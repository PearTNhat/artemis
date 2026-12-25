"""What the system held back or changed is recorded for the interface, and a clear mis-aim is corrected (L-272)."""

from __future__ import annotations

from types import SimpleNamespace

from langchain_core.messages import ToolMessage
import pytest

from artemis.agents.flash.block_notice import publish_report_refusals, step_notice
from artemis.agents.flash.tap_targets import names_exactly
from tests.unit.agents.flash_phone import Phone, text


@pytest.fixture
def phone(tmp_path, monkeypatch):
    home = [text(1, "Home", 230), {"index": 2, "data_kind": "icon", "text": "", "bounds": [900, 700, 980, 780]},
            text(3, "Food", 1500), text(4, "Car", 1900)]
    home = [{**e, "center": [(e["bounds"][0] + e["bounds"][2]) // 2, (e["bounds"][1] + e["bounds"][3]) // 2]} for e in home]
    p = Phone(tmp_path, monkeypatch, {"home": home, "food": [text(1, "Food page", 230)]}, {("home", "Food"): "food"},
              "home", goal="Open the food section", think=lambda _p: "{}", answer=lambda _c: {"type": "manual"})
    p.steps = []
    monkeypatch.setattr(p.r.ctx.data_engine, "record_step", lambda **kw: p.steps.append(kw) or "s1", raising=False)
    return p


@pytest.mark.asyncio
async def test_a_tap_on_a_nameless_control_goes_to_the_element_the_model_named(phone):
    reply = await phone.turn("click", target=2, target_description="Food icon")
    assert phone.sent == ["Food"] and phone.at == "food" and "[3]" in reply
    notice = phone.steps[-1]["extra_metadata"]["system_notice"]
    assert notice["kind"] == "corrected" and notice["guard"] == "mis_aimed_tap"
    assert notice["asked"]["target"] == "" and notice["done"] == {"action": "click", "target": "Food", "by": "system"}


@pytest.mark.asyncio
@pytest.mark.parametrize("target, words", [(4, "Food"), (2, "add Food to the cart")])
async def test_an_unclear_mis_aim_is_still_held_back_and_shown(phone, target, words):
    await phone.turn("click", target=target, target_description=words)
    assert phone.sent == []
    notice = phone.steps[-1]["extra_metadata"]["system_notice"]
    assert notice == {"kind": "blocked", "guard": "mis_aimed_tap", "asked": {"action": "click", "target": words}}


@pytest.mark.asyncio
async def test_an_ordinary_tap_carries_no_notice(phone):
    await phone.turn("click", target=3, target_description="Food")
    assert phone.sent == ["Food"] and "system_notice" not in phone.steps[-1]["extra_metadata"]


def test_two_elements_of_one_name_or_extra_words_are_not_exact():
    assert names_exactly("viên matcha checkbox", "viên matcha") and names_exactly("ly l radio button", "ly l")
    assert not names_exactly("thêm viên matcha", "viên matcha") and not names_exactly("checkbox", "")


def test_a_device_error_is_no_block_and_a_card_opened_by_the_system_is_a_takeover():
    def result(status, **meta):
        return SimpleNamespace(status=status, metadata=meta)

    assert step_notice(result("error")) is None and step_notice(result("success")) is None
    assert step_notice(result("success", guard={"guard": "unasked_add_tap"}))["kind"] == "taken_over"


@pytest.mark.parametrize("by_user, by", [(False, "system"), (True, "user")])
def test_a_takeover_names_the_item_the_model_wanted_and_the_one_opened(by_user, by):
    """Run 758919ec steps 16 and 21: the interface could only say "handled as you chose" (L-282)."""
    res = SimpleNamespace(status="success", metadata={
        "guard": {"guard": "unasked_comparable_item", "matched_item": "Shop A"},
        "pick_applied": {"applied": True, "label": "Shop B", "by_user": by_user}})
    assert step_notice(res, "click", {"target": 3, "target_description": "first shop"}) == {
        "kind": "taken_over", "guard": "unasked_comparable_item",
        "asked": {"action": "click", "target": "Shop A"}, "done": {"action": "click", "target": "Shop B", "by": by}}


def test_an_item_the_user_picked_on_the_card_says_so():
    """Run b221a7f3 step 17: "the system tapped X" read as if nobody had chosen it (L-324)."""
    res = SimpleNamespace(status="success", metadata={
        "guard": {"guard": "unasked_add_tap"}, "pick_applied": {"applied": True, "label": "Shop B", "picked_by_user": True}})
    assert step_notice(res, "click")["done"] == {"action": "click", "target": "Shop B", "by": "system", "picked_by": "user"}


def test_a_refused_report_is_recorded_for_the_next_step():
    seen = []
    engine = SimpleNamespace(current_session_id="s", current_step_id=None, allocate_step_id=lambda: "next",
                             record_trace=lambda **kw: seen.append(kw))
    messages = [
        ToolMessage(tool_call_id="1", name="report_task_status", content="Completion not accepted yet: x", status="error"),
        ToolMessage(tool_call_id="2", name="click", content="Tap not sent", status="error"),  # has a step of its own
        ToolMessage(tool_call_id="3", name="report_task_status", content="ok", status="success"),
    ]
    publish_report_refusals(engine, messages)
    assert [(s["type"], s["name"], s["step_id"]) for s in seen] == [("log", "system_block", "next")]
    assert seen[0]["payload"] == {"tool": "report_task_status", "message": "Completion not accepted yet: x"}


def test_a_tap_that_changed_nothing_is_said_on_its_step():
    done = lambda text, **meta: SimpleNamespace(status="success", text_summary=text, metadata=meta)  # noqa: E731
    assert step_notice(done("Tapped at [1, 2] (normalized). (no visible change)"), "click", {}) == {"kind": "no_change"}
    assert step_notice(done("Tapped at [1, 2] (normalized)."), "click", {}) is None
    # what the system did itself is said first
    guarded = done("Tapped (no visible change)", corrected={"guard": "mis_aimed_tap", "asked": "A", "tapped": "B"})
    assert step_notice(guarded, "click", {})["kind"] == "corrected"
    failed = SimpleNamespace(status="error", text_summary="adb: device offline (no visible change)", metadata={})
    assert step_notice(failed, "click", {}) is None  # the step already shows the error of the device
