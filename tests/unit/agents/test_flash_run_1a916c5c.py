"""Run 1a916c5c: a form box the card missed, answers that mean "leave it", rows jumped over, text typed twice (L-251)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from artemis.agents.flash import user_choice
from artemis.agents.flash.form_extras import find_text_boxes
from artemis.agents.flash.form_stitcher import stitch_and_group
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_choice import build_pending_choice_payload, validate_choice_selection
from artemis.agents.flash.user_rules import UserRules, verify_completion_checks

_FIX = Path(__file__).resolve().parents[2] / "fixtures"
BOX, SWITCH = "Thông tin khác", "Không áp dụng cho địa chỉ này"


@pytest.fixture(scope="module")
def address():
    from artemis.vision.svg_observation import build_svg_observation

    return build_svg_observation((_FIX / "svg_regression/grab_address_empty_box_1a916c5c.jpg").read_bytes())["elements"]


# --- the address form -------------------------------------------------------------------------------------------


def test_an_empty_box_holding_only_the_caret_is_a_text_box(address):
    assert [b["label"] for b in find_text_boxes(address, 2772)] == [BOX]
    assert not any("vertical alignment" in str(e.get("text")) for e in address)
    assert [e["index"] for e in address] == list(range(1, len(address) + 1))


def test_a_switch_under_a_box_belongs_to_the_box_not_to_the_map_logo(address):
    group = stitch_and_group([address], width=1280, height=2772)["groups"][0]
    assert (group["title"], group["max_select"], [o["label"] for o in group["options"]]) == (BOX, None, [SWITCH])


def _card():
    return {"kind": "form_options", "question": "q", "multi_select": True,
            "options": [{"id": "1", "label": SWITCH, "group": BOX}, {"id": "2", "label": "Khác", "group": "Giao"}],
            "groups": [{"id": "g1", "title": BOX, "rule": "", "multi_select": True, "option_ids": ["1"]},
                       {"id": "g2", "title": "Giao", "rule": "", "multi_select": False, "option_ids": ["2"]}],
            "extras": {"fields": [{"id": "f1", "label": BOX, "required": False}]}}


def _mark(address, reply):
    r = object.__new__(FlashRunner)
    r._ask_pick_model = AsyncMock(return_value=reply)
    card = _card()
    asyncio.run(r._mark_box_alternatives(card, SimpleNamespace(indexed_elements=address)))
    return r, card


def _answer(card, ids, text=""):
    pending = build_pending_choice_payload(choice_id="c", session_id="s", **card)
    return validate_choice_selection(
        {"choice_id": "c", "type": "options", "option_ids": ids,
         "field_values": [{"id": "f1", "text": text}] if text else []}, pending)


def test_a_box_and_the_switch_that_leaves_it_out_are_one_choice(address):
    _, card = _mark(address, {"replaces_box": True})
    out, err = _answer(card, ["1", "2"], "tầng 3")
    assert out is None and BOX in err and SWITCH in err
    assert _answer(card, ["2"], "tầng 3")[1] is None and _answer(card, ["1", "2"])[1] is None
    assert card["groups"][0]["rule"]


@pytest.mark.parametrize("reply", [{"replaces_box": False}, {}, None])
def test_a_switch_with_another_meaning_stays_an_ordinary_option(address, reply):
    """L-196: "save this address" under a box must not be read as "leave the box out"."""
    r, card = _mark(address, reply)
    assert r._ask_pick_model.await_count == 1 and card == _card()
    assert _answer(card, ["1", "2"], "tầng 3")[1] is None


# --- nothing chosen ---------------------------------------------------------------------------------------------


def _pending(**kw):
    return build_pending_choice_payload(choice_id="c", session_id="s", question="q", **{"kind": "form_options", **kw})


_TOPPING = {"id": "g1", "title": "Topping", "multi_select": True, "option_ids": ["1"]}
_SIZE = {"id": "g2", "title": "Size", "multi_select": False, "option_ids": ["2"]}
_ROWS = [{"id": "1", "label": "Jelly", "group": "Topping"}, {"id": "2", "label": "M", "group": "Size"}]
_NONE = {"choice_id": "c", "type": "options", "option_ids": []}


def test_a_form_of_optional_boxes_can_be_sent_with_nothing_chosen():
    out, err = validate_choice_selection(_NONE, _pending(options=_ROWS[:1], groups=[_TOPPING], multi_select=True))
    assert err is None and out["option_ids"] == []


def test_nothing_chosen_names_the_groups_that_need_a_choice():
    pending = _pending(options=_ROWS, groups=[_TOPPING, _SIZE], multi_select=True)
    out, err = validate_choice_selection(_NONE, pending)
    assert out is None and "Size" in err and "Topping" not in err
    chosen = [_ROWS[0], {**_ROWS[1], "detail": "already selected"}]
    assert validate_choice_selection(_NONE, _pending(options=chosen, groups=[_TOPPING, _SIZE], multi_select=True))[1] is None


def test_other_cards_still_need_a_choice():
    assert validate_choice_selection(_NONE, _pending(kind="pick_item", options=_ROWS, multi_select=True))[1]
    assert "Note" in validate_choice_selection(_NONE, _pending(options=[], extras={"fields": [{"id": "f1", "label": "Note"}]}))[1]


# --- text the system typed ----------------------------------------------------------------------------------------


def test_text_is_found_in_its_box_after_the_page_moved_and_the_box_took_its_name():
    from artemis.agents.flash.form_box_text import box_holding

    els = json.loads((_FIX / "svg_choice/typed_note_after_scroll_1a916c5c.json").read_text())
    assert box_holding("oke đi tiếp", els)["text"] == "oke đi tiếp 11/255"
    assert box_holding("oke đi", els) is None and box_holding("Xác nhận địa chỉ", els) is None


@pytest.mark.asyncio
async def test_a_note_typed_on_a_page_that_moved_is_not_typed_again():
    els = json.loads((_FIX / "svg_choice/typed_note_after_scroll_1a916c5c.json").read_text())
    r = object.__new__(FlashRunner)
    r.executor = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(status="success")))
    r.controller, r._raise_if_device_offline = None, lambda **_: None
    r._frame_bytes = AsyncMock(return_value=None)
    state = SimpleNamespace(indexed_elements=[], latest_screenshot=None)

    async def refresh(st):
        st.indexed_elements = els
        return True

    r._refresh_live_state = refresh
    target = {"index": 20, "text": "Thêm hướng dẫn", "bounds": [55, 1540, 1228, 1915]}
    with patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=False)):
        assert await r._type_note("oke đi tiếp", state, "t", target=target)
        assert not await r._type_note("chữ khác hẳn", state, "t", target=target)


# --- the model's own swipes on a list -------------------------------------------------------------------------------


@pytest.mark.parametrize("args,listed,held", [
    ({"direction": "down"}, ["Shop A", "Shop B"], True),
    ({"direction": "up"}, ["Shop A", "Shop B"], True),
    ({"direction": "down"}, [], False),  # not a list: the swipe stays fast
    ({"direction": "left"}, ["Shop A", "Shop B"], False),
    ({"start": [500, 800], "end": [500, 200]}, ["Shop A", "Shop B"], False),
])
def test_a_swipe_of_the_model_over_a_list_stops_where_the_finger_stops(monkeypatch, args, listed, held):
    """Step 14: the drag flew past a whole screen, no shop of the screen before was left."""
    monkeypatch.setattr(user_choice, "find_comparable_items", lambda *_: listed)
    r = object.__new__(FlashRunner)
    r.user_choice_enabled, r.ctx = True, SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    override = r._list_swipe_override("swipe", args, [{"text": "x", "bounds": [0, 0, 9, 9]}])
    assert bool(override and override["hold_ms"]) is held


# --- the end of the run ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_pick_the_system_opened_counts_although_the_list_cut_its_name():
    label = "MUA 1 món series Oreo TẶNG 1 Best Seller + 1 Wra.."
    r = object.__new__(FlashRunner)
    r.user_rules = UserRules(must_do=[])
    r._remember_pick_answer([label])
    r._record_opened_pick(label)
    checks = [{"wanted": "Tổng cộng", "on_screen": "Tổng cộng", "match": "yes"}]
    args = dict(xml_list="Tổng cộng", state=SimpleNamespace(indexed_elements=[{"index": 1, "text": "Tổng cộng"}]))
    assert verify_completion_checks(checks, r.user_rules.must_do, past_evidence=r._completion_evidence(), **args) is None
    assert verify_completion_checks(checks, r.user_rules.must_do, past_evidence=["COMBO 3 LY"], **args)
