"""L-179 / L-181: nothing is sent when the target is no longer where the model saw it (run bb54c25d step 9)."""

import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock

import cv2
import numpy as np
import pytest

from artemis.agents.flash.user_rules import UserRules
from artemis.mcp.action_types import ActionResult

W, H = 720, 1280
FIELD = {"index": 1, "text": "Search", "data_kind": "block", "bounds": [20, 300, 700, 400], "center": [360, 350]}


def _png(img):
    return cv2.imencode(".png", img)[1].tobytes()


def _page(hint="Search food"):
    img = np.full((H, W, 3), 255, np.uint8)
    cv2.rectangle(img, (20, 300), (700, 400), (200, 200, 200), 3)
    cv2.putText(img, hint, (60, 365), cv2.FONT_HERSHEY_SIMPLEX, 1, (120, 120, 120), 2)
    return _png(img)


def _promo():
    img = np.full((H, W, 3), 255, np.uint8)
    cv2.rectangle(img, (0, 290), (W, 600), (40, 120, 230), -1)
    return _png(img)


class _Session:
    """``frames``: live screens in order, the last one stays; None is a failed screenshot."""

    started = True

    def __init__(self, *frames):
        self.frames, self.shots, self.observed = list(frames), 0, 0
        self.call = AsyncMock(return_value=ActionResult.success("click", "sent"))

    async def screenshot_b64(self, timeout=8.0):
        frame = self.frames[min(self.shots, len(self.frames) - 1)]
        self.shots += 1
        if frame is None:
            raise RuntimeError("no frame")
        return base64.b64encode(frame).decode()

    async def observe(self, settle_ms=0, **_):
        self.observed += 1
        return SimpleNamespace(
            ok=True, hierarchy_ok=True, screenshot_path=None, scrollable=None, elements_text="NEW SCREEN",
            elements=[{"index": 1, "center": [360, 100], "bounds": [0, 50, 720, 150]}], timings={}, height=H, width=W,
        )


class _Judge:
    model_name = "Qwen4-35B-A3B"

    def __init__(self, verdict="safe"):
        self.calls, self.verdict = 0, verdict

    async def ainvoke(self, *_a, **_k):
        self.calls += 1
        return SimpleNamespace(content='{"verdict": "%s", "irreversible": false, "reason": "r"}' % self.verdict)


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    monkeypatch.setattr("artemis.mcp.commitment_gate._LIVE_RETRY_DELAY_S", 0)
    monkeypatch.setattr("artemis.mcp.stale_field_guard.JUST_CHECKED_S", 0)


def _executor(session, *, judge=None):
    from tests.unit.mcp.test_commitment_gate import _make_executor

    ex, _ = _make_executor([_page()])
    ex._session = session
    ex.ctx.device = SimpleNamespace(device_width=W, device_height=H)
    ex.pre_screenshot_bytes = _page()
    if judge:
        ex.commitment_mode = "forbid"
        ex.safety_judge_rules = UserRules(must_not=["no milk"], confirmed=True)
        ex.safety_judge_llm = judge
    return ex


def _do(ex, name="click", **extra):
    args = {"target": 1, "text": "tea"} if name == "input_text" else {"target": 1}
    state = SimpleNamespace(indexed_elements=[FIELD], indexed_points=[[360, 350]], screen_scrollable=False)
    res = asyncio.run(ex.execute(name, {**args, **extra}, "c1", state, index_elements=[FIELD], skip_observe=True))
    return res, state


@pytest.mark.parametrize("name", ["click", "long_press", "input_text"])
def test_moved_target_is_refused_once_with_the_new_screen(name):
    session = _Session(_promo())
    ex = _executor(session)
    res, state = _do(ex, name)
    assert res.status == "error" and "changed on the live screen" in res.text_summary
    assert res.ui_elements_text == "NEW SCREEN" and state.indexed_points == [[360, 100]]
    assert not res.metadata.get("commitment_blocked") and res.metadata["guard"]["guard"] == "target_moved"
    session.call.assert_not_called()
    assert _do(ex, name)[0].status == "success"  # insisted on the same spot
    assert _do(ex, name)[0].status == "error"  # only the very next action passes unchecked


@pytest.mark.parametrize("name", ["click", "input_text"])
def test_unchanged_target_is_used(name):
    assert _do(_executor(_Session(_page())), name)[0].status == "success"


def test_rotating_hint_is_typed_into_even_with_rules_armed():
    hint = _page("Milk tea near you")
    assert _do(_executor(_Session(hint)), "input_text")[0].status == "success"
    assert _do(_executor(_Session(hint), judge=_Judge()), "input_text")[0].status == "success"


def test_failed_screenshot_lets_an_ordinary_step_through():
    assert _do(_executor(_Session(None)))[0].status == "success"


def test_target_replaced_while_the_judge_was_thinking_is_refused():
    session, judge = _Session(_page(), _promo()), _Judge()
    res, _ = _do(_executor(session, judge=judge))
    assert judge.calls == 1 and res.status == "error" and res.ui_elements_text == "NEW SCREEN"
    assert not res.metadata.get("commitment_blocked")
    session.call.assert_not_called()


def test_judged_step_fails_closed_without_a_screenshot():
    session = _Session(_page(), None)
    assert _do(_executor(session, judge=_Judge()))[0].status == "error"
    session.call.assert_not_called()


def test_judged_step_is_never_let_through_by_insisting():
    session = _Session(_promo())
    ex = _executor(session, judge=_Judge())
    assert [_do(ex)[0].status for _ in range(3)] == ["error"] * 3
    session.call.assert_not_called()


def test_form_applier_taps_keep_their_own_check():
    session = _Session(_promo())
    ex = _executor(session)
    ex.applier_tap = True
    assert _do(ex)[0].status == "success"
    ex = _executor(session, judge=_Judge())
    ex.applier_tap = True
    assert _do(ex)[0].status == "error" and session.observed == 0
