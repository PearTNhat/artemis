"""L-165: an element half hidden under a pinned bar loses its data-i (data-state="cut-off")."""
from pathlib import Path

import numpy as np
import pytest

from artemis.vision.cut_off import bar_edges, cut_off_elements, hide

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"


def _page():
    """720x1280 white page; a text row sliced at y=1000 by a bar (shadow line) holding a wide button."""
    img = np.full((1280, 720, 3), 255, np.uint8)
    img[1000:1003, :] = 200  # the bar's top shadow, full width
    img[1100:1180, 40:680] = (40, 80, 230)  # the pinned button
    img[980:1000, 100:300] = 20  # the upper half of a text line, cut at the bar edge
    img[600:640, 100:300] = 20  # a whole text line
    els = [{"index": 1, "kind": "text", "label": "Whole line", "bounds": [100, 600, 300, 640]},
           {"index": 2, "kind": "text", "label": "Half line", "bounds": [100, 980, 300, 1000]},
           {"index": 3, "kind": "block", "label": "Add to basket", "bounds": [40, 1100, 680, 1180]}]
    return img, els


def test_bottom_bar_edge_is_found_above_the_pinned_button():
    img, els = _page()
    assert any(abs(y - 1000) <= 3 and s == "bottom" for y, s in bar_edges(img, els))


def test_half_text_line_at_the_bar_edge_is_cut_off_whole_line_is_not():
    img, els = _page()
    assert cut_off_elements(img, els, 720) == [2]


def test_no_bar_no_cut():
    img, els = _page()
    img[1000:1003, :] = 255
    assert cut_off_elements(img, els, 720) == []


def test_hide_drops_the_number():
    svg = '<text data-i="7" x="1" y="2">Half</text>'
    out = hide(svg, 7)
    assert 'data-i="7"' not in out and 'data-state="cut-off"' in out


@pytest.mark.parametrize("name,gone", [
    ("chrome_radio_under_header.jpg", ["Trân châu trắng"]),   # half under the bottom action bar
    ("radio_cut_by_header.jpg", ["Knong"]),                     # radio row half under the sticky header (OCR of "Không")
])
def test_real_screens(name, gone):
    cv2 = pytest.importorskip("cv2")
    from artemis.vision.svg_observation import build_svg_observation

    img = cv2.imread(str(FIX / name))
    o = build_svg_observation(cv2.imencode(".png", img)[1].tobytes())
    texts = [e.get("text") or "" for e in o["elements"]]
    for g in gone:
        assert g not in texts, (g, texts)
        assert f">{g}</text>" in o["svg"]  # still drawn, without a number
    assert 'data-state="cut-off"' in o["svg"]
    assert any(t.startswith(("Thêm vào giỏ", "Trà Sữa")) for t in texts)  # the bar's own content stays


def test_numbers_stay_dense_after_cut():
    cv2 = pytest.importorskip("cv2")
    import re
    from artemis.vision.svg_observation import build_svg_observation

    img = cv2.imread(str(FIX / "chrome_radio_under_header.jpg"))
    o = build_svg_observation(cv2.imencode(".png", img)[1].tobytes())
    nums = sorted({int(n) for n in re.findall(r' data-i="(\d+)"', o["svg"])})
    assert nums == list(range(1, len(o["elements"]) + 1))
    assert [e["index"] for e in o["elements"]] == nums
