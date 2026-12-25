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
    assert policy.decide({"guard": "pending_form_selections"}, signature(1, "B")) == "pause_once"
    for event in (
        {"guard": "wrong_group_pick_tap", "replaces_pick": True},
        {"guard": "unasked_comparable_item"},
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


def test_going_back_and_forth_between_two_screens_ends_before_the_idle_window():
    """Run 36ef56da: ten drags between two screens for a pick that was on neither (L-291)."""
    progress = FormProgress(0, 600)
    targets = [{"screens": [1], "label_fold": "a", "group_idx": 1, "done": False}]
    looks = [progress.observe(t, i, 500 * i, [0, 500, 1000], [0, 0, 0], 1000, targets, [])
             or progress.stop_reason(t) for t, i in enumerate([2, 1, 2, 1, 2, 1])]
    assert looks[:4] == [None] * 4 and looks[-1] == "no_progress"

    progress.last_progress = 6  # a pick was ticked: the count starts again
    progress.observe(6, 2, 1000, [0, 500, 1000], [0, 0, 0], 1000, targets, [])
    assert progress.stop_reason(6) is None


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


# --- L-236: unsourced typing has its own per-field memory in the policy, and never "warn" ---------------------

import json as _json
from types import SimpleNamespace as _NS

from artemis.agents.flash.typed_source_guard import TypedSourceGuardMixin, typing_field

_NOTE = "Thêm hướng dẫn để giúp tài xế giao nhanh hơn"


def _box(index, label=_NOTE, top=1540):
    return {"index": index, "text": label, "data_kind": "input", "data_state": "empty",
            "bounds": [55, top, 1228, top + 375]}


class _Typing(TypedSourceGuardMixin):
    def __init__(self, ask=True, answer="", verdict=False):
        self.goal = "đặt trà sữa, dừng trước khi đặt"
        self.user_rules = None
        self.user_choice_enabled = ask
        self.judge_calls = 0
        self.cards = []
        self._verdict = verdict
        self._answer = answer

    def _resolve_safety_judge_llm(self):
        guard = self

        class _Llm:
            async def ainvoke(self, _msgs):
                guard.judge_calls += 1
                return _NS(content=_json.dumps({"from_user": guard._verdict, "reason": "x"}))

        return _Llm()

    async def _ask_for_box(self, label, note, state, tc_id, *, reason, lead, **_kw):
        self.cards.append(label)
        self.reasons = [*getattr(self, "reasons", []), reason]
        if self._answer:
            self._remember_user_text(self._answer)
            return f"{lead} The user was asked and gave '{self._answer}'.", self._answer
        return f"{lead} The user was asked and gave no text for it.", ""


def _type(g, text, els, target=None):
    args = {"text": text, **({"target": target} if target is not None else {})}
    return g._unsourced_text("input_text", args, _NS(indexed_elements=els), els)


def test_unsourced_text_never_resolves_to_warn():
    p = GuardPolicy()
    assert [p.decide_typing("note#0") for _ in range(5)] == ["protect", "ask_user", "protect", "protect", "protect"]
    assert {p.decide_typing(None) for _ in range(3)} == {"protect"}
    assert p.typing_refused("note#0") and not p.typing_refused(None)


@pytest.mark.asyncio
async def test_second_unsourced_typing_into_the_same_field_asks_the_user_even_with_new_text():
    g = _Typing()
    els = [_box(20)]
    first = await _type(g, "Giao đến sảnh tòa nhà", els, 20)
    assert first.startswith("Typing not sent") and g.cards == [] and g.judge_calls == 1
    # the keyboard opened: the same box has a new index; the model reworded its made-up text
    second = await _type(g, "Gọi khi đến nơi", [_box(23)], 23)
    assert g.cards == [_NOTE] and "The user was asked" in second
    assert g.judge_calls == 1  # a refused field is not judged again
    assert g._last_guard_event["policy"] == "ask_user" and g._form_error_handover is True


@pytest.mark.asyncio
async def test_unsourced_typing_into_another_field_starts_fresh():
    g = _Typing()
    els = [_box(20), _box(21, "Tên tòa nhà", top=2000)]
    await _type(g, "Giao đến sảnh", els, 20)
    assert (await _type(g, "Tòa A", els, 21)).startswith("Typing not sent") and g.cards == []
    assert g._last_guard_event["policy"] == "protect"


def test_two_boxes_with_one_name_are_two_fields_and_a_focused_box_is_found():
    els = [_box(5, top=500), _box(9, top=1500)]
    assert typing_field({"target": 5}, els)[0] != typing_field({"target": 9}, els)[0]
    focused = [_box(5), {**_box(6, "Ghi chú", top=2000), "data_state": "focused"}]
    key, box = typing_field({}, focused)
    assert box["index"] == 6 and key.endswith("#0")
    assert typing_field({"target": 7}, [{"index": 7, "text": "", "data_kind": "input"}])[0] is None


@pytest.mark.asyncio
async def test_a_value_given_after_the_refusal_is_typed_and_the_field_is_freed():
    g = _Typing(answer="cổng sau")
    els = [_box(20)]
    await _type(g, "Giao đến sảnh", els, 20)
    await _type(g, "Gọi khi đến", els, 20)
    assert g.cards == [_NOTE] and not g._typing_policy().typing_refused(f"{_fold_label()}#0")
    assert await _type(g, "cổng sau", els, 20) is None


def _fold_label():
    from artemis.agents.flash.typed_source_guard import _fold

    return _fold(_NOTE)


@pytest.mark.asyncio
async def test_without_asking_or_after_the_user_was_asked_the_refusal_stands():
    g = _Typing(ask=False)
    els = [_box(20)]
    for _ in range(4):
        assert (await _type(g, "Giao đến sảnh", els, 20)).startswith("Typing not sent")
    assert g.cards == []
    g = _Typing()
    g._asked_box_labels = {_fold_label()}  # P0.1 already asked for this box after the app's error
    await _type(g, "Giao đến sảnh", els, 20)
    msg = await _type(g, "Giao đến sảnh", els, 20)
    assert "already asked" in msg and g.cards == []


# --- L-237: the refusal names the box being typed into ----------------------------------------------------------

from artemis.agents.flash.form_extras import left_empty_labels, left_empty_note


def test_note_left_empty_counts_as_left_empty():
    fields = [{"id": "f1", "label": "Thông tin khác"}]
    note = {"title": _NOTE, "hint": "Ví dụ: …", "given": ""}
    picked = {"type": "options", "option_ids": ["1", "3"]}
    assert left_empty_labels(fields, picked, note) == ["Thông tin khác", _NOTE]
    assert left_empty_labels([], picked, {**note, "given": "cổng sau"}) == []
    assert left_empty_labels([], picked, note) == [_NOTE]  # a card with only the note box
    for other in ({"type": "custom", "text": "x"}, {"type": "manual"}, {"type": "auto"}):
        assert left_empty_labels(fields, other, note) == []


@pytest.mark.asyncio
async def test_left_empty_reason_only_for_the_field_being_typed():
    g = _Typing()
    g._fields_left_empty = ["Thông tin khác"]
    msg = await _type(g, "Giao đến sảnh tòa nhà", [_box(20)], 20)
    assert "Thông tin khác" not in msg and "already applied" not in msg  # another box is never named
    g = _Typing()
    g._fields_left_empty = ["Thông tin khác", _NOTE]
    msg = await _type(g, "Giao đến sảnh tòa nhà", [_box(20)], 20)
    assert f"left '{_NOTE}' empty: do not type" in msg and "'Thông tin khác'" not in msg


@pytest.mark.asyncio
async def test_no_go_on_advice_while_the_field_shows_an_error():
    g = _Typing()
    g._fields_left_empty = [_NOTE]
    errored = [{**_box(20), "data_state": "empty error"}]
    msg = await _type(g, "Giao đến sảnh tòa nhà", errored, 20)
    assert "Go on" not in msg and "marks it as needed" in msg
    g = _Typing()
    g._fields_left_empty = [_NOTE]
    assert "Go on with the next step" in await _type(g, "Giao đến sảnh tòa nhà", [_box(20)], 20)


@pytest.mark.asyncio
async def test_typing_again_into_a_box_left_empty_asks_the_user_once():
    """The app may show no readable error (no line, only a dimmed button): the model kept typing into the box the
    user left empty and was refused each time (turns 19-25). The second try asks, saying they left it empty."""
    g = _Typing()
    g._fields_left_empty = [_NOTE]
    first = await _type(g, "Giao đến sảnh", [_box(20)], 20)
    assert g.cards == [] and "do not type" in first
    await _type(g, "Gọi khi đến", [_box(20)], 20)
    assert g.cards == [_NOTE] and "để trống" in g.reasons[0]


def test_a_later_answer_drops_the_box_from_the_left_empty_memory_and_its_pinned_line():
    from artemis.agents.flash.form_error_ask import FormErrorAskMixin
    from artemis.agents.flash.user_rules import UserRules

    class _R(FormErrorAskMixin):
        def _note_user_instruction(self, text, label="", *, kind="prohibition"):
            self.user_rules.add_note(text, label, kind=kind)

    r = _R()
    r.user_rules = UserRules()
    r._fields_left_empty = ["Thông tin khác", _NOTE]
    r._note_user_instruction(left_empty_note(r._fields_left_empty), "card", kind="instruction")
    r._drop_left_empty(_NOTE)
    assert r._fields_left_empty == ["Thông tin khác"]
    from artemis.agents.flash.user_rules import unpack_note

    texts = [unpack_note(n)[1] for n in r.user_rules.notes]
    assert texts == [left_empty_note(["Thông tin khác"])]
