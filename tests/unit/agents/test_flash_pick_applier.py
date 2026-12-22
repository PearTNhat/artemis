"""Tests for PickApplierMixin: auto-opening a single pick_item choice."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest


def _el(index, text, bounds, kind="text", **extra):
    return {"index": index, "text": text, "bounds": list(bounds), "data_kind": kind, **extra}


def _runner(executor=None):
    from artemis.agents.flash.runner import FlashRunner

    r = object.__new__(FlashRunner)
    r._reset_user_choice_state()
    r.user_choice_enabled = True
    r._default_ask_on_choice = True
    r._default_ask_when_stuck = True
    r.user_rules = None
    r.executor = executor
    r.ctx = SimpleNamespace(
        data_engine=None,
        device=SimpleNamespace(device_width=1280, device_height=2772),
    )
    r._user_choice_trace_dir = lambda: "/tmp"
    r._diagnostic_log_target = lambda: (None, None)
    return r


# Real-layout 2-column menu grid from run adca94c7 Turn 12 with card_id preserved from SVG.
_CARD_GRID = [
    _el(11, "", (85, 484, 597, 910), kind="image", card_id=1),
    _el(12, "(add icon)", (462, 780, 562, 880), kind="block", icon="add", card_id=1),
    _el(14, "Trà Sữa Trân Châu Phô", (53, 954, 500, 994), kind="text", card_id=1),
    _el(16, "Mai", (48, 1006, 120, 1043), kind="text", card_id=1),
    _el(18, "33.000", (51, 1093, 190, 1129), kind="text", card_id=1),
    _el(10, "", (683, 427, 1280, 910), kind="image", card_id=2),
    _el(13, "(add icon)", (1100, 780, 1202, 880), kind="block", icon="add", card_id=2),
    _el(15, "COMBO 5 LY BEST", (693, 954, 1096, 994), kind="text", card_id=2),
    _el(17, "SELLER", (692, 1008, 860, 1049), kind="text", card_id=2),
]


def test_resolve_pick_target_opens_card_title_and_never_plus_icon():
    from artemis.agents.flash.pick_applier import resolve_pick_tap_target

    r = _runner()
    # Match by full 2-line card title -> taps [15] (title), NEVER [13] ('+').
    hit = resolve_pick_tap_target(
        "COMBO 5 LY BEST SELLER",
        _CARD_GRID,
        fold_fn=r._pick_match_fold,
        match_fn=r._pick_matches,
        screen_h=2772,
    )
    assert hit is not None and hit["index"] == 15

    # Even if the pick card carried the '+' button's index [13], redirect to [15] (title).
    hit2 = resolve_pick_tap_target(
        "COMBO 5 LY BEST SELLER",
        _CARD_GRID,
        option_index=13,
        fold_fn=r._pick_match_fold,
        match_fn=r._pick_matches,
        screen_h=2772,
    )
    assert hit2 is not None and hit2["index"] == 15


def test_resolve_pick_target_handles_store_rows_and_ambiguity():
    from artemis.agents.flash.pick_applier import resolve_pick_tap_target

    r = _runner()
    stores = [
        _el(2, "trà sữa maycha", (210, 194, 1228, 322), kind="input", editable=True),
        _el(20, "Trà sữa Sunday Basic - Nguyễn Duy Trinh", (460, 820, 1180, 870)),
        _el(38, "Trà sữa May Cha - Nguyễn Duy Trinh", (460, 1220, 1180, 1270)),
    ]
    hit = resolve_pick_tap_target(
        "Trà sữa May Cha - Nguyễn Duy Trinh",
        stores,
        fold_fn=r._pick_match_fold,
        match_fn=r._pick_matches,
        screen_h=2772,
    )
    assert hit is not None and hit["index"] == 38

    # Not on current screen -> None (do not tap blindly).
    assert (
        resolve_pick_tap_target(
            "Hồng Trà Sữa Nướng",
            stores,
            fold_fn=r._pick_match_fold,
            match_fn=r._pick_matches,
            screen_h=2772,
        )
        is None
    )

    # Ambiguous duplicate rows -> None.
    dup = [
        _el(10, "Trà sữa MayCha", (460, 820, 1100, 870)),
        _el(20, "Trà sữa MayCha", (460, 1320, 1100, 1370)),
    ]
    assert (
        resolve_pick_tap_target(
            "Trà sữa MayCha",
            dup,
            fold_fn=r._pick_match_fold,
            match_fn=r._pick_matches,
            screen_h=2772,
        )
        is None
    )


@pytest.mark.asyncio
async def test_apply_pick_taps_the_card_title():
    """The system opens the user's pick by its title [15], never the '+' [13] (L-211)."""
    async def fake_execute(name, args, tc_id, state, **kwargs):
        assert name == "click" and args["target"] == 15
        return SimpleNamespace(status="success", text_summary="Tapped")

    executor = SimpleNamespace(execute=AsyncMock(side_effect=fake_execute), pre_screenshot_bytes=None)
    r = _runner(executor=executor)
    r._remember_pick_answer(["COMBO 5 LY BEST SELLER"])
    state = SimpleNamespace(indexed_elements=list(_CARD_GRID), latest_screenshot=None)
    res = await r._apply_pick_selection("COMBO 5 LY BEST SELLER", state, "tc1", skip_observe=False)
    assert res is not None and res["applied"] is True and res["target"] == 15


def test_unasked_comparable_item_tap_catches_plus_icon_by_card_id_even_for_short_title():
    """L-212 (run de0134c1 Turn 10): tapping '(add icon)' [27] inside card_id=3 whose title is short
    ('Mai', 3 chars) must still be caught by _unasked_comparable_item_tap using card_id."""
    r = _runner()
    els = [
        _el(25, "", (42, 1092, 597, 1650), kind="image", card_id=3),
        _el(27, "(add icon)", (460, 1506, 562, 1607), kind="block", icon="add", card_id=3),
        _el(31, "Mai", (46, 1728, 136, 1780), kind="text", card_id=3),
        _el(32, "COMBO 5 LY BEST SELLER", (691, 1679, 1096, 1775), kind="text", card_id=4),
    ]
    r._pending_comparable_pick = ["Mai", "COMBO 5 LY BEST SELLER"]
    state = SimpleNamespace(indexed_elements=els)
    note = r._unasked_comparable_item_tap(
        "click",
        {"target": 27, "target_description": "add button for 'Mai' drink"},
        els,
        state,
    )
    assert note is not None and r._last_guard_event["matched_item"] == "Mai"




def _item_page_after_tap():
    return [
        _el(1, "COMBOSLYBEST", (56, 796, 611, 850)),  # OCR-garbled title of 'COMBO 5 LY BEST' (run adca94c7)
        _el(3, "Chọn Ly 1", (53, 1000, 500, 1050)),
        _el(10, "Trà Sữa Truyền Thống L", (150, 1100, 700, 1150), kind="radio", data_state="unchecked"),
        _el(11, "Trà Sữa Matcha L", (150, 1200, 700, 1250), kind="radio", data_state="unchecked"),
    ]


async def _answer_pick_through_choice_handler(tmp_path, monkeypatch, opened_elements):
    """Drive the real ask_user_choice(pick_item) path: the tap runs with skip_observe, so the state still holds
    the menu until the handler re-observes the opened page (run adca94c7, L-211)."""
    from artemis.agents.flash import form_applier as fa_mod
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import FlashRunner, _TurnRecord
    from artemis.agents.validator.tool_declarations import ToolExecutionResult
    from artemis.graph.state import State
    from test_flash_user_choice import _make_context

    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    ctx.device = SimpleNamespace(device_width=1280, device_height=2772)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="Đặt COMBO trà sữa")
    state = State.initial("Đặt COMBO trà sữa")
    state.indexed_elements = list(_CARD_GRID)
    state.latest_screenshot = str(tmp_path / "shot.png")
    clicks: list[dict] = []

    async def fake_execute(name, args, tc_id, st, **kwargs):
        assert name == "click" and kwargs.get("skip_observe") is False
        clicks.append(dict(args))
        st.indexed_elements = list(opened_elements)
        return ToolExecutionResult(
            tool_call_id=tc_id,
            tool_name="click",
            status="success",
            text_summary="Tapped.",
            screenshot_bytes=b"POST",
            screenshot_path=state.latest_screenshot,
            ui_elements_text="<svg/>",
        )

    runner.executor.execute = fake_execute
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", ""))
    monkeypatch.setattr(fa_mod, "observe", AsyncMock(return_value=(
        SimpleNamespace(ok=True, elements=opened_elements, screenshot_path=state.latest_screenshot, scrollable=True),
        None,
    )))

    async def fake_wait(**_kwargs):
        return {"choice_id": "c-pick", "type": "option", "option_id": "2", "label": "COMBO 5 LY BEST"}, 0.1

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    call = {"id": "tc-pick", "name": "ask_user_choice", "args": {
        "kind": "pick_item", "question": "Bạn muốn món nào?",
        "options": [{"label": "Trà Sữa Trân Châu Phô Mai", "index": 14}, {"label": "COMBO 5 LY BEST", "index": 15}],
    }}
    msgs: list = []
    await runner._process_tool_calls([call], state, msgs, "t", {}, b"PRE", "xml", 0, _TurnRecord())
    return runner, state, clicks


@pytest.mark.asyncio
async def test_real_choice_path_with_skip_observe_observes_the_opened_page(tmp_path, monkeypatch):
    runner, state, clicks = await _answer_pick_through_choice_handler(tmp_path, monkeypatch, _item_page_after_tap())
    assert [c["target"] for c in clicks] == [15]  # the title, never the '+' [13]
    assert state.indexed_elements[0]["text"] == "COMBOSLYBEST"  # the opened page was observed
    assert runner._pick_applied_this_turn is True
    # Opening a new item form inside ask_user_choice must surface the form_options hint immediately
    # on the very next turn (L-213, run dd5fe8de Turn 23->24).
    notices: list[str] = []
    runner._add_comparable_items_hint(state, notices)
    assert any("form_options" in n for n in notices)


@pytest.mark.asyncio
async def test_real_choice_path_tap_that_opened_nothing_is_not_applied(tmp_path, monkeypatch):
    runner, _state, clicks = await _answer_pick_through_choice_handler(tmp_path, monkeypatch, list(_CARD_GRID))
    assert clicks
    assert runner._pick_applied_this_turn is False
