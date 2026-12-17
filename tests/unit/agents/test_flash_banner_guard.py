"""L-178: a tap on the spot a notification covers presses the notification: hide it first."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from artemis.agents.flash.banner_guard import BannerGuardMixin, tap_points_on_banner

W, H = 1080, 2400
BOX = (40, 100, 1040, 420)
ELS = [
    {"index": 1, "text": "New message", "center": [400, 200], "bounds": [120, 170, 700, 230], "overlay": True},
    {"index": 2, "text": "Size L", "center": [300, 900], "bounds": [100, 870, 500, 930]},
]


def test_tap_points():
    assert tap_points_on_banner("click", {"target": 1}, ELS, BOX, W, H)
    assert not tap_points_on_banner("click", {"target": 2}, ELS, BOX, W, H)
    assert tap_points_on_banner("click", {"target": [500, 100]}, ELS, BOX, W, H)  # 240 px: on it
    assert not tap_points_on_banner("click", {"target": [500, 400]}, ELS, BOX, W, H)
    assert tap_points_on_banner("click_sequence", {"targets": [2, [500, 100]]}, ELS, BOX, W, H)
    assert not tap_points_on_banner("swipe", {"target": 1}, ELS, BOX, W, H)
    assert not tap_points_on_banner("click", {"target": 1}, ELS, None, W, H)


class _Exec:
    def __init__(self):
        self.calls = []

    async def execute(self, name, args, tc_id, state):
        self.calls.append((name, args))
        return SimpleNamespace(status="success")


class _Runner(BannerGuardMixin):
    def __init__(self):
        self.ctx = SimpleNamespace(last_svg_banner=BOX, device=SimpleNamespace(device_width=W, device_height=H))
        self.executor = _Exec()


def test_tap_on_the_banner_flicks_it_away_once_and_refuses_the_tap():
    r = _Runner()
    note = asyncio.run(r._tap_under_banner("click", {"target": [500, 100]}, ELS, None, "t1"))
    assert note and "flicked away" in note
    assert r.executor.calls == [("swipe", {"target": 1, "direction": "down"})]
    assert r._last_guard_event["guard"] == "tap_under_banner"
    # the same banner again (the flick did not move it): the tap goes through, no second flick
    assert asyncio.run(r._tap_under_banner("click", {"target": [500, 100]}, ELS, None, "t2")) is None
    assert len(r.executor.calls) == 1


def test_tap_elsewhere_leaves_the_banner_alone():
    r = _Runner()
    assert asyncio.run(r._tap_under_banner("click", {"target": 2}, ELS, None, "t1")) is None
    assert r.executor.calls == []
