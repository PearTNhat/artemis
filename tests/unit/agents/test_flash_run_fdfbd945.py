"""Run fdfbd945: a dish listed by its description, a card asked about line by line, red stars nobody read (L-309..L-311)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from artemis.agents.flash.item_choice_guard import addable_items
from artemis.agents.flash.svg_choice import _text
from tests.unit.agents.test_flash_list_cards import _Runner

_FIX = Path(__file__).resolve().parents[2] / "fixtures"
SCREENS = json.loads((_FIX / "svg_choice/dishes_fdfbd945.json").read_text())
W, H = 1280, 2772
FIRST = "Super Sundae Trân Châu Đường Đen (MT)"


def _runner(reply):
    r = _Runner()
    r._reset_user_choice_state()
    r.user_choice_enabled, r.goal, r.asked = True, "một món trà sữa", []

    async def ask(prompt):
        r.asked.append(prompt)
        return reply(prompt) if callable(reply) else reply

    r._ask_pick_model = ask
    for n, name in enumerate(("shop_first_screen", "scrolled_once", "scrolled_twice")):
        r._see_list(SCREENS[name], 1 if n else 0)
    return r


def _shown(r):
    cards = []

    async def show(options, question, screenshot):
        cards.append(options)
        return {"type": "option", "option_id": "1"}, 0.0

    args = {"question": "?", "options": [{"id": str(n), "label": lb} for n, lb in enumerate(r._list_labels(), 1)]}
    asyncio.run(r._ask_from_list(show, args, SimpleNamespace(indexed_elements=[], latest_screenshot=None), "t", None))
    return cards[0]


def _answers_well(prompt):
    lines = {int(x.split(".")[0]): x.split(". ", 1)[1] for x in prompt.split("ROWS:")[1].split("For each row")[0].splitlines()
             if x.strip()[:1].isdigit()}
    name = next(k for k, x in lines.items() if FIRST in x)
    return {"names": {"1": name}, "facts": {"1": [k for k, x in lines.items() if x[0].isdigit()]}}


# --- the name of the first dish ---------------------------------------------------------------------------------


def test_a_name_that_starts_and_ends_with_a_bracket_is_a_name_not_an_icon():
    assert _text({"text": "(Lạnh) Super Sundae (MT)"}) == "(Lạnh) Super Sundae (MT)"
    assert _text({"text": "(left arrow icon)"}) == _text({"text": "(unread text)"}) == ""


def test_the_dish_alone_on_the_screen_is_known_by_its_name():
    items = addable_items(SCREENS["shop_first_screen"], W, H)
    assert len(items) == 1 and items[0].endswith(FIRST)


@pytest.mark.parametrize("reply", [_answers_well, None])
def test_the_card_starts_with_the_name_and_the_price_not_the_description(reply):
    options = _shown(_runner(reply))
    assert options[0]["label"].endswith(FIRST) and not any("Kem vani" in str(o) for o in options)
    assert options[0]["detail"] == "22.000 · giá cũ 30.000"
    assert sum(o["label"].endswith(FIRST) for o in options) == 1
    assert any("Bá Vương" in o["label"] and o["detail"] == "36.000" for o in options)


def test_the_model_sees_one_sample_not_the_whole_list():
    r = _runner(_answers_well)
    _shown(r)
    assert len(r.asked) == 1 and r.asked[0].split("ROWS:")[1].count("Row ") == 1
    _shown(r)
    assert len(r.asked) == 1


# --- one sample for the cards that look alike -------------------------------------------------------------------


def _plain_cards(*cards, tag_ink="#cc3300"):
    """Pictures with lines beside them; no price, so the names are doubtful. The first line is a coloured tag."""
    els = []
    for n, lines in enumerate(cards):
        y = 300 + 500 * n
        els.append({"data_kind": "image", "text": "", "bounds": [50, y, 410, y + 360]})
        for k, (line, ink) in enumerate(lines):
            els.append({"data_kind": "text", "text": line, "ink": ink, "paper": "#ffffff", "line_h": 48,
                        "bounds": [460, y + 10 + 70 * k, 1100, y + 58 + 70 * k]})
    return [{**e, "index": i} for i, e in enumerate(els)]


TAG, NAME, GREY = "#cc3300", "#111111", "#888888"


def _asked_on(els, reply):
    r = _Runner()
    r._reset_user_choice_state()
    r.user_choice_enabled, r.goal, r.asked = True, "a shop", []

    async def ask(prompt):
        r.asked.append(prompt)
        return reply[len(r.asked) - 1] if isinstance(reply, list) else reply

    r._ask_pick_model = ask
    r._see_list(els)
    asyncio.run(r._settle_doubtful_rows())
    return r


def test_the_answer_for_the_sample_holds_for_the_cards_set_like_it():
    els = _plain_cards([("Best seller", TAG), ("Alpha shop", NAME), ("opens late", GREY)],
                       [("Top rated", TAG), ("Beta shop", NAME), ("near you", GREY)],
                       [("New here", TAG), ("Gamma shop", NAME), ("in the mall", GREY)])
    r = _asked_on(els, {"names": {"1": 2}, "facts": {"1": []}})
    assert r._list_labels() == ["Alpha shop", "Beta shop", "Gamma shop"]
    assert r.asked[0].split("ROWS:")[1].count("Row ") == 1
    assert not any("detail" in o for o in r._complete_pick_options([{"label": x} for x in r._list_labels()]))


def test_a_card_set_another_way_is_asked_on_its_own():
    els = _plain_cards([("Best seller", TAG), ("Alpha shop", NAME)], [("Top rated", TAG), ("Beta shop", NAME)],
                       [("Gamma shop", NAME), ("in the mall", GREY)])
    r = _asked_on(els, {"names": {"1": 2, "2": 1}})
    assert r._list_labels() == ["Alpha shop", "Beta shop", "Gamma shop"]
    assert r.asked[0].split("ROWS:")[1].count("Row ") == 2


def test_no_name_in_the_sample_asks_about_the_next_one():
    els = _plain_cards([("Free delivery", TAG), ("near you", GREY)], [("Top rated", TAG), ("Beta shop", NAME)],
                       [("Gamma shop", NAME)])
    replies = [{"names": {"1": 0, "2": 1}}, {"names": {"1": 2}}]
    r = _asked_on(els, replies)
    assert r._list_labels() == ["Beta shop", "Gamma shop"] and len(r.asked) == 2


def test_a_name_set_like_another_line_is_not_guessed_for_the_others():
    els = _plain_cards([("Best seller", TAG), ("Alpha shop", NAME), ("opens late", NAME)],
                       [("Top rated", TAG), ("near you", NAME), ("in the mall", GREY)])
    r = _asked_on(els, [{"names": {"1": 2}}, {"names": {"1": 0}}])
    assert r._list_labels() == ["Alpha shop"] and len(r.asked) == 2


# --- the red star -----------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def address():
    from artemis.vision.svg_observation import build_svg_observation

    return build_svg_observation((_FIX / "svg_regression/address_form_red_stars.jpg").read_bytes())["elements"]


def test_a_star_the_text_reader_left_out_is_read_from_the_picture(address):
    from artemis.agents.flash.form_extras import find_text_boxes

    assert {e["text"] for e in address if str(e.get("text")).endswith("*")} >= {"Thông tin khác *", "Hướng dẫn giao đơn *"}
    assert [(b["label"], b["required"]) for b in find_text_boxes(address, H)] == [("Thông tin khác", True)]


def test_only_a_star_counts_after_a_line():
    import cv2

    from artemis.vision.required_mark import mark_after

    def line(draw):
        img = np.full((60, 260, 3), 255, np.uint8)
        cv2.putText(img, "Size", (10, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2)
        draw(img)
        return img

    def star(img, x=112, y=22, ink=(0, 0, 220)):
        for a in (0, 60, 120):
            dx, dy = int(7 * np.cos(np.radians(a))), int(7 * np.sin(np.radians(a)))
            cv2.line(img, (x - dx, y - dy), (x + dx, y + dy), ink, 2)

    box = [8, 10, 90, 50]
    assert mark_after(line(star), box)
    assert not mark_after(line(lambda i: None), box)
    assert not mark_after(line(lambda i: star(i, y=40)), box)  # on the baseline
    assert not mark_after(line(lambda i: star(i, x=170)), box)  # far away: something else
    assert not mark_after(line(lambda i: cv2.circle(i, (112, 22), 7, (0, 0, 220), 2)), box)  # a ring
    assert not mark_after(line(lambda i: cv2.putText(i, "New", (105, 30), 0, 0.7, (0, 0, 220), 2)), box)  # a tag


# --- the box and its switch on the card -------------------------------------------------------------------------


def test_a_box_stands_in_the_group_of_its_switch(address):
    from artemis.agents.flash.runner import FlashRunner

    r = object.__new__(FlashRunner)

    async def ask(prompt):
        return {"replaces_box": True}

    r._ask_pick_model = ask
    box, switch = "Thông tin khác", "Không áp dụng cho địa chỉ này"
    card = {"options": [{"id": "1", "label": switch, "group": box}],
            "groups": [{"id": "g1", "title": box, "rule": "", "option_ids": ["1"]}],
            "extras": {"fields": [{"id": "f1", "label": box, "required": True}]}}
    asyncio.run(r._mark_box_alternatives(card, SimpleNamespace(indexed_elements=address)))
    assert card["extras"]["fields"][0]["or_option"] == "1"
