"""Text the system typed counts as typed however OCR reads it (L-277). Screens of run 758919ec."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from artemis.agents.flash.form_box_text import find_text_box
from artemis.agents.flash.runner import FlashRunner

SCREENS = json.loads((Path(__file__).resolve().parents[2] / "fixtures/svg_choice/typed_boxes_758919ec.json").read_text())
GUIDE, OTHER, NOTE = "Thêm hướng dẫn để giúp tài xế giao nhanh hơn", "Thông tin khác", "Thêm lưu ý cho quán"
ZZZ = "z" * 29


def _runner(after):
    r = object.__new__(FlashRunner)
    r.executor = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(status="success")))
    r.controller, r._raise_if_device_offline = None, lambda **_: None
    r._frame_bytes = AsyncMock(return_value=None)

    async def look(state):
        state.indexed_elements = SCREENS[after]
        return True

    r._refresh_live_state = look
    return r


async def _type(r, text, before, box, *, note=False):
    state = SimpleNamespace(indexed_elements=SCREENS[before], latest_screenshot=None)
    with patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=False)):
        if note:
            return await r._type_note(text, state, "t", target=box)
        return await r._type_plain_box(text, box, state, "t")


def _guide():
    return find_text_box(SCREENS["guide_empty"], GUIDE)


@pytest.mark.asyncio
@pytest.mark.parametrize("before, after, label, text", [
    ("guide_empty", "guide_filled", GUIDE, "111"),
    ("other_empty", "other_filled", OTHER, "aaa"),
])
async def test_text_in_the_named_box_was_typed(before, after, label, text):
    r = _runner(after)
    assert await _type(r, text, before, find_text_box(SCREENS[before], label)) is True
    assert not r._plain_box.reads


def _note_box():
    hint = next(e for e in SCREENS["note_empty"] if e["text"].startswith("Việc thực hiện"))
    return {"el": hint, "box": tuple(hint["bounds"]), "title": NOTE, "hint": hint["text"]}


async def _type_note(r, after):
    state = SimpleNamespace(indexed_elements=SCREENS["note_empty"], latest_screenshot=None)
    with (patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=False)),
          patch("artemis.agents.flash.form_extras.find_note_box", lambda *_: _note_box())):
        return await r._apply_form_extras({"note": ZZZ}, state, "t")


@pytest.mark.asyncio
async def test_a_note_ocr_reads_longer_than_it_is_does_not_hold_the_button():
    """Steps 46-50: 29 letters read as 65; the note was typed twice more and the button was held back twice."""
    r = _runner("note_filled")
    assert "System also set" in await _type_note(r, "note_filled") and not r._pending_form_extras


@pytest.mark.asyncio
async def test_a_note_typed_later_by_the_model_frees_the_button():
    r = _runner("note_empty")
    assert "Still to do" in await _type_note(r, "note_empty")
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    r._screen_shows_form = lambda _els: True
    button = {"target": SCREENS["note_empty"][-1]["index"]}
    assert "Tap not sent" in r._pending_extras_tap("click", button, SCREENS["note_empty"])
    button = {"target": SCREENS["note_filled"][-1]["index"]}
    assert r._pending_extras_tap("click", button, SCREENS["note_filled"]) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("note", [True, False])
async def test_typing_that_missed_is_still_missing(note):
    assert await _type(_runner("guide_empty"), "111", "guide_empty", _guide(), note=note) is False


@pytest.mark.asyncio
async def test_other_digits_on_the_screen_are_reported_and_not_typed_again():
    r = _runner("guide_filled")
    assert await _type(r, "117", "guide_empty", _guide()) is True
    assert r._plain_box.reads == "111"


@pytest.mark.asyncio
async def test_a_box_that_held_text_must_hold_the_new_text():
    r = _runner("guide_filled")
    held = next(e for e in SCREENS["guide_filled"] if e["text"].startswith("111"))
    assert await _type(r, "cổng sau tòa A", "guide_filled", held) is False


def _last_look(path, state_path):
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(last_look=(path, b"new", "new svg"))
    r.executor = SimpleNamespace(record_observation=lambda els, shot: seen.append((els, shot)))
    seen = []
    state = SimpleNamespace(latest_screenshot=state_path, indexed_elements=[1])
    return r._screen_as_left(state, b"old", "old svg"), seen


def test_the_model_gets_the_screen_the_system_left():
    assert _last_look("b.jpg", "b.jpg") == ((b"new", "new svg"), [([1], b"new")])
    assert _last_look("a.jpg", "b.jpg") == ((b"old", "old svg"), [])  # read for something else
