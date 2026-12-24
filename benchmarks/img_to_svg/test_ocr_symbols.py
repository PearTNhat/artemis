"""ocr_symbols: ≥ / ≤ glyph test, star chip split and reattach (synthetic images, no models)."""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from artemis.vision.svg_convert.ocr_symbols import clean_repeated_ocr_words, detect_ge_le, reattach, split_symbols  # noqa: E402


def _ge_mask(flip=False) -> np.ndarray:
    m = np.zeros((30, 20), np.uint8)
    cv2.polylines(m, [np.array([[2, 2], [17, 10], [2, 18]])], False, 1, 2)  # ">" opens to the left
    m[25:28, 2:18] = 1  # flat bar below
    return m[:, ::-1].copy() if flip else m


def test_detect_ge_le():
    assert detect_ge_le(_ge_mask()) == "≥"
    assert detect_ge_le(_ge_mask(flip=True)) == "≤"
    eq = np.zeros((30, 20), np.uint8)
    eq[8:11, 2:18] = 1
    eq[19:22, 2:18] = 1
    assert detect_ge_le(eq) == ""  # "=": two bars, no chevron


def _chip(star_color=(40, 200, 250)) -> tuple[np.ndarray, dict]:
    img = np.full((60, 200, 3), 245, np.uint8)
    img[15:45, 20:40][_ge_mask().astype(bool)] = (60, 60, 60)  # ≥
    cv2.putText(img, "4", (48, 44), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (60, 60, 60), 3)  # digit
    cv2.circle(img, (110, 30), 12, star_color, -1)  # coloured glyph standing in for the star
    return img, {"position": [{"x": 10, "y": 10}, {"x": 130, "y": 10}, {"x": 130, "y": 50}, {"x": 10, "y": 50}]}


def test_split_and_reattach_star_chip():
    img, r = _chip()
    s = split_symbols(img, r, is_star=lambda im, b: True)
    xs = [p["x"] for p in s["position"]]
    assert s["_prefix"] == "≥" and s["_star"] and min(xs) > 10 and max(xs) < 130  # only the digit is read
    s["text"] = "4"
    reattach([s])
    xs = [p["x"] for p in s["position"]]
    assert s["text"] == "≥4 ★" and (min(xs), max(xs)) == (10, 130)  # full box again


def test_non_star_trailing_glyph_stays():
    img, r = _chip()
    s = split_symbols(img, r, is_star=lambda im, b: False)
    assert "_star" not in s and max(p["x"] for p in s["position"]) == 130


def test_long_or_plain_line_untouched():
    img = np.full((60, 600, 3), 245, np.uint8)
    cv2.putText(img, "plain text line", (10, 44), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (60, 60, 60), 2)
    r = {"position": [{"x": 5, "y": 10}, {"x": 590, "y": 10}, {"x": 590, "y": 50}, {"x": 5, "y": 50}]}
    assert split_symbols(img, r, is_star=lambda im, b: True) is r


def test_clean_repeated_ocr_words_preserves_numbers_and_single_chars():
    assert (
        clean_repeated_ocr_words("chi nhong này nhần này thí thí thí thí thí thi thi thi thi thi t")
        == "chi nhong này nhần này thí"
    )
    assert clean_repeated_ocr_words("thí thí thí thí") == "thí"
    assert clean_repeated_ocr_words("bật bật bật bật chế độ") == "bật chế độ"
    assert clean_repeated_ocr_words("Ha Ha Ha") == "Ha Ha Ha"
    assert clean_repeated_ocr_words("0000 0000 0000 0000") == "0000 0000 0000 0000"
    assert clean_repeated_ocr_words("1111 1111 1111 1111") == "1111 1111 1111 1111"
    assert clean_repeated_ocr_words("120.000") == "120.000"
    assert clean_repeated_ocr_words("A A A A A") == "A A A A A"
