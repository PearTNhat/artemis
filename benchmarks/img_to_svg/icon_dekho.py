"""Name an icon crop with Dekho UI Classify Small (MobileNetV4-Small, Apache-2.0, by Shikhar Srivastava;
https://huggingface.co/shikhar-cs-eng/dekho-ui-classify-small, ONNX export, onnxruntime on CPU, no torch).

Input is the icon cut from the screenshot (at conversion time the image is still available) or an image drawn
from the SVG path. Preprocessing follows the release's dekho_ui_classify.py: fit into 96x96 keeping the aspect ratio
(Lanczos), pad with the median colour of the four corners, ImageNet mean/std. Scores are independent sigmoids.

    name, score, top = IconDekho().predict(rgb_crop)
"""

from __future__ import annotations

import json
import os
from functools import lru_cache

import numpy as np
from PIL import Image, ImageOps

MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "dekho")


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort
    s = ort.InferenceSession(os.path.join(MODEL_DIR, "dekho-ui-classify-small.onnx"), providers=["CPUExecutionProvider"])
    labels = json.load(open(os.path.join(MODEL_DIR, "labels.json"), encoding="utf-8"))
    cfg = json.load(open(os.path.join(MODEL_DIR, "preprocessing.json"), encoding="utf-8"))
    return s, labels, cfg


def preprocess(rgb: Image.Image, cfg: dict) -> np.ndarray:
    rgb = rgb.convert("RGB")
    px = np.asarray(rgb)
    fill = tuple(int(v) for v in np.median(px[[0, 0, -1, -1], [0, -1, 0, -1]], axis=0))
    n = cfg["input_size"]
    a = np.asarray(ImageOps.pad(rgb, (n, n), Image.Resampling.LANCZOS, color=fill), np.float32).transpose(2, 0, 1) / 255
    a = (a - np.array(cfg["mean"], np.float32)[:, None, None]) / np.array(cfg["std"], np.float32)[:, None, None]
    return a[None].astype(np.float32)


class IconDekho:
    def __init__(self, min_score: float = 0.95):
        self.min_score = min_score

    def predict(self, rgb: Image.Image | None, k: int = 3):
        if rgb is None or rgb.width < 2 or rgb.height < 2:
            return None, 0.0, []
        s, labels, cfg = _session()
        z = s.run(None, {s.get_inputs()[0].name: preprocess(rgb, cfg)})[0][0].astype(np.float64)
        p = 1 / (1 + np.exp(-z))
        idx = np.argsort(-p)[:k]
        top = [(labels[i], float(p[i])) for i in idx]
        return (top[0][0] if top[0][1] >= self.min_score else None), top[0][1], top
