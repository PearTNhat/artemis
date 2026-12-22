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


def _plain_list():
    """No bold anywhere; the first row lost its name under the header, the last one was read from the wrong line."""
    els = _rows([("Free delivery", False, 40, 90), ("Beta shop", False, 48, 10), ("Open until nine", False, 48, 10)])
    els.append({"index": 90, "data_kind": "text", "text": "Gamma shop", "bounds": [460, 1380, 1100, 1420]})
    return els


def test_one_differing_sign_keeps_the_row_and_marks_it_doubtful():
    from artemis.agents.flash.svg_choice import doubtful_rows

    els = _rows([("Alpha shop", True, 48, 10), ("Beta shop", True, 48, 10), ("Gamma shop", False, 48, 10)])
    assert len(find_comparable_items(els, W, H)) == 3  # a missed bold must not lose a shop
    assert list(doubtful_rows(els, W, H)) == ["Gamma shop"]
    bold = _rows([("Alpha shop", True, 48, 10), ("Beta shop", True, 48, 10)])
    assert doubtful_rows(bold, W, H) == {}


def test_a_list_without_bold_names_gives_every_row_with_its_lines():
    from artemis.agents.flash.svg_choice import doubtful_rows

    rows = doubtful_rows(_plain_list(), W, H)
    assert rows == {"Free delivery": ["Free delivery"], "Beta shop": ["Beta shop"],
                    "Open until nine": ["Open until nine", "Gamma shop"]}


def _list_runner(els, reply):
    r = object.__new__(FlashRunner)
    r._reset_user_choice_state()
    r.goal, r.user_choice_enabled = "find a shop", True
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    r._ask_pick_model = AsyncMock(return_value=reply)
    r._see_list(els)
    return r


@pytest.mark.parametrize("reply,labels", [
    ({"names": {"1": 0, "2": 1, "3": 2}}, ["Beta shop", "Gamma shop"]),  # no name in view; right; another line
    ({"names": {"1": 1, "2": 0, "3": 2}}, ["Free delivery", "Gamma shop"]),
    ({"names": {"2": 1}}, ["Free delivery", "Beta shop", "Open until nine"]),  # unsure rows stay
    ({"names": {"1": 9, "x": 0, "3": "Gamma"}}, ["Free delivery", "Beta shop", "Open until nine"]),
    (None, ["Free delivery", "Beta shop", "Open until nine"]),
])
def test_the_model_points_at_the_name_and_silence_keeps_the_row(reply, labels):
    r = _list_runner(_plain_list(), reply)
    asyncio.run(r._settle_doubtful_rows())
    r._see_list(_plain_list())  # the same screen read again does not bring a settled row back
    asyncio.run(r._settle_doubtful_rows())
    assert r._list_labels() == labels and r._ask_pick_model.await_count == 1


def test_a_corrected_name_keeps_its_place_in_the_list():
    from artemis.agents.flash.list_memory import ListMemory

    memory = ListMemory()
    memory.add_screen(["Best seller", "Beta shop"], str.lower)
    memory.rename("Best seller", "Alpha shop", str.lower)
    assert memory.labels() == ["Alpha shop", "Beta shop"]


def test_the_card_shows_the_names_the_model_pointed_at():
    r = _list_runner(_plain_list(), {"names": {"1": 0, "2": 1, "3": 2}})
    shown = []

    async def show(options, question, screenshot):
        shown.append([o["label"] for o in options])
        return {"type": "option", "option_id": "1"}, 0.0

    args = {"question": "Which?", "options": [
        {"id": str(n), "label": lb} for n, lb in enumerate(["Free delivery", "Beta shop", "Open until nine"], 1)]}
    asyncio.run(r._ask_from_list(show, args, SimpleNamespace(indexed_elements=[], latest_screenshot=None), "t", None))
    assert shown[0][:2] == ["Beta shop", "Gamma shop"] and "Free delivery" not in shown[0]
    assert "Open until nine" not in shown[0]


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
