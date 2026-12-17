"""L-183: a text line may reuse the words read on an earlier screen only when it is the very same line."""

import cv2
import numpy as np
import pytest

from artemis.vision import svg_observation

svg_observation._converter()  # puts the converter on sys.path

import img_to_svg as m  # noqa: E402
from line_match import ink_of, same_line  # noqa: E402


def _line(text, *, pad=6, fg=20, bg=255):
    (w, h), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 1.6, 3)
    img = np.full((h + base + 2 * pad, w + 2 * pad, 3), bg, np.uint8)
    cv2.putText(img, text, (pad, h + pad), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (fg,) * 3, 3, cv2.LINE_AA)
    return img


@pytest.mark.parametrize("a,b", [("Chon Ly 2", "Chon Ly 3"), ("Them vao gio hang - 42.000", "Them vao gio hang - 60.000"),
                                 ("+3.000", "+5.000"), ("Tower A", "Tower B")])
def test_one_changed_character_is_another_line(a, b):
    assert same_line(ink_of(_line(a)), ink_of(_line(a, pad=9)))  # same line, the detector's box moved a little
    assert not same_line(ink_of(_line(a)), ink_of(_line(b)))


def test_lookup_returns_the_old_text_only_for_the_same_line(monkeypatch):
    def entry(img):
        return m._line_vec(img), img.shape[1], img.shape[0], ink_of(img)

    old, new = _line("Total of your order - 42.000"), _line("Total of your order - 43.000")
    v, w, h, ink = entry(old)
    monkeypatch.setattr(m, "_LINE_CACHE", [(v, w, h, "Total of your order - 42.000", ink)])
    v2, w2, h2, ink2 = entry(new)
    assert float(v @ v2) >= 0.95  # the whole-line correlation alone cannot tell them apart
    assert m._cache_lookup(v2, w2, h2, ink2) is None
    assert m._cache_lookup(v, w, h, ink) == "Total of your order - 42.000"
