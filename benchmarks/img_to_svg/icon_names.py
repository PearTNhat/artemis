"""Name icons while converting a screenshot to SVG, using the real pixels (not the simplified SVG path).

For each numbered icon with no text, the icon is cut from the screenshot and named:
  1. Dekho UI Classify Small (icon_dekho.py), kept only when sure (sigmoid >= 0.95);
  2. otherwise the tiny Material-Icons CNN (icon_cnn.py), kept when prob >= 0.5;
  3. otherwise left unnamed.
The name is stored on the element (El.icon) and written to the SVG as data-icon="...".
Shape rules (svg_enrich, data-shape) still run afterwards on the SVG and take priority where they fire.

Cost on CPU: Dekho ~4-9 ms and the CNN ~1 ms per icon; models load once (~0.3 s, ~230 MB RAM).
If onnxruntime or a model file is missing, naming is skipped and the SVG is produced as before.
"""

from __future__ import annotations

import logging

import numpy as np

log = logging.getLogger(__name__)

KINDS = ("icon", "tile")  # tile: coloured square with a glyph (app grid / settings rows)
_models: dict = {}


def _load():
    if "dekho" not in _models:
        try:
            import icon_cnn
            import icon_dekho
            _models["dekho"] = icon_dekho.IconDekho(min_score=0.95)
            _models["cnn"] = icon_cnn.IconCNN(min_prob=0.5)
            _models["cnn_mod"] = icon_cnn
        except Exception as exc:  # optional step: never break the conversion
            log.warning("icon naming disabled: %s", exc)
            _models["dekho"] = None
    return _models["dekho"]


def name_one(rgb_crop) -> tuple[str, str]:
    """(name, source) for one icon crop (PIL RGB); ("", "") when no model is sure."""
    dekho = _load()
    if dekho is None:
        return "", ""
    name, _, _ = dekho.predict(rgb_crop)
    if name:
        return name, "dekho"
    cnn_mod = _models["cnn_mod"]
    name, _, _ = _models["cnn"].predict(cnn_mod.from_crop(rgb_crop))
    return (cnn_mod.words(name), "cnn") if name else ("", "")


def name_icons(img_bgr: np.ndarray, els: list) -> int:
    """Set El.icon on unlabeled, numbered icons. Returns how many were named."""
    from PIL import Image
    H, W = img_bgr.shape[:2]
    todo = [e for e in els if e.kind in KINDS and e.i >= 0 and not e.label
            and min(e.w, e.h) >= 6 and max(e.w, e.h) <= 0.2 * W]
    if not todo or _load() is None:
        return 0
    rgb = Image.fromarray(img_bgr[:, :, ::-1])
    n = 0
    for e in todo:
        x1, y1, x2, y2 = e.box
        p = 0.25 * max(e.w, e.h)
        crop = rgb.crop((max(0, int(x1 - p)), max(0, int(y1 - p)), min(W, int(x2 + p)), min(H, int(y2 + p))))
        name, _ = name_one(crop)
        if name:
            e.icon = name
            n += 1
    return n
