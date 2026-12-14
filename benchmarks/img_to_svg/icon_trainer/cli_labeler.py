"""Label unknown icons using an installed LLM CLI (Gemini CLI / Claude CLI) or Gemini REST API.

No MCP server is required: this module spawns the user's CLI directly via ``subprocess`` (in the
background or from the Icon Studio web UI) with a single composite image showing BOTH:
  1. Left: zoomed icon crop (128x128) so thin strokes / white-on-dark glyphs are crystal clear,
  2. Right: surrounding screen context with a red box around the icon so app-specific icons
     (e.g. YouTube Shorts, Google Maps Layers, Grab/Shopee buttons) are named accurately.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

TRAINER_DIR = Path(__file__).resolve().parent
IMG_TO_SVG_DIR = TRAINER_DIR.parent
if str(IMG_TO_SVG_DIR) not in sys.path:
    sys.path.insert(0, str(IMG_TO_SVG_DIR))

from icon_trainer import library as lib

log = logging.getLogger(__name__)

SIGLIP_NAMES_FILE = IMG_TO_SVG_DIR / "assets" / "siglip2" / "names.json"

_vocab_cache: set[str] | None = None


def _extra_path() -> str:
    """Include common user/nvm bin directories when locating CLI binaries."""
    parts = [os.environ.get("PATH", "")]
    home = Path.home()
    for p in (home / ".local" / "bin", home / ".npm-global" / "bin", Path("/usr/local/bin")):
        if p.is_dir():
            parts.append(str(p))
    nvm_dir = home / ".nvm" / "versions" / "node"
    if nvm_dir.is_dir():
        for ver in sorted(nvm_dir.iterdir(), reverse=True):
            b = ver / "bin"
            if b.is_dir():
                parts.append(str(b))
    return os.pathsep.join(p for p in parts if p)


def find_cli(name: str) -> str | None:
    return shutil.which(name, path=_extra_path())


def _api_key() -> str:
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        if os.environ.get(k):
            return os.environ[k].strip()
    env_file = IMG_TO_SVG_DIR.parents[1] / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and v.strip():
                return v.strip().strip('"').strip("'")
    return ""


def detect_backends() -> dict[str, Any]:
    """Report which CLI / API backends are ready on this machine."""
    gemini_bin = find_cli("gemini")
    claude_bin = find_cli("claude")
    has_key = bool(_api_key())
    recommended = "gemini" if gemini_bin else ("claude" if claude_bin else ("gemini_api" if has_key else "none"))
    return {
        "gemini": {"available": bool(gemini_bin), "path": gemini_bin or "", "install_hint": "npm install -g @google/gemini-cli"},
        "claude": {"available": bool(claude_bin), "path": claude_bin or "", "install_hint": ""},
        "gemini_api": {"available": has_key, "path": "REST API (gemini-3.1-flash-lite)" if has_key else ""},
        "recommended": recommended,
    }


def _load_vocab() -> set[str]:
    global _vocab_cache
    if _vocab_cache is None:
        if SIGLIP_NAMES_FILE.exists():
            try:
                _vocab_cache = set(json.loads(SIGLIP_NAMES_FILE.read_text(encoding="utf-8")))
            except Exception:
                _vocab_cache = set()
        else:
            _vocab_cache = set()
    return _vocab_cache


def make_composite_image(crop_path: Path, context_path: Path | None, out_path: Path) -> Path:
    """Create a side-by-side image: zoomed icon crop on the left + red-boxed context on the right."""
    crop = Image.open(crop_path).convert("RGB")
    zoom = crop.resize((128, 128), Image.Resampling.NEAREST if max(crop.size) <= 32 else Image.Resampling.LANCZOS)

    pad = 16
    header = 24
    if context_path and context_path.exists():
        ctx = Image.open(context_path).convert("RGB")
        scale = min(1.0, 260 / max(ctx.height, 1), 360 / max(ctx.width, 1))
        if scale < 1.0:
            ctx = ctx.resize((max(1, int(ctx.width * scale)), max(1, int(ctx.height * scale))), Image.Resampling.LANCZOS)
        H = max(zoom.height, ctx.height) + pad * 2 + header
        W = zoom.width + ctx.width + pad * 3
        canvas = Image.new("RGB", (W, H), (236, 239, 244))
        draw = ImageDraw.Draw(canvas)
        draw.text((pad, 6), "ICON (zoom)", fill=(20, 20, 20))
        draw.text((pad * 2 + zoom.width, 6), "CONTEXT (red box)", fill=(180, 20, 20))
        canvas.paste(zoom, (pad, header + pad))
        draw.rectangle([pad - 1, header + pad - 1, pad + zoom.width, header + pad + zoom.height], outline=(120, 120, 120))
        canvas.paste(ctx, (pad * 2 + zoom.width, header + pad))
    else:
        W, H = zoom.width + pad * 2, zoom.height + pad * 2 + header
        canvas = Image.new("RGB", (W, H), (236, 239, 244))
        draw = ImageDraw.Draw(canvas)
        draw.text((pad, 6), "ICON (zoom)", fill=(20, 20, 20))
        canvas.paste(zoom, (pad, header + pad))

    canvas.save(out_path, format="PNG")
    return out_path


def build_prompt(model_guess: str = "") -> str:
    hint = f' Current weak model guess: "{model_guess}" (may be wrong).' if model_guess else ""
    return (
        "You are naming a mobile UI icon for an Android automation wireframe.\n"
        "The image shows the zoomed icon on the left and its surrounding screen context (red box) on the right."
        f"{hint}\n"
        "Rules:\n"
        "1. Reply with STRICT JSON ONLY (no markdown fence, no extra prose): "
        '{"label": "<short english name>", "is_noise": false, "reason": "<short Vietnamese or English note>"}\n'
        "2. Name by visual shape/symbol (1 to 3 lowercase English words):\n"
        "   - If it is a stylistic variant of a standard UI icon, use the standard name "
        "(e.g. 'back', 'chevron right', 'search', 'shopping cart', 'notifications', 'settings', 'menu', "
        "'more vert', 'share', 'favorite', 'close', 'add', 'filter', 'location', 'star').\n"
        "   - Only invent a specific short name when the symbol itself is visually distinct and app-specific "
        "(e.g. 'shorts', 'layers', 'qr code', 'delivery bike', 'coin', 'wallet').\n"
        "3. If the red box is NOT an icon (e.g. random photo fragment, clipped text, background noise), "
        'set "is_noise": true and "label": "".'
    )


def parse_llm_json(raw: str) -> dict[str, Any]:
    """Extract {"label", "is_noise", "reason"} robustly from CLI stdout."""
    text = str(raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    m = re.search(r"\{[^{}]*\}", text, flags=re.DOTALL)
    if m:
        try:
            obj = json.loads(m.group(0))
            return {
                "label": lib.normalize_label(obj.get("label", "")),
                "is_noise": bool(obj.get("is_noise", False)),
                "reason": str(obj.get("reason", "")).strip()[:240],
            }
        except Exception:
            pass
    first_line = text.splitlines()[0].strip() if text else ""
    return {
        "label": lib.normalize_label(first_line),
        "is_noise": False,
        "reason": first_line[:240],
    }


def _call_gemini_cli(img_path: Path, prompt: str, model: str, timeout: int = 90) -> str:
    exe = find_cli("gemini")
    if not exe:
        raise FileNotFoundError("Không tìm thấy lệnh `gemini` trên PATH. Cài bằng: npm install -g @google/gemini-cli")
    env = os.environ.copy()
    env["PATH"] = _extra_path()
    full_prompt = f"@{img_path}\n{prompt}"
    cmd = [exe]
    if model:
        cmd += ["-m", model]
    cmd += ["-p", full_prompt]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, cwd=str(img_path.parent))
    if proc.returncode != 0:
        raise RuntimeError(f"gemini CLI exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:300]}")
    return proc.stdout.strip()


def _call_claude_cli(img_path: Path, prompt: str, timeout: int = 90) -> str:
    exe = find_cli("claude")
    if not exe:
        raise FileNotFoundError("Không tìm thấy lệnh `claude` trên PATH.")
    env = os.environ.copy()
    env["PATH"] = _extra_path()
    full_prompt = f"Inspect the image file at `{img_path}` using Read tool.\n{prompt}"
    cmd = [exe, "-p", full_prompt, "--allowedTools", "Read", "--output-format", "text"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"claude CLI exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:300]}")
    return proc.stdout.strip()


def _call_gemini_api(img_path: Path, prompt: str, model: str, timeout: int = 45) -> str:
    key = _api_key()
    if not key:
        raise RuntimeError("Thiếu GEMINI_API_KEY / GOOGLE_API_KEY trong môi trường hoặc file .env")
    m = model or "gemini-3.1-flash-lite"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={key}"
    b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
    payload = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": "image/png", "data": b64}},
                {"text": prompt},
            ]
        }],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 128},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    cands = data.get("candidates") or []
    parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
    return "".join(p.get("text", "") for p in parts).strip()


def label_image(
    crop_path: Path,
    context_path: Path | None = None,
    *,
    backend: str = "auto",
    model: str = "gemini-3.1-flash-lite",
    model_guess: str = "",
) -> dict[str, Any]:
    """Call the selected CLI/API to name one icon. Returns {label, is_noise, reason, backend, in_vocab}."""
    avail = detect_backends()
    chosen = avail["recommended"] if backend == "auto" else backend
    if chosen == "none":
        raise RuntimeError("Không có backend CLI/API nào sẵn sàng (cài `gemini` CLI, `claude` CLI hoặc đặt GEMINI_API_KEY).")

    prompt = build_prompt(model_guess)
    with tempfile.TemporaryDirectory(prefix="icon_cli_") as td:
        comp = make_composite_image(crop_path, context_path, Path(td) / "icon_composite.png")
        if chosen == "gemini":
            raw = _call_gemini_cli(comp, prompt, model=model)
        elif chosen == "claude":
            raw = _call_claude_cli(comp, prompt)
        elif chosen == "gemini_api":
            raw = _call_gemini_api(comp, prompt, model=model)
        else:
            raise ValueError(f"Unknown backend: {chosen}")

    parsed = parse_llm_json(raw)
    vocab = _load_vocab()
    parsed["backend"] = chosen
    parsed["in_vocab"] = bool(parsed["label"] and parsed["label"] in vocab)
    return parsed


def label_icon_by_id(
    icon_id: str,
    *,
    backend: str | None = None,
    model: str | None = None,
    lib_dir: Path = lib.LIB_DIR,
) -> dict[str, Any]:
    """Label a single icon in ``icon_trainer/data`` and save ``cli_guess`` / ``cli_reason`` back to index.json."""
    index = lib.load_index(lib_dir)
    if icon_id not in index:
        raise KeyError(f"Icon {icon_id} not found")
    item = index[icon_id]
    cfg = lib.load_config(lib_dir)
    use_backend = backend or cfg.get("cli_backend", "auto")
    use_model = model or cfg.get("cli_model", "gemini-3.1-flash-lite")

    crop_path = lib_dir / item["crop_file"]
    ctx_rel = item.get("context_file") or ""
    ctx_path = (lib_dir / ctx_rel) if ctx_rel else None

    res = label_image(
        crop_path, ctx_path,
        backend=use_backend,
        model=use_model,
        model_guess=item.get("model_guess", ""),
    )
    reason = res["reason"]
    if res["is_noise"]:
        reason = f"[NHIỄU] {reason}".strip()
    updated = lib.update_icon(
        icon_id,
        cli_guess=res["label"],
        cli_backend=res["backend"],
        cli_reason=reason,
        rebuild=False,
        lib_dir=lib_dir,
    )
    return {"item": updated, "result": res}

