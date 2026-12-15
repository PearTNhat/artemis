"""L-159: unchecked Chrome radio / checkbox read as "(circle icon)" / "(square icon)" (run 665aac6d).

A radio right under the pinned header: its outer contour merged with the bar, only the inner contour was found
(3 px inside the ring) and the 1.5 r clear-around test hit the bar. A checkbox's outer contour read circularity
0.69 (< 0.7). Fixed by shape only: retry an EMPTY box grown by a few px, a wide arc above / below that runs past
both sides is a bar's edge, and a square box may go down to 0.65.
"""

from pathlib import Path

from artemis.vision.svg_observation import build_svg_observation

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"


def _controls(name):
    o = build_svg_observation((_FIX / name).read_bytes())
    return {(e["data_kind"], e["text"]) for e in o["elements"] if e.get("data_kind") in ("radio", "checkbox")}, o


def test_radio_under_a_pinned_header_and_checkbox_are_controls():
    found, o = _controls("chrome_radio_under_header.jpg")
    assert ("radio", "Không") in found
    assert ("checkbox", "Trân châu đen") in found
    assert not [e for e in o["elements"] if e["text"] in ("(circle icon)", "(square icon)")]


def test_checkbox_with_a_rounder_outer_contour_is_a_checkbox():
    found, _ = _controls("chrome_checkbox_circ069.jpg")
    assert ("checkbox", "Thêm ly đá riêng") in found
