"""A dark popup on a dark page, seen by comparing with the screen before it (L-262)."""

import asyncio
import base64
from pathlib import Path
from types import SimpleNamespace

import pytest

cv2 = pytest.importorskip("cv2")
import numpy as np  # noqa: E402

from artemis.mcp import observation  # noqa: E402

FIXTURES = Path(__file__).parents[2] / "fixtures" / "svg_regression"
PAGE = (FIXTURES / "dark_alarms_page.jpg").read_bytes()
POPUP = (FIXTURES / "dark_alarms_popup.jpg").read_bytes()


def _img(data):
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def _png(img):
    return cv2.imencode(".png", img)[1].tobytes()


def _see(monkeypatch, *shots):
    """The elements of the last of these screens, observed one after the other."""
    monkeypatch.setattr("artemis.vision.svg_swipe.keyboard_top", _none)
    ctx = SimpleNamespace(device=SimpleNamespace(device_width=0, device_height=0), data_engine=None)
    left = list(shots)

    async def screen_data(*_a, **_k):
        shot = left.pop(0)
        h, w = _img(shot).shape[:2]
        return SimpleNamespace(base64=base64.b64encode(shot).decode(), width=w, height=h, elements=[])

    controller = SimpleNamespace(get_screen_data=screen_data)
    for _ in shots:
        out, _raw = asyncio.run(observation.observe(ctx, controller, settle_ms=0, persist=False))
        assert out.hierarchy_ok
    return out.elements


async def _none(*_a, **_k):
    return None


def _texts(elements):
    return " | ".join(str(e.get("text") or "") for e in elements)


def test_only_the_dark_popup_can_be_tapped(monkeypatch):
    shown = _texts(_see(monkeypatch, PAGE, POPUP))
    assert "Cancel" in shown and "OK" in shown and "PM" in shown
    assert not [w for w in ("Bedtime", "Timers", "Alarms", "Not scheduled", "Tomorrow", "add icon") if w in shown]


def test_the_popup_is_still_known_on_the_next_look_and_forgotten_when_it_closes(monkeypatch):
    again = _img(POPUP)
    again[560:600, 100:300] = again[560:600, 100:300] // 2  # something moved inside the popup
    assert "Bedtime" not in _texts(_see(monkeypatch, PAGE, POPUP, _png(again)))
    assert "Bedtime" in _texts(_see(monkeypatch, PAGE, POPUP, PAGE))


def test_a_control_drawn_over_the_dimmed_page_can_be_tapped(monkeypatch):
    """A player's buttons, a floating back button: the page is dimmed, they are not."""
    img = (_img(PAGE) * 0.4).astype(np.uint8)
    cv2.circle(img, (360, 900), 60, (255, 255, 255), -1)
    cv2.putText(img, "GO", (322, 918), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 5)
    els = _see(monkeypatch, PAGE, _png(img))
    assert [e for e in els if abs((e["bounds"][1] + e["bounds"][3]) / 2 - 900) < 40
            and abs((e["bounds"][0] + e["bounds"][2]) / 2 - 360) < 40]
    assert "Bedtime" not in _texts(els)


def test_another_dark_page_is_not_a_dimmed_one(monkeypatch):
    img = np.full_like(_img(PAGE), 28)
    cv2.putText(img, "Settings", (60, 700), cv2.FONT_HERSHEY_SIMPLEX, 2, (240, 240, 240), 4)
    assert "Settings" in _texts(_see(monkeypatch, PAGE, _png(img)))
    assert "Bedtime" in _texts(_see(monkeypatch, _png(img), PAGE))
