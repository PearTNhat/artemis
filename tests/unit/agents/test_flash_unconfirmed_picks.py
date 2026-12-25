"""Run 8e3f3281: a topping that was tapped but never showed a tick was reported to the model as applied, and the form
was sent without it (L-268)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from artemis.agents.flash.form_applier import extract_probe_screen_rows
from artemis.agents.flash.form_extras import FormExtrasMixin
from artemis.agents.flash.guard_policy import GuardPolicy, action_signature
from artemis.agents.flash.runner import FlashRunner

BUTTON = {"index": 9, "text": "Add to cart", "bounds": [80, 2200, 1000, 2350], "data_kind": "block"}


def _row(index, label, y, state="unchecked"):
    return [
        {"index": index, "text": label, "bounds": [40, y, 500, y + 50], "data_kind": "text"},
        {"index": index + 1, "text": "", "bounds": [980, y, 1030, y + 50], "data_kind": "checkbox", "data_state": state},
    ]


FORM = [{"index": 1, "text": "Topping", "bounds": [40, 300, 300, 350], "data_kind": "text"},
        *_row(2, "Aloe", 450), *_row(4, "Six kinds", 600), BUTTON]


def _runner(labels, *, asks=True):
    r = object.__new__(FlashRunner)
    r._reset_user_choice_state()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1080, device_height=2400, device_id="t"))
    r.executor = SimpleNamespace(session=None, execute=AsyncMock(
        return_value=SimpleNamespace(status="success", text_summary="OK")))
    r._capture_live_shot_bytes = AsyncMock(return_value=b"img")
    r.controller = MagicMock()
    r.user_choice_enabled = asks
    r._current_user_choice_mode = lambda: (asks, False)
    r._guard_advice = {}
    group = {"title": "Topping", "options": [{"label": "Aloe"}, {"label": "Six kinds"}]}
    rows = extract_probe_screen_rows(FORM, [group], [0], 1080, 2400)
    r._form_probe_map = {"start_els": FORM, "pinned_keys": set(), "scrolled": 0, "span": 520, "at_bottom": False,
                         "group_titles": ["Topping"], "screens": [{"screen_idx": 0, "els": FORM, "rows": rows}]}
    r._pending_form_selections = [{"group": "Topping", "label": lb, "verified": False, "seen": False} for lb in labels]
    return r


def _state(els=FORM):
    return SimpleNamespace(indexed_elements=els, latest_screenshot=b"img")


def _apply(r, state, tick):
    with (patch("artemis.agents.flash.form_applier.tick_change", side_effect=tick),
          patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0)):
        return asyncio.run(r._apply_form_selections(state, "t", skip_final_observe=True))


def test_a_tap_without_a_tick_is_not_called_applied():
    out = _apply(_runner(["Aloe", "Six kinds"]), _state(), ["filled", None])
    assert out["applied"] == ["Topping: 'Aloe'"] and out["applied_count"] == 1
    assert out["unconfirmed"] == ["Topping: 'Six kinds'"] and out["remaining"] == []


def test_two_seen_ticks_are_applied():
    out = _apply(_runner(["Aloe", "Six kinds"]), _state(), ["filled", "filled"])
    assert out["applied_count"] == 2 and out["unconfirmed"] == []


# --- the form's main button, sent again while a pick was tapped but has no tick ---


def _send_button(r, monkeypatch, answer):
    cards = []

    async def card(_runner, question, labels, _reason, _state=None, multi=False):
        cards.append(labels)
        return answer(labels) if callable(answer) else answer

    monkeypatch.setattr("artemis.agents.flash.unconfirmed_picks.system_card", card)
    r._last_guard_event = None
    note = asyncio.run(r._pending_picks_tap("click", {"target": 9}, _state(), None, FORM, None))
    return note, cards


def _tapped(labels, **kw):
    r = _runner(labels, **kw)
    for sel in r._pending_form_selections:
        sel.update(seen=True, tapped=True)
    return r


def _pick(text):
    return lambda labels: {"type": "option", "option_id": str(next(i for i, lb in enumerate(labels, 1) if text in lb))}


def test_the_user_is_asked_before_the_form_goes_without_a_tick(monkeypatch):
    r = _tapped(["Six kinds"])
    first, cards = _send_button(r, monkeypatch, _pick("Không thiếu"))
    assert "no tick seen" in first and not cards  # the model looks once more first
    second, cards = _send_button(r, monkeypatch, _pick("Không thiếu"))
    assert second is None and len(cards) == 1
    third, cards = _send_button(r, monkeypatch, _pick("Không thiếu"))
    assert third is None and not cards  # answered once


def test_letting_the_ai_decide_does_not_confirm_the_pick(monkeypatch):
    r = _tapped(["Six kinds"])
    _send_button(r, monkeypatch, {"type": "auto"})
    note, cards = _send_button(r, monkeypatch, {"type": "auto"})
    assert note is None and len(cards) == 1 and "pending_form_selections" in r._guard_advice
    assert not r._pending_form_selections[0]["verified"]


def test_without_cards_the_old_advice_stays(monkeypatch):
    r = _tapped(["Six kinds"], asks=False)
    assert _send_button(r, monkeypatch, None)[0]
    note, cards = _send_button(r, monkeypatch, None)
    assert note is None and not cards and "pending_form_selections" in r._guard_advice


def test_leaving_the_form_with_back_does_not_open_a_card():
    policy, sig = GuardPolicy(), action_signature("press_key", {"key": "back"}, FORM)
    event = {"guard": "pending_form_selections", "context": "exit_form"}
    assert [policy.decide(event, sig) for _ in range(2)] == ["pause_once", "warn"]


# --- the screen could not be read after typing ---


def _type_note(monkeypatch, read_ok):
    from artemis.agents.flash import form_extras
    from artemis.mcp.actuators import adb

    box = {"index": 5, "text": "hint", "bounds": [50, 1800, 1030, 2100]}
    monkeypatch.setattr(form_extras, "find_note_box", lambda *_: {"el": box, "box": tuple(box["bounds"]), "title": "Note",
                                                                "hint": "hint"})
    monkeypatch.setattr(adb, "_keyboard_shown", AsyncMock(return_value=False))
    r = _runner(["Aloe"])
    r.executor.execute = AsyncMock(return_value=SimpleNamespace(status="error", text_summary="timed out"))
    r._frame_bytes = AsyncMock(return_value=None)
    r._raise_if_device_offline = lambda **_: None
    r._refresh_live_state = AsyncMock(return_value=read_ok)
    state = _state()
    assert asyncio.run(FormExtrasMixin._type_note(r, "xx", state, "t")) is False
    r.executor.execute = AsyncMock(return_value=SimpleNamespace(status="success", text_summary="OK"))
    out = _apply(r, state, ["filled"])
    return out, r.executor.execute.await_count


def test_no_tick_is_aimed_with_a_screen_that_could_not_be_read_again(monkeypatch):
    out, taps = _type_note(monkeypatch, read_ok=False)
    assert taps == 0 and out["applied_count"] == 0 and len(out["remaining"]) == 1


def test_ticks_go_on_when_the_screen_was_read(monkeypatch):
    out, taps = _type_note(monkeypatch, read_ok=True)
    assert taps == 1 and out["applied_count"] == 1


# --- the recorded step shows the screen that was tapped ---


def test_an_opened_pick_carries_the_screen_it_was_tapped_on(tmp_path):
    from tests.unit.agents.test_flash_pick_applier import _CARD_GRID, _runner as pick_runner

    shot = tmp_path / "now.jpg"
    shot.write_bytes(b"the screen after the system scrolled")
    executor = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(status="success", text_summary="Tapped")),
                               pre_screenshot_bytes=b"the screen of the turn")
    r = pick_runner(executor=executor)
    r._remember_pick_answer(["COMBO 5 LY BEST SELLER"])
    state = SimpleNamespace(indexed_elements=list(_CARD_GRID), latest_screenshot=str(shot))
    res = asyncio.run(r._apply_pick_selection("COMBO 5 LY BEST SELLER", state, "t", skip_observe=False))
    assert res["pre_screenshot_bytes"] == shot.read_bytes()
