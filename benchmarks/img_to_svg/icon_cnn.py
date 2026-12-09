"""Name an icon with the tiny CNN trained by train_icon_cnn.py (2.6M params, OpenCV DNN, no torch).

Input is a binary ink mask, from either source:
    from_crop(rgb)   - icon cut from the screenshot (at conversion time, the image is still there)
    from_svg(el)     - icon redrawn from its SVG <path> (only the SVG is available)
    name, prob, top = IconCNN().predict(mask)

`name` is None when the top probability is below `min_prob`. The classes are Material Icons names; aliases with
the same glyph are joined by '|' in classes.json, and `words()` turns 'notifications|...' into 'notifications'.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "assets", "icon_cnn")
N = 32


@lru_cache(maxsize=1)
def _word_freq() -> dict:
    """How often each word appears across all class names: common words ('add', 'circle') describe a glyph
    better than rare ones ('control', 'point')."""
    from collections import Counter
    c = Counter()
    for cls in json.load(open(os.path.join(MODEL_DIR, "classes.json"))):
        for n in cls.split("|"):
            c.update(n.split("_"))
    return c


def words(name: str) -> str:
    """Readable name: the alias made of the most common words ('control_point|add_circle_outline' -> 'add circle outline')."""
    f = _word_freq()
    best = max(name.split("|"), key=lambda n: (min(f[w] for w in n.split("_")), -len(n)))
    return best.replace("_", " ")


def from_crop(rgb) -> np.ndarray | None:
    import icon_match
    return icon_match.crop_mask(rgb)


def from_svg(el) -> np.ndarray | None:
    import icon_match
    import svg_enrich
    m = svg_enrich.icon_mask(el, size=96, glyph_only=False)
    return None if m is None else icon_match._norm_mask(m > 0)


@lru_cache(maxsize=1)
def _net():
    net = cv2.dnn.readNetFromONNX(os.path.join(MODEL_DIR, "icon_cnn.onnx"))
    classes = json.load(open(os.path.join(MODEL_DIR, "classes.json")))
    return net, classes


class IconCNN:
    def __init__(self, min_prob: float = 0.5):
        self.min_prob = min_prob

    def predict(self, mask: np.ndarray | None, k: int = 3):
        if mask is None:
            return None, 0.0, []
        net, classes = _net()
        net.setInput(mask.astype(np.float32)[None, None])
        z = net.forward()[0].astype(np.float64)
        p = np.exp(z - z.max())
        p /= p.sum()
        idx = np.argsort(-p)[:k]
        top = [(classes[i], float(p[i])) for i in idx]
        name = top[0][0] if top[0][1] >= self.min_prob else None
        return name, top[0][1], top
