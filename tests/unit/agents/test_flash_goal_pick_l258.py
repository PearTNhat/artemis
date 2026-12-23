"""L-258: when the goal decides the item, it is that item that is opened, and the goal must really decide it."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from artemis.agents.flash.user_rules import UserRules
from tests.unit.agents.test_flash_list_rows_l256 import _runner, _screen

SHOPS = (["Alpha shop", "4.8", "5,0 km"], ["Gamma shop", "4.2", "1,2 km"], ["Beta shop", "4.6", "3,0 km"])
BRANCHES = (["Milk MayCha", "Le Loi", "1,2 km"], ["Milk MayCha", "Tran Phu", "3,4 km"], ["Tra Hu", "Nguyen Trai", "0,8 km"])


def _reply(entry, by, quote, proof=0, extreme="", among=None):
    # ``goal_decides`` is what the earlier question answered
    return {"purpose": "choose", "goal_decides": entry > 0, "not_items": [], "entry": entry, "by": by, "quote": quote,
            "proof": " abcdefghi"[proof].strip(), "extreme": extreme, "among": among or []}


def _phone(goal, cards, reply):
    els = _screen(*cards, bold=True)
    r = _runner(els)
    r.goal, r.user_rules = goal, UserRules()
    r._current_user_choice_mode = lambda: (True, True)
    r._pending_comparable_pick = list(dict.fromkeys(c[0] for c in cards))
    r._pick_escape_request = r._pick_escape_applied = None
    r._guard_advice = {}
    r.asked, r.cards, r.opened = [], [], []

    async def ask(prompt):
        if "says_which" in prompt:
            return {"says_which": True}  # the rules of these goals are spelled out
        r.asked.append(prompt)
        return reply

    async def card(_state):
        r.cards.append(r._pick_escape_request["items"])
        return "CARD"

    async def apply(label, *_a, **_k):
        r.opened.append(label)
        return {"applied": True, "label": label, "target": 1}

    r._ask_pick_model, r._open_pick_escape_card, r._apply_pick_selection = ask, card, apply
    return r, els


def _tap(r, els, text, n=0):
    t = [e["index"] for e in els if e["text"] == text][n]
    args, state = {"target": t, "target_description": text}, SimpleNamespace(indexed_elements=els, latest_screenshot=None)
    return asyncio.run(r._unasked_item_tap("click", args, els, state))


NEAREST = _reply(2, "rule", "gần nhất", 2, "min")


@pytest.mark.parametrize("goal,reply", [("Mở quán gần nhất", NEAREST), ("Mở Gamma shop", _reply(2, "name", "Gamma shop"))])
def test_a_tap_on_another_item_opens_the_one_the_goal_decides(goal, reply):
    r, els = _phone(goal, SHOPS, reply)
    note = _tap(r, els, "Alpha shop")
    assert note and "Gamma shop" in note and r.opened == ["Gamma shop"] and not r.cards


def test_the_item_the_goal_decides_is_let_through():
    r, els = _phone("Mở quán gần nhất", SHOPS, NEAREST)
    assert _tap(r, els, "Gamma shop") is None and not r.cards and not r.opened


@pytest.mark.parametrize("cards,text", [
    (BRANCHES, "Milk MayCha"),
    ((["Milk MayCha", "x"], ["Milk MayCha - Tran Phu", "y"], ["Tra Hu", "z"]), "Milk MayCha"),
])
def test_a_goal_that_fits_two_items_does_not_let_the_tap_through(cards, text):
    r, els = _phone("tim milk maycha", cards, _reply(0, "", ""))
    assert _tap(r, els, text) == "CARD" and len(r.asked) == 1


def test_a_goal_that_spells_out_one_item_asks_nothing():
    r, els = _phone("tim milk maycha", (BRANCHES[0], BRANCHES[2]), None)
    assert _tap(r, els, "Milk MayCha") is None and not r.asked and not r.cards


def test_the_right_branch_is_opened_by_its_address():
    r, els = _phone("mở milk maycha ở tran phu", BRANCHES, _reply(2, "name", "milk maycha ở tran phu"))
    assert _tap(r, els, "Milk MayCha", 1) is None
    assert _tap(r, els, "Milk MayCha", 0) and r.opened == ["Milk MayCha · Tran Phu"] and not r.cards


@pytest.mark.parametrize("why,goal,reply", [
    ("words that are not in the goal", "find a shop", _reply(1, "name", "Alpha shop")),
    ("words that fit every item", "find a shop", _reply(1, "name", "shop")),
    ("a rule without a line that shows it", "find a shop", _reply(1, "rule", "find a shop")),
    ("a line that is not there", "the nearest shop", _reply(1, "rule", "nearest", 9, "min")),
    ("another item is nearer", "the nearest shop", _reply(1, "rule", "nearest", 2, "min")),
    ("not the first one", "the first shop", _reply(2, "rule", "first", 0, "first")),
    ("no such entry", "the nearest shop", _reply(9, "rule", "nearest", 2, "min")),
])
def test_a_decision_the_screen_does_not_bear_out_is_the_users(why, goal, reply):
    r, els = _phone(goal, SHOPS, reply)
    assert _tap(r, els, "Alpha shop") == "CARD" and not r.opened, why


def test_the_nearest_of_a_brand_is_compared_with_that_brand_only():
    r, els = _phone("mở milk maycha gần nhất", BRANCHES, _reply(1, "rule", "gần nhất", 2, "min", [1, 2]))
    assert _tap(r, els, "Milk MayCha", 0) is None
    assert _tap(r, els, "Milk MayCha", 1) and r.opened == ["Milk MayCha · Le Loi"] and not r.cards


def test_other_units_are_left_to_the_model():
    cards = (["Alpha shop", "1,2 km"], ["Beta shop", "800 m"], ["Gamma shop", "2 km"])
    r, els = _phone("the nearest shop", cards, _reply(2, "rule", "nearest", 1, "min"))
    assert _tap(r, els, "Beta shop") is None and not r.cards


def test_new_items_after_a_scroll_are_judged_again():
    r, els = _phone("Mở quán gần nhất", SHOPS, NEAREST)
    assert _tap(r, els, "Gamma shop") is None
    assert _tap(r, els, "Gamma shop") is None and len(r.asked) == 1
    r._see_list(_screen(["Beta shop", "4.6", "3,0 km"], ["Delta shop", "4.0", "0,3 km"], bold=True), 1)

    async def ask(prompt):
        if "says_which" in prompt:
            return {"says_which": True}
        r.asked.append(prompt)
        return _reply(4, "rule", "gần nhất", 2, "min")

    r._ask_pick_model = ask
    assert _tap(r, els, "Gamma shop") and r.opened == ["Delta shop"] and len(r.asked) == 2


def test_the_report_must_say_a_rule_was_met_among_the_items_seen():
    r, els = _phone("Mở quán gần nhất", SHOPS, NEAREST)
    _tap(r, els, "Gamma shop")
    assert "3" in r._guard_advice["goal_pick"]
