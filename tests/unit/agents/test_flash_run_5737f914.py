"""Run 5737f914: junk rows on the shop card, a late text box, and "go on" on a page that was still loading (L-255)."""

from __future__ import annotations

import asyncio
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from artemis.agents.flash import commitment_gate, list_memory
from artemis.agents.flash import stop_point_guard as spg
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_choice import find_comparable_items

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"
W, H = 1280, 2772


@lru_cache
def _screen(name):
    from artemis.vision.svg_observation import build_svg_observation

    return build_svg_observation((_FIX / f"{name}.jpg").read_bytes())["elements"]


# --- names of a scrolled list


@pytest.mark.parametrize("screen,names", [
    ("grab_search_scrolled_1_5737f914", ["Trà sữa MayCha", "Trà Hú", "Trà Sữa HongKong"]),
    ("grab_search_scrolled_2_5737f914", ["Trà Hú", "Trà Sữa HongKong"]),
])
def test_a_row_whose_name_scrolled_away_gives_no_name(screen, names):
    found = find_comparable_items(_screen(screen), W, H)
    assert len(found) == len(names) and all(f.startswith(n) for f, n in zip(found, names)), found


def _rows(specs):
    """Rows of a picture and one line beside it: ``(line, bold, line height, offset from the picture's top)``."""
    els, y = [], 300
    for text, bold, tall, off in specs:
        els.append({"data_kind": "image", "text": "", "bounds": [50, y, 410, y + 360]})
        els.append({"data_kind": "text", "text": text, "bold": bold, "bounds": [460, y + off, 1100, y + off + tall]})
        y += 500
    return [{**e, "index": i} for i, e in enumerate(els)]


def test_one_differing_sign_keeps_the_row_and_marks_it_doubtful():
    from artemis.agents.flash.svg_choice import doubtful_titles

    els = _rows([("Alpha shop", True, 48, 10), ("Beta shop", True, 48, 10), ("Gamma shop", False, 48, 10)])
    assert len(find_comparable_items(els, W, H)) == 3  # a missed bold must not lose a shop
    assert doubtful_titles(els, W, H) == ["Gamma shop"]
    plain = _rows([("Alpha shop", False, 48, 10), ("Beta shop", False, 48, 10), ("Gamma shop", False, 48, 10)])
    assert doubtful_titles(plain, W, H) == []


def _list_runner(els, reply):
    r = object.__new__(FlashRunner)
    r._reset_user_choice_state()
    r.goal, r.user_choice_enabled = "find a shop", True
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    r._ask_pick_model = AsyncMock(return_value=reply)
    r._see_list(els)
    return r


@pytest.mark.parametrize("reply,left", [({"not_names": [1]}, 2), ({"not_names": []}, 3), (None, 3)])
def test_the_model_settles_a_doubtful_row_and_silence_keeps_it(reply, left):
    els = _rows([("Alpha shop", True, 48, 10), ("Beta shop", True, 48, 10), ("Free delivery", False, 48, 10)])
    r = _list_runner(els, reply)
    asyncio.run(r._settle_doubtful_rows())
    asyncio.run(r._settle_doubtful_rows())
    assert len(r._list_labels()) == left and r._ask_pick_model.await_count == 1


def test_a_scroll_of_the_system_is_a_step_of_the_run(monkeypatch):

    els = _rows([("Alpha shop", True, 48, 10), ("Beta shop", True, 48, 10)])
    r = _list_runner(els, None)
    steps = []
    monkeypatch.setattr(list_memory, "record_internal_step", lambda ctx, **kw: steps.append(kw))
    r.executor = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(status="success", text_summary="")))
    r._raise_if_device_offline = lambda **_: None
    asyncio.run(r._list_swipe("down", SimpleNamespace(indexed_elements=els, latest_screenshot=b"x"), "t"))
    assert len(steps) == 1 and steps[0]["action"] == "swipe" and steps[0]["args"]["direction"] == "down"


# --- "go on" while the page was loading

NEXT = {"index": 32, "data_kind": "block", "text": "Check address", "bounds": [82, 2468, 1202, 2642]}
ORDER = {**NEXT, "index": 40, "text": "Place order"}
TOTAL = {"index": 27, "data_kind": "text", "text": "Total", "bounds": [74, 2280, 300, 2340]}
_NOT_THERE = '{"final_control_visible": false, "next_control": 32}'
_THERE = '{"final_control_visible": true, "final_control": 40}'


def _stop_runner(monkeypatch, looks, replies):
    """``looks``: what each new look at the phone shows; ``None`` for a look that fails."""
    r = object.__new__(FlashRunner)
    r.goal, r.user_choice_enabled = "stop before ordering", True
    r.user_rules = SimpleNamespace(must_not=["order"], stop_when=["the order button shows"], no_commitment=True)
    r.ctx = SimpleNamespace(data_engine=None)
    r._user_choice_trace_dir = lambda: "/nonexistent"
    r._resolve_safety_judge_llm = lambda: SimpleNamespace(
        ainvoke=AsyncMock(side_effect=lambda _m: SimpleNamespace(content=replies.pop(0))))
    r.taps, r.cards = [], []

    async def _look(state):
        seen = looks.pop(0) if len(looks) > 1 else looks[0]
        if seen is None:
            return False
        state.indexed_elements, state.latest_screenshot = seen, b"fresh"
        return True

    async def _execute(name, args, tc_id, state, **_):
        trusted = getattr(r.ctx, "_form_applier_trusted_tap", False) or getattr(r.executor, "applier_tap", False)
        r.taps.append((args["target"], r.executor.pre_screenshot_bytes, bool(trusted)))
        return SimpleNamespace(status="success")

    async def _wait(**kw):
        r.cards.append(kw["question"])
        return {"type": "option", "option_id": "1"}, 0.0

    r._refresh_live_state = _look
    r._capture_live_shot_bytes = AsyncMock(return_value=b"taken after the answer")
    r._raise_if_device_offline = lambda **_: None
    r.executor = SimpleNamespace(execute=_execute, pre_screenshot_bytes=b"old")
    monkeypatch.setattr(commitment_gate, "_wait_for_user_choice_fn", lambda: _wait)
    monkeypatch.setattr(spg.TapSafetyJudge, "evaluate",
                        AsyncMock(return_value=SimpleNamespace(verdict="safe", reason="", irreversible=False)))
    return r


def _report(r):
    state = SimpleNamespace(indexed_elements=[TOTAL, NEXT], latest_screenshot=b"old")
    return asyncio.run(r._stopped_short_refusal({"status": "completed"}, state))


@pytest.mark.parametrize("after_answer", [[TOTAL, ORDER], None])
def test_go_on_never_taps_a_button_that_changed_under_the_card(monkeypatch, after_answer):
    same = [TOTAL, NEXT]
    r = _stop_runner(monkeypatch, [same, after_answer], [_NOT_THERE])
    note = _report(r)
    assert len(r.cards) == 1 and r.taps == [] and note.startswith("Not finished yet")
    assert "Check address' now" not in note and r._stop_point_tapped


def test_go_on_taps_the_same_button_with_every_check_on(monkeypatch):
    r = _stop_runner(monkeypatch, [[TOTAL, NEXT]], [_NOT_THERE])
    assert "system tapped" in _report(r)
    assert r.taps == [(32, b"fresh", False)]  # compared with the look after the answer, safety judge not skipped


def test_a_page_that_finished_loading_is_judged_as_it_is_now(monkeypatch):
    r = _stop_runner(monkeypatch, [[TOTAL, ORDER]], [_THERE])
    assert _report(r) is None and r.cards == [] and r.taps == []


# --- the text boxes of the card


FIELD = {"index": 5, "data_kind": "input", "text": "Other info", "data_state": "empty", "bounds": [50, 480, 1220, 660]}
HEAD = {"index": 1, "data_kind": "text", "text": "Address details", "bounds": [200, 230, 620, 290]}
OPTION = {"index": 7, "data_kind": "text", "text": "Something else", "bounds": [60, 1500, 500, 1550]}
LOW = {"index": 9, "data_kind": "text", "text": "Save this place", "bounds": [60, 2000, 500, 2050]}


def _field_runner(pages, at):
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    r.pos, r.swipes, r.typed = at, [], []

    async def _swipe(direction, state, tc_id):
        r.swipes.append(direction)
        new = min(len(pages) - 1, max(0, r.pos + (1 if direction == "down" else -1)))
        moved, r.pos = new != r.pos, new
        state.indexed_elements = pages[new]
        return list_memory.MOVED if moved else list_memory.END

    async def _type(label, text, state, tc_id, is_note, **_):
        from artemis.agents.flash.form_box_text import find_text_box
        from artemis.agents.flash.form_error_ask import Typed

        ok = find_text_box(state.indexed_elements, label) is not None
        r.typed.append((label, text, ok))
        return Typed(ok, sent=ok)

    r._plain_swipe, r._type_into_error_box = _swipe, _type
    return r, SimpleNamespace(indexed_elements=pages[at], latest_screenshot=None)


def test_a_box_above_the_screen_is_scrolled_to_and_filled():
    r, state = _field_runner([[HEAD, FIELD, OPTION], [OPTION, LOW]], at=1)
    done = asyncio.run(r._fill_card_fields([{"id": "f1", "label": "Other info", "text": "abc"}], state, "t"))
    assert done == {"f1"} and r.typed == [("Other info", "abc", True)] and r.swipes == ["up"]


def test_a_box_that_is_nowhere_is_left_to_the_model():
    r, state = _field_runner([[HEAD, OPTION], [OPTION, LOW]], at=1)
    assert asyncio.run(r._fill_card_fields([{"id": "f1", "label": "Other info", "text": "abc"}], state, "t")) == set()
    assert r.typed == [] and len(r.swipes) <= 8


def test_the_model_is_told_which_boxes_are_done():
    from artemis.agents.flash.form_extras import fields_instruction

    fields = [{"id": "f1", "label": "Other info", "text": "abc"}, {"id": "f2", "label": "Floor", "text": "3"}]
    text = fields_instruction(fields, fields, {"f1"})
    assert "'Floor' -> type exactly '3'" in text and "type exactly 'abc'" not in text and "'abc'" in text
