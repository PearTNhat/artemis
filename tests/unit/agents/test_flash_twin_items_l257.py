"""L-257: items of one name are known by their whole card, for the card, for the tap and for the guards."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from artemis.agents.flash import commitment_gate
from artemis.agents.flash.user_rules import UserRules
from tests.unit.agents.test_flash_list_rows_l256 import _runner, _screen

OTHER = ["Beta shop", "Nearby"]


def _list(*cards):
    return _runner(_screen(*cards, bold=True))


def _state(els):
    return SimpleNamespace(indexed_elements=els, latest_screenshot=None)


def _phone(r):
    taps = []

    async def execute(name, args, *_a, **_k):
        if name == "click":
            taps.append(args["target"])
        return SimpleNamespace(status="success", metadata={}, text_summary="no visible change")

    r.executor = SimpleNamespace(execute=execute)
    r._raise_if_device_offline = lambda **_: None
    r._diagnostic_log_target = lambda: (None, None)
    r._user_choice_trace_dir = lambda: None
    return taps


def _titles(els, name):
    return [e["index"] for e in els if e["text"] == name]


def _details(r):
    return {o["label"]: o.get("detail") for o in r._complete_pick_options([{"id": "1", "label": r._list_labels()[0]}])}


# --- what the card shows ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("cards,labels", [
    ([["Shirt", "120.000đ"], ["Shirt", "95.000đ"]], ["Shirt · 120.000đ", "Shirt · 95.000đ"]),
    ([["Shop", "4.8"], ["Shop", "4.2"]], ["Shop · 4.8", "Shop · 4.2"]),
    ([["Shop", "25 min", "Le Loi"], ["Shop", "30 min", "Tran Phu"]], ["Shop · Le Loi", "Shop · Tran Phu"]),
    ([["Shop", "Open"], ["Shop", "Open", "Freeship"]], ["Shop", "Shop · Freeship"]),
    ([["Shirt", "Black", "Large"], ["Shirt", "Black", "Medium"], ["Shirt", "White", "Medium"]],
     ["Shirt · Large", "Shirt · Black · Medium", "Shirt · White"]),
])
def test_every_item_of_one_name_has_its_own_shortest_label(cards, labels):
    assert _list(*cards, OTHER)._list_labels() == [*labels, "Beta shop"]


def test_a_badge_other_items_carry_too_is_not_what_tells_two_apart():
    r = _list(["Shop", "Sponsored", "Le Loi"], ["Shop", "Tran Phu"], ["Beta shop", "Sponsored"])
    assert r._list_labels() == ["Shop · Le Loi", "Shop · Tran Phu", "Beta shop"]


def test_the_other_differences_are_in_the_detail_line():
    d = _details(_list(["Shop", "25 min", "Le Loi", "Open"], ["Shop", "30 min", "Tran Phu", "Open"], OTHER))
    assert d == {"Shop · Le Loi": "25 min", "Shop · Tran Phu": "30 min", "Beta shop": "Nearby"}


def test_two_items_that_read_the_same_are_one_row_that_says_so():
    r = _list(["Shirt", "Black"], ["Shirt", "Black"], OTHER)
    assert r._list_labels() == ["Shirt", "Beta shop"] and "2" in _details(r)["Shirt"]


# --- which row is opened ------------------------------------------------------------------------------------------


A, B = ["Shop", "25 min", "Le Loi"], ["Shop", "30 min", "Tran Phu"]


def test_minutes_that_changed_places_do_not_open_the_other_shop():
    r = _list(A, B, OTHER)
    later = _screen(["Shop", "30 min", "Le Loi"], ["Shop", "25 min", "Tran Phu"], OTHER, bold=True)
    r._see_list(later)
    assert r._list_labels() == ["Shop · Le Loi", "Shop · Tran Phu", "Beta shop"]
    assert r._pick_index_on_screen("Shop · Le Loi", later) == _titles(later, "Shop")[0]


def test_numbers_that_point_at_two_items_open_none():
    r = _list(["Shop", "12 Le Loi", "25 min"], ["Shop", "45 Le Loi", "30 min"], OTHER)
    mixed = _screen(["Shop", "12 Le Loi", "30 min"], OTHER, bold=True)
    assert r._pick_index_on_screen("Shop · 12 Le Loi", mixed) is None
    clear = _screen(["Shop", "45 Le Loi", "30 min"], ["Shop", "12 Le Loi", "25 min"], OTHER, bold=True)
    assert r._pick_index_on_screen("Shop · 12 Le Loi", clear) == _titles(clear, "Shop")[1]


def test_the_item_without_a_line_of_its_own_is_opened_next_to_its_twin():
    els = _screen(["Shop", "Open"], ["Shop", "Open", "Freeship"], OTHER, bold=True)
    r = _runner(els)
    assert r._pick_index_on_screen("Shop", els) == _titles(els, "Shop")[0]
    assert r._pick_index_on_screen("Shop · Freeship", els) == _titles(els, "Shop")[1]


# --- the user decides when the screen does not --------------------------------------------------------------------


def _answers(monkeypatch, *ids):
    shown, left = [], list(ids)

    async def wait(**kw):
        shown.append([o["label"] for o in kw["options"]])
        i = left.pop(0)
        return {"type": "option", "option_id": i, "label": kw["options"][int(i) - 1]["label"]}, 0.0

    monkeypatch.setattr(commitment_gate, "_wait_for_user_choice_fn", lambda: wait)
    return shown


def test_an_unclear_row_is_asked_about_once_and_then_opened(monkeypatch):
    r = _list(["Shop", "12 Le Loi", "25 min"], ["Shop", "45 Le Loi", "30 min"], OTHER)
    taps = _phone(r)
    now = _screen(["Shop", "12 Le Loi", "30 min"], ["Shop", "45 Le Loi", "25 min"], OTHER, bold=True)
    shown = _answers(monkeypatch, "1")
    res = asyncio.run(r._apply_pick_selection("Shop · 12 Le Loi", _state(now), "t"))
    assert len(shown) == 1 and res["applied"] and taps == [_titles(now, "Shop")[0]]


def test_two_items_that_read_the_same_are_left_to_the_users_finger(monkeypatch):
    els = _screen(["Shirt", "Black"], ["Shirt", "Black"], OTHER, bold=True)
    r = _runner(els)
    taps = _phone(r)
    shown = _answers(monkeypatch, "1")
    res = asyncio.run(r._apply_pick_selection("Shirt", _state(els), "t"))
    assert len(shown) == 1 and taps == [] and res["applied"] and res["by_user"]


# --- the model's own tap after the pick ---------------------------------------------------------------------------


def _picked(els, label):
    r = _runner(els)
    r.user_rules = UserRules()
    r._current_user_choice_mode = lambda: (True, True)
    r._note_picked_cards([label])
    r._chosen_pick_items = {r._label_fold(label)}
    r._remember_pick_answer([label])
    r._pending_comparable_pick = ["Shop", "Beta shop"]
    return r


def _tap(r, els, target):
    args = {"target": target, "target_description": "Shop"}
    state = _state(els)
    return asyncio.run(r._unasked_add_tap("click", args, els, state)) or asyncio.run(
        r._unasked_item_tap("click", args, els, state))


def test_the_model_cannot_open_the_other_branch():
    els = _screen(A, B, OTHER, bold=True)
    r = _picked(els, "Shop · Le Loi")
    mine, other = _titles(els, "Shop")
    assert _tap(r, els, mine) is None
    note = _tap(r, els, other)
    assert note and "Shop · Le Loi" in note
    assert _tap(r, els, other + 2)  # its address, not its name


def test_must_do_keeps_the_name_alone():
    r = _picked(_screen(["Pho", "Tran Hung Dao street"], ["Pho", "Le Loi street"], OTHER, bold=True), "Pho · Le Loi street")
    assert r.user_rules.must_do == ['User pick: "Pho"']
    assert r._pick_matches("Pho", "Pho")


# --- a screen of one name only ------------------------------------------------------------------------------------


def test_a_screen_with_branches_of_one_shop_is_a_list_and_the_name_is_asked():
    r = _list(["Best shop", "Le Loi"], ["Best shop", "Tran Phu"])
    asyncio.run(r._settle_doubtful_rows())
    assert len(r.asked) == 1 and r._list_labels() == ["Best shop · Le Loi", "Best shop · Tran Phu"]


def test_a_repeated_badge_is_replaced_by_the_names_behind_it():
    r = _list(["Free delivery", "Alpha shop"], ["Free delivery", "Delta shop"])
    asyncio.run(r._settle_doubtful_rows())
    assert r._list_labels() == ["Alpha shop", "Delta shop"]


def test_one_label_repeated_with_nothing_else_is_no_list():
    assert _list(["Free delivery"], ["Free delivery"], ["Free delivery"])._list_labels() == []


def test_a_price_that_is_part_of_the_label_is_not_cut_off():
    r = _list(["Shirt", "1,200"], ["Shirt", "1,500"], OTHER)
    assert [r._strip_price_suffix(x) for x in r._list_labels()] == ["Shirt · 1,200", "Shirt · 1,500", "Beta shop"]
    assert r._strip_price_suffix("Milk tea M, 33.000") == "Milk tea M"


def test_the_third_tap_on_the_other_branch_asks_the_user_again():
    els = _screen(A, B, OTHER, bold=True)
    r = _picked(els, "Shop · Le Loi")
    asked = []

    async def card(_state):
        asked.append(r._pick_escape_request)
        return "asked"

    r._open_pick_escape_card = card
    notes = [_tap(r, els, _titles(els, "Shop")[1]) for _ in range(3)]
    assert notes[-1] == "asked" and len(asked) == 1 and "Shop · Tran Phu" in asked[0]["items"]


def test_a_typed_name_that_two_items_have_is_asked_about(monkeypatch):
    els = _screen(A, B, OTHER, bold=True)
    r = _runner(els)
    taps = _phone(r)
    shown = _answers(monkeypatch, "2")
    res = asyncio.run(r._apply_pick_selection("Shop", _state(els), "t"))
    assert shown == [["Shop · Le Loi", "Shop · Tran Phu"]]
    assert res["applied"] and taps == [_titles(els, "Shop")[1]]
