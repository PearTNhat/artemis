"""Run 8e3f3281: a finished run reported as failed, a pick that opened the filter above it, a tick on the wrong row
after the note was typed, and scrolls back on a list that had lost nothing (L-266)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from artemis.agents.flash.form_extras import FormExtrasMixin
from artemis.agents.flash.pick_applier import resolve_pick_tap_target
from artemis.agents.flash.stop_point_guard import screen_keys
from tests.unit.agents.test_flash_list_rows_l256 import _runner
from tests.unit.agents.test_flash_run_5737f914 import _stop_runner

NEXT = "Kiểm tra địa chỉ"
FIXTURES = Path(__file__).parents[2] / "fixtures" / "svg_choice"


def _screen(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _went_on(monkeypatch):
    page = _screen("order_summary_check_address_8e3f3281")
    r = _stop_runner(monkeypatch, [[]], [])
    r._stop_point_go_on = {"keys": screen_keys(page), "label": NEXT, "repeats": 0}
    return r, page


def test_go_on_ends_when_its_button_became_the_final_one(monkeypatch):
    r, _ = _went_on(monkeypatch)
    assert r._go_on_already_answered(_screen("order_summary_place_order_8e3f3281")) is None
    assert r._stop_point_go_on is None and not getattr(r, "_stop_point_unreached", None)


def test_go_on_is_still_said_again_while_its_button_is_there(monkeypatch):
    r, page = _went_on(monkeypatch)
    assert NEXT in r._go_on_already_answered(page)


def _dish_under_the_filter_bar():
    return [
        {"index": 7, "text": "Ăn chay", "data_kind": "outline", "bounds": [758, 359, 1073, 466], "card_id": 1},
        {"index": 9, "text": "", "data_kind": "image", "bounds": [683, 370, 1280, 768], "card_id": 1},
        {"index": 14, "text": "Combo Best Seller", "data_kind": "text", "bounds": [693, 809, 1091, 855], "card_id": 1},
    ]


@pytest.mark.parametrize("option_index", [None, 14, 9])
def test_the_name_is_tapped_not_the_filter_that_covers_the_card(option_index):
    r = _runner(_dish_under_the_filter_bar())
    hit = resolve_pick_tap_target("Combo Best Seller", _dish_under_the_filter_bar(), option_index=option_index,
                                  fold_fn=r._pick_match_fold, match_fn=r._pick_matches, screen_h=2772)
    assert hit["index"] == 14


def test_rows_that_moved_together_mean_nothing_was_jumped_over():
    before, after = _screen("dish_grid_before_scroll_8e3f3281"), _screen("dish_grid_after_scroll_8e3f3281")
    assert _runner(before)._items_lost(before, after) is False


def _typing(monkeypatch, status, found_after=False):
    """A note box; typing ends with ``status`` while the page jumps under it."""
    from artemis.agents.flash import form_extras
    from artemis.mcp.actuators import adb

    box = {"index": 5, "text": "hint", "bounds": [50, 1800, 1230, 2100]}
    monkeypatch.setattr(form_extras, "find_note_box", lambda *_: {"el": box, "box": (50, 1800, 1230, 2100),
                                                                "title": "Note", "hint": "hint"})
    monkeypatch.setattr(adb, "_keyboard_shown", AsyncMock(return_value=True))
    state = SimpleNamespace(indexed_elements=[box], latest_screenshot=None)
    jumped = [{"index": 1, "text": "xx" if found_after else "hint", "data_kind": "text",
               "bounds": [60, 1850, 300, 1900] if found_after else [60, 900, 300, 950]}]

    async def look(st):
        st.indexed_elements = jumped
        return True

    r = SimpleNamespace(executor=SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(status=status))),
                        controller=MagicMock(), _frame_bytes=AsyncMock(return_value=None),
                        _raise_if_device_offline=lambda **_: None, _refresh_live_state=look)
    ok = asyncio.run(FormExtrasMixin._type_note(r, "xx", state, "t"))
    keys = [c.args[1].get("key") for c in r.executor.execute.await_args_list if c.args[0] == "press_key"]
    return ok, state.indexed_elements is jumped, keys


def test_the_screen_is_read_again_when_typing_did_not_end_well(monkeypatch):
    assert _typing(monkeypatch, "error") == (False, True, ["back"])


def test_a_note_that_is_in_the_box_counts_even_when_typing_reported_an_error(monkeypatch):
    assert _typing(monkeypatch, "error", found_after=True) == (True, True, ["back"])
