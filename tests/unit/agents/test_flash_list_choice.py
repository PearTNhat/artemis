"""Run 65d68f1e: the system asks which item of a list the user wants, the model cannot tap past it (L-254)."""

from __future__ import annotations

import asyncio
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from artemis.agents.flash.item_choice_guard import addable_items
from artemis.agents.flash import commitment_gate, tap_guards
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_choice import find_comparable_items
from artemis.agents.validator.tool_declarations import ToolExecutionResult

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"
W, H = 1280, 2772
ALL = {"purpose": "choose", "entry": 0, "not_items": []}
NAMED = {**ALL, "entry": 2, "by": "name", "quote": "maycha"}


@lru_cache
def _screen(name):
    from artemis.vision.svg_observation import build_svg_observation

    return build_svg_observation((_FIX / f"{name}.jpg").read_bytes())["elements"]


@pytest.fixture
def shops():
    return _screen("grab_search_shops_65d68f1e")


@pytest.fixture
def menu():
    return _screen("grab_menu_plus_name_below_65d68f1e")


def _runner(monkeypatch, els, reply=ALL, answer=None):
    r = object.__new__(FlashRunner)
    r._reset_user_choice_state()
    r.goal = "tìm trà sữa maycha rồi dừng trước khi đặt"
    r.user_choice_enabled = r._default_ask_on_choice = r._default_ask_when_stuck = True
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    r._user_choice_trace_dir = lambda: "/nonexistent"
    r._ask_pick_model = AsyncMock(return_value=reply)
    r._apply_pick_selection = AsyncMock(return_value=None)
    r._settle_goal_lines = AsyncMock(return_value=None)
    r.cards = []

    async def _wait(**kw):
        r.cards.append(kw)
        return answer or {"type": "option", "option_id": "1", "label": kw["options"][0]["label"]}, 0.0

    for mod in (commitment_gate, tap_guards):
        monkeypatch.setattr(mod, "_wait_for_user_choice_fn", lambda: _wait)
    state = SimpleNamespace(indexed_elements=els, latest_screenshot=None)
    r._see_list(els)
    r._pending_comparable_pick = find_comparable_items(els, W, H)
    return r, state


def _labels(card):
    return [o["label"] for o in card["options"]]


def _shop_tap(els):
    el = next(e for e in els if "MayCha" in str(e.get("text")))
    return {"target": el["index"], "target_description": "MayCha restaurant card"}


def _tap(r, args, els, state):
    return asyncio.run(r._unasked_item_tap("click", args, els, state))


def test_the_first_tap_on_an_unasked_list_shows_the_card(monkeypatch, shops):
    r, state = _runner(monkeypatch, shops)
    assert _tap(r, _shop_tap(shops), shops, state)
    assert len(_labels(r.cards[0])) == 4 and _labels(r.cards[0])[-1] == "Xem thêm lựa chọn"


def test_no_answer_from_the_model_still_shows_the_card(monkeypatch, shops):
    r, state = _runner(monkeypatch, shops, reply=None)
    assert _tap(r, _shop_tap(shops), shops, state) and len(r.cards) == 1


@pytest.mark.parametrize("reply", [{**ALL, "purpose": "passing"}, NAMED])
def test_a_list_on_the_way_or_decided_by_the_goal_is_not_asked(monkeypatch, shops, reply):
    r, state = _runner(monkeypatch, shops, reply=reply)
    for _ in range(3):
        assert _tap(r, _shop_tap(shops), shops, state) is None
    assert not r.cards and r._ask_pick_model.await_count == 1  # one question per list


def test_a_typed_instruction_makes_the_list_judged_again(monkeypatch, shops):
    r, state = _runner(monkeypatch, shops, answer={"type": "custom", "text": "chọn quán gần nhất"})
    r._classify_and_note_user_instruction = AsyncMock()
    r._asks_for_more = AsyncMock(return_value=False)
    assert _tap(r, _shop_tap(shops), shops, state)
    r.user_rules = SimpleNamespace(notes=["[1:00] chọn quán gần nhất"], must_do=[])
    r._ask_pick_model.return_value = {**ALL, "entry": 2, "by": "rule", "quote": "gần nhất", "proof": "a", "extreme": "min",
                                    "says_which": True}
    assert _tap(r, _shop_tap(shops), shops, state) is None and len(r.cards) == 1


def test_let_the_ai_choose_frees_the_list(monkeypatch, shops):
    r, state = _runner(monkeypatch, shops, answer={"type": "auto"})
    assert _tap(r, _shop_tap(shops), shops, state)
    assert _tap(r, _shop_tap(shops), shops, state) is None and len(r.cards) == 1


def test_rows_that_are_not_items_stay_off_the_card(monkeypatch):
    grid = _screen("grab_two_line_menu_grid")
    found = find_comparable_items(grid, W, H)
    assert len(found) == 4
    r, _ = _runner(monkeypatch, grid, reply={**ALL, "not_items": [1, 2]})
    asyncio.run(r._judge_list(r._list_labels(), grid))
    assert r._list_labels() == found[2:]


def test_the_header_of_a_shop_is_not_read_as_dishes(menu):
    """One dish on the screen is no list to compare; its add button still names it (L-303)."""
    assert find_comparable_items(menu, W, H) == []
    assert [x[:23] for x in addable_items(menu, W, H)] == ["MUA 1 món series Oreo T"]


def test_cards_with_an_add_button_are_never_passed_by(monkeypatch, menu):
    r, _ = _runner(monkeypatch, menu, reply={**ALL, "purpose": "passing", "not_items": [1, 2]})
    assert asyncio.run(r._judge_list(r._list_labels(), menu)) == "ask"


def test_a_list_said_to_hold_no_item_keeps_its_rows(monkeypatch, shops):
    r, _ = _runner(monkeypatch, shops, reply={**ALL, "not_items": [1, 2, 3]})
    asyncio.run(r._judge_list(r._list_labels(), shops))
    assert len(r._list_labels()) == 3


def _guarded(r, els, el, state):
    args = {"target": el["index"], "target_description": "open the item"}
    return asyncio.run(r._unasked_add_tap("click", args, els, state)) or _tap(r, args, els, state)


@pytest.mark.parametrize("screen,texts,guarded", [
    ("grab_menu_plus_name_below_65d68f1e", ["TẶNG 01", "31.000", "MUA1"], True),  # description, price, on the photo
    ("grab_search_shops_65d68f1e", ["4.5 (2K+)", "25 phút"], True),
    ("grab_menu_plus_name_below_65d68f1e", ["Nổi bật nhất", "GrabMore"], False),
    ("grab_search_shops_65d68f1e", ["Xem tất cả 52", "Tiết kiệm"], False),
])
def test_every_part_of_a_card_opens_its_item(monkeypatch, screen, texts, guarded):
    els = _screen(screen)
    for text in texts:
        r, state = _runner(monkeypatch, els)
        _scrolls_to(r, ["Trà Sữa Trân Châu Phô Mai"])
        el = next(e for e in els if str(e.get("text")).startswith(text))
        assert bool(_guarded(r, els, el, state)) is guarded, text


def test_the_arrow_of_a_section_is_not_the_item_below_it(monkeypatch, menu):
    r, state = _runner(monkeypatch, menu)
    arrow = next(e for e in menu if e.get("data_icon") == "right arrow" and e["bounds"][1] > 1300)
    assert _guarded(r, menu, arrow, state) is None


def test_the_only_product_on_screen_is_still_a_choice(monkeypatch, menu):
    r, state = _runner(monkeypatch, menu)
    r._pending_comparable_pick = []
    name = next(e for e in menu if str(e.get("text")).startswith("MUA 1 món"))
    assert _guarded(r, menu, name, state) and len(r.cards) == 1


# --- a plus whose item name is below the edge of the screen -------------------------------------------------------


def _plus(menu):
    el = next(e for e in menu if e.get("data_icon") == "add" and e["bounds"][1] > 2500)
    return {"target": el["index"], "target_description": "'add' button for Oreo Mint"}


def _scrolls_to(r, names):
    async def _probe(_state, _tc, _swipes=4):
        r._list_memory.page += 1
        r._list_memory.add_screen(names, r._label_fold)
        return r._list_labels()

    r._probe_list = _probe


def test_a_plus_without_a_readable_name_is_never_tapped(monkeypatch, menu):
    r, state = _runner(monkeypatch, menu)
    _scrolls_to(r, ["Trà Sữa Trân Châu Phô Mai", "Combo 2 ly"])
    note = asyncio.run(r._unasked_add_tap("click", _plus(menu), menu, state))
    assert note and "Trà Sữa Trân Châu Phô Mai" in _labels(r.cards[0])


def test_a_nameless_plus_after_the_users_pick_asks_to_scroll_not_the_user(monkeypatch, menu):
    r, state = _runner(monkeypatch, menu)
    r._list_memory.add_screen(["Trà Sữa Trân Châu Phô Mai"], r._label_fold)
    r._chosen_pick_items = {r._label_fold("Trà Sữa Trân Châu Phô Mai")}
    note = asyncio.run(r._unasked_add_tap("click", _plus(menu), menu, state))
    assert "name" in note and not r.cards


def test_a_plus_that_is_not_on_a_picture_is_left_alone(monkeypatch):
    els = [{"index": 1, "data_kind": "icon", "data_icon": "add", "text": "(add icon)", "bounds": [1100, 2500, 1200, 2600]},
           {"index": 2, "data_kind": "text", "text": "Notes", "bounds": [80, 200, 400, 260]}]
    r, state = _runner(monkeypatch, els)
    assert asyncio.run(r._unasked_add_tap("click", {"target": 1}, els, state)) is None and not r.cards


# --- the model's own card -----------------------------------------------------------------------------------------


def test_a_card_with_one_option_is_completed_from_the_list(monkeypatch, shops):
    from artemis.agents.flash.user_choice import validate_ask_user_choice_args

    r, _ = _runner(monkeypatch, shops)
    args = {"kind": "pick_item", "question": "Bạn muốn chọn quán nào?",
            "options": [{"label": "Trà sữa MayCha Nguyễn Duy Tr", "index": 37}]}
    assert not validate_ask_user_choice_args(args)[0]
    ok, _, norm = validate_ask_user_choice_args(asyncio.run(r._fill_pick_args(args, shops)))
    assert ok and len(norm["options"]) == 3


def test_a_card_about_something_else_is_not_completed(monkeypatch, shops):
    r, _ = _runner(monkeypatch, shops)
    args = {"kind": "pick_item", "question": "?", "options": [{"label": "Tiền mặt"}]}
    assert asyncio.run(r._fill_pick_args(args, shops))["options"] == args["options"]


# --- through the runner -------------------------------------------------------------------------------------------


def test_the_runner_never_sends_the_repeated_tap(monkeypatch, shops):
    from artemis.agents.flash.runner import _TurnRecord

    r, state = _runner(monkeypatch, shops, answer={"type": "custom", "text": "khoan đã"})
    r._asks_for_more = AsyncMock(return_value=False)
    r._classify_and_note_user_instruction = AsyncMock()
    r.summarizer, r.fast_burst, r._wf, r._loop_guard = None, False, None, None
    r._diagnostic_log_target = lambda: (None, None)
    r._capture_post_screenshot = AsyncMock(return_value=None)
    r._record_action_step = lambda *a, **k: "s"
    sent = AsyncMock(return_value=ToolExecutionResult(tool_call_id="t", tool_name="click", status="success", text_summary="Tapped."))
    r.executor = SimpleNamespace(execute=sent, commitment_mode="ask", action_tool_names=frozenset({"click"}))
    state.ui_change_history, state.screen_scrollable = [], True
    r._system_permission_tap = AsyncMock(return_value=None)
    for i in range(3):
        asyncio.run(r._execute_and_record_action(
            "click", _shop_tap(shops), f"t{i}", state, [], "", {}, b"IMG", "[]", 0, _TurnRecord(), index_elements=shops))
    sent.assert_not_awaited()
    assert len(r.cards) == 3
