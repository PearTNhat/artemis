"""L-134: SVG element flags read whole state tokens ("unchecked" is not checked)."""
from artemis.vision.svg_observation import _element


def _el(kind, state):
    return _element({"index": 1, "kind": kind, "state": state, "label": "x", "bounds": [0, 0, 10, 10]})


def test_unchecked_and_unselected_are_not_flagged():
    assert "checked" not in _el("radio", "unchecked")
    assert "checked" not in _el("checkbox", "unchecked")
    assert "selected" not in _el("block", "unselected")
    assert "checked" not in _el("switch", "off under-nav-bar")


def test_checked_selected_on_focused_are_flagged():
    assert _el("radio", "checked")["checked"] is True
    assert _el("switch", "on")["checked"] is True
    assert _el("block", "selected")["selected"] is True
    assert _el("outline", "focused")["focused"] is True
    assert _el("text", "low-contrast")["unavailable"] is True
