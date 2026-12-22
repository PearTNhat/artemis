"""A form the app rejects after a tap: the user is asked for the note box it marked (L-235, run f8fa4fee)."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from langchain_core.messages import ToolMessage

from artemis.agents.flash.form_answer_scope import FormAnswerScopeMixin, card_context, same_form
from artemis.agents.flash.form_error_ask import (
    FormErrorAskMixin,
    askable_error_field,
    find_text_box,
    matches_note,
    same_text,
    value_in_box,
)
from artemis.agents.flash.form_errors import tap_form_error_note, tap_form_errors

_FIX = json.loads(
    (Path(__file__).parents[2] / "fixtures" / "svg_choice" / "form_error_note_f8fa4fee.json").read_text()
)
BEFORE, AFTER = _FIX["before_tap"], _FIX["after_tap"]
TAPPED = next(e for e in BEFORE if e["index"] == _FIX["tapped_index"])
LABEL = "Thêm hướng dẫn để giúp tài xế giao nhanh hơn"
MESSAGE = "Vui lòng cho tài xế biết họ cần đến đâu"
NOTE = {"title": LABEL, "hint": "Ví dụ: Rẽ phải ở lối vào, đi thang máy lên tầng 2", "given": ""}
SCREEN = ("Chi tiết địa chỉ", "com.example")


def _errors(before=BEFORE, after=AFTER, same_screen=True):
    return tap_form_errors(before, after, same_screen=same_screen, unchanged=False, tapped=TAPPED)


def test_turn_18_error_is_new_and_belongs_to_the_empty_note_box():
    err = askable_error_field(_errors(), AFTER)
    assert err is not None and err.owner["index"] == 20 and err.line["text"] == MESSAGE
    assert matches_note(err.owner["text"], NOTE)


def test_tool_message_text_is_unchanged_by_the_refactor():
    note = tap_form_error_note(BEFORE, AFTER, same_screen=True, unchanged=False, tapped=TAPPED)
    assert note.startswith(f" Form error on screen: '{MESSAGE}' under [20] '{LABEL}' (empty). The form was not")


def test_error_present_before_the_tap_is_not_new():
    assert askable_error_field(_errors(before=AFTER), AFTER) is None
    assert tap_form_errors(AFTER, AFTER, same_screen=True, unchanged=True, tapped=TAPPED)[0].is_new is False


def test_another_screen_or_a_filled_box_is_not_askable():
    assert _errors(same_screen=False) == []
    filled = copy.deepcopy(AFTER)
    box = next(e for e in filled if e["index"] == 20)
    box["data_state"] = "error"
    filled.append({"index": 99, "text": "abc", "data_kind": "text", "bounds": [100, 1600, 200, 1650]})
    assert askable_error_field(_errors(after=filled), filled) is None


def test_two_boxes_with_the_same_message_are_two_errors():
    after = copy.deepcopy(AFTER)
    after.append({"index": 30, "text": "Tên tòa nhà", "data_kind": "input", "data_state": "empty error",
                  "bounds": [55, 2300, 1228, 2400]})
    after.append({"index": 31, "text": MESSAGE, "data_kind": "text", "data_state": "error",
                  "bounds": [53, 2410, 657, 2448]})
    before = copy.deepcopy(AFTER)  # the first box's error was already there
    errors = _errors(before=before, after=after)
    assert [e.owner["index"] for e in errors] == [30]


def test_a_sentence_seen_only_after_a_button_tap_is_not_asked_about():
    after = [e for e in AFTER if e["index"] != 14]
    after.append({"index": 14, "text": MESSAGE + " ngay", "data_kind": "text", "bounds": [53, 1944, 657, 1982]})
    errors = _errors(after=after)
    assert errors and not errors[0].marked_error
    assert askable_error_field(errors, after) is None


def test_note_match_needs_the_card_note():
    assert not matches_note(LABEL, None)
    assert not matches_note("Thông tin khác", NOTE)
    assert find_text_box(AFTER, LABEL)["index"] == 20


class _Runner(FormAnswerScopeMixin, FormErrorAskMixin):
    def __init__(self, answer):
        self.user_choice_enabled = True
        self.ctx = SimpleNamespace(data_engine=None, transcript_ledger=None)
        self._card_note_offer = dict(NOTE)
        self._fields_left_empty = ["Thông tin khác", LABEL]
        self._pending_form_selections = [{"group": "g", "label": "Khác"}]
        self._user_given_texts = []
        self._form_error_handover = False
        self.answer = answer
        self.cards = []
        self._type_note = AsyncMock(return_value=True)
        self._refresh_live_state = AsyncMock(return_value=True)
        self._card_form_context = card_context(
            {"options": [{"label": "Giao trực tiếp đến tôi"}, {"label": "Giao gián tiếp"}]})
        self._classify_and_note_user_instruction = AsyncMock()
        self._apply_form_selections = AsyncMock(side_effect=AssertionError("no form re-apply"))
        self._card_field_values = {}
        self.executor = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(status="success")))
        self.controller = None
        self._raise_if_device_offline = lambda **kw: None

    def _user_choice_trace_dir(self):
        return "/tmp"

    def _remember_user_text(self, *texts):
        self._user_given_texts.extend(texts)

    async def wait(self, **kw):
        self.cards.append(kw)
        return self.answer, 0.0

    async def run(self, before=BEFORE, after=AFTER, fresh=True):
        state = SimpleNamespace(indexed_elements=copy.deepcopy(after), latest_screenshot=None)
        with patch("artemis.agents.flash.commitment_gate._wait_for_user_choice_fn", return_value=self.wait):
            return await self._ask_after_form_error(
                "click", {"target": 16}, before, after, SCREEN, SCREEN,
                success=True, fresh=fresh, state=state, tc_id="tc",
            )


_TYPED = {"type": "options", "option_ids": [], "fields": [{"id": "f1", "label": LABEL, "text": "abc"}]}


@pytest.mark.asyncio
async def test_new_error_under_an_empty_field_opens_a_card_for_that_field():
    r = _Runner(_TYPED)
    note = await r.run()
    assert len(r.cards) == 1
    card = r.cards[0]
    assert card["kind"] == "form_options" and card["allow_auto"] is False
    assert card["options"] == []
    assert card["extras"] == {"fields": [{"id": "f1", "label": LABEL, "required": True}]}
    assert MESSAGE in card["reason"]
    assert "gave 'abc'" in note and "typed the user's text 'abc'" in note
    assert r._form_error_handover is True


@pytest.mark.asyncio
async def test_note_repair_applies_once_without_touching_form_choices():
    r = _Runner(_TYPED)
    await r.run()
    r._type_note.assert_awaited_once()
    args, kwargs = r._type_note.call_args
    assert args[0] == "abc" and kwargs["target"]["index"] == 20
    assert r._pending_form_selections == [{"group": "g", "label": "Khác"}]
    assert r._user_given_texts == ["abc"] and r._fields_left_empty == ["Thông tin khác"]
    assert r._card_note_offer["given"] == "abc"


@pytest.mark.asyncio
async def test_same_issue_does_not_reopen():
    r = _Runner({"type": "options", "option_ids": [], "fields": []})
    first = await r.run()
    assert "gave no text" in first
    assert await r.run() == ""
    assert len(r.cards) == 1
    r._type_note.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,expect", [
    ({"type": "custom", "text": "chọn Gặp mặt ở sảnh"}, "Do what the user said"),
    ({"type": "manual"}, "fill it on the phone"),
    ({"type": "auto"}, "gave no text"),
])
async def test_answers_that_give_no_text_type_nothing(answer, expect):
    r = _Runner(answer)
    note = await r.run()
    assert expect in note
    r._type_note.assert_not_awaited()


@pytest.mark.asyncio
async def test_value_the_user_already_gave_is_typed_without_asking():
    r = _Runner(_TYPED)
    r._card_note_offer["given"] = "ở sảnh"
    note = await r.run()
    assert r.cards == [] and "typed the user's text 'ở sảnh'" in note


@pytest.mark.asyncio
async def test_nothing_happens_without_a_fresh_screen_or_asking():
    r = _Runner(_TYPED)
    assert await r.run(fresh=False) == ""
    r.user_choice_enabled = False
    assert await r.run() == ""
    assert r.cards == [] and r._form_error_handover is False


@pytest.mark.asyncio
async def test_box_gone_or_filled_before_typing_is_not_typed_into():
    r = _Runner(_TYPED)
    r._refresh_live_state = AsyncMock(side_effect=lambda state: state.indexed_elements.clear() or True)
    note = await r.run()
    assert "could not type 'abc'" in note
    r._type_note.assert_not_awaited()


@pytest.mark.asyncio
async def test_card_answer_lands_in_the_tap_tool_message_and_stops_the_burst():
    from artemis.agents.flash.runner import FlashRunner, _TurnRecord
    from artemis.context import ArtemisContext

    ctx = Mock(spec=ArtemisContext)
    ctx.llm_config = Mock()
    ctx.llm_config.get_agent.return_value = Mock(model="m", temperature=0.1)
    ctx.device = Mock(device_width=1280, device_height=2772)
    ctx.data_engine = None
    ctx.adb_client = None
    with patch("artemis.controllers.unified_controller.get_driver"):
        r = FlashRunner(ctx, goal="g")

    async def tap(name, args, tc_id, state, messages, *a, **k):
        messages.append(ToolMessage(tool_call_id=tc_id, name=name, content="Tapped. The user was asked."))
        r._form_error_handover = True
        turn = a[-1]
        turn.actions.append((name, "success", "Tapped."))
        return b"", "", 0

    r._execute_and_record_action = tap
    calls = [
        {"id": "a", "name": "click", "args": {"target": 16}},
        {"id": "b", "name": "click", "args": {"target": 21}},
        {"id": "c", "name": "input_text", "args": {"text": "x"}},
    ]
    msgs: list = []
    state = SimpleNamespace(indexed_elements=list(AFTER), indexed_points=[], latest_screenshot=None)
    await r._process_tool_calls(calls, state, msgs, "t", {}, b"", "", 0, _TurnRecord())
    tool_msgs = [m for m in msgs if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_msgs] == ["a", "b", "c"]
    assert all("Action not executed" in str(m.content) for m in tool_msgs[1:])
    assert r._form_error_handover is False


@pytest.mark.parametrize("values,expect", [
    ([{"id": "f1", "text": "  abc  "}], [{"id": "f1", "label": LABEL, "text": "abc"}]),
    ([{"id": "f9", "text": "abc"}], None),
    ([{"id": "f1", "text": "   "}], None),
])
def test_the_repair_card_payload_and_its_answers_pass_the_real_validator(values, expect):
    from artemis.agents.flash.user_choice import _validate_answer_for_pending, build_pending_choice_payload

    pending = build_pending_choice_payload(
        choice_id="c", session_id="s", kind="form_options", question="q", options=[], reason=MESSAGE,
        extras={"fields": [{"id": "f1", "label": LABEL, "required": True}]},
    )
    assert [o["kind"] for o in pending["options"]] == ["auto", "custom", "manual"]
    out = _validate_answer_for_pending(
        {"choice_id": "c", "type": "options", "option_ids": [], "field_values": values}, pending)
    assert (out or {}).get("fields") == expect


# --- P0.1b: a plain text box (not the card's note) -------------------------------------------------------------


def _plain(after=AFTER):
    return copy.deepcopy(after)


def _typed_screen(state, index=20, text="abc"):
    box = next(e for e in state.indexed_elements if e["text"] == LABEL and e["data_kind"] == "input")
    box["index"] = index
    box["data_state"] = ""
    b = box["bounds"]
    state.indexed_elements.append({"index": 98, "text": text, "data_kind": "text",
                                   "bounds": [b[0] + 40, b[1] + 40, b[0] + 200, b[1] + 90]})


@pytest.mark.asyncio
async def test_plain_box_is_asked_for_and_typed_through_the_executor_then_read_back():
    r = _Runner(_TYPED)
    r._card_note_offer = None
    r._refresh_live_state = AsyncMock(return_value=True)
    calls = []

    async def execute(name, args, tc_id, state):
        calls.append((name, args))
        if name == "input_text":
            _typed_screen(state)
        return SimpleNamespace(status="success")

    r.executor.execute = execute
    with patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=True)):
        note = await r.run()
    assert len(r.cards) == 1 and "typed the user's text 'abc'" in note
    assert calls[0] == ("input_text", {"target": 20, "text": "abc", "target_description": LABEL})
    assert calls[1] == ("press_key", {"key": "back"})
    r._type_note.assert_not_awaited()
    assert r._card_field_values == {LABEL: "abc"} and r._user_given_texts == ["abc"]


@pytest.mark.asyncio
async def test_plain_box_found_again_by_name_after_its_index_moved():
    r = _Runner(_TYPED)
    r._card_note_offer = None

    async def moved(state):
        next(e for e in state.indexed_elements if e["text"] == LABEL and e["data_kind"] == "input")["index"] = 41
        return True

    r._refresh_live_state = AsyncMock(side_effect=moved)
    seen = []

    async def execute(name, args, tc_id, state):
        seen.append(args.get("target"))
        return SimpleNamespace(status="success")

    r.executor.execute = execute
    with patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=False)):
        await r.run()
    assert seen[0] == 41


@pytest.mark.asyncio
async def test_plain_box_value_from_the_card_is_typed_without_asking():
    r = _Runner(_TYPED)
    r._card_note_offer = None
    r._card_field_values = {LABEL.upper(): "tầng 2"}
    with patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=False)):
        note = await r.run()
    assert r.cards == []
    r.executor.execute.assert_awaited()
    assert r.executor.execute.call_args_list[0].args[1]["text"] == "tầng 2"
    assert "not read back" in note and "do not type it again" in note  # sent, not claimed typed


@pytest.mark.asyncio
async def test_plain_box_failed_typing_or_two_boxes_of_that_name_are_not_claimed():
    r = _Runner(_TYPED)
    r._card_note_offer = None
    r.executor.execute = AsyncMock(return_value=SimpleNamespace(status="error"))
    assert "could not type 'abc'" in await r.run()
    twin = _Runner(_TYPED)
    twin._card_note_offer = None

    async def add_twin(state):
        box = copy.deepcopy(next(e for e in state.indexed_elements if e["text"] == LABEL and e["data_kind"] == "input"))
        box["index"] = 77
        box["bounds"] = [55, 2300, 1228, 2400]
        state.indexed_elements.append(box)
        return True

    twin._refresh_live_state = AsyncMock(side_effect=add_twin)
    assert "could not type 'abc'" in await twin.run()
    twin.executor.execute.assert_not_awaited()


def test_a_group_error_next_to_the_box_leaves_the_whole_form_to_the_model():
    after = copy.deepcopy(AFTER)
    after.append({"index": 40, "text": "Giao gián tiếp", "data_kind": "radio", "bounds": [53, 2300, 300, 2350]})
    after.append({"index": 41, "text": "Vui lòng chọn một hướng dẫn giao đơn", "data_kind": "text",
                  "data_state": "error", "bounds": [53, 2360, 700, 2400]})
    assert askable_error_field(_errors(after=after), after) is None


def test_two_error_lines_under_the_same_box_are_one_question():
    after = copy.deepcopy(AFTER)
    after.append({"index": 42, "text": "tối đa 255 ký tự", "data_kind": "text", "data_state": "error",
                  "bounds": [53, 1985, 500, 2020]})
    err = askable_error_field(_errors(after=after), after)
    assert err is not None and err.owner["index"] == 20


# --- review fixes: answers stay with their form, a refused answer goes back, no typing on a stale screen ---------


def _filled(message="Vui lòng nhập tối thiểu 5 ký tự", with_error=True):
    els = [e for e in copy.deepcopy(AFTER) if e["index"] not in (11, 12)]  # a filled box shows no hint
    box = next(e for e in els if e["index"] == 20)
    box["data_state"] = "error" if with_error else ""
    b = box["bounds"]
    els.append({"index": 98, "text": "abc", "data_kind": "text", "bounds": [b[0] + 40, b[1] + 40, b[0] + 200, b[1] + 90]})
    line = next(e for e in els if e["index"] == 14)
    if with_error:
        line["text"] = message
    else:
        els.remove(line)
    return els


def test_card_context_and_same_form():
    ctx = card_context({"options": [{"label": "Khác", "group": "Hướng dẫn giao đơn"}],
                        "extras": {"fields": [{"label": "Thông tin khác"}], "note": {"title": LABEL}}})
    assert ctx == {"titles": ["huong dan giao don"], "names": ["khac", "thong tin khac"]}
    # the title is misread on this real screen ("Hương oan giao đơn"): two option names are enough, one is not
    both = card_context({"options": [{"label": "Giao trực tiếp đến tôi"}, {"label": "Giao gián tiếp"}]})
    assert same_form(AFTER, both, LABEL)
    assert not same_form(AFTER, card_context({"options": [{"label": "Giao trực tiếp đến tôi"}]}), LABEL)
    assert same_form(BEFORE, ctx, LABEL)  # its group title, read in full
    assert not same_form(AFTER, card_context({"options": [{"label": "Size L"}]}), LABEL)
    assert not same_form(AFTER, {}, LABEL)
    assert not same_form(AFTER, card_context({"extras": {"fields": [{"label": LABEL}]}}), LABEL)  # its own name


@pytest.mark.asyncio
async def test_an_answer_from_another_form_is_never_typed_into_a_box_of_the_same_name():
    """Form A's note answered on a card; form B shows a note box of the same name with an error and none of
    form A's options: the user is asked for form B, form A's text is not typed."""
    r = _Runner({"type": "options", "option_ids": [], "fields": [{"id": "f1", "label": LABEL, "text": "cổng B"}]})
    r._card_note_offer = {**NOTE, "given": "Giao ở tầng 3"}
    r._card_form_context = card_context({"options": [{"label": "Size L"}, {"label": "Ít đá"}]})
    await r.run()
    assert len(r.cards) == 1
    assert [c.kwargs.get("note") or c.args[0] for c in r._type_note.await_args_list] == ["cổng B"]


@pytest.mark.asyncio
async def test_text_the_app_refused_goes_back_to_the_user_with_the_app_message():
    r = _Runner({"type": "options", "option_ids": [], "fields": [{"id": "f1", "label": LABEL, "text": "cổng sau tòa A"}]})
    r._card_note_offer = {**NOTE, "given": "abc"}
    note = await r.run(before=_filled(with_error=False), after=_filled())
    assert len(r.cards) == 1
    card = r.cards[0]
    assert "không nhận 'abc'" in card["question"] and "tối thiểu 5 ký tự" in card["reason"]
    assert "refused 'abc'" in note
    assert r._type_note.await_args.args[0] == "cổng sau tòa A"
    assert r._card_note_offer["given"] == "cổng sau tòa A"
    # the same refusal of the same text is not asked twice
    r._card_note_offer["given"] = "abc"
    assert await r.run(before=_filled(with_error=False), after=_filled()) == "" and len(r.cards) == 1


@pytest.mark.asyncio
async def test_text_in_the_box_that_the_user_never_gave_is_left_to_the_model():
    r = _Runner(_TYPED)
    r._card_note_offer = {**NOTE, "given": ""}
    assert await r.run(before=_filled(with_error=False), after=_filled()) == ""
    r._card_note_offer = {**NOTE, "given": "khác hẳn"}
    assert await r.run(before=_filled(with_error=False), after=_filled()) == ""
    assert r.cards == []


@pytest.mark.asyncio
async def test_nothing_is_typed_when_the_screen_cannot_be_read_again():
    r = _Runner(_TYPED)
    r._refresh_live_state = AsyncMock(return_value=False)
    note = await r.run()
    assert len(r.cards) == 1 and "could not type 'abc'" in note
    r._type_note.assert_not_awaited()
    r.executor.execute.assert_not_awaited()


# --- L-243: changed boxes, wrapped notes, "leave it", second refusal ------------------------------------------


def _fields(text):
    return {"type": "options", "option_ids": [], "fields": [{"id": "f1", "label": LABEL, "text": text}]}


def _filled_with(*lines, with_error=True):
    els = _filled(with_error=with_error)
    first = next(e for e in els if e["index"] == 98)
    first["text"] = lines[0]
    x0, y0, x1, y1 = first["bounds"]
    for k, line in enumerate(lines[1:], 1):
        els.append({**first, "index": 98 + k, "text": line, "bounds": [x0, y0 + 60 * k, x1, y1 + 60 * k]})
    return els


def _screen_now(r, els):
    async def refresh(state):
        state.indexed_elements = els
        return True

    r._refresh_live_state = refresh


async def _refused(r, *lines):
    return await r.run(before=_filled_with(*lines, with_error=False), after=_filled_with(*lines))


def test_one_shared_option_name_is_not_the_same_form():
    invoice = [{"text": t, "data_kind": "text"} for t in ("Yêu cầu xuất hóa đơn", "Cá nhân", "Khác", "Ghi chú")]
    delivery = card_context({"options": [{"label": "Gặp tại cửa", "group": "Hướng dẫn giao hàng"},
                                         {"label": "Khác", "group": "Hướng dẫn giao hàng"}]})
    assert not same_form(invoice, delivery, "Ghi chú")
    # two names read from one line are one piece of evidence
    nested = card_context({"options": [{"label": "Trân châu đen"}, {"label": "Thêm trân châu đen"}]})
    assert not same_form([{"text": "Thêm trân châu đen", "data_kind": "text"}], nested, "Ghi chú")


@pytest.mark.asyncio
async def test_text_the_user_put_in_the_box_meanwhile_is_kept_and_the_model_is_told_so():
    r = _Runner(_fields("abcdef"))
    r._card_note_offer = {**NOTE, "given": "abc"}
    _screen_now(r, _filled_with("xyz", with_error=False))
    note = await _refused(r, "abc")
    r._type_note.assert_not_awaited()
    assert "now holds 'xyz'" in note and "do not type over it" in note and "Type exactly" not in note


@pytest.mark.asyncio
async def test_refused_text_still_in_the_box_is_replaced_and_the_new_text_is_not_typed_twice():
    r = _Runner(_fields("abcdef"))
    r._card_note_offer = {**NOTE, "given": "abc"}
    await _refused(r, "abc")
    assert r._type_note.await_args.args[0] == "abcdef"
    done = _Runner(_fields("abcdef"))
    done._card_note_offer = {**NOTE, "given": "abc"}
    _screen_now(done, _filled_with("abcdef", with_error=False))
    assert "typed the user's text 'abcdef'" in await _refused(done, "abc")
    done._type_note.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_second_refused_text_under_the_same_message_is_asked_again():
    r = _Runner(_fields("abcd"))
    r._card_note_offer = {**NOTE, "given": "abc"}
    await _refused(r, "abc")
    assert r._card_note_offer["given"] == "abcd"
    await _refused(r, "abcd")
    assert len(r.cards) == 2 and "không nhận 'abcd'" in r.cards[1]["question"]
    await _refused(r, "abcd")
    assert len(r.cards) == 2


@pytest.mark.asyncio
async def test_a_refused_note_wrapped_over_two_lines_is_asked_about():
    long = "Giao ở tầng 3 tòa nhà A gọi trước khi đến"
    r = _Runner(_fields("Giao ở sảnh"))
    r._card_note_offer = {**NOTE, "given": long}
    await _refused(r, "Giao ở tầng 3 tòa nhà A", "gọi trước khi đến")
    assert len(r.cards) == 1 and r._type_note.await_args.args[0] == "Giao ở sảnh"


def test_value_in_box_joins_lines_and_skips_the_counter():
    els = _filled_with("Giao ở tầng 3", "gọi trước")
    box = next(e for e in els if e["index"] == 20)
    b = box["bounds"]
    els.append({"index": 120, "text": "22/255", "data_kind": "text", "bounds": [1063, b[3] - 60, 1148, b[3] - 20]})
    assert value_in_box("Giao ở tầng 3 gọi trước", els, b)
    assert not value_in_box("Giao ở tầng 5 gọi trước", els, b)


@pytest.mark.asyncio
@pytest.mark.parametrize("given", ["", "abc"])
async def test_a_box_the_app_complains_about_has_no_leave_it_answer(given):
    """Run 1a916c5c: the app demanded the text and the card still offered "leave it empty"."""
    r = _Runner(_TYPED)
    r._card_note_offer = {**NOTE, "given": given}
    await (_refused(r, "abc") if given else r.run())
    assert r.cards[0]["options"] == []


@pytest.mark.asyncio
async def test_a_box_only_the_model_wants_to_fill_may_be_left_empty():
    """No error of the app: "leave it empty" is a real answer and is remembered."""
    from artemis.agents.flash.user_choice import build_pending_choice_payload, validate_choice_selection

    r = _Runner(None)
    r._fields_left_empty = []

    async def wait(**kw):
        keep = {k: kw[k] for k in ("kind", "question", "options", "reason", "extras", "allow_auto")}
        pending = build_pending_choice_payload(choice_id="c", session_id="s", **keep)
        assert pending["options"][0]["label"] == "Giữ nguyên, không điền"
        # text left in the field next to the explicit choice is not typed
        answer, err = validate_choice_selection(
            {"choice_id": "c", "type": "option", "option_id": pending["options"][0]["id"],
             "field_values": [{"id": "f1", "text": "nháp"}]}, pending)
        assert err is None
        return answer, 0.0

    state = SimpleNamespace(indexed_elements=copy.deepcopy(AFTER), latest_screenshot=None)
    with patch("artemis.agents.flash.commitment_gate._wait_for_user_choice_fn", return_value=wait):
        note, _ = await r._ask_for_box(LABEL, None, state, "t", reason="r", lead="L", may_skip=True)
    assert "chose to leave" in note and r._fields_left_empty == [LABEL]
    r._type_note.assert_not_awaited()


# --- L-244: what may be replaced, the page that was asked on, a text already used -------------------------------


def test_same_text_counts_accents_and_punctuation_but_not_wraps():
    assert same_text("Giao ở tầng 3 gọi trước", ["Giao ở tầng 3", "gọi trước"])
    for a, b in (("A-12", "A12"), ("tầng ba", "tang ba"), ("ABCDEF", "ABCDE"), ("", "")):
        assert not same_text(a, [b])


@pytest.mark.asyncio
@pytest.mark.parametrize("old,new", [("A12", "A-12"), ("Tang ba toa A", "Tầng ba tòa A"), ("abcdef", "abcde")])
async def test_a_correction_of_accents_or_punctuation_is_really_typed(old, new):
    r = _Runner(_fields(new))
    r._card_note_offer = {**NOTE, "given": old}
    assert f"typed the user's text '{new}'" in await _refused(r, old)
    assert r._type_note.await_args.args[0] == new


@pytest.mark.asyncio
async def test_text_misread_the_same_way_before_and_after_the_question_may_be_replaced():
    r = _Runner(_fields("Giao ở cổng"))
    r._card_note_offer = {**NOTE, "given": "Giao ở sảnh"}
    await _refused(r, "Giao o sanh")
    assert r._type_note.await_args.args[0] == "Giao ở cổng"


@pytest.mark.asyncio
async def test_a_small_edit_on_the_phone_is_kept():
    r = _Runner(_fields("cổng sau"))
    r._card_note_offer = {**NOTE, "given": "ABCDEF"}
    _screen_now(r, _filled_with("ABCDE", with_error=False))
    assert "now holds 'ABCDE'" in await _refused(r, "ABCDEF")
    r._type_note.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_box_emptied_while_asking_gets_the_users_new_text():
    r = _Runner(_fields("cổng sau"))
    r._card_note_offer = {**NOTE, "given": "abc"}
    _screen_now(r, copy.deepcopy(AFTER))
    await _refused(r, "abc")
    assert r._type_note.await_args.args[0] == "cổng sau"


@pytest.mark.asyncio
async def test_a_box_of_that_name_on_another_page_is_not_typed_into():
    r = _Runner(_TYPED)
    box = next(e for e in AFTER if e["index"] == 20)
    _screen_now(r, [{"index": 1, "text": "Trang khác", "data_kind": "text", "bounds": [0, 200, 900, 260]}, dict(box)])
    note = await r.run()
    r._type_note.assert_not_awaited()
    assert "another page is open" in note and "Type exactly" not in note


@pytest.mark.asyncio
async def test_a_text_already_seen_in_its_box_is_asked_for_when_the_box_is_empty_again():
    """Item A's note was in the box; item B of the same template shows it empty and required."""
    r = _Runner(_fields("nhiều đá"))
    r._card_note_offer = {**NOTE, "given": "ít đá"}
    r._track_card_form("click", {"target": 19}, _filled_with("ít đá", with_error=False), AFTER, (1284, 2778),
                       success=True, fresh=True)
    assert r._card_note_offer["seen"] is True
    await r.run()
    assert len(r.cards) == 1 and "trước đó đã điền 'ít đá'" in r.cards[0]["question"]
    assert r._type_note.await_args.args[0] == "nhiều đá"


@pytest.mark.asyncio
async def test_a_plain_box_text_already_used_is_asked_for_again():
    r = _Runner(_TYPED)
    r._card_note_offer = None
    r._card_field_values = {LABEL: "tầng 2"}
    r._see_card_texts(AFTER)
    assert not r._card_text_was_seen(LABEL, None)  # empty box
    r._see_card_texts([e for e in AFTER if e["index"] != 20])
    assert not r._card_text_was_seen(LABEL, None)  # scrolled out of view
    r._see_card_texts(_filled_with("tầng 2", with_error=False))
    assert r._card_text_was_seen(LABEL, None)
    with patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=False)):
        await r.run()
    assert len(r.cards) == 1


@pytest.mark.asyncio
async def test_a_refused_text_stops_being_the_users_word_once_corrected():
    r = _Runner(_fields("cổng sau"))
    r._card_note_offer = {**NOTE, "given": "abc"}
    r._user_given_texts = ["abc"]
    await _refused(r, "abc")
    assert r._user_given_texts == ["cổng sau"]
