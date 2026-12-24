"""icon_clean: a round button over a photo is cleaned; an icon on a plain background or on a launcher tile is not."""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from artemis.vision.svg_convert.icon_clean import clean_crop, is_busy  # noqa: E402

BOX = (100, 100, 200, 200)


def _photo(seed=1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = cv2.resize(rng.integers(0, 255, (30, 30, 3), dtype=np.uint8), (300, 300), interpolation=cv2.INTER_NEAREST)
    return cv2.GaussianBlur(img, (31, 31), 0)  # photo-like: smooth colour patches


def _plus(img, c=(255, 255, 255)):
    cv2.line(img, (130, 150), (170, 150), c, 6)
    cv2.line(img, (150, 130), (150, 170), c, 6)


def test_round_button_on_photo_is_cleaned():
    img = _photo()
    cv2.circle(img, (150, 150), 50, (60, 60, 60), -1)  # dark translucent-looking disc
    _plus(img)
    assert is_busy(img, BOX)
    out = clean_crop(img, BOX)
    assert out is not None
    a = np.asarray(out.convert("L"))
    assert (a < 128).mean() > 0.03 and a[0, 0] == 255  # black glyph on white, photo gone


def test_plain_background_untouched():
    img = np.full((300, 300, 3), 250, np.uint8)
    cv2.circle(img, (150, 150), 50, (120, 120, 120), -1)
    _plus(img)
    assert not is_busy(img, BOX) and clean_crop(img, BOX) is None


def test_circle_inside_tile_untouched():
    img = _photo(2)
    cv2.rectangle(img, (95, 95), (205, 205), (200, 200, 200), -1)  # tile filling the box
    cv2.circle(img, (150, 150), 34, (90, 90, 90), -1)  # a disc drawn on it (gear, clock face)
    assert clean_crop(img, BOX) is None
