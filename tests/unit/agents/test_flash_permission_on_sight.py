"""The system asks about a permission dialog on sight and taps the picked button itself (L-278, run 758919ec: the
same dialog was asked twice, and the first "Bật" was never tapped because the card said "already selected")."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from tests.unit.agents.flash_phone import Phone, picture_of, text

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_choice"
DIALOG = json.loads((_FIX / "location_dialog_758919ec.json").read_text(encoding="utf-8"))
OTHER = [{**e, "text": "Allow this app to send you notifications about offers and news of the shops near you?" * 3}
         if e["index"] == 10 else e for e in DIALOG]
HOME = [text(1, "Home", 100), text(2, "Search places", 300, kind="outline")]


def _phone(tmp_path, monkeypatch, answer, moves=None, screens=None, start="dialog", system=("dialog", "other")):
    phone = Phone(tmp_path, monkeypatch, {"dialog": DIALOG, "other": OTHER, "home": HOME, **(screens or {})},
                  {("dialog", "Bật"): "home", ("dialog", "Không, cảm ơn"): "home", **(moves or {})}, start,
                  goal="order a drink", think=lambda _p: {}, answer=answer)
    phone.focus_calls = 0

    async def focused(_state):
        phone.focus_calls += 1
        return "com.google.android.gms" if phone.at in system else "com.example.app"

    phone.r._focused_package_for_screen = focused
    return phone


def _pick(label):
    return lambda kw: {"type": "option", "label": label}


@pytest.mark.asyncio
@pytest.mark.parametrize("label", ["Bật", "Không, cảm ơn"])
async def test_the_dialog_is_asked_once_and_the_picked_button_is_tapped(tmp_path, monkeypatch, label):
    phone = _phone(tmp_path, monkeypatch, _pick(label))
    notice = await phone.look()
    assert phone.sent == [label] and phone.at == "home" and phone.ai == 0
    (card,) = phone.cards
    assert [o["label"] for o in card["options"]] == ["Không, cảm ơn", "Bật"]
    assert not any(o.get("detail") for o in card["options"]) and card["allow_auto"] is False
    assert label in notice
    await phone.look()
    assert len(phone.cards) == 1 and phone.sent == [label]


@pytest.mark.asyncio
async def test_a_tap_that_did_nothing_is_sent_once_more(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, _pick("Bật"), moves={("dialog", "Bật"): "dialog"})
    notice = await phone.look()
    assert phone.sent == ["Bật", "Bật"] and "still open" in notice
    await phone.look()
    assert len(phone.cards) == 1 and len(phone.sent) == 2
    # the model may press the picked button without a new card, and only that one
    await phone.tap("Bật")
    assert phone.sent[-1] == "Bật" and len(phone.sent) == 3 and len(phone.cards) == 1
    await phone.tap("Không, cảm ơn")
    assert len(phone.sent) == 3


@pytest.mark.asyncio
async def test_a_second_dialog_with_the_same_buttons_is_asked_again(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, _pick("Bật"), moves={("dialog", "Bật"): "other", ("other", "Bật"): "home"})
    await phone.look()
    assert len(phone.cards) == 2 and phone.cards[0]["question"] and phone.at == "home"


@pytest.mark.asyncio
async def test_the_same_dialog_opened_later_is_asked_again(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, _pick("Bật"))
    await phone.look()
    await phone.look()
    phone.at = "dialog"
    phone._show(phone.state)
    await phone.look()
    assert len(phone.cards) == 2


@pytest.mark.asyncio
async def test_a_dialog_that_differs_in_one_word_is_another_dialog(tmp_path, monkeypatch):
    """The answer for one permission was used for the next, as their words are 85% alike (L-278)."""
    other = [{**e, "text": e["text"].replace("vị trí", "danh bạ")} for e in DIALOG]
    phone = _phone(tmp_path, monkeypatch, _pick("Bật"), screens={"near": other}, system=("dialog", "near"),
                   moves={("dialog", "Bật"): "near", ("near", "Bật"): "home"})
    await phone.look()
    assert len(phone.cards) == 2 and phone.sent == ["Bật", "Bật"]


@pytest.mark.asyncio
async def test_the_same_dialog_read_with_other_letters_is_not_asked_again(tmp_path, monkeypatch):
    misread = [{**e, "drawn": e["text"], "text": "x" * len(e["text"])} if e["index"] < 14 else e for e in DIALOG]
    phone = _phone(tmp_path, monkeypatch, _pick("Bật"), screens={"misread": misread}, system=("dialog", "misread"),
                   moves={("dialog", "Bật"): "misread", ("misread", "Bật"): "home"})
    await phone.look()
    assert len(phone.cards) == 1 and phone.sent == ["Bật", "Bật"] and phone.at == "home"


@pytest.mark.asyncio
async def test_a_button_that_changed_its_colour_is_the_same_dialog(tmp_path, monkeypatch):
    pressed = [{**e, "drawn": "pressed"} if e["index"] == 15 else e for e in DIALOG]
    clock = text(90, "10:27", 20)
    phone = _phone(tmp_path, monkeypatch, _pick("Bật"), screens={"pressed": [clock, *pressed]},
                   system=("dialog", "pressed"), moves={("dialog", "Bật"): "pressed", ("pressed", "Bật"): "home"})
    phone.screens["dialog"] = [{**clock, "drawn": "10:26"}, *DIALOG]
    phone._show(phone.state)
    monkeypatch.setattr("artemis.agents.flash.permission_guard.looks_like_dialog", lambda *_: phone.at != "home")
    await phone.look()
    assert len(phone.cards) == 1 and phone.sent == ["Bật", "Bật"]


def test_a_choice_inside_the_dialog_is_no_new_dialog():
    """Precise / approximate: the frame of the chosen picture changes, and nothing of the question."""
    from PIL import Image, ImageDraw

    from artemis.agents.flash.dialog_consent import DialogConsent

    els = [text(1, "Allow this app to access the location of this device?", 800), text(2, "Precise", 1500),
           text(3, "While using the app", 1800, kind="outline"), text(4, "Do not allow", 2000, kind="outline")]
    before = Image.open(io.BytesIO(picture_of(els))).convert("RGB")
    after = before.copy()
    ImageDraw.Draw(after).rectangle([100, 1100, 600, 1480], outline=(0, 90, 220), width=14)
    dialog = DialogConsent("p", els, _png(before), [])
    assert dialog.shown_by(_png(after)) and dialog.shown_by(_png(before)) and not dialog.shown_by(None)


def _png(im):
    out = io.BytesIO()
    im.save(out, "PNG", compress_level=1)
    return out.getvalue()


@pytest.mark.asyncio
@pytest.mark.parametrize("live", [None, "other"])
async def test_the_second_tap_is_sent_only_on_the_same_dialog_seen_just_before(tmp_path, monkeypatch, live):
    phone = _phone(tmp_path, monkeypatch, _pick("Bật"), moves={("dialog", "Bật"): "dialog"})

    async def photo(_state):
        if not phone.sent:
            return picture_of(DIALOG)
        return picture_of(OTHER) if live else None  # the next dialog opens, or the phone gives no picture

    monkeypatch.setattr(phone.r, "_capture_live_shot_bytes", photo)
    await phone.look()
    assert phone.sent == ["Bật"]


@pytest.mark.asyncio
async def test_operating_the_phone_oneself_allows_no_tap(tmp_path, monkeypatch):
    """The model pressed "Bật" right after "I do it myself" (review of L-278)."""
    phone = _phone(tmp_path, monkeypatch, lambda kw: {"type": "manual"})
    await phone.look()
    asked = len(phone.cards)
    assert phone.sent == [] and 1 < asked < 5  # still open after "Continue": asked again, but not for ever
    await phone.tap("Bật")
    await phone.turn("click", target=[770, 860], target_description="Bật")
    assert phone.sent == [] and len(phone.cards) > asked


@pytest.mark.asyncio
async def test_after_the_user_closed_the_dialog_the_run_goes_on(tmp_path, monkeypatch):
    def answer(_kw):
        phone.at = "home"
        return {"type": "manual"}

    phone = _phone(tmp_path, monkeypatch, answer)
    await phone.look()
    await phone.tap("Home")
    assert len(phone.cards) == 1 and phone.sent == ["Home"]


@pytest.mark.asyncio
async def test_the_users_own_words_are_for_the_model_to_carry_out_on_that_dialog_only(tmp_path, monkeypatch):
    other = [{**e, "text": e["text"].replace("vị trí", "danh bạ")} for e in DIALOG]
    phone = _phone(tmp_path, monkeypatch, lambda kw: {"type": "custom", "text": "cứ bật đi"}, screens={"near": other},
                   system=("dialog", "near"), moves={("dialog", "Bật"): "near"})
    phone.r._classify_and_note_user_instruction = _noted
    notice = await phone.look()
    assert "cứ bật đi" in notice and phone.sent == []
    await phone.tap("Bật")
    assert phone.sent == ["Bật"] and phone.at == "near"
    await phone.tap("Bật")
    assert phone.sent == ["Bật"] and len(phone.cards) == 2


async def _noted(*_a, **_k):
    return None


@pytest.mark.asyncio
async def test_the_dialog_was_closed_while_the_user_thought(tmp_path, monkeypatch):
    def answer(_kw):
        phone.at = "home"
        return {"type": "option", "label": "Bật"}

    phone = _phone(tmp_path, monkeypatch, answer)
    notice = await phone.look()
    assert phone.sent == [] and "nothing was tapped" in notice


@pytest.mark.asyncio
async def test_the_card_the_model_wrote_is_enough(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, lambda kw: {
        "type": "options", "labels": ["Bật"], "group_selections": [{"title": "", "labels": ["Bật"]}]})
    reply = await phone.turn(
        "ask_user_choice", kind="form_options", question="Bạn có muốn bật Độ chính xác của vị trí không?",
        reason="cần bạn quyết định", multi_select=False,
        options=[{"label": "Không, cảm ơn", "index": 14}, {"label": "Bật", "index": 15}])
    assert phone.sent == ["Bật"] and phone.at == "home", reply
    assert len(phone.cards) == 1 and not any(o.get("detail") for o in phone.cards[0]["options"])
    await phone.look()
    assert len(phone.cards) == 1


@pytest.mark.asyncio
async def test_other_screens_cost_no_question_to_the_phone(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, _pick("Bật"), start="home")
    await phone.look()
    assert phone.focus_calls == 0 and phone.cards == []
    # a dialog of the app itself is no system dialog
    phone = _phone(tmp_path, monkeypatch, _pick("Bật"), system=())
    await phone.look()
    assert phone.cards == [] and phone.sent == []
    assert phone.focus_calls > 0
