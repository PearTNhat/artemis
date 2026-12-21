"""L-232: the tap result names a control's state before → after (run 5f3f6dc6, Settings Dark theme)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from artemis.agents.flash.control_states import control_change_note, control_state, empty_body_note
from artemis.agents.flash.history_context import enrich_tool_outcome

_FIX = json.loads(
    (Path(__file__).parents[2] / "fixtures" / "svg_choice" / "settings_dark_theme_switch_5f3f6dc6.json").read_text()
)
ON, OFF, LOADING = _FIX["switch_on"], _FIX["switch_off"], _FIX["loading"]
SIZE = (720, 1280)


def test_tap_on_the_switch_reports_its_state_change():
    out = enrich_tool_outcome("click", {"target": 5}, "Tapped at [878, 205] (normalized).",
                              elements_before=ON, elements_after=OFF, screen_size=SIZE)
    assert "Control state: [5] 'Dark theme' switch: on → off." in out


def test_same_switch_by_point_and_twice_in_a_sequence():
    out = enrich_tool_outcome("click", {"target": [878, 205]}, "Tapped at [878, 205] (normalized).",
                              elements_before=OFF, elements_after=ON, screen_size=SIZE)
    assert "off → on" in out
    seq = enrich_tool_outcome("click_sequence", {"targets": [5, 5]}, "Tapped in sequence.",
                              elements_before=OFF, elements_after=OFF, screen_size=SIZE)
    assert "[5] 'Dark theme' switch: still off (tapped 2 times; states between the taps were not read)" in seq


def test_no_claim_when_the_screen_after_was_not_read():
    out = enrich_tool_outcome("click", {"target": 5}, "Tapped at [878, 205] (normalized).",
                              elements_before=ON, elements_after=ON, screen_size=SIZE, fresh_after=False)
    assert "Control state" not in out


def test_unreadable_after_is_not_a_failure_and_empty_body_says_loading():
    out = enrich_tool_outcome("click", {"target": 5}, "Tapped at [878, 205] (normalized).",
                              elements_before=ON, elements_after=LOADING, screen_size=SIZE)
    assert "state is not readable now" in out and "not a failure" in out
    assert "may still be loading" in out
    assert empty_body_note(ON, 1280) == ""


def test_state_words_by_kind():
    assert control_state({"data_kind": "switch", "data_state": "on"}) == "on"
    assert control_state({"data_kind": "checkbox", "data_state": "unchecked disabled"}) == "unchecked"
    assert control_state({"data_kind": "radio", "checked": True}) == "checked"
    assert control_state({"data_kind": "text", "data_state": "on"}) is None
    assert control_change_note([9], ON, OFF) == " Control state: also 'Dark theme' switch on → off."


def test_completion_check_reads_the_final_state_first():
    """L-233: 'Dark theme switch: on' was accepted on a screen showing it off, because it had been on once."""
    from artemis.agents.flash.control_states import control_state_verdict
    from artemis.agents.flash.history_context import tapped_control_evidence

    ev = tapped_control_evidence("click", {"target": 5}, OFF, ON, SIZE)
    ev += tapped_control_evidence("click", {"target": [878, 205]}, ON, OFF, SIZE)
    assert ev == ["control_state:Dark theme|switch|on", "control_state:Dark theme|switch|off"]
    # on the final screen (shows off): the screen decides, history never overrides it
    ok, why = control_state_verdict("Dark theme switch: on", ev, OFF)
    assert not ok and "shows off on the screen now" in why and "not_on_screen" in why
    assert control_state_verdict("Dark theme: OFF", ev, OFF) == (True, "")
    # off screen: only the LAST state seen counts
    assert control_state_verdict("Dark theme switch: off", ev, LOADING) == (True, "")
    assert control_state_verdict("Dark theme switch: on", ev, LOADING)[0] is False
    # a longer name, another control, both states named: not this claim
    assert control_state_verdict("Dark theme schedule: on", ev, LOADING) is None
    assert control_state_verdict("Battery saver: on", ev, LOADING) is None
    assert control_state_verdict("Dark theme on → off", ev, LOADING) is None
    assert tapped_control_evidence("click", {"target": 5}, ON, ON, SIZE) == []


def test_the_store_preserves_repeated_transitions():
    from artemis.agents.flash.completion_evidence import CompletionEvidenceMixin

    m = CompletionEvidenceMixin()
    for st in ("on", "off", "on"):
        m._record_control_evidence([f"control_state:Dark theme|switch|{st}"])
    assert m._completion_evidence() == [f"control_state:Dark theme|switch|{s}" for s in ("on", "off", "on")]


def test_a_twin_of_the_tapped_switch_is_not_taken_for_it():
    """L-233: the tapped 'Alerts' left the screen; the other 'Alerts' (already on) was read as its new state."""
    from artemis.agents.flash.control_states import control_change_note, control_changes

    before = [
        {"index": 1, "text": "Alerts", "data_kind": "switch", "data_state": "off", "bounds": [560, 200, 680, 260]},
        {"index": 2, "text": "Alerts", "data_kind": "switch", "data_state": "on", "bounds": [560, 600, 680, 660]},
    ]
    after = [{"index": 1, "text": "Alerts", "data_kind": "switch", "data_state": "on", "bounds": [560, 600, 680, 660]}]
    assert control_changes([1], before, after) == []
    assert "not readable now" in control_change_note([1], before, after)
    # the twin that stays in place is still matched to itself
    moved = [dict(before[0], data_state="on"), before[1]]
    assert control_changes([1], before, moved) == [("Alerts", "switch", "on")]


def test_verify_completion_checks_end_to_end():
    from types import SimpleNamespace

    from artemis.agents.flash.user_rules import verify_completion_checks

    ev = ["control_state:Dark theme|switch|on", "control_state:Dark theme|switch|off"]
    st = SimpleNamespace(indexed_elements=OFF)

    def check(on_screen):
        return verify_completion_checks(
            [{"wanted": "Keep Dark theme ON", "on_screen": on_screen, "match": "yes"}],
            ["Keep Dark theme ON"], xml_list="", state=st, past_evidence=ev,
        )

    for claim in ("Dark theme switch: on", "Dark theme switch: off", "not_on_screen"):
        assert check(claim)[0] == "mismatch"


def _verify_states(goals, states, screen=OFF):
    from types import SimpleNamespace

    from artemis.agents.flash.user_rules import verify_completion_checks

    return verify_completion_checks(
        [{"wanted": goal, "on_screen": "not_on_screen", "match": "yes"} for goal in goals],
        goals, xml_list="", state=SimpleNamespace(indexed_elements=screen),
        past_evidence=[f"control_state:Dark theme|switch|{state}" for state in states],
    )


def test_intermediate_step_requires_ordered_observations():
    goals = ["Turn Dark theme ON", "Turn Dark theme OFF"]
    for states in ([], ["off"], ["off", "on"], ["on"], ["on", "unknown", "off"]):
        assert _verify_states(goals, states)
    assert _verify_states(goals, [], LOADING)
    assert _verify_states(goals, ["on", "off"]) is None
    assert _verify_states(["Bật rồi tắt Dark theme"], ["off"])
    assert _verify_states(["Bật rồi tắt Dark theme"], ["on", "off"]) is None
    assert _verify_states(["Keep Dark theme ON"], ["on", "off"], LOADING)
    assert _verify_states(["Keep Dark theme ON"], ["on", "off", "on"], LOADING) is None


def test_equidistant_twins_cannot_both_claim_the_same_switch():
    from artemis.agents.flash.control_states import control_changes
    from artemis.agents.flash.history_context import tapped_control_evidence

    a = dict(index=1, text="Alerts", data_kind="switch", data_state="off", bounds=[10, 50, 40, 90])
    b = dict(a, index=2, bounds=[10, 150, 40, 190])
    after = [dict(a, bounds=[10, 100, 40, 140], data_state="on")]
    assert control_changes([1, 2], [a, b], after) == []
    assert tapped_control_evidence("click", {"target": 1}, [a, b], [dict(a, data_state="on"), b], SIZE) == [
        "control_state:Alerts|switch|unknown"
    ]


def test_unreadable_or_ambiguous_control_does_not_reuse_past_state():
    el = dict(text="Dark theme", data_kind="switch", data_state="on")
    for screen in ([el, dict(el)], [dict(el, data_state="")]):
        assert _verify_states(["Keep Dark theme ON"], ["on"], screen)


def test_runner_repeated_missing_transition_never_completes():
    from types import SimpleNamespace

    from artemis.agents.flash.runner import FlashRunner
    from artemis.agents.flash.user_rules import UserRules

    runner = object.__new__(FlashRunner)
    goals = ["Turn Dark theme ON", "Turn Dark theme OFF"]
    runner.user_rules = UserRules(must_do=goals)
    checks = [{"wanted": goal, "on_screen": "not_on_screen", "match": "yes"} for goal in goals]
    state = SimpleNamespace(indexed_elements=OFF)
    for attempt in range(3):
        args = {"status": "completed", "checks": checks}
        refusal = runner._check_completion_verification(args, state, "")
        if attempt < 2:
            assert refusal and "Missing observed changes" in refusal
    assert args["status"] == "failed"
    assert runner._completion_verified is False


def test_runner_confirms_ordered_taps_with_an_offscreen_intermediate_step():
    from types import SimpleNamespace

    from artemis.agents.flash.history_context import tapped_control_evidence
    from artemis.agents.flash.runner import FlashRunner
    from artemis.agents.flash.user_rules import UserRules

    runner = object.__new__(FlashRunner)
    goals = ["Turn Dark theme ON", "Turn Dark theme OFF"]
    runner.user_rules = UserRules(must_do=goals)
    for before, after in ((OFF, ON), (ON, OFF)):
        runner._record_control_evidence(tapped_control_evidence("click", {"target": 5}, before, after, SIZE))
    args = {"status": "completed", "checks": [
        {"wanted": goals[0], "on_screen": "not_on_screen", "match": "yes"},
        {"wanted": goals[1], "on_screen": "Dark theme switch (currently OFF) [5]", "match": "yes"},
    ]}
    assert runner._check_completion_verification(args, SimpleNamespace(indexed_elements=OFF), "") is None
    assert runner._completion_verified is True


def test_late_switch_transition_on_target_moved_refresh():
    from artemis.agents.flash.completion_evidence import CompletionEvidenceMixin

    m = CompletionEvidenceMixin()
    m._record_control_result("click", {"target": 5}, OFF, ON, SIZE, success=False, fresh=True)
    assert not m._completion_evidence()
    m._record_control_result("click", {"target": 5}, OFF, OFF, SIZE, success=True, fresh=True)
    assert not m._completion_evidence()
    m._record_control_result("click", {"target": 5}, OFF, ON, SIZE, success=False, fresh=True)
    m._record_control_result("click", {"target": 5}, ON, OFF, SIZE, success=True, fresh=True)
    assert m._completion_evidence() == ["control_state:Dark theme|switch|on", "control_state:Dark theme|switch|off"]


def test_loading_after_both_taps_preserves_the_verified_order():
    from types import SimpleNamespace

    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=720, device_height=1280))
    for before, after in ((OFF, ON), (ON, OFF)):
        args = {"target": 5}
        assert runner._control_page_loading("click", args, before, SimpleNamespace(indexed_elements=LOADING))
        assert not runner._control_page_loading("click", args, before, SimpleNamespace(indexed_elements=after))
        runner._record_control_result("click", args, before, LOADING, SIZE, success=True, fresh=True)
        runner._record_control_result("wait_for_screen_change", {}, LOADING, after, SIZE, success=True, fresh=True)
    assert runner._completion_evidence() == ["control_state:Dark theme|switch|on", "control_state:Dark theme|switch|off"]


@pytest.mark.asyncio
async def test_refresh_replaces_loading_frame_and_executor_baseline():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock, patch

    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    runner.ctx, runner.controller, runner.executor = Mock(), Mock(), Mock()
    runner.executor._wait_screen_settled = AsyncMock(return_value={"stable": True})
    state = SimpleNamespace(indexed_elements=LOADING)
    result = SimpleNamespace(screenshot_bytes=b"loading", ui_elements_text="old", screenshot_path="old.jpg")
    observed = SimpleNamespace(ok=True, hierarchy_ok=True, elements=[dict(e, center=(1, 2)) for e in ON],
                               elements_text="new", screenshot_path="new.jpg")
    capture = AsyncMock(return_value=(observed, b"new"))
    with patch("artemis.agents.flash.runner.observe", capture):
        await runner._capture_post_screenshot(result, "click", {"click"}, state, refresh=True)
    runner.executor._wait_screen_settled.assert_awaited_once()
    capture.assert_awaited_once_with(runner.ctx, runner.controller, settle_ms=0)
    assert (result.screenshot_bytes, result.ui_elements_text, state.latest_screenshot) == (b"new", "new", "new.jpg")
    assert state.indexed_elements == observed.elements
    runner.executor.record_observation.assert_called_once_with(observed.elements, b"new")
