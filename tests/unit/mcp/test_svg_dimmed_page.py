"""A page dimmed behind a popup: what lies behind cannot be tapped (run d666eea5 step 13, L-261)."""

from pathlib import Path

import pytest

pytest.importorskip("cv2")
from artemis.vision.svg_observation import build_svg_observation  # noqa: E402

FIXTURES = Path(__file__).parents[2] / "fixtures" / "svg_regression"


def _elements(name):
    return build_svg_observation((FIXTURES / name).read_bytes())["elements"]


def test_only_the_popup_can_be_tapped():
    els = _elements("popup_over_dimmed_page.jpg")
    assert any(e["text"] == "Đã hiểu" for e in els)
    assert not [e for e in els if e.get("data_icon") in ("add", "latin cross")]
    assert not [e for e in els if e["bounds"][1] > 1700 and e["bounds"][3] < 2700]


def test_a_dark_app_with_a_light_keyboard_is_not_a_dimmed_page():
    import cv2
    from artemis.vision.svg_convert.overlays import nav_bar_top, scrim_bands

    img = cv2.imread(str(FIXTURES / "dark_search_with_light_keyboard.jpg"))
    assert scrim_bands(img, nav_bar_top(img)) == []
