"""Run the choice-control classifier (trained by benchmarks/img_to_svg/choice_cnn/train.py) with OpenCV DNN, no torch.

    clf = ChoiceCNN()
    kinds = clf.predict(img_bgr, boxes)   # [(class, prob), ...]; class in radio_off/on, check_off/on, switch_off/on, other
Crops are made like in training: a square 1.35 x the box's long side around the box, 40 px, centre 32 px."""
from __future__ import annotations

import json
import os
from functools import lru_cache

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "models")


def _edge_bg(img, b):
    """Off-screen part of a crop is filled with the background around the box (not a stretched edge row:
    a control cut by the screen edge became a smear, 15/12)."""
    import numpy as _np
    h, w = img.shape[:2]
    x1, y1, x2, y2 = (int(max(0, min(v, lim))) for v, lim in zip(b, (w, h, w, h)))
    pad = max(4, int((b[3] - b[1]) * 0.3))
    ring = img[max(0, y1 - pad):min(h, y2 + pad), max(0, x1 - pad):min(w, x2 + pad)].reshape(-1, 3)
    return [int(v) for v in _np.median(ring, axis=0)] if len(ring) else [255, 255, 255]


def crop(img: np.ndarray, b) -> np.ndarray:
    w, h = b[2] - b[0], b[3] - b[1]
    side = max(w, h) * 1.35
    s = max(2, int(round(side)))
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    pad = cv2.copyMakeBorder(img, s, s, s, s, cv2.BORDER_CONSTANT, value=_edge_bg(img, b))
    x1, y1 = int(round(cx - side / 2)) + s, int(round(cy - side / 2)) + s
    return cv2.resize(pad[y1:y1 + s, x1:x1 + s], (40, 40), interpolation=cv2.INTER_AREA)


def prep(c: np.ndarray) -> np.ndarray:
    c = cv2.resize(c[2:38, 2:38], (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    c = (c - c.mean()) / (c.std() + 8.0)
    return c.transpose(2, 0, 1)


@lru_cache(maxsize=1)
def _net():
    path = os.environ.get("ARTEMIS_CHOICE_CNN_MODEL") or os.path.join(MODEL, "choice_cnn.onnx")  # A/B of model files
    return cv2.dnn.readNetFromONNX(path), json.load(open(os.path.join(MODEL, "choice_cnn_classes.json")))


def predict(img: np.ndarray, boxes) -> list[tuple[str, float]]:
    if not len(boxes):
        return []
    net, classes = _net()
    x = np.stack([prep(crop(img, b)) for b in boxes])
    net.setInput(x)
    z = net.forward()
    z = np.exp(z - z.max(1, keepdims=True))
    p = z / z.sum(1, keepdims=True)
    return [(classes[int(k)], float(p[i, k])) for i, k in enumerate(p.argmax(1))]
