"""The system writes the card itself when the screen holds the question (L-248)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import ToolMessage

from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.system_ask import dialog_buttons, permission_ask_args

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"


def _screen(name):
    from artemis.vision.svg_observation import build_svg_observation

    return build_svg_observation((_FIX / f"{name}.jpg").read_bytes())["elements"]


def _runner(pkg=""):
    r = object.__new__(FlashRunner)
    r.goal = "order a drink"
    r.user_rules = None
    r.user_choice_enabled = True
    r._current_user_choice_mode = lambda: (True, True)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772), data_engine=None)
    r._focused_package_for_screen = AsyncMock(return_value=pkg)
    r._diagnostic_log_target = lambda: (None, "system-ask")
    return r


def test_the_buttons_of_the_location_dialog_become_the_card():
    els = _screen("gms_location_accuracy_dialog_ea1d0137")
    refuse = next(e["index"] for e in els if e.get("text") == "Không, cảm ơn")
    ask = asyncio.run(_runner("com.google.android.gms")._system_ask_args(
        "click", {"target": refuse}, SimpleNamespace(indexed_elements=els), els))
    assert [o["label"] for o in ask["options"]] == ["Không, cảm ơn", "Bật"] and ask["multi_select"] is False
    assert "Để có trải nghiệm tốt hơn" in ask["question"]


def test_unclear_dialogs_are_left_to_the_model():
    els = _screen("gms_location_accuracy_dialog_ea1d0137")
    assert permission_ask_args([1], els) is None  # the tap aims at no button
    assert permission_ask_args([14], [e for e in els if e.get("text") != "Bật"]) is None
    outer = {"index": 9, "data_kind": "block", "text": "Allow access", "bounds": [0, 0, 900, 900]}
    inner = {"index": 10, "data_kind": "block", "text": "Allow", "bounds": [100, 700, 400, 800]}
    assert dialog_buttons([outer, inner]) == [inner]


def test_an_unasked_topping_form_becomes_the_card_and_the_reply_keeps_the_calls_name():
    els = _screen("grab_optional_topping_a082a63b")
    cta = next(e["index"] for e in els if e.get("pinned_bar"))
    r = _runner()
    state = SimpleNamespace(indexed_elements=els)
    ask = asyncio.run(r._system_ask_args("click", {"target": cta}, state, els))
    assert ask["multi_select"] and len(ask["options"]) == 6 and {o["group"] for o in ask["options"]} == {"Topping thêm"}
    messages = [ToolMessage(tool_call_id="1", name="ask_user_choice", content="User chose", status="success")]
    r._finish_system_ask(ask, "click", messages, 0)
    assert messages[0].name == "click" and "asked the user first" in messages[0].content
    assert asyncio.run(r._system_ask_args("click", {"target": cta}, state, els)) is None  # asked once


def test_an_ordinary_tap_asks_nothing():
    els = _screen("grab_menu_old_cart_ea1d0137")
    r = _runner("com.example.app")
    assert asyncio.run(r._system_ask_args("click", {"target": 1}, SimpleNamespace(indexed_elements=els), els)) is None
