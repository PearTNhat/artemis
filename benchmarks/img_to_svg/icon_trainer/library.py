"""Self-learning icon library: capture unknown icons, deduplicate, manage review, and match fast.

Data layout under ``icon_trainer/data/``:
  - ``index.json``: metadata of all captured icons, each with status:
      * ``pending``  - newly captured / low-confidence icon waiting for CLI labeling & user review
      * ``approved`` - approved by user, active immediately via ``prototypes.npz`` (no retrain needed)
      * ``trained``  - approved AND already merged into an ``icon_cnn`` training run (still active)
      * ``ignored``  - false positive / clutter (skipped on future captures)
  - ``config.json``: runtime toggles (``auto_capture``, ``auto_label_cli``, ``cli_backend``, thresholds)
  - ``crops/<id>.png``: clean icon crop (RGB)
  - ``contexts/<id>.jpg``: surrounding screen region with red box around the icon (for human + LLM context)
  - ``prototypes.npz``: fast lookup table (32x32 normalised ink masks + optional SigLIP embeddings)
  - ``train_export/<label>/*.png``: exported real-app icons ready for ``train_icon_cnn.py --extra-dir``
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

log = logging.getLogger(__name__)

TRAINER_DIR = Path(__file__).resolve().parent
IMG_TO_SVG_DIR = TRAINER_DIR.parent
LIB_DIR = TRAINER_DIR / "data"
INDEX_FILE = LIB_DIR / "index.json"
CONFIG_FILE = LIB_DIR / "config.json"
PROTO_FILE = LIB_DIR / "prototypes.npz"
CROPS_DIR = LIB_DIR / "crops"
CONTEXTS_DIR = LIB_DIR / "contexts"
EXPORT_DIR = LIB_DIR / "train_export"

VALID_STATUSES = ("pending", "approved", "trained", "ignored")
DEFAULT_CONFIG: dict[str, Any] = {
    "auto_capture": False,          # True -> icon_names captures unknown/low-conf icons automatically
    "auto_label_cli": False,        # True -> newly captured icons trigger background CLI labeling
    "cli_backend": "auto",          # "auto" | "gemini" | "claude" | "gemini_api"
    "cli_model": "gemini-3.1-flash-lite",
    "siglip_capture_below": 0.19,   # capture unnamed icons or SigLIP hits below this cosine
    "mask_match_min": 0.92,         # fast 32x32 mask cosine threshold (tier 0)
    "siglip_match_min": 0.88,       # SigLIP visual-prototype cosine threshold
    "dedup_mask_min": 0.94,         # treat two captured icons as same if mask cosine >= this
}

_lock = threading.RLock()
_proto_cache: dict[str, Any] = {"mtime": -1.0, "data": None}
_config_cache: dict[str, Any] = {"mtime": -1.0, "data": None}
_label_threads: set[str] = set()


def _ensure_img_to_svg_on_path() -> None:
    if str(IMG_TO_SVG_DIR) not in sys.path:
        sys.path.insert(0, str(IMG_TO_SVG_DIR))


def _ensure_dirs(lib_dir: Path = LIB_DIR) -> None:
    (lib_dir / "crops").mkdir(parents=True, exist_ok=True)
    (lib_dir / "contexts").mkdir(parents=True, exist_ok=True)


def normalize_label(raw: str) -> str:
    """Normalise an icon label to clean lowercase words ('Arrow_Back!' -> 'arrow back')."""
    s = str(raw or "").strip().lower()
    s = s.replace("_", " ").replace("-", " ")
    s = re.sub(r"[^a-z0-9 +/]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:48]


def crop_to_mask_vec(rgb: Image.Image, size: int = 32) -> np.ndarray | None:
    """Convert a PIL RGB icon crop to a unit-length float32 32x32 ink-mask vector (background-invariant)."""
    arr = np.asarray(rgb.convert("RGB"))
    if arr.size == 0 or arr.shape[0] < 2 or arr.shape[1] < 2:
        return None
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    border = np.concatenate([bw[0], bw[-1], bw[:, 0], bw[:, -1]])
    ink = (bw == 0) if border.mean() >= 127.5 else (bw > 0)
    ys, xs = np.nonzero(ink)
    if len(xs) < 4:
        g = cv2.resize(gray.astype(np.float32), (size, size), interpolation=cv2.INTER_AREA).reshape(-1)
        g = g - g.mean()
        n = float(np.linalg.norm(g))
        return (g / n).astype(np.float32) if n > 1e-6 else None
    sub = ink[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
    h, w = sub.shape
    k = (size - 2) / max(h, w)
    nh, nw = max(1, round(h * k)), max(1, round(w * k))
    resized = cv2.resize(sub.astype(np.uint8) * 255, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.zeros((size, size), dtype=np.float32)
    y0, x0 = (size - nh) // 2, (size - nw) // 2
    canvas[y0: y0 + nh, x0: x0 + nw] = (resized > 96).astype(np.float32)
    vec = canvas.reshape(-1)
    norm = float(np.linalg.norm(vec))
    return (vec / norm).astype(np.float32) if norm > 1e-6 else None


def crop_hash(rgb: Image.Image) -> str:
    """Stable short ID from the normalised mask (or 32x32 grayscale if blank)."""
    vec = crop_to_mask_vec(rgb)
    if vec is not None:
        bits = (vec > 0.01).astype(np.uint8).tobytes()
        return hashlib.sha1(bits).hexdigest()[:12]
    raw = np.asarray(rgb.convert("L").resize((32, 32))).tobytes()
    return hashlib.sha1(raw).hexdigest()[:12]


def make_context_crop(img_bgr: np.ndarray, box: tuple[int, int, int, int], pad_px: int = 140) -> np.ndarray:
    """Cut a context window around ``box`` and draw a red rectangle showing which icon is being inspected."""
    H, W = img_bgr.shape[:2]
    x1, y1, x2, y2 = [int(round(v)) for v in box]
    cx1, cy1 = max(0, x1 - pad_px), max(0, y1 - pad_px)
    cx2, cy2 = min(W, x2 + pad_px), min(H, y2 + pad_px)
    ctx = img_bgr[cy1:cy2, cx1:cx2].copy()
    rx1, ry1 = max(0, x1 - cx1 - 2), max(0, y1 - cy1 - 2)
    rx2, ry2 = min(ctx.shape[1] - 1, x2 - cx1 + 2), min(ctx.shape[0] - 1, y2 - cy1 + 2)
    cv2.rectangle(ctx, (rx1, ry1), (rx2, ry2), (0, 0, 255), 2)
    return ctx


def load_config(lib_dir: Path = LIB_DIR) -> dict[str, Any]:
    cfg_path = lib_dir / "config.json"
    with _lock:
        if lib_dir == LIB_DIR and cfg_path.exists():
            mt = cfg_path.stat().st_mtime
            if _config_cache["mtime"] == mt and _config_cache["data"] is not None:
                return dict(_config_cache["data"])
        cfg = dict(DEFAULT_CONFIG)
        if cfg_path.exists():
            try:
                cfg.update(json.loads(cfg_path.read_text(encoding="utf-8")))
            except Exception as exc:
                log.warning("Failed to read %s: %s", cfg_path, exc)
        env_cap = os.environ.get("ARTEMIS_ICON_CAPTURE")
        if env_cap is not None:
            cfg["auto_capture"] = env_cap.strip().lower() in ("1", "true", "yes", "on")
        env_cli = os.environ.get("ARTEMIS_ICON_AUTO_CLI")
        if env_cli is not None:
            cfg["auto_label_cli"] = env_cli.strip().lower() in ("1", "true", "yes", "on")
        if lib_dir == LIB_DIR and cfg_path.exists():
            _config_cache["mtime"] = cfg_path.stat().st_mtime
            _config_cache["data"] = dict(cfg)
        return cfg


def save_config(updates: dict[str, Any], lib_dir: Path = LIB_DIR) -> dict[str, Any]:
    _ensure_dirs(lib_dir)
    with _lock:
        cfg = load_config(lib_dir)
        for k, v in updates.items():
            if k in DEFAULT_CONFIG:
                cfg[k] = v
        cfg_path = lib_dir / "config.json"
        cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        if lib_dir == LIB_DIR:
            _config_cache["mtime"] = cfg_path.stat().st_mtime
            _config_cache["data"] = dict(cfg)
        return cfg


def load_index(lib_dir: Path = LIB_DIR) -> dict[str, dict[str, Any]]:
    idx_path = lib_dir / "index.json"
    with _lock:
        if not idx_path.exists():
            return {}
        try:
            data = json.loads(idx_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception as exc:
            log.warning("Failed to read %s: %s", idx_path, exc)
            return {}


def save_index(index: dict[str, dict[str, Any]], lib_dir: Path = LIB_DIR) -> None:
    _ensure_dirs(lib_dir)
    idx_path = lib_dir / "index.json"
    tmp = idx_path.with_suffix(".json.tmp")
    with _lock:
        tmp.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(idx_path)


def rebuild_prototypes(lib_dir: Path = LIB_DIR, compute_siglip: bool = True) -> dict[str, int]:
    """Rebuild ``prototypes.npz`` from all ``approved`` and ``trained`` icons."""
    _ensure_dirs(lib_dir)
    _ensure_img_to_svg_on_path()
    with _lock:
        index = load_index(lib_dir)
        active = [item for item in index.values()
                  if item.get("status") in ("approved", "trained") and normalize_label(item.get("label", ""))]
        proto_path = lib_dir / "prototypes.npz"
        if not active:
            if proto_path.exists():
                proto_path.unlink()
            if lib_dir == LIB_DIR:
                _proto_cache["mtime"] = -1.0
                _proto_cache["data"] = None
            return {"active": 0, "with_siglip": 0}

        ids: list[str] = []
        labels: list[str] = []
        masks: list[np.ndarray] = []
        crops_for_siglip: list[Image.Image] = []

        for item in active:
            crop_path = lib_dir / item["crop_file"]
            if not crop_path.exists():
                continue
            try:
                rgb = Image.open(crop_path).convert("RGB")
            except Exception:
                continue
            vec = crop_to_mask_vec(rgb)
            if vec is None:
                continue
            ids.append(item["id"])
            labels.append(normalize_label(item["label"]))
            masks.append(vec)
            crops_for_siglip.append(rgb)

        if not ids:
            if proto_path.exists():
                proto_path.unlink()
            return {"active": 0, "with_siglip": 0}

        siglip_vecs = np.zeros((0, 0), dtype=np.float32)
        if compute_siglip and crops_for_siglip:
            try:
                import icon_siglip
                sig = icon_siglip.IconSiglip()
                batch = np.stack([sig.preprocess(c) for c in crops_for_siglip])
                siglip_vecs = sig.sess.run(None, {"pixel_values": batch})[0].astype(np.float32)
                norms = np.linalg.norm(siglip_vecs, axis=1, keepdims=True)
                siglip_vecs = siglip_vecs / np.maximum(norms, 1e-8)
            except Exception as exc:
                log.debug("SigLIP embeddings skipped during prototype rebuild: %s", exc)
                siglip_vecs = np.zeros((0, 0), dtype=np.float32)

        np.savez_compressed(
            proto_path,
            ids=np.array(ids, dtype=object),
            labels=np.array(labels, dtype=object),
            masks=np.stack(masks).astype(np.float32),
            siglip=siglip_vecs,
        )
        if lib_dir == LIB_DIR:
            _proto_cache["mtime"] = -1.0
            _proto_cache["data"] = None
        return {"active": len(ids), "with_siglip": int(siglip_vecs.shape[0])}


def _load_prototypes(lib_dir: Path = LIB_DIR) -> dict[str, Any] | None:
    proto_path = lib_dir / "prototypes.npz"
    if not proto_path.exists():
        return None
    with _lock:
        mt = proto_path.stat().st_mtime
        if lib_dir == LIB_DIR and _proto_cache["mtime"] == mt:
            return _proto_cache["data"]
        try:
            with np.load(proto_path, allow_pickle=True) as z:
                data = {
                    "ids": list(z["ids"]),
                    "labels": list(z["labels"]),
                    "masks": np.asarray(z["masks"], dtype=np.float32),
                    "siglip": np.asarray(z["siglip"], dtype=np.float32),
                }
        except Exception as exc:
            log.warning("Failed to load %s: %s", proto_path, exc)
            data = None
        if lib_dir == LIB_DIR:
            _proto_cache["mtime"] = mt
            _proto_cache["data"] = data
        return data


def lookup_fast(rgb: Image.Image, min_score: float | None = None, lib_dir: Path = LIB_DIR) -> tuple[str | None, float]:
    """Tier-0 fast lookup (<0.5 ms) against approved/trained icon masks."""
    proto = _load_prototypes(lib_dir)
    if not proto or proto["masks"].size == 0:
        return None, 0.0
    vec = crop_to_mask_vec(rgb)
    if vec is None:
        return None, 0.0
    sims = proto["masks"] @ vec
    best = int(np.argmax(sims))
    score = float(sims[best])
    thr = load_config(lib_dir)["mask_match_min"] if min_score is None else min_score
    return (str(proto["labels"][best]) if score >= thr else None), score


def lookup_siglip(emb: np.ndarray, min_score: float | None = None, lib_dir: Path = LIB_DIR) -> tuple[str | None, float]:
    """Match a unit-length SigLIP image embedding against approved/trained icon prototypes."""
    proto = _load_prototypes(lib_dir)
    if not proto or proto["siglip"].size == 0 or proto["siglip"].shape[1] != emb.shape[-1]:
        return None, 0.0
    sims = proto["siglip"] @ emb.astype(np.float32)
    best = int(np.argmax(sims))
    score = float(sims[best])
    thr = load_config(lib_dir)["siglip_match_min"] if min_score is None else min_score
    return (str(proto["labels"][best]) if score >= thr else None), score


def _find_duplicate(vec: np.ndarray | None, index: dict[str, dict[str, Any]], lib_dir: Path, thr: float) -> str | None:
    if vec is None or not index:
        return None
    for iid, item in index.items():
        crop_path = lib_dir / item["crop_file"]
        if not crop_path.exists():
            continue
        try:
            other = crop_to_mask_vec(Image.open(crop_path).convert("RGB"))
        except Exception:
            continue
        if other is not None and float(np.dot(vec, other)) >= thr:
            return iid
    return None


def capture_icon(
    crop_rgb: Image.Image,
    img_bgr: np.ndarray | None = None,
    box: tuple[int, int, int, int] | None = None,
    *,
    source_screen: str = "",
    model_guess: str = "",
    model_source: str = "",
    model_score: float = 0.0,
    lib_dir: Path = LIB_DIR,
    trigger_cli: bool | None = None,
) -> tuple[dict[str, Any], bool]:
    """Save an unknown/low-confidence icon into ``pending`` (deduplicated). Returns (item, is_new)."""
    _ensure_dirs(lib_dir)
    cfg = load_config(lib_dir)
    iid = crop_hash(crop_rgb)
    vec = crop_to_mask_vec(crop_rgb)
    now = time.strftime("%Y-%m-%d %H:%M:%S")

    with _lock:
        index = load_index(lib_dir)
        existing_id = iid if iid in index else _find_duplicate(vec, index, lib_dir, float(cfg["dedup_mask_min"]))
        if existing_id is not None:
            item = index[existing_id]
            item["seen_count"] = int(item.get("seen_count", 1)) + 1
            item["last_seen"] = now
            if source_screen and source_screen not in item.get("screens", []):
                item.setdefault("screens", []).append(source_screen)
                item["screens"] = item["screens"][-10:]
            save_index(index, lib_dir)
            return item, False

        crop_rel = f"crops/{iid}.png"
        crop_rgb.convert("RGB").save(lib_dir / crop_rel)

        ctx_rel = ""
        if img_bgr is not None and box is not None:
            ctx_img = make_context_crop(img_bgr, box)
            ctx_rel = f"contexts/{iid}.jpg"
            cv2.imwrite(str(lib_dir / ctx_rel), ctx_img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])

        item = {
            "id": iid,
            "status": "pending",
            "label": "",
            "cli_guess": "",
            "cli_backend": "",
            "cli_reason": "",
            "model_guess": model_guess,
            "model_source": model_source,
            "model_score": round(float(model_score), 4),
            "crop_file": crop_rel,
            "context_file": ctx_rel,
            "size": [crop_rgb.width, crop_rgb.height],
            "box": [int(round(v)) for v in box] if box is not None else None,
            "screens": [source_screen] if source_screen else [],
            "seen_count": 1,
            "created_at": now,
            "last_seen": now,
            "approved_at": "",
            "trained_at": "",
        }
        index[iid] = item
        save_index(index, lib_dir)

    should_cli = cfg["auto_label_cli"] if trigger_cli is None else trigger_cli
    if should_cli:
        spawn_background_cli_label(iid, lib_dir=lib_dir)
    return item, True


def spawn_background_cli_label(icon_id: str, lib_dir: Path = LIB_DIR) -> bool:
    """Ask the configured CLI to suggest a label in a background daemon thread (never blocks conversion)."""
    with _lock:
        if icon_id in _label_threads:
            return False
        _label_threads.add(icon_id)

    def _worker():
        try:
            from icon_trainer import cli_labeler
            cli_labeler.label_icon_by_id(icon_id, lib_dir=lib_dir)
        except Exception as exc:
            log.warning("Background CLI labeling failed for %s: %s", icon_id, exc)
        finally:
            with _lock:
                _label_threads.discard(icon_id)

    t = threading.Thread(target=_worker, name=f"icon-cli-{icon_id}", daemon=True)
    t.start()
    return True


def update_icon(
    icon_id: str,
    *,
    label: str | None = None,
    status: str | None = None,
    cli_guess: str | None = None,
    cli_backend: str | None = None,
    cli_reason: str | None = None,
    rebuild: bool = True,
    lib_dir: Path = LIB_DIR,
) -> dict[str, Any]:
    """Update label/status of an icon and refresh prototypes when active set changes."""
    with _lock:
        index = load_index(lib_dir)
        if icon_id not in index:
            raise KeyError(f"Icon {icon_id} not found")
        item = index[icon_id]
        old_status = item.get("status")
        old_label = item.get("label")
        now = time.strftime("%Y-%m-%d %H:%M:%S")

        if label is not None:
            item["label"] = normalize_label(label)
        if cli_guess is not None:
            item["cli_guess"] = normalize_label(cli_guess)
        if cli_backend is not None:
            item["cli_backend"] = cli_backend
        if cli_reason is not None:
            item["cli_reason"] = str(cli_reason)[:240]
        if status is not None:
            if status not in VALID_STATUSES:
                raise ValueError(f"Invalid status: {status}")
            if status in ("approved", "trained"):
                if not item.get("label"):
                    item["label"] = normalize_label(item.get("cli_guess") or item.get("model_guess") or "")
                if not item.get("label"):
                    raise ValueError("Cannot approve an icon without a label")
                item["approved_at"] = item.get("approved_at") or now
            if status == "trained":
                item["trained_at"] = now
            item["status"] = status

        save_index(index, lib_dir)
        needs_rebuild = rebuild and (
            old_status != item.get("status")
            or (item.get("status") in ("approved", "trained") and old_label != item.get("label"))
        )

    if needs_rebuild:
        rebuild_prototypes(lib_dir=lib_dir)
    return item


def delete_icon(icon_id: str, lib_dir: Path = LIB_DIR) -> bool:
    with _lock:
        index = load_index(lib_dir)
        item = index.pop(icon_id, None)
        if item is None:
            return False
        for rel in (item.get("crop_file"), item.get("context_file")):
            if rel:
                p = lib_dir / rel
                if p.exists():
                    p.unlink(missing_ok=True)
        save_index(index, lib_dir)
        was_active = item.get("status") in ("approved", "trained")
    if was_active:
        rebuild_prototypes(lib_dir=lib_dir)
    return True


def export_for_cnn(lib_dir: Path = LIB_DIR, export_dir: Path | None = None) -> dict[str, Any]:
    """Export all ``approved`` and ``trained`` icons into ``<export_dir>/<snake_label>/<id>.png``."""
    target = export_dir or (lib_dir / "train_export")
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    index = load_index(lib_dir)
    exported_ids: list[str] = []
    classes: set[str] = set()
    for item in index.values():
        if item.get("status") not in ("approved", "trained"):
            continue
        lbl = normalize_label(item.get("label", ""))
        if not lbl:
            continue
        src = lib_dir / item["crop_file"]
        if not src.exists():
            continue
        cls_dir = target / lbl.replace(" ", "_")
        cls_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, cls_dir / f"{item['id']}.png")
        exported_ids.append(item["id"])
        classes.add(lbl)
    return {
        "export_dir": str(target),
        "count": len(exported_ids),
        "classes": len(classes),
        "ids": exported_ids,
    }


def mark_trained(icon_ids: list[str] | None = None, lib_dir: Path = LIB_DIR) -> int:
    """Transition ``approved`` icons to ``trained`` after a CNN training run completes."""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    n = 0
    with _lock:
        index = load_index(lib_dir)
        for iid, item in index.items():
            if icon_ids is not None and iid not in icon_ids:
                continue
            if item.get("status") == "approved" and item.get("label"):
                item["status"] = "trained"
                item["trained_at"] = now
                n += 1
        if n:
            save_index(index, lib_dir)
    return n


def scan_directory(
    folder: str | Path,
    *,
    limit: int = 20,
    threshold: float | None = None,
    capture_all: bool = False,
    lib_dir: Path = LIB_DIR,
) -> dict[str, Any]:
    """Scan screenshots in ``folder`` and capture unknown / low-confidence icons into ``pending``."""
    _ensure_img_to_svg_on_path()
    import img_to_svg as s
    import icon_names
    from icon_clean import clean_crop

    root = Path(folder).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(f"Folder not found: {root}")
    files = sorted(
        [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
    )[:limit]

    cfg = load_config(lib_dir)
    cap_thr = float(cfg["siglip_capture_below"] if threshold is None else threshold)
    added = 0
    duped = 0
    scanned = 0
    dekho, siglip = icon_names._load()

    for fp in files:
        img_bgr = cv2.imread(str(fp))
        if img_bgr is None:
            continue
        scanned += 1
        b = fp.read_bytes()
        r = s.convert(b, output="wire", icon_names=False)
        els = r.get("elements") or []
        H, W = img_bgr.shape[:2]
        todo = [e for e in els if e.kind in icon_names.KINDS and e.i >= 0 and not e.label
                and min(e.w, e.h) >= 6 and max(e.w, e.h) <= 0.2 * W]
        buttons = [e for e in els if icon_names.is_icon_button(e, W)]
        if not (todo or buttons):
            continue
        rgb = Image.fromarray(img_bgr[:, :, ::-1])
        crops = []
        for e in todo:
            x1, y1, x2, y2 = e.box
            p = 0.25 * max(e.w, e.h)
            crops.append(rgb.crop((max(0, int(x1 - p)), max(0, int(y1 - p)), min(W, int(x2 + p)), min(H, int(y2 + p)))))
        for e in buttons:
            x1, y1, x2, y2 = e.box
            dx, dy = 0.1 * e.w, 0.1 * e.h
            crops.append(rgb.crop((max(0, int(x1 + dx)), max(0, int(y1 + dy)), min(W, int(x2 - dx)), min(H, int(y2 - dy)))))
        all_els = todo + buttons
        for j, e in enumerate(all_els):
            c = clean_crop(img_bgr, e.box)
            if c is not None:
                crops[j] = c

        rest = []
        scores: list[tuple[str, str, float]] = [("", "", 0.0)] * len(crops)
        for j, c in enumerate(crops):
            ln, ls = lookup_fast(c, lib_dir=lib_dir)
            if ln:
                scores[j] = (ln, "learned", ls)
                continue
            if dekho is not None:
                dn, ds, _ = dekho.predict(c)
                if dn:
                    scores[j] = (dn, "dekho", ds)
                    continue
            rest.append(j)
        if rest and siglip is not None:
            for j, (sn, ss) in zip(rest, siglip.predict_many([crops[j] for j in rest])):
                scores[j] = (sn, "siglip", ss)

        for e, c, (gname, gsrc, gscore) in zip(all_els, crops, scores):
            if gsrc == "learned":
                continue
            needs_review = capture_all or (gsrc != "dekho" and gscore < cap_thr)
            if not needs_review:
                continue
            _, is_new = capture_icon(
                c, img_bgr, e.box,
                source_screen=str(fp.relative_to(root)) if fp.is_relative_to(root) else fp.name,
                model_guess=gname,
                model_source=gsrc,
                model_score=gscore,
                lib_dir=lib_dir,
                trigger_cli=False,
            )
            if is_new:
                added += 1
            else:
                duped += 1

    return {"scanned_screens": scanned, "added": added, "duplicates": duped, "folder": str(root)}

