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


def test_nothing_chosen_is_refused_only_for_a_group_known_to_be_required():
    """L-253: "choose one" says how many, not that one is needed; a partly filled card already passed."""
    assert validate_choice_selection(_NONE, _pending(options=_ROWS, groups=[_TOPPING, _SIZE], multi_select=True))[1] is None
    starred = {**_SIZE, "required": True}
    out, err = validate_choice_selection(_NONE, _pending(options=_ROWS, groups=[_TOPPING, starred], multi_select=True))
    assert out is None and "Size" in err and "Topping" not in err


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


# --- review of L-251 (L-252) ------------------------------------------------------------------------------------------


def _required_card(**kw):
    from artemis.agents.flash.user_choice import build_option_groups

    rows = [{"id": "1", "label": "M", "group": "Cup 1"}, {"id": "2", "label": "L", "group": "Cup 2"},
            {"id": "3", "label": "Jelly", "group": "Topping", "group_multi_select": True}]
    for r in rows[:2]:
        r.update(group_multi_select=False, group_required=True)
    rows[1].update(kw)
    return _pending(options=rows, groups=build_option_groups(rows), multi_select=True)


def _send(ids, pending, **kw):
    return validate_choice_selection({**_NONE, "option_ids": ids, **kw}, pending)[1]


def test_a_partly_filled_card_names_the_required_group_left_open():
    err = _send(["1", "3"], _required_card())
    assert err and "Cup 2" in err and "Cup 1" not in err and "Topping" not in err
    assert _send(["1", "2"], _required_card()) is None
    assert _send(["1"], _required_card(detail="already selected")) is None
    assert _send(["1"], _required_card(unavailable=True)) is None  # nothing in it can be chosen
    assert _send(["1"], _required_card(group_required=False)) is None  # "choose one" alone is not "must choose"


def test_text_in_a_required_box_does_not_also_need_its_switch():
    card = _card()
    card["groups"][0]["required"] = True
    pending = build_pending_choice_payload(choice_id="c", session_id="s", **card)
    text = [{"id": "f1", "text": "tầng 3"}]
    assert _send(["2"], pending, field_values=text) is None
    assert BOX in _send(["2"], pending)


def _heading(text, y, bold=True):
    return {"text": text, "data_kind": "text", "bounds": [50, y, 50 + 22 * len(text), y + 56], "bold": bold}


def _radio(text, y):
    return [{"text": text, "data_kind": "text", "bounds": [100, y, 100 + 20 * len(text), y + 50]},
            {"text": text, "data_kind": "radio", "bounds": [1080, y, 1140, y + 60]}]


def test_only_a_star_on_its_own_heading_makes_a_group_required():
    """"Delivery *" over two ways of delivery needs one choice in all, not one in each."""
    from artemis.agents.flash.user_choice import build_option_groups, merge_form_options_across_screens

    els = [_heading("Delivery guide *", 300), _heading("Hand it to me", 440), *_radio("Lobby", 560), *_radio("Door", 700),
           _heading("Leave it there", 900), *_radio("Guard desk", 1020), *_radio("Locker", 1160),
           _heading("Cup size *", 1500), *_radio("Medium", 1620), *_radio("Large", 1760)]
    found = stitch_and_group([els], width=1280, height=2772)["groups"]
    groups = build_option_groups(merge_form_options_across_screens([], found, max_options=50))
    assert {g["title"]: bool(g.get("required")) for g in groups} == {
        "Hand it to me": False, "Leave it there": False, "Cup size": True}


@pytest.mark.asyncio
@pytest.mark.parametrize("twin_before", [True, False])
async def test_another_box_with_the_same_text_does_not_confirm_the_typing(twin_before):
    target = {"index": 1, "text": "Phone", "data_kind": "input", "bounds": [50, 300, 1200, 420]}
    twin = [{"index": 2, "text": "Other phone", "data_kind": "input", "bounds": [50, 900, 1200, 1020]},
            {"index": 3, "text": "0123456789", "data_kind": "text", "bounds": [80, 930, 500, 990]}]
    r = object.__new__(FlashRunner)
    r.executor = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(status="success")))
    r.controller, r._raise_if_device_offline = None, lambda **_: None
    r._frame_bytes = AsyncMock(return_value=None)

    async def refresh(st):
        st.indexed_elements = twin
        return True

    r._refresh_live_state = refresh
    for typing in (lambda st: r._type_note("0123456789", st, "t", target=target),
                   lambda st: r._type_plain_box("0123456789", target, st, "t")):
        state = SimpleNamespace(indexed_elements=[target, *(twin if twin_before else [])], latest_screenshot=None)
        with patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=False)):
            assert await typing(state) is (not twin_before)


@pytest.mark.parametrize("ids,held", [([], False), (["3"], False), (None, True)])
def test_a_radio_group_the_user_left_empty_does_not_hold_the_submit_button(ids, held):
    """L-253: the guard told the model to ask again for the group the user had just skipped."""
    els = [*_radio("Less ice", 560), *_radio("No ice", 700),
           {"text": "Add to cart", "data_kind": "block", "bounds": [60, 2500, 1220, 2640]}]
    els = [{**e, "index": i} for i, e in enumerate(els, 1)]
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    if ids is not None:
        r._note_options_left({
            "options": [{"id": "1", "label": "Less ice"}, {"id": "2", "label": "No ice"}, {"id": "3", "label": "Jelly"}],
            "groups": [{"option_ids": ["1", "2"]}, {"option_ids": ["3"]}]}, {"type": "options", "option_ids": ids})
    assert bool(r._required_field_tap("click", {"target": 5}, els, None)) is held
    r._forget_card_answers()  # another form: its own groups are open again
    assert r._required_field_tap("click", {"target": 5}, els, None) or held
