"""Run 2755d873: the system kept opening the page of the shop it was on, an error of a form tapped by the system was
not asked about, a text box was also an option to tick, and the applier swiped on at the end of the page (L-259)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from artemis.agents.flash import commitment_gate
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_rules import UserRules
from tests.unit.agents.test_flash_goal_pick_l258 import SHOPS, _phone, _reply, _tap
from tests.unit.agents.test_flash_list_rows_l256 import _screen as _cards
from tests.unit.agents.test_flash_run_5737f914 import H, W, _screen, _stop_runner

SHOP = "Trà sữa MayCha - Nguyễn Duy Tr."
RESULTS = [SHOP, "KOI Thé - TTTM Estella", "Trà Hú - Trà Sữa Đậm Hú Hồ.."]
NOTE = "Thêm hướng dẫn để giúp tài xế giao nhanh hơn"
NEXT = "Xác nhận địa chỉ"


# --- the page of an opened item


def _on_shop_page(monkeypatch):
    r = _stop_runner(monkeypatch, [[]], [])
    r._reset_user_choice_state()
    r.goal, r.user_rules, r.user_choice_enabled = "tìm trà sữa maycha, chọn món", UserRules(), True
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    r._current_user_choice_mode = lambda: (True, True)
    r._pick_escape_request = r._pick_escape_applied = None
    r.opened, r.lists = [], []
    return r


def _open(r, label, siblings, els):
    """The system opens ``label`` out of a list, as after the pick card."""
    from artemis.agents.flash.svg_choice import ListRow

    r._list_memory = None
    r._see_list([])
    r._list_memory.add_screen([ListRow(s) for s in siblings], r._label_fold)
    state = SimpleNamespace(indexed_elements=els, latest_screenshot=None)
    r._scroll_to_item = AsyncMock(return_value=els[0]["index"])
    r._one_of_family = AsyncMock(side_effect=lambda label, _s: label)
    done = asyncio.run(r._apply_pick_selection(label, state, "t", option_index=els[0]["index"]))
    assert done and done["applied"]


def test_the_title_of_the_opened_shop_is_no_entry_of_its_own_page(monkeypatch):
    r = _on_shop_page(monkeypatch)
    _open(r, SHOP, RESULTS, [{"index": 1, "data_kind": "text", "text": SHOP, "bounds": [400, 400, 1200, 460]}])
    page = _screen("grab_shop_header_2755d873")
    r._see_list(page)
    labels = r._list_labels()
    assert any(lb.startswith("MUA 1") for lb in labels)
    assert not any("Nguyễn Duy Trinh" in lb for lb in labels), labels


def test_a_tap_on_a_dish_asks_the_user_instead_of_opening_the_shop_again(monkeypatch):
    r = _on_shop_page(monkeypatch)
    _open(r, SHOP, RESULTS, [{"index": 1, "data_kind": "text", "text": SHOP, "bounds": [400, 400, 1200, 460]}])
    page = _screen("grab_shop_header_2755d873")
    r._see_list(page)

    async def ask(prompt):
        listed = prompt.split("(it can contain rows that are no entries):")[1].split('1. "purpose"')[0]
        n = next((k for k, x in enumerate([x for x in listed.splitlines() if x[:1].isdigit()], 1) if "Duy Trinh" in x), 0)
        return {**_reply(n, "name" if n else "", "trà sữa maycha" if n else "")}

    r._ask_pick_model = ask
    r._open_pick_escape_card = AsyncMock(return_value="CARD")
    r._probe_list = AsyncMock(side_effect=lambda *_: r._list_labels())
    r._apply_pick_selection = AsyncMock(side_effect=AssertionError("the shop was opened again"))
    plus = next(e for e in page if e.get("data_kind") == "block" and e.get("bounds", [0])[0] == 981)
    args = {"target": plus["index"], "target_description": "Thêm món vào giỏ hàng"}
    state = SimpleNamespace(indexed_elements=page, latest_screenshot=None)
    assert asyncio.run(r._unasked_add_tap("click", args, page, state)) == "CARD"
    assert any(i.startswith("MUA 1") for i in r._pick_escape_request["items"])


def test_back_on_the_list_the_opened_shop_is_an_entry_again(monkeypatch):
    r = _on_shop_page(monkeypatch)
    names = ["Alpha shop", "Beta shop", "Gamma shop"]
    _open(r, "Beta shop", names, [{"index": 1, "data_kind": "text", "text": "Beta shop", "bounds": [400, 400, 1200, 460]}])
    r._see_list(_cards(*[[n] for n in names], bold=True))
    assert r._list_labels() == names


def test_the_item_of_the_goal_is_opened_once_then_the_user_decides():
    r, els = _phone("Mở Gamma shop", SHOPS, _reply(2, "name", "Gamma shop"))
    assert "Gamma shop" in _tap(r, els, "Alpha shop") and r.opened == ["Gamma shop"]
    assert _tap(r, els, "Alpha shop") == "CARD" and r.opened == ["Gamma shop"]
    assert "Alpha shop" in r.cards[0]


# --- a picture described by words printed on a banner


def test_a_picture_is_refused_once_whatever_the_wording():
    page = _screen("grab_shop_header_2755d873")
    picture = next(e for e in page if e.get("data_kind") == "image" and e["bounds"][:2] == [89, 1531])
    r = FlashRunner.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H))
    state = SimpleNamespace(indexed_elements=page, screen_scrollable=True)

    def tap(words):
        return r._mis_aimed_tap("click", {"target": picture["index"], "target_description": words}, page, state)

    note = tap("Oreo Mint")
    assert note and "the picture of 'MUA 1 món series Oreo" in note and "again" in note
    assert tap("Oreo Mint (hình ảnh món)") is None


# --- "go on" taps the form's button


def _confirm(monkeypatch, looks, answer):
    r = _stop_runner(monkeypatch, looks, [f'{{"final_control_visible": false, "next_control": {_index(looks[0], NEXT)}}}'] * 4)
    r._reset_user_choice_state()
    r.user_choice_enabled = True
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    r._card_note_offer = {"title": NOTE, "hint": "", "given": "", "seen": False}
    r._card_form_context = {"titles": ["huong dan giao don"], "names": ["gap mat o sanh", "khac"]}
    r._form_error_handover = False
    r._asked_form_labels = {"gap mat o sanh", "khac"}  # answered before, as in the run
    r.typed = []

    async def type_note(text, state, tc_id, target=None):
        r.typed.append((text, target["text"]))
        return True

    async def wait(**kw):
        r.cards.append(kw)
        return ({"type": "option", "option_id": "1"} if kw["kind"] == "confirm_tap" else answer), 0.0

    r._type_note = type_note
    monkeypatch.setattr(commitment_gate, "_wait_for_user_choice_fn", lambda: wait)
    return r


def _index(els, text):
    return next(e["index"] for e in els if e.get("text") == text)


def test_an_error_after_the_systems_own_go_on_tap_is_asked_about_at_once(monkeypatch):
    before, after = _screen("grab_address_before_confirm_2755d873"), _screen("grab_address_note_error_2755d873")
    answer = {"type": "options", "option_ids": [], "fields": [{"id": "f1", "label": NOTE, "text": "abc"}]}
    r = _confirm(monkeypatch, [before, before, after], answer)
    state = SimpleNamespace(indexed_elements=before, latest_screenshot=None)
    note = asyncio.run(r._stopped_short_refusal({"status": "completed"}, state))
    assert len(r.taps) == 1 and [c["kind"] for c in r.cards] == ["confirm_tap", "form_options"]
    assert r.cards[1]["options"] == [] and [f["label"] for f in r.cards[1]["extras"]["fields"]] == [NOTE]
    assert r.typed == [("abc", NOTE)] and "abc" in note
    assert r._form_error_handover is False


def test_a_next_page_after_go_on_asks_nothing(monkeypatch):
    before = _screen("grab_address_before_confirm_2755d873")
    other = [{"index": 1, "data_kind": "text", "text": "Payment", "bounds": [50, 200, 400, 260]}]
    r = _confirm(monkeypatch, [before, before, other], None)
    state = SimpleNamespace(indexed_elements=before, latest_screenshot=None)
    assert "system tapped" in asyncio.run(r._stopped_short_refusal({"status": "completed"}, state))
    assert len(r.cards) == 1


def test_the_user_says_go_on_through_a_button_once(monkeypatch):
    before, filled = _screen("grab_address_before_confirm_2755d873"), _screen("grab_address_note_filled_2755d873")
    error = _screen("grab_address_note_error_2755d873")
    r = _confirm(monkeypatch, [before, before, error], None)
    r._ask_after_form_error = AsyncMock(return_value="")
    asyncio.run(r._stopped_short_refusal({"status": "completed"}, SimpleNamespace(indexed_elements=before, latest_screenshot=None)))
    looks = [filled]

    async def look(state):
        state.indexed_elements = looks[0]
        return True

    r._refresh_live_state = look
    r._resolve_safety_judge_llm = lambda: SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(
        content=f'{{"final_control_visible": false, "next_control": {_index(filled, NEXT)}}}')))
    note = asyncio.run(r._stopped_short_refusal({"status": "completed"}, SimpleNamespace(indexed_elements=filled, latest_screenshot=None)))
    assert note and len(r.cards) == 1 and len(r.taps) == 2


def test_the_button_the_user_went_on_through_is_not_the_final_one(monkeypatch):
    before, filled = _screen("grab_address_before_confirm_2755d873"), _screen("grab_address_note_filled_2755d873")
    r = _confirm(monkeypatch, [before], None)
    asyncio.run(r._stopped_short_refusal({"status": "completed"}, SimpleNamespace(indexed_elements=before, latest_screenshot=None)))
    r._stop_point_go_on = None
    r._refresh_live_state = AsyncMock(return_value=True)
    r._resolve_safety_judge_llm = lambda: SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(
        content=f'{{"final_control_visible": true, "final_control": {_index(filled, NEXT)}}}')))
    args = {"status": "completed"}
    assert asyncio.run(r._stopped_short_refusal(args, SimpleNamespace(indexed_elements=filled, latest_screenshot=None)))


# --- the card after an error


def _card():
    return {
        "options": [
            {"id": "1", "label": "Gặp mặt ở sảnh", "group": "Hướng dẫn giao đơn"},
            {"id": "2", "label": "Khác", "group": "Hướng dẫn giao đơn", "detail": "already selected"},
            {"id": "3", "label": NOTE},
        ],
        "groups": [{"id": "g1", "title": "Hướng dẫn giao đơn", "option_ids": ["1", "2"]},
                   {"id": "g2", "title": "", "option_ids": ["3"]}],
        "extras": {"note": {"title": NOTE, "hint": ""}},
    }


def test_a_text_box_is_not_also_an_option_to_tick():
    from artemis.agents.flash.form_card_trim import without_box_options

    card = _card()
    without_box_options(card, [NOTE], [_screen("grab_address_note_error_2755d873")])
    assert [o["id"] for o in card["options"]] == ["1", "2"] and [g["id"] for g in card["groups"]] == ["g1"]


def test_a_switch_named_like_a_box_stays_an_option():
    from artemis.agents.flash.form_card_trim import without_box_options

    card = _card()
    switch = {"index": 1, "data_kind": "switch", "text": NOTE, "bounds": [1000, 100, 1100, 160]}
    without_box_options(card, [NOTE], [[switch]])
    assert len(card["options"]) == 3


MEMORY = [{"title": "Hướng dẫn giao đơn", "options": ["Gặp mặt ở sảnh", "Khác"], "chosen": ["Khác"]}]


@pytest.mark.parametrize("asked,memory,left", [
    ([NOTE], MEMORY, ["3"]),  # answered before and still ticked: only what is new is asked
    ([NOTE, "Gặp mặt ở sảnh"], MEMORY, ["1", "2", "3"]),  # the model asks about this very group
    ([NOTE], [{**MEMORY[0], "chosen": ["Gặp mặt ở sảnh"]}], ["1", "2", "3"]),  # the tick is not what the user chose
    ([NOTE], [], ["1", "2", "3"]),
    ([NOTE], [{**MEMORY[0], "title": "Hương oan giao đơn"}], ["3"]),  # how the run read the same title once
    ([NOTE], [{**MEMORY[0], "title": "Hướng dẫn nhận đơn"}], ["1", "2", "3"]),
])
def test_groups_answered_before_are_not_shown_again(asked, memory, left):
    from artemis.agents.flash.form_card_trim import without_answered_groups

    card = _card()
    without_answered_groups(card, asked, memory, [_screen("grab_address_note_error_2755d873")])
    assert [o["id"] for o in card["options"]] == left


# --- the end of the page


@pytest.mark.asyncio
async def test_the_applier_stops_at_the_end_of_the_page():
    els = [{"index": 1, "data_kind": "text", "text": "Group A", "bounds": [40, 1120, 420, 1160]},
           {"index": 2, "data_kind": "radio", "text": "Alpha", "bounds": [40, 1220, 80, 1260]}]
    low = [{"index": 1, "data_kind": "text", "text": "Low", "bounds": [40, 1120, 420, 1160]}]
    swipes = []

    async def execute(name, args, tc_id, state, **_):
        swipes.append(args["direction"])
        return SimpleNamespace(status="success", metadata={}, text_summary=(
            "End of the page reached: it scrolled down before, and now swipes from two places ([500,631] and "
            "[800,532]) moved nothing. Do not scroll down again here."))

    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1080, device_height=2400, device_id="t"))
    r.executor, r.controller = SimpleNamespace(execute=execute), MagicMock()
    row = {"label": "Gamma", "label_fold": "gamma", "y": 500.0, "group_idx": 0, "unavailable": False}
    r._form_probe_map = {"start_els": None, "pinned_keys": set(), "scrolled": 1, "span": 520, "at_bottom": False,
                         "group_titles": ["Group A"], "screens": [{"screen_idx": 0, "els": els, "rows": []},
                                                                 {"screen_idx": 1, "els": low, "rows": [row]}]}
    r._pending_form_selections = [{"group": "Group A", "label": "Gamma", "verified": False, "seen": False}]
    out = await r._apply_form_selections(SimpleNamespace(indexed_elements=els, latest_screenshot=b"x"), "t", skip_final_observe=True)
    assert out["stop_reason"] == "end_of_page" and len(swipes) == 1


# --- text already typed


@pytest.mark.parametrize("target", [8, 9])  # the box itself, and the icon under it the model named as the box
def test_a_box_that_holds_the_users_text_is_not_typed_over_or_asked_about(target):
    page = _screen("grab_address_note_filled_2755d873")
    r = object.__new__(FlashRunner)
    r._reset_user_choice_state()
    r.goal, r.user_rules, r.user_choice_enabled = "mua trà sữa", UserRules(), True
    r._form_fields_answered, r._user_given_texts = True, ["abc"]
    r._card_note_offer = {"title": NOTE, "hint": "", "given": "abc", "seen": True}
    r._ask_from_user = AsyncMock(return_value=False)
    r._ask_for_box = AsyncMock(side_effect=AssertionError("asked again"))
    args = {"target": target, "text": "Giao đến sảnh tòa nhà", "target_description": NOTE}
    state = SimpleNamespace(indexed_elements=page, latest_screenshot=None)
    for _ in range(3):
        note = asyncio.run(r._unsourced_text("input_text", args, state, page))
        assert "already holds the user's text 'abc'" in note


# --- the whole card, from the model's call to the typed text


@pytest.mark.asyncio
async def test_the_card_after_the_error_asks_for_the_text_only_and_the_system_types_it(tmp_path, monkeypatch):
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import _TurnRecord

    page = _screen("grab_address_note_error_2755d873")
    r = object.__new__(FlashRunner)
    r._reset_user_choice_state()
    r.goal, r.user_rules, r.user_choice_enabled = "mua trà sữa", UserRules(), True
    r._default_ask_on_choice = r._default_ask_when_stuck = True
    r.image_on_demand = r._text_only_turn = False
    r.summarizer = r._wf = None
    r.ctx = SimpleNamespace(data_engine=SimpleNamespace(base_dir=tmp_path, current_session_id="s"), transcript_ledger=None,
                            device=SimpleNamespace(device_width=W, device_height=H))
    r.controller, r.executor = None, SimpleNamespace(commitment_mode="allow")
    r._reobserve_after_resume = AsyncMock(return_value=(b"POST", "[]"))
    r._record_user_choice_step = lambda **kw: "step"
    r._form_memory = {"groups": [dict(MEMORY[0])], "auto_answered": set(), "notes_at_answer": 0}

    async def probe(state, norm_args, tc_id, **_):  # what the probe found on the phone
        norm_args.update(_card())

    cards, typed = [], []

    async def wait(**kw):
        cards.append(kw)
        return {"type": "options", "option_ids": [], "labels": [], "note": "abc"}, 0.0

    async def type_note(text, state, tc_id, target=None):
        typed.append(text)
        return True

    r._collect_form_groups_across_scrolls, r._type_note = probe, type_note
    r._apply_form_selections = AsyncMock(side_effect=AssertionError("there is nothing to tick"))
    monkeypatch.setattr(runner_mod, "wait_for_user_choice", wait)
    monkeypatch.setattr(runner_mod, "observe", AsyncMock(return_value=(SimpleNamespace(ok=False), None)))
    args = {"kind": "form_options", "question": "?", "reason": "?", "options": [{"label": NOTE, "index": 20}],
            "text_fields": [{"required": True, "index": 20, "label": NOTE}]}
    state = SimpleNamespace(indexed_elements=page, latest_screenshot=None, screen_scrollable=True)
    messages = []
    await r._handle_ask_user_choice(
        args=args, tc_id="t", tool_calls=[{"id": "t", "name": "ask_user_choice", "args": args}], idx=0, state=state,
        messages=messages, raw_text="", step_token_usage={}, pre_screenshot_bytes=b"", xml_list="[]", turn=_TurnRecord())
    assert len(cards) == 1 and cards[0]["options"] == [], messages
    assert cards[0]["extras"]["note"]["title"] == NOTE and typed == ["abc"]
    assert not r._pending_form_selections and r._card_note_offer["given"] == "abc"
    assert r._form_memory["groups"][0]["chosen"] == ["Khác"]  # still part of this form
