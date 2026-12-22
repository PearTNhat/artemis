"""Items, options and old carts are the user's choice (L-247); real screens of runs a082a63b and ea1d0137."""

from __future__ import annotations

import asyncio
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pytest

from artemis.agents.flash import commitment_gate
from artemis.agents.flash.item_choice_guard import (
    NOTHING_LABEL, add_control_item, addable_items, goal_names, with_nothing_option, without_nothing_option)
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_choice import validate_choice_selection

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"
W, H = 1280, 2772


@lru_cache
def _screen(name):
    from artemis.vision.svg_observation import build_svg_observation

    return build_svg_observation((_FIX / f"{name}.jpg").read_bytes())["elements"]


def _find(els, pred):
    return next(e for e in els if pred(e))


def _plus(els):
    return _find(els, lambda e: e.get("data_icon") in ("add", "latin cross") and 1700 < e["bounds"][1] < 1900)


def _runner(goal="order a drink and stop before paying"):
    r = object.__new__(FlashRunner)
    r.goal = goal
    r.user_choice_enabled = True
    r._current_user_choice_mode = lambda: (True, True)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    r._user_choice_trace_dir = lambda: "/nonexistent"
    return r


def _answers(monkeypatch, *answers):
    cards, queue = [], list(answers)

    async def _wait(**kw):
        cards.append(kw)
        return queue.pop(0), 0.0

    monkeypatch.setattr(commitment_gate, "_wait_for_user_choice_fn", lambda: _wait)
    return cards


def _tap(el, desc=""):
    return {"target": el["index"], "target_description": desc}


def test_the_plus_of_a_card_belongs_to_the_item_beside_it():
    els = _screen("grab_menu_add_button_a082a63b")
    assert add_control_item(_plus(els), els, W, H).startswith("Trà Sữa Kem Phomai Mặn")
    assert [i.split(" +")[0] for i in addable_items(els, W, H)] == ["Trà Sữa Kem Phomai Mặn"]  # not the shop's name


def test_an_unasked_plus_is_refused_then_the_system_asks(monkeypatch):
    els = _screen("grab_menu_add_button_a082a63b")
    r, state = _runner(), SimpleNamespace(indexed_elements=els, latest_screenshot=None)
    shown = []

    async def _no_more(_state, _tc):
        return addable_items(els, W, H)

    r._probe_list = _no_more

    async def _card(_state):
        shown.append(r._pick_escape_request)
        return "card"

    r._open_pick_escape_card = _card
    args = _tap(_plus(els), "add button for Trà Sữa Kem Phomai Mặn")  # the short name let it through before
    first = asyncio.run(r._unasked_add_tap("click", args, els, state))
    assert "ask_user_choice" in first and not shown
    assert asyncio.run(r._unasked_add_tap("click", args, els, state)) == "card"
    assert len(shown[0]["items"]) == 1


def test_a_picked_released_or_named_item_can_be_added():
    els = _screen("grab_menu_add_button_a082a63b")
    item = add_control_item(_plus(els), els, W, H)
    state = SimpleNamespace(indexed_elements=els)
    picked, released, named = _runner(), _runner(), _runner(goal=f"mua {item} rồi dừng")
    picked._chosen_pick_items = {picked._label_fold(item)}
    released._pick_escape_screens = {frozenset({released._label_fold(item)})}
    for r in (picked, released, named):
        assert asyncio.run(r._unasked_add_tap("click", _tap(_plus(els)), els, state)) is None


def test_a_quantity_stepper_is_not_an_add_button():
    els = [
        {"index": 1, "data_kind": "image", "bounds": [80, 500, 400, 800]},
        {"index": 2, "data_kind": "text", "text": "Green tea", "bounds": [450, 520, 800, 580]},
        {"index": 3, "data_kind": "text", "text": "2", "bounds": [900, 700, 930, 750]},
        {"index": 4, "data_kind": "icon", "data_icon": "add", "text": "(add icon)", "bounds": [980, 690, 1050, 760]},
    ]
    assert add_control_item(els[3], els, W, H) is None
    assert add_control_item(els[3], [e for e in els if e["index"] != 3], W, H) == "Green tea"


def test_goal_names_needs_most_of_the_name():
    assert goal_names("mua tra sua kem trung roi dung", "tra sua kem trung")
    assert not goal_names("tim mon tra sua maycha", "tra sua kem pho mai man")


def test_an_optional_group_is_asked_before_the_bottom_button():
    els = _screen("grab_optional_topping_a082a63b")
    state = SimpleNamespace(indexed_elements=els)
    cta = _tap(_find(els, lambda e: e.get("pinned_bar")))
    r = _runner()
    assert "Topping" in r._unasked_form_tap("click", cta, els, state)
    labels = ["Thạch xoài", "Combo Béo Ngậy", "Combo Thạch Hạt", "Combo Thập Cẩm", "Suong Sao", "Thạch đào"]
    r._note_form_asked([{"label": lb} for lb in labels])  # one label read differently on the card
    assert r._unasked_form_tap("click", cta, els, state) is None
    r.user_rules = None
    r._remember_pick_answer(["Trà đào"])
    assert r._unasked_form_tap("click", cta, els, state)  # the next item is a new form
    assert _runner(goal="một ly có Thạch xoài")._unasked_form_tap("click", cta, els, state) is None


@pytest.mark.parametrize("option,sent", [("1", False), ("2", True)])
def test_a_cart_from_before_the_run_is_the_users_decision(monkeypatch, option, sent):
    els = _screen("grab_menu_old_cart_ea1d0137")
    cards = _answers(monkeypatch, {"type": "option", "option_id": option})
    r, state = _runner(), SimpleNamespace(indexed_elements=els, latest_screenshot=None)
    bar = _tap(_find(els, lambda e: e.get("pinned_bar")))
    note = asyncio.run(r._old_cart_tap("click", bar, els, state))
    assert (note is None) is sent and "446.000" in cards[0]["question"]


def test_a_cart_this_run_filled_is_not_asked_about(monkeypatch):
    cards = _answers(monkeypatch)
    form, menu = _screen("grab_optional_topping_a082a63b"), _screen("grab_menu_old_cart_ea1d0137")
    r = _runner()
    r._note_item_added("click", _tap(_find(form, lambda e: e.get("pinned_bar"))), form)
    bar = _tap(_find(menu, lambda e: e.get("pinned_bar")))
    state = SimpleNamespace(indexed_elements=menu, latest_screenshot=None)
    assert asyncio.run(r._old_cart_tap("click", bar, menu, state)) is None and not cards


def test_the_card_can_answer_nothing():
    norm = {"kind": "form_options", "multi_select": True,
            "options": [{"id": "1", "label": "Jelly", "group": "Topping"}, {"id": "2", "label": "Pearl", "group": "Topping"}],
            "groups": [{"id": "g1", "title": "Topping", "multi_select": True, "option_ids": ["1", "2"]}]}
    options, groups, nid = with_nothing_option(norm)
    assert options[-1]["label"] == NOTHING_LABEL and len(norm["options"]) == 2
    pending = {"choice_id": "c", "options": options, "groups": groups, "multi_select": True}
    ans, err = validate_choice_selection({"choice_id": "c", "type": "options", "option_ids": [nid]}, pending)
    assert err is None
    out = without_nothing_option(ans, nid)
    assert out["nothing"] and out["labels"] == [] and [g["title"] for g in out["group_selections"]] == ["Topping"]
    both, _ = validate_choice_selection({"choice_id": "c", "type": "options", "option_ids": ["2", nid]}, pending)
    both = without_nothing_option(both, nid)
    assert both["labels"] == ["Pearl"] and "nothing" not in both
    assert with_nothing_option({**norm, "groups": [{**norm["groups"][0], "multi_select": False}]})[2] is None


def test_a_form_nobody_was_asked_about_is_never_let_through():
    els = _screen("grab_optional_topping_a082a63b")
    r, cta = _runner(), _tap(_find(els, lambda e: e.get("pinned_bar")))
    assert all(r._unasked_form_tap("click", cta, els, SimpleNamespace(indexed_elements=els)) for _ in range(6))


def test_two_of_six_options_on_a_card_is_not_the_whole_group():
    els = _screen("grab_optional_topping_a082a63b")
    r, cta = _runner(), _tap(_find(els, lambda e: e.get("pinned_bar")))
    r._note_form_asked([{"label": "Thạch xoài"}, {"label": "Combo Béo Ngậy"}])
    assert r._unasked_form_tap("click", cta, els, SimpleNamespace(indexed_elements=els))


def test_opening_a_form_and_going_back_adds_nothing(monkeypatch):
    """The "+" opened the options form, the user went back: the old cart is still an old cart."""
    cards = _answers(monkeypatch, {"type": "option", "option_id": "1"})
    menu = _screen("grab_menu_old_cart_ea1d0137")
    r, state = _runner(), SimpleNamespace(indexed_elements=menu, latest_screenshot=None)
    r._track_cart_bar(menu)
    r._note_item_added("click", _tap(_plus(menu)), menu)
    r._track_cart_bar(menu)  # back on the list, same amount
    bar = _tap(_find(menu, lambda e: e.get("pinned_bar")))
    assert asyncio.run(r._old_cart_tap("click", bar, menu, state)) and len(cards) == 1


def test_a_changed_amount_after_the_add_is_this_runs_item(monkeypatch):
    cards = _answers(monkeypatch)
    menu = _screen("grab_menu_old_cart_ea1d0137")
    more = [{**e, "text": "483.800g"} if e.get("text") == "446.000g" else e for e in menu]
    r = _runner()
    r._track_cart_bar(menu)
    r._note_item_added("click", _tap(_plus(menu)), menu)
    r._track_cart_bar(more)
    bar = _tap(_find(more, lambda e: e.get("pinned_bar")))
    state = SimpleNamespace(indexed_elements=more, latest_screenshot=None)
    assert asyncio.run(r._old_cart_tap("click", bar, more, state)) is None and not cards
