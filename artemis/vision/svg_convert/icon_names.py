"""Name icons while converting a screenshot to SVG, using the real pixels (not the simplified SVG path).

For each numbered icon with no text, the icon is cut from the screenshot and named:
  1. Dekho UI Classify Small (icon_dekho.py), kept only when sure (sigmoid >= 0.95);
  2. otherwise SigLIP 2 base-patch32-256 (icon_siglip.py): closest of ~9.4k icon names, all leftover icons
     of one screen in a single batch, kept only when its cosine >= SIGLIP_MIN; below that the icon stays unnamed
     and the SVG keeps its drawing (a wrong name misleads the model more than a shape it has to read).
The name is stored on the element (El.icon) and written to the SVG as data-icon="...".
Shape rules (svg_enrich, data-shape) still run afterwards on the SVG and take priority where they fire.
On 96 hand-checked icons: rules -> Dekho S -> SigLIP 2 names 92 right, 4 wrong (README, report_100_icons_eval).

Cost on CPU: Dekho ~5 ms per icon, SigLIP ~40 ms per icon (batched, cached by crop hash); models load once
(~1 s, ~1 GB RAM). If onnxruntime or a model file is missing, that step is skipped and the SVG is produced as before.
"""

from __future__ import annotations

import logging

import numpy as np

log = logging.getLogger(__name__)

KINDS = ("icon", "tile")  # tile: coloured square with a glyph (app grid / settings rows)
# SigLIP cosine floor. On the 96 hand-labelled crops (click_verify/icon_visual_gt.json) that reach SigLIP every
# name scores >= 0.155, right and wrong mixed at 0.155-0.19; on the 110-case screens the junk names score lower:
# share button -> "text rotate up" 0.136, sheet handle -> "table down" 0.131, "camera plus" 0.143.
SIGLIP_MIN = 0.15
_models: dict = {}


def _load():
    from .icon_models import INSTALL_COMMAND, missing_files

    if "dekho" not in _models:
        for name in ("dekho", "siglip2"):
            _models[name] = None
            absent = missing_files(name)
            if absent:
                log.warning("Icon model '%s' is not installed (%s): icons without text get fewer or no names. "
                            "Install: %s", name, absent[0].parent, INSTALL_COMMAND)
                continue
            try:
                _models[name] = _open(name)
            except Exception as exc:  # optional step: never break the conversion
                log.warning("Icon model '%s' disabled: %s", name, exc)
    return _models["dekho"], _models["siglip2"]


def _open(name: str):
    if name == "dekho":
        from . import icon_dekho
        return icon_dekho.IconDekho(min_score=0.95)
    from . import icon_siglip
    return icon_siglip.IconSiglip()


def name_crops(crops: list) -> list[tuple[str, str]]:
    """[(name, source)] for PIL RGB icon crops; ("", "") when nothing names it."""
    res = name_crops_detailed(crops)
    return [(n, s) for n, s, _ in res]


def name_crops_detailed(crops: list) -> list[tuple[str, str, float]]:
    """[(name, source, score)] for PIL RGB icon crops: learned prototypes -> Dekho -> SigLIP."""
    dekho, siglip = _load()
    out: list[tuple[str, str, float]] = [("", "", 0.0)] * len(crops)
    try:
        from .icon_trainer import library as _lib
    except Exception:
        _lib = None

    rest = []
    for j, c in enumerate(crops):
        if _lib is not None:
            ln, ls = _lib.lookup_fast(c)
            if ln:
                out[j] = (ln, "learned", ls)
                continue
        if dekho is not None:
            name, score, _ = dekho.predict(c)
            if name:
                out[j] = (name, "dekho", score)
                continue
        rest.append(j)
    if rest and siglip is not None:
        for j, (name, score) in zip(rest, siglip.predict_many([crops[j] for j in rest])):
            if score >= SIGLIP_MIN:
                out[j] = (name, "siglip", score)
            else:
                out[j] = ("", "siglip_low", score)
    return out


def name_icons(img_bgr: np.ndarray, els: list) -> int:
    """Set El.icon on unlabeled, numbered icons. Returns how many were named."""
    from PIL import Image
    H, W = img_bgr.shape[:2]
    todo = [e for e in els if e.kind in KINDS and e.i >= 0 and not e.label
            and min(e.w, e.h) >= 6 and max(e.w, e.h) <= 0.2 * W]
    buttons = [e for e in els if is_icon_button(e, W)]
    if not (todo or buttons) or _load() == (None, None):
        return 0
    rgb = Image.fromarray(img_bgr[:, :, ::-1])
    crops = []
    for e in todo:
        x1, y1, x2, y2 = e.box
        p = 0.25 * max(e.w, e.h)
        crops.append(rgb.crop((max(0, int(x1 - p)), max(0, int(y1 - p)), min(W, int(x2 + p)), min(H, int(y2 + p)))))
    for e in buttons:  # the glyph sits in the middle: crop the inner 80% (drops the disc edge and the map corners;
        x1, y1, x2, y2 = e.box  # Maps location button: whole box -> "rotate phone", inner 80% -> "target off")
        dx, dy = 0.1 * e.w, 0.1 * e.h
        crops.append(rgb.crop((max(0, int(x1 + dx)), max(0, int(y1 + dy)), min(W, int(x2 - dx)), min(H, int(y2 - dy)))))
    todo = todo + buttons
    from .icon_clean import clean_crop  # icon floating over a photo: name the glyph alone, not the clutter around it
    for j, e in enumerate(todo):
        c = clean_crop(img_bgr, e.box)
        if c is not None:
            crops[j] = c

    try:
        from .icon_trainer import library as _lib
        cap_cfg = _lib.load_config()
    except Exception:
        _lib, cap_cfg = None, {}

    auto_cap = bool(cap_cfg.get("auto_capture", False))
    cap_thr = float(cap_cfg.get("siglip_capture_below", 0.19))

    n = 0
    for e, c, (name, src, score) in zip(todo, crops, name_crops_detailed(crops)):
        if name:
            e.icon = name
            e.fill = ink_fill(img_bgr, e.box)
            n += 1
        if auto_cap and _lib is not None and src not in ("learned", "dekho") and (not name or score < cap_thr):
            try:
                _lib.capture_icon(
                    c, img_bgr, e.box,
                    model_guess=name,
                    model_source=src,
                    model_score=score,
                )
            except Exception as exc:
                log.debug("Failed to auto-capture icon: %s", exc)
    return n


def is_icon_button(e, W: int) -> bool:
    """A numbered, unlabelled, roughly square block small enough to be a button (round map button, FAB): the glyph
    drawn inside it was never a separate numbered icon, so the button itself is named from its pixels."""
    return (e.kind == "block" and e.i >= 0 and not e.label and not e.icon and min(e.w, e.h) >= 24
            and max(e.w, e.h) <= 0.2 * W and 0.75 <= e.w / max(e.h, 1) <= 1.33)


def ink_fill(img_bgr: np.ndarray, box) -> str:
    """"solid" or "outline": share of the icon box covered by ink (Otsu split, ink = the class not touching the
    border). Filled glyphs (star, heart, home) cover ~0.45+ of their box, outline glyphs ~0.15-0.3."""
    import cv2
    x1, y1, x2, y2 = (int(v) for v in box)
    g = cv2.cvtColor(img_bgr[max(0, y1):y2, max(0, x1):x2], cv2.COLOR_BGR2GRAY)
    if g.size < 16:
        return ""
    _, m = cv2.threshold(g, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    border = np.concatenate([m[0], m[-1], m[:, 0], m[:, -1]])
    ink = m if border.mean() < 0.5 else 1 - m  # background = majority class on the border
    return "solid" if ink.mean() >= 0.4 else "outline"
