"""A dialog of the app that asks the user to agree is put to the user; text for a page under an offer waits (L-350)."""

from __future__ import annotations

from pathlib import Path

import pytest

from artemis.agents.flash.app_consent import consent_card
from artemis.agents.flash.offer_panel import panel_on
from artemis.vision.svg_observation import build_svg_observation
from tests.unit.agents import flash_phone
from tests.unit.agents.flash_phone import Phone, text
from tests.unit.agents.test_flash_offer_popup import PLAIN, POPUP

_PIC = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression" / "consent_dialog_over_page.jpg"


def _button(index, words, y, x1, x2):
    return {"index": index, "data_kind": "block", "text": words, "bounds": [x1, y, x2, y + 100]}


def _read(*elements):
    """As the reader gives them: every element with its middle."""
    return [{**e, "center": [(e["bounds"][0] + e["bounds"][2]) // 2, (e["bounds"][1] + e["bounds"][3]) // 2]} for e in elements]


ASKS = _read(text(1, "Search food", 300, kind="input"), text(2, "Your text will be sent to our server", 1000, 200),
             _button(3, "Cancel", 1700, 200, 560), _button(4, "OK", 1700, 640, 1000))
PAGE = _read(text(1, "Search food", 300, kind="input"))


def _phone(tmp_path, monkeypatch, *, says="consent", answer=None, moves=None):
    monkeypatch.setattr(flash_phone, "picture_of", lambda els: POPUP if els is ASKS else PLAIN)
    phone = Phone(tmp_path, monkeypatch, {"asks": ASKS, "page": PAGE},
                  {("asks", "OK"): "page", ("asks", "Cancel"): "page", **(moves or {})}, "asks", goal="translate a word",
                  think=lambda _p: {"panel": says, "goal_names_it": False}, answer=answer)

    async def focused(_state):
        return "com.example.app"

    phone.r._focused_package_for_screen = focused

    async def again(_s):
        return b"IMG", phone._show(phone.state)

    phone.r._reobserve_after_resume = again
    return phone


def _pick(label):
    return lambda _kw: {"type": "option", "label": label}


def test_the_card_holds_what_the_real_dialog_says_and_its_buttons():
    seen = build_svg_observation(_PIC.read_bytes())
    box = panel_on(seen["elements"], _PIC.read_bytes(), seen["svg"]).box
    held = [e for e in seen["elements"] if box[0] <= e["center"][0] <= box[2] and box[1] <= e["center"][1] <= box[3]]
    question, labels = consent_card(held)
    assert labels == ["Cancel", "OK"] and "Google" in question and "translation" in question


@pytest.mark.asyncio
@pytest.mark.parametrize("label", ["OK", "Cancel"])
async def test_the_user_is_asked_once_and_the_picked_button_is_tapped(tmp_path, monkeypatch, label):
    phone = _phone(tmp_path, monkeypatch, answer=_pick(label))
    said = await phone.look()
    (card,) = phone.cards
    assert [o["label"] for o in card["options"]] == ["Cancel", "OK"] and card["allow_auto"] is False
    assert "sent to our server" in card["question"] and "Search food" not in card["question"]
    assert phone.sent == [label] and phone.at == "page" and label in said
    await phone.look()
    assert len(phone.cards) == 1 and phone.ai == 1


@pytest.mark.asyncio
async def test_the_model_cannot_answer_for_a_user_who_does_it_on_the_phone(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, answer=lambda _kw: {"type": "manual"})
    await phone.look()
    assert "not sent" in await phone.turn("click", target=4, target_description="OK")
    assert phone.sent == [] and phone.at == "asks"


@pytest.mark.asyncio
async def test_a_dialog_that_is_a_step_of_the_task_is_the_models(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, says="step")
    assert await phone.look() == "" and phone.cards == []
    await phone.turn("click", target=4, target_description="OK")
    assert phone.sent == ["OK"] and phone.at == "page"


@pytest.mark.asyncio
async def test_without_a_user_to_ask_nothing_is_tapped_for_them(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch)
    phone.r.user_choice_enabled = False
    assert await phone.look() == "" and phone.cards == [] and phone.sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize("closes", [True, False])
async def test_text_for_the_page_under_an_offer_waits_until_it_is_closed(tmp_path, monkeypatch, closes):
    phone = _phone(tmp_path, monkeypatch, says="offer")
    tries = []

    async def close(_panel, state):
        tries.append(1)
        if len(tries) == 2 and closes:
            phone.at = "page"
            phone._show(state)
            return True
        return False

    phone.r._close_offer_panel = close
    assert "still open" in await phone.look()
    said = await phone.turn("input_text", target=1, text="translate a word")
    assert phone.sent == [] and "Not typed" in said and len(tries) == 2
    assert ("closed it" in said) is closes and ("still open" in said) is not closes
    await phone.turn("input_text", target=1, text="translate a word")
    assert len(phone.sent) == 1 and len(tries) == 2  # never refused twice
