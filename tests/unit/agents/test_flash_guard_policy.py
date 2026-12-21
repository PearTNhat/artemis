"""L-225: one pause per action and verified progress during long forms."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from artemis.agents.flash.form_progress import FormProgress
from artemis.agents.flash.guard_policy import GuardPolicy, action_signature


def test_guards_share_a_pause_but_cannot_release_user_conflicts_or_old_targets():
    policy = GuardPolicy()

    def signature(index, label="A"):
        return action_signature("click", {"target": index}, [
            {"index": index, "text": label, "bounds": [10, 10, 30, 30]}
        ])

    assert policy.decide({"guard": "pending_form_selections"}, signature(1)) == "pause_once"
    assert policy.decide({"guard": "wrong_group_pick_tap"}, signature(3)) == "warn"
    assert policy.decide({"guard": "unasked_comparable_item"}, signature(3)) == "warn"
    assert policy.decide({"guard": "pending_form_selections"}, signature(1, "B")) == "pause_once"
    for event in (
        {"guard": "wrong_group_pick_tap", "replaces_pick": True},
        {"guard": "unasked_comparable_item", "reason": "contrary_to_user_pick"},
        {"guard": "pending_form_selections", "screen_moved": True},
        {"guard": "commitment"},
    ):
        assert policy.decide(event, signature(1)) == "protect"


def test_long_form_new_best_distance_extends_idle_window_but_oscillation_does_not():
    progress = FormProgress(0, 600)
    targets = [{"screens": [1], "label_fold": "a", "group_idx": 1, "done": False}]

    def observe(now, position):
        progress.observe(now, 0, position, [0, 1000], [0, 0], 1000, targets, [])

    for i in range(10):
        observe(i * 20, i * 60)
        assert progress.stop_reason(i * 20) is None
    observe(190, 480)
    observe(201, 540)
    assert progress.stop_reason(210) == "no_progress"
    assert FormProgress(599, 600).stop_reason(600) == "timeout"


@pytest.mark.asyncio
async def test_runner_retries_same_cta_across_ocr_and_position_drift():
    from artemis.agents.flash.runner import FlashRunner, _TurnRecord
    from artemis.agents.validator.tool_declarations import ToolExecutionResult

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.user_choice_enabled = False
    runner.goal = "Fill in the form"
    runner.summarizer = None
    runner.fast_burst = False
    runner.ctx = SimpleNamespace(
        device=SimpleNamespace(device_width=1000, device_height=1000),
        data_engine=None, last_raw_observation=None,
    )
    runner._pending_form_selections = [{"label": "X", "verified": False, "seen": True, "tapped": True}]
    runner._capture_post_screenshot = AsyncMock(return_value=None)
    execute = AsyncMock(return_value=ToolExecutionResult(
        tool_call_id="retry", tool_name="click", status="success", text_summary="Tapped."
    ))
    runner.executor = SimpleNamespace(execute=execute, commitment_mode="ask", action_tool_names={"click"})
    messages = []
    for call, index, center, label in (("first", 20, 499, "Header"), ("retry", 21, 501, "Heađer")):
        labels = [label, *(f"line {c}" for c in "abcdefghijklmnop")]
        elements = [
            {"index": i, "text": text, "bounds": [10, i * 40, 300, i * 40 + 30]}
            for i, text in enumerate(labels)
        ]
        elements.append({"index": index, "text": "Apply", "bounds": [center - 400, 900, center + 400, 980]})
        svg = "<svg>" + "".join(f"<text>{el['text']}</text>" for el in elements) + "</svg>"
        state = SimpleNamespace(indexed_elements=elements)
        await runner._execute_and_record_action(
            "click", {"target": index}, call, state, messages, "", {}, b"IMG", svg, 0,
            _TurnRecord(), index_elements=elements,
        )
        if call == "first":
            execute.assert_not_awaited()
            assert "Action paused" in str(messages[-1].content)
    execute.assert_awaited_once()
    assert execute.await_args.args[1]["target"] == 21
    assert [m.tool_call_id for m in messages] == ["first", "retry"]
    assert "Check their ticks" in str(messages[-1].content)


def test_movement_is_measured_from_first_pause_and_near_or_changed_state_cannot_release():
    def signature(x, *, checked=False, counter="1", caption="alpha"):
        elements = [
            {"text": "Apply", "index": 5, "bounds": [x, 800, x + 50, 850]},
            {"text": "Option", "checked": checked},
            {"text": counter}, {"text": caption},
            *({"text": c} for c in "abcdefg"),
        ]
        return action_signature("click", {"target": 5}, elements)

    first = signature(10)
    assert first.matches(signature(50))
    assert not first.matches(signature(51))
    assert not first.matches(signature(10, checked=True))
    assert not first.matches(signature(10, counter="2"))
    assert not first.matches(signature(10, caption="beta"))  # only near on a small screen
    policy = GuardPolicy()
    event = {"guard": "pending_form_selections"}
    assert policy.decide(event, first) == "pause_once"
    assert policy.decide(event, signature(50)) == "warn"
    assert policy.decide(event, signature(90)) == "pause_once"


def test_a_user_pick_never_tapped_is_not_released_by_a_resend():
    """Runs 62a3f568 / ec488adf (L-103, L-104): the CTA passed with the user's picks never applied. A pick that
    was never seen or never tapped is a fact, not a guess: the policy keeps it; only the guard's own cap ends it."""
    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    runner._pending_form_selections = [{"group": "G", "label": "X", "verified": False, "seen": False}]
    els = [{"index": 5, "text": "Apply", "bounds": [100, 900, 900, 980]}]
    st = SimpleNamespace(indexed_elements=els)
    runner._guard_advice = {}

    def tap():
        runner._last_guard_event = None
        note = runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta")
        return runner._guard_response(note, "click", {"target": 5}, els)

    answers = [tap() for _ in range(runner._FORM_UNSEEN_MAX_REFUSALS + 1)]
    assert all(answers[:-1]) and answers[-1] is None
