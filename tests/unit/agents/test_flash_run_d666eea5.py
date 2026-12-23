"""Run d666eea5: the user was asked whether to go on, without the list of items to choose from (L-261)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from artemis.agents.flash import item_choice_guard as guard
from artemis.agents.flash import stop_point_guard as spg
from artemis.agents.flash.goal_pick import Entry, verified_pick
from artemis.agents.flash.user_rules import UserRules
from tests.unit.agents.flash_phone import Phone, text

FIXTURES = Path(__file__).parents[2] / "fixtures" / "svg_choice"
W, H = 1280, 2772


def _screen(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _at(elements, index):
    return next(e for e in elements if e["index"] == index)


# --- a plus whose picture was not found


def test_a_plus_like_those_of_the_other_cards_adds_an_unknown_item():
    els = _screen("shop_plus_under_header_d666eea5")
    assert guard.is_nameless_add(_at(els, 14), els, W, H)


def test_a_plus_unlike_the_cards_or_alone_is_no_item():
    els = _screen("shop_plus_under_header_d666eea5")
    other = {**_at(els, 14), "bounds": [1130, 640, 1180, 690]}
    assert not guard.is_nameless_add(other, [*els, other], W, H)
    alone = [text(1, "New note", 300), {**_at(els, 14), "index": 2}]
    assert not guard.is_nameless_add(alone[1], alone, W, H)


# --- the report on a list the user never chose from


def _phone(tmp_path, monkeypatch, *, status=spg.NOT_REACHED, purpose="choose", answer=None):
    grid = _screen("shop_grid_d666eea5")
    item = "Trà Sữa Mochi Triple Cheese"

    def choose(card):
        o = next((o for o in card["options"] if o["label"].startswith(item)), card["options"][0])
        return {"type": "option", "option_id": o["id"], "label": o["label"]}

    p = Phone(tmp_path, monkeypatch, {"list": grid, "item": [text(1, item, 500)]}, {("list", "Trà Sữa Mochi Triple Cheese"): "item"}, "list",
              goal="mua trà sữa, dừng trước khi đặt hàng", answer=answer or choose,
              think=lambda _p: {"purpose": purpose, "entry": 0, "not_items": []})
    p.r.ctx.device.device_width, p.r.ctx.device.device_height = W, H
    p.r.user_rules = UserRules(stop_when=["nút đặt hàng"], must_not=["không đặt hàng"], no_commitment=True)
    p.r._resolve_safety_judge_llm = lambda: object()

    async def judged(*_a, **_k):
        return status, next(e for e in grid if e["index"] == 38)

    async def safe(*_a, **_k):
        return SimpleNamespace(verdict="safe")

    p.r._stop_point_status = judged
    monkeypatch.setattr(spg.TapSafetyJudge, "evaluate", safe)

    async def report():
        p.r._see_screen(p.state)
        return await p.r._stopped_short_refusal({"status": "completed"}, p.state)

    p.report = report
    return p


@pytest.mark.asyncio
async def test_a_report_on_a_list_nobody_chose_from_shows_the_list(tmp_path, monkeypatch):
    p = _phone(tmp_path, monkeypatch)
    note = await p.report()
    assert [c["kind"] for c in p.cards] == ["pick_item"]
    labels = " ".join(o["label"] for o in p.cards[0]["options"])
    assert "Milo Dầm" in labels and "COMBO 5 LY" in labels
    assert note.startswith("Not finished yet") and p.at == "item"


@pytest.mark.asyncio
async def test_the_list_is_not_shown_when_it_is_not_the_question(tmp_path, monkeypatch):
    done = _phone(tmp_path, monkeypatch, status=spg.REACHED)
    await done.report()
    assert not done.cards  # the user asked for this very page
    chosen = _phone(tmp_path, monkeypatch)
    chosen.r._item_added = True
    await chosen.report()
    assert [c["kind"] for c in chosen.cards] == ["confirm_tap"]


# --- a rule that picks one of a single entry


def _fold(s):
    return str(s or "").lower()


@pytest.mark.parametrize("not_items,picked", [([2], False), ([], True)])
def test_first_of_one_entry_decides_nothing(not_items, picked):
    data = {"entry": 1, "by": "rule", "quote": "add it", "extreme": "first", "among": [], "not_items": not_items}
    got = verified_pick(data, [Entry("Oreo", ()), Entry("Unlock the offer", ())], ["please add it"], _fold)
    assert (got is not None) == picked


# --- a choice made on another list


@pytest.mark.asyncio
@pytest.mark.parametrize("name,value", [
    ("_chosen_pick_items", {"shop a"}), ("_pick_escape_screens", {frozenset({"shop a", "shop b"})})])
async def test_a_choice_on_the_list_before_does_not_hide_this_list(tmp_path, monkeypatch, name, value):
    p = _phone(tmp_path, monkeypatch)
    setattr(p.r, name, value)
    await p.report()
    assert [c["kind"] for c in p.cards] == ["pick_item"]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["_chosen_pick_items", "_pick_escape_screens"])
async def test_a_choice_on_this_list_is_not_asked_again(tmp_path, monkeypatch, name):
    p = _phone(tmp_path, monkeypatch)
    item = p.r._label_fold("Trà Sữa Mochi Triple Cheese")
    setattr(p.r, name, {item} if name == "_chosen_pick_items" else {frozenset({item, "x"})})
    await p.report()
    assert [c["kind"] for c in p.cards] == ["confirm_tap"]
