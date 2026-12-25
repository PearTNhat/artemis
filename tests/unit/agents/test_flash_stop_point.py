"""A stop point nobody could check is the user's decision (L-245, run ea1d0137)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from artemis.agents.flash import commitment_gate
from artemis.agents.flash import stop_point_guard as spg


BUTTON = {"index": 36, "data_kind": "block", "text": "Check address", "bounds": [80, 2400, 1200, 2600]}


def _run(monkeypatch, replies, answer=None, elements=None, no_llm=False):
    asked, cards = [], []

    class _L:
        async def ainvoke(self, _m):
            asked.append(1)
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return SimpleNamespace(content=reply)

    class _R(spg.StopPointGuardMixin):
        user_choice_enabled = True
        user_rules = SimpleNamespace(stop_when=["screen with the order button"], no_commitment=True, must_not=["order"])
        goal = "stop before ordering"

        def _resolve_safety_judge_llm(self):
            return None if no_llm else _L()

        def _user_choice_trace_dir(self):
            return "/nonexistent"

        async def _classify_and_note_user_instruction(self, text, label):
            self.noted = text

    async def _wait(**kw):
        cards.append(kw)
        return answer, 0.0

    monkeypatch.setattr(commitment_gate, "_wait_for_user_choice_fn", lambda: _wait)
    r, args = _R(), {"status": "completed"}
    state = SimpleNamespace(indexed_elements=[BUTTON] if elements is None else elements)
    return asyncio.run(r._stopped_short_refusal(args, state)), len(asked), cards, r


@pytest.mark.parametrize("bad", [TimeoutError(), "sorry"])
def test_no_answer_twice_asks_the_user(monkeypatch, bad):
    note, asked, cards, _ = _run(monkeypatch, [bad, bad], {"type": "option", "option_id": "1"})
    assert asked == 2 and len(cards) == 1 and note.startswith("Not finished yet")
    note, _, cards, r = _run(monkeypatch, [bad, bad], {"type": "option", "option_id": "2"})
    assert note is None and r._stop_point_settled and len(cards) == 1


def test_a_second_try_that_answers_needs_no_card(monkeypatch):
    note, asked, cards, _ = _run(monkeypatch, [TimeoutError(), '{"final_control_visible": true, "final_control": 36}'])
    assert note is None and asked == 2 and not cards


def test_typed_words_are_followed(monkeypatch):
    note, _, _, r = _run(monkeypatch, [TimeoutError(), TimeoutError()], {"type": "custom", "text": "chọn lại món"})
    assert "chọn lại món" in note and r.noted == "chọn lại món"


@pytest.mark.parametrize("reply", [
    "{}",
    "{bad",
    '{"final_control_visible": null}',
    '{"final_control_visible": "maybe"}',
    '{"final_control_visible": true, "final_control": 99}',  # the button it saw is not on the screen
])
def test_an_answer_that_proves_nothing_is_asked_again_then_goes_to_the_user(monkeypatch, reply):
    note, asked, cards, _ = _run(monkeypatch, [reply, reply], {"type": "option", "option_id": "1"})
    assert asked == 2 and len(cards) == 1 and note.startswith("Not finished yet")


@pytest.mark.parametrize("reply", [
    '{"final_control_visible": false, "next_control": null}',
    '{"final_control_visible": false, "next_control": 99}',
])
def test_not_there_yet_without_a_next_button_still_goes_to_the_user(monkeypatch, reply):
    note, asked, cards, _ = _run(monkeypatch, [reply], {"type": "option", "option_id": "1"})
    assert asked == 1 and len(cards) == 1 and note.startswith("Not finished yet")


def test_the_final_button_named_on_the_screen_is_accepted(monkeypatch):
    note, asked, cards, _ = _run(monkeypatch, ['{"final_control_visible": true, "final_control": 36}'])
    assert note is None and asked == 1 and not cards


_TOTAL = {"index": 1, "data_kind": "text", "text": "Tổng cộng", "bounds": [80, 2210, 335, 2260]}
_FRAME = {"index": 2, "data_kind": "block", "text": "Tổng cộng 463.000", "bounds": [60, 2190, 1220, 2390]}
_LINE = {"index": 3, "data_kind": "text", "text": "Đã áp dụng ưu đãi", "bounds": [80, 2300, 600, 2350]}
_SEEN = '{"final_control_visible": true, "final_control": %d}'


@pytest.mark.parametrize("index,elements", [
    (1, [_TOTAL, BUTTON]),  # a line of text
    (1, [_FRAME, _TOTAL, _LINE]),  # a line inside a summary frame
    (2, [_FRAME, _TOTAL, _LINE]),  # the summary frame itself
])
def test_a_line_of_text_is_not_the_final_button(monkeypatch, index, elements):
    """Review of L-248: "Tổng cộng" named as the final control ended the run as done."""
    note, asked, cards, _ = _run(
        monkeypatch, [_SEEN % index] * 2, {"type": "option", "option_id": "1"}, elements=elements)
    assert asked == 2 and len(cards) == 1 and note.startswith("Not finished yet")


def test_a_label_inside_its_button_and_an_icon_button_are_controls(monkeypatch):
    label = {"index": 5, "data_kind": "text", "text": "Check address", "bounds": [500, 2470, 780, 2530]}
    send = {"index": 6, "data_kind": "icon", "text": "(send icon)", "bounds": [1100, 2500, 1180, 2580]}
    for index, elements in ((5, [BUTTON, label]), (6, [_TOTAL, send])):
        note, _, cards, _ = _run(monkeypatch, [_SEEN % index], elements=elements)
        assert note is None and not cards


@pytest.mark.parametrize("kw", [{"elements": []}, {"no_llm": True}])
def test_nothing_to_check_with_is_not_a_pass(monkeypatch, kw):
    note, asked, cards, _ = _run(monkeypatch, [], {"type": "option", "option_id": "1"}, **kw)
    assert asked == 0 and len(cards) == 1 and note.startswith("Not finished yet")


def test_no_final_action_needs_the_element_that_proves_the_stop(monkeypatch):
    for bare in ('{"request_has_final_step": false}', '{"request_has_final_step": false, "stop_evidence": 99}'):
        note, asked, cards, _ = _run(monkeypatch, [bare] * 2, {"type": "option", "option_id": "1"})
        assert asked == 2 and len(cards) == 1 and note
    note, asked, cards, _ = _run(
        monkeypatch, ['{"request_has_final_step": false, "stop_evidence": 1}'], elements=[_TOTAL, BUTTON])
    assert note is None and asked == 1 and not cards


def test_no_final_action_with_a_way_on_is_not_there_yet():
    """gemini-3.1-flash-lite on the last screen of run a97e3859: the "evidence" is the button that leads on."""
    reply = ('{"final_control_visible": false, "final_control": null, "request_has_final_step": false, "stop_evidence": 36, '
             '"next_control": 36}')
    assert spg.parse_stop_point(reply, [BUTTON]) == (spg.NOT_REACHED, BUTTON)


@pytest.mark.parametrize("next_control, status", [("36", "not_reached"), ("null", "not_reached"), ("99", "not_reached")])
def test_a_final_step_still_ahead_is_never_the_stop_point(next_control, status):
    """Run 2e915bc2 was accepted as done in front of "check address": the answer pointed at the page's heading (L-330)."""
    reply = ('{"final_control_visible": false, "request_has_final_step": true, "stop_evidence": 36, '
             f'"next_control": {next_control}}}')
    assert spg.parse_stop_point(reply, [BUTTON])[0] == status


def test_the_answer_of_the_check_is_kept_in_the_log(monkeypatch):
    kept = []
    monkeypatch.setattr(spg.StopPointGuardMixin, "_note_event", lambda self, e, **kw: kept.append((e, kw)), raising=False)
    reply = '{"final_control_visible": true, "final_control": 36}'
    _run(monkeypatch, [reply])
    assert kept == [("stop_point_checked", {"status": "reached", "reply": reply})]


def test_a_dimmed_final_button_ends_the_run_with_the_reason_in_the_report(monkeypatch):
    """Run 1a916c5c: the order button was greyed out, the app had said why, and the report did not mention it."""
    dimmed = {**BUTTON, "text": "Place order", "unavailable": True}
    seen = '{"final_control_visible": true, "final_control": 36}'
    note, _, cards, r = _run(monkeypatch, [seen], elements=[dimmed])
    assert "Place order" in note and "explanation" in note and not cards

    class _L:
        async def ainvoke(self, _m):
            return SimpleNamespace(content=seen)

    r._resolve_safety_judge_llm = _L
    args = {"status": "completed", "explanation": "The app says an option is sold out."}
    assert asyncio.run(r._stopped_short_refusal(args, SimpleNamespace(indexed_elements=[dimmed]))) is None
    assert args["status"] == "completed" and "sold out" in args["explanation"] and "Place order" in args["explanation"]
