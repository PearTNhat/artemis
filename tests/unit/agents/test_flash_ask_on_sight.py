"""The card of a product list comes when the list is on screen, not when the model happens to tap it (L-265)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from artemis.agents.flash.goal_pick import Entry
from tests.unit.agents.flash_phone import Phone, text
from tests.unit.agents.test_flash_list_rows_l256 import _runner, _screen

W, H = 1280, 2772
GRID = json.loads((Path(__file__).parents[2] / "fixtures" / "svg_choice" / "shop_grid_d666eea5.json").read_text("utf-8"))
DISH = "Trà Sữa Mochi Triple Cheese"
ASK = {"purpose": "choose", "entry": 0, "not_items": [], "ask_now": True}


def _pick(name):
    def answer(card):
        o = next(o for o in card["options"] if o["label"].startswith(name))
        return {"type": "option", "option_id": o["id"], "label": o["label"]}
    return answer


def _phone(tmp_path, monkeypatch, *, reply=ASK, answer=None, start="list", screens=None, moves=None):
    p = Phone(tmp_path, monkeypatch, {"list": GRID, "item": [text(1, DISH, 500)], **(screens or {})},
              {("list", "Được yêu thích"): "item", **(moves or {})}, start,
              goal="mua trà sữa, dừng trước khi đặt hàng", answer=answer or _pick(DISH), think=lambda _p: reply)
    p.r.ctx.device.device_width, p.r.ctx.device.device_height = W, H
    return p


@pytest.mark.asyncio
async def test_the_list_is_shown_before_the_model_does_anything(tmp_path, monkeypatch):
    p = _phone(tmp_path, monkeypatch)
    note = await p.look()
    assert [c["kind"] for c in p.cards] == ["pick_item"] and p.at == "item"
    assert DISH in note and "not sent" not in note.lower()
    assert p.state.indexed_elements is p.screens["item"]  # the next turn sees the page that was opened


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", [
    {**ASK, "ask_now": False},                # only to be read, or the named item is further down
    {**ASK, "purpose": "passing"},            # offers on a home page
    {k: v for k, v in ASK.items() if k != "ask_now"}, None,  # no clear answer
])
async def test_a_list_that_is_not_the_question_is_left_to_the_model(tmp_path, monkeypatch, reply):
    p = _phone(tmp_path, monkeypatch, reply=reply)
    for _ in range(3):
        await p.look()
    assert not p.cards and not p.sent and p.ai == 1  # asked about once, also without an answer


@pytest.mark.asyncio
async def test_a_page_without_products_costs_nothing(tmp_path, monkeypatch):
    p = _phone(tmp_path, monkeypatch, start="item")
    looks = p.looks
    await p.look()
    assert (p.ai, p.looks, p.cards, p.sent) == (0, looks, [], [])


@pytest.mark.asyncio
async def test_an_instruction_instead_of_a_pick_is_not_asked_over_and_over(tmp_path, monkeypatch):
    p = _phone(tmp_path, monkeypatch, answer=lambda _c: {"type": "custom", "text": "look at the reviews first"})

    async def note(*_a, **_k):
        return None

    p.r._classify_and_note_user_instruction = note
    first = await p.look()
    await p.look()
    assert len(p.cards) == 1 and "look at the reviews first" in first


@pytest.mark.asyncio
@pytest.mark.parametrize("shop", ["Alpha shop", DISH])
async def test_from_the_shop_to_the_dish_each_list_is_asked_once(tmp_path, monkeypatch, shop):
    """Also when a dish has the name of the shop the user chose before."""
    shops = _screen([shop, "4.8", "5,0 km"], ["Gamma shop", "4.2", "1,2 km"], ["Beta shop", "4.6", "3,0 km"], bold=True)
    answers = iter([_pick(shop), _pick("Milo Dầm")])
    p = _phone(tmp_path, monkeypatch, start="shops", screens={"shops": shops}, moves={("shops", shop): "list"},
               answer=lambda card: next(answers)(card))
    await p.tap("Gamma shop")
    assert p.at == "list" and len(p.cards) == 1
    await p.look()
    assert len(p.cards) == 2 and p.sent[-1].startswith("Milo Dầm")


# --- words that say to go on do not say which


@pytest.mark.asyncio
@pytest.mark.parametrize("which,picked", [(True, True), (False, False), (None, False)])
async def test_a_position_is_only_taken_from_words_that_name_one(which, picked):
    els = _screen(["Oreo", "10"], ["Milo", "12"], ["Latte", "14"], bold=True)
    r = _runner(els)
    r.goal = "buy a drink, go on"
    rule = {"purpose": "choose", "entry": 1, "by": "rule", "quote": "go on", "extreme": "first", "among": [], "not_items": []}
    asked = []

    async def ask(prompt):
        asked.append(prompt)
        return rule if len(asked) == 1 else None if which is None else {"says_which": which}

    r._ask_pick_model = ask
    r._list_entries = lambda names: [Entry(n) for n in names]
    decision = await r._judge_list(["Oreo", "Milo", "Latte"], els)
    assert (decision == "decided") == picked and len(asked) == 2
    assert "go on" in asked[1] and "Oreo" not in asked[1]  # judged by the words alone


# --- the system's own scroll that jumps over items


def _items(*names):
    return [{"index": 90, "data_kind": "text", "text": "Shop title", "bounds": [60, 150, 700, 210]},
            *_screen(*([n, f"{len(n)} km"] for n in names), bold=True)]


A, B, C = (("Alpha tea", "Bravo tea", "Cocoa tea"), ("Cocoa tea", "Delta tea", "Earl grey"), ("Earl grey", "Fresh milk", "Green tea"))


@pytest.mark.asyncio
async def test_a_scroll_that_lost_every_item_goes_back_for_the_ones_between(tmp_path, monkeypatch):
    """The pinned title is on both screens and proves nothing about the items."""
    p = _phone(tmp_path, monkeypatch, start="a", screens={"a": _items(*A), "b": _items(*B), "c": _items(*C)},
               moves={("a", "swipe down"): "c", ("c", "swipe up"): "b", ("b", "swipe down"): "c"})
    p.r._see_screen(p.state)
    await p.r._probe_list(p.state, "t", 2)
    assert p.sent == ["swipe down", "swipe up", "swipe down"]
    assert set(p.r._list_labels()) == {*A, *B, *C}


@pytest.mark.asyncio
async def test_a_scroll_that_kept_an_item_is_not_repeated(tmp_path, monkeypatch):
    p = _phone(tmp_path, monkeypatch, start="a", screens={"a": _items(*A), "b": _items(*B)}, moves={("a", "swipe down"): "b"})
    p.r._see_screen(p.state)
    await p.r._probe_list(p.state, "t", 1)
    assert p.sent == ["swipe down"] and set(p.r._list_labels()) == {*A, *B}


@pytest.mark.asyncio
async def test_another_page_is_still_left_alone(tmp_path, monkeypatch):
    other = _items("Pay by card", "Pay by phone", "Pay in cash")
    p = _phone(tmp_path, monkeypatch, start="a", screens={"a": _items(*A)[1:], "x": other[1:]}, moves={("a", "swipe down"): "x"})
    p.r._see_screen(p.state)
    await p.r._probe_list(p.state, "t", 3)
    assert p.sent == ["swipe down", "swipe up"] and set(p.r._list_labels()) == set(A)


@pytest.mark.asyncio
async def test_a_list_that_turns_whole_pages_goes_on(tmp_path, monkeypatch):
    """Going back lands on the page before: without going on again the list would never move."""
    p = _phone(tmp_path, monkeypatch, start="a", screens={"a": _items(*A), "c": _items(*C), "d": _items("Iced tea", "Jasmine tea", "Kombucha")},
               moves={("a", "swipe down"): "c", ("c", "swipe up"): "a", ("c", "swipe down"): "d", ("d", "swipe up"): "c"})
    p.r._see_screen(p.state)
    await p.r._probe_list(p.state, "t", 2)
    assert p.sent == ["swipe down", "swipe up", "swipe down", "swipe down"] and p.at == "d"
    assert len(p.r._list_labels()) == 9
