"""The keyboard hides the lower part of a form and pushes its button up (run 5157f50d step 36, L-271)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from artemis.agents.flash.system_ask import button_over_keyboard
from tests.unit.agents.flash_phone import Phone, text

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_choice"
SEND = "Confirm address"


def _box(i, words, y):
    return {**text(i, words, y), "data_kind": "block", "editable": True}


def _form(*rows):
    els = [text(1, "Address details", 230), text(2, "Other info", 900), _box(3, "Other info", 980)]
    els += rows
    return [{**e, "center": [(e["bounds"][0] + e["bounds"][2]) // 2, (e["bounds"][1] + e["bounds"][3]) // 2]} for e in els]


def _button(i, y):
    return text(i, SEND, y, kind="block")


TYPING = _form(_button(4, 1450))
RADIOS = [text(4, "Handover", 1300, bold=True), text(5, "In the lobby", 1450, kind="radio", data_state="unchecked"),
          text(6, "Other", 1600, kind="radio", data_state="unchecked")]


@pytest.fixture
def phone(tmp_path, monkeypatch):
    def make(below, *, shown=True, typing=TYPING):
        p = Phone(tmp_path, monkeypatch,
                  {"typing": typing, "form": _form(*below), "next": [text(1, "Summary", 230)]},
                  {("typing", "back"): "form", ("typing", SEND): "next", ("form", SEND): "next"}, "typing",
                  goal="Order a drink", think=lambda _p: "{}", answer=lambda _c: {"type": "manual"})
        checks = []

        async def keyboard(_controller):
            checks.append(1)
            return shown and p.at == "typing"

        monkeypatch.setattr("artemis.mcp.actuators.adb._keyboard_shown", keyboard)
        p.checks = checks
        return p

    return make


@pytest.mark.asyncio
async def test_choices_hidden_by_the_keyboard_are_asked_before_the_button_is_tapped(phone):
    p = phone([*RADIOS, _button(7, 2350)])
    await p.tap(SEND)
    assert SEND not in p.sent and p.sent[0] == "back"
    assert [o["label"] for o in p.cards[0]["options"]][:2] == ["In the lobby", "Other"]


@pytest.mark.asyncio
async def test_a_form_with_nothing_hidden_is_sent_in_the_same_turn(phone):
    p = phone([_button(9, 2350)])
    await p.tap(SEND)
    assert p.sent == ["back", SEND] and p.at == "next" and not p.cards


@pytest.mark.asyncio
async def test_without_a_keyboard_the_tap_goes_straight_through(phone):
    p = phone([_button(9, 2350)], shown=False)
    await p.tap(SEND)
    assert p.sent == [SEND] and not p.cards


@pytest.mark.asyncio
async def test_an_ordinary_bottom_button_costs_no_keyboard_check(phone):
    p = phone([], typing=_form(_button(4, 2350)))
    await p.tap(SEND)
    assert p.sent == [SEND] and not p.checks


def test_the_real_address_form_and_what_is_no_form_button():
    els = json.loads((_FIX / "address_form_keyboard_open_5157f50d.json").read_text())
    send = next(e for e in els if e["text"] == "Xác nhận địa chỉ")
    assert button_over_keyboard("click", {"target": send["index"]}, els, 1280, 2772) is send
    assert button_over_keyboard("click", {"target": 3}, els, 1280, 2772) is None  # a banner above the box
    # suggestions under a search box at the top of the page: Back would leave the search
    search = [_box(1, "tea", 200), text(2, "tea shop", 1450, kind="block")]
    assert button_over_keyboard("click", {"target": 2}, search, 1220, 2712) is None
