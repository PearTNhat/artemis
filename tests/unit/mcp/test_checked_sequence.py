"""L-256: with a rule against a final step armed, every tap of a sequence is checked on the screen the tap before left."""

import asyncio
import base64
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from artemis.agents.flash.user_rules import UserRules
from artemis.mcp.action_types import ActionResult
from tests.unit.mcp.test_stale_field_guard import H, W, _Judge, _executor, _png

KEY_A = {"index": 1, "text": "Three", "data_kind": "block", "bounds": [60, 900, 260, 1000], "center": [160, 950]}
KEY_B = {"index": 2, "text": "Zero", "data_kind": "block", "bounds": [400, 900, 600, 1000], "center": [500, 950]}


def _keypad(typed="", b="0", body="Enter the amount"):
    img = np.full((H, W, 3), 255, np.uint8)
    for k in range(5):
        cv2.putText(img, f"{body} {k}", (40, 260 + 110 * k), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (60, 60, 60), 3)
    cv2.putText(img, typed, (400, 860), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
    for el, name in ((KEY_A, "3"), (KEY_B, b)):
        x1, y1, x2, y2 = el["bounds"]
        cv2.rectangle(img, (x1, y1), (x2, y2), (180, 180, 180), -1)
        cv2.putText(img, name, (x1 + 20, y2 - 30), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 3)
    return _png(img)


def _other_page():
    """Another page with the same button in the same place."""
    img = cv2.imdecode(np.frombuffer(_keypad(), np.uint8), 1)
    img[180:880] = (40, 120, 230)
    return _png(img)


class _Phone:
    """The screen changes by taps only: ``screens[k]`` is what the phone shows after ``k`` taps."""

    started = True

    def __init__(self, *screens):
        self.screens, self.taps, self.observed = screens, [], 0

    async def call(self, name, args):
        self.taps += [tuple(p) for p in args["sequence"]]
        return ActionResult.success(name, "Tapped in sequence.")

    async def screenshot_b64(self, timeout=8.0, **_):
        shot = self.screens[min(len(self.taps), len(self.screens) - 1)]
        if shot is None:
            raise RuntimeError("no frame")
        return base64.b64encode(shot).decode()

    async def observe(self, settle_ms=0, **_):
        self.observed += 1
        return SimpleNamespace(ok=True, hierarchy_ok=True, screenshot_path=None, scrollable=None, height=H, width=W,
                               elements_text="NEW SCREEN", elements=[dict(KEY_A)], timings={})


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    monkeypatch.setattr("artemis.mcp.commitment_gate._LIVE_RETRY_DELAY_S", 0)
    monkeypatch.setattr("artemis.mcp.action_executor.McpActionExecutor._SETTLE_CHANGE_WINDOW_S", 0)


def _tap(phone, targets, *, armed=True):
    ex = _executor(phone, judge=_Judge() if armed else None)
    ex.agent_name = "flash"
    ex.pre_screenshot_bytes = phone.screens[0]
    if armed:
        ex.safety_judge_rules = UserRules(must_not=["order"], confirmed=True)
    listed = [KEY_A, KEY_B]
    state = SimpleNamespace(indexed_elements=listed, indexed_points=[e["center"] for e in listed],
                            screen_scrollable=False)
    return asyncio.run(ex.execute("click_sequence", {"targets": targets, "target_descriptions": ["key"] * len(targets)}, "c1", state, index_elements=listed,
                                  skip_observe=True))


def test_a_target_replaced_by_the_first_tap_is_not_tapped():
    phone = _Phone(_keypad(), _keypad(b="PAY"))
    res = _tap(phone, [1, 2])
    assert len(phone.taps) == 1 and res.status == "error"
    assert "1 of 2" in res.text_summary and "Nothing was tapped" not in res.text_summary
    assert res.ui_elements_text == "NEW SCREEN"


def test_the_same_button_on_another_page_is_not_tapped():
    phone = _Phone(_keypad(), _other_page())
    assert _tap(phone, [1, 2]).status == "error" and len(phone.taps) == 1


def test_a_screen_that_cannot_be_read_ends_the_sequence():
    phone = _Phone(_keypad(), None)
    assert _tap(phone, [1, 2]).status == "error" and len(phone.taps) == 1


def test_keys_of_a_keypad_are_all_tapped():
    phone = _Phone(_keypad(), _keypad("3"), _keypad("30"), _keypad("300"))
    assert _tap(phone, [1, 2, 2]).status == "success" and len(phone.taps) == 3


def test_without_a_rule_the_sequence_goes_out_in_one_call():
    phone = _Phone(_keypad(), _keypad(b="PAY"))
    assert _tap(phone, [1, 2], armed=False).status == "success" and len(phone.taps) == 2 and phone.observed == 0
