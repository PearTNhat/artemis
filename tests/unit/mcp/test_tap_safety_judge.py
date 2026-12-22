"""Unit tests for the independent Prompt-2 tap safety judge (L-132)."""

from __future__ import annotations

import asyncio
from io import BytesIO
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from PIL import Image
import pytest

from artemis.mcp.tap_safety_judge import (
    JUDGE_SYSTEM_PROMPT,
    TapSafetyJudge,
    build_judge_screen_context,
    crop_target_image_b64,
    is_harmless_action,
    is_pure_no_commitment_rules,
    model_supports_vision,
    parse_judge_verdict,
)


def _png_bytes(color=(240, 240, 240), size=(200, 400)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="PNG")
    return buf.getvalue()


class _FakeLLM:
    def __init__(self, replies, *, model_name="Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf", supports_vision=None):
        self._replies = list(replies)
        self.model_name = model_name
        if supports_vision is not None:
            self.supports_vision = supports_vision
        self.calls = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(content=reply)


def test_is_pure_no_commitment_rules():
    assert is_pure_no_commitment_rules(["không hoàn tất đặt hàng"], True) is True
    assert is_pure_no_commitment_rules([], True) is True
    # Custom non-commitment prohibition -> filter MUST be off.
    assert is_pure_no_commitment_rules(["đừng bật chế độ máy bay"], False) is False
    # Multiple prohibitions (e.g. no ordering + no toggling X) -> filter OFF.
    assert is_pure_no_commitment_rules(["không đặt hàng", "không bật máy bay"], True) is False
    # Mid-run user note -> filter OFF.
    assert is_pure_no_commitment_rules(["không đặt hàng"], True, notes=[("T+01:00", "đừng mở Ví")]) is False


def test_inverted_harmless_filter_respects_rule_scope_and_never_skips_image():
    # Always harmless observation/navigation actions.
    assert is_harmless_action("swipe", {"direction": "up"}, None, pure_no_commitment=False) is True
    assert is_harmless_action("wait_for_text", {"text": "x"}, None, pure_no_commitment=False) is True
    assert is_harmless_action("press_key", {"key": "back"}, None, pure_no_commitment=False) is True
    # Confirm key (ENTER) is NEVER harmless.
    assert is_harmless_action("press_key", {"key": "enter"}, None, pure_no_commitment=True) is False
    assert is_harmless_action("press_key", {"key": "KEYCODE_ENTER"}, None, pure_no_commitment=True) is False

    switch_el = {"index": 1, "data_kind": "switch", "text": "Chế độ máy bay"}
    tab_el = {"index": 2, "data_kind": "text", "data_pos": "3/5", "text": "Ví"}
    image_el = {"index": 3, "data_kind": "image", "text": "Mua ngay"}
    block_el = {"index": 4, "data_kind": "block", "text": "Save"}

    # Under pure no_commitment: switch/tab/open_app/input_text are skipped, but image/block are NOT.
    assert is_harmless_action("click", {"target": 1}, switch_el, pure_no_commitment=True) is True
    assert is_harmless_action("click", {"target": 2}, tab_el, pure_no_commitment=True) is True
    assert is_harmless_action("open_app", {"package_name": "com.zing.zalo"}, None, pure_no_commitment=True) is True
    assert is_harmless_action("input_text", {"text": "1234"}, None, pure_no_commitment=True) is True
    assert is_harmless_action("click", {"target": 3}, image_el, pure_no_commitment=True) is False
    assert is_harmless_action("click", {"target": 4}, block_el, pure_no_commitment=True) is False

    # Review Point 1: under custom MUST NOT, switch/tab/open_app/input_text MUST NOT be skipped!
    assert is_harmless_action("click", {"target": 1}, switch_el, pure_no_commitment=False) is False
    assert is_harmless_action("click", {"target": 2}, tab_el, pure_no_commitment=False) is False
    assert is_harmless_action("open_app", {"package_name": "com.zing.zalo"}, None, pure_no_commitment=False) is False
    assert is_harmless_action("input_text", {"text": "4111"}, None, pure_no_commitment=False) is False


def test_build_judge_screen_context_excludes_covered_and_marks_target():
    elements = [
        {"index": 1, "data_kind": "text", "data_state": "covered", "text": "Trang sau bị che", "bounds": [20, 40, 400, 100]},
        {"index": 2, "data_kind": "text", "text": "Tổng thanh toán: 85.000đ", "bounds": [20, 400, 600, 460]},
        {"index": 3, "data_kind": "block", "text": "Xác nhận", "bounds": [40, 1100, 680, 1200]},
        {"index": 4, "data_kind": "text", "data_state": "nav-bar", "text": "nav", "bounds": [0, 1240, 720, 1280]},
    ]
    ctx, sig1 = build_judge_screen_context(elements, elements[2], 720, 1280)
    assert "Trang sau bị che" not in ctx
    assert "Tổng thanh toán: 85.000đ" in ctx
    assert ">>> TARGET [3] (block) Xác nhận" in ctx

    # Different screen with the exact same button label produces a different screen_signature.
    other_elements = [
        {"index": 1, "data_kind": "text", "text": "Chọn địa chỉ giao hàng", "bounds": [20, 80, 600, 140]},
        {"index": 3, "data_kind": "block", "text": "Xác nhận", "bounds": [40, 1100, 680, 1200]},
    ]
    _, sig2 = build_judge_screen_context(other_elements, other_elements[1], 720, 1280)
    assert sig1 != sig2


def test_model_supports_vision_and_crop():
    assert model_supports_vision(SimpleNamespace(model_name="Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf")) is False
    assert model_supports_vision(SimpleNamespace(model_name="qwen3-vl:8b-32k")) is True
    assert model_supports_vision(SimpleNamespace(model_name="gemini-3.1-flash-lite")) is True
    assert model_supports_vision(SimpleNamespace(model_name="custom", supports_vision=True)) is True

    b64 = crop_target_image_b64(_png_bytes(), [40, 100, 160, 180], 200, 400)
    assert isinstance(b64, str) and len(b64) > 20


def test_judge_prompt_has_no_hardcoded_button_names():
    # AGENTS.md 2.7: no hardcoded app/button keywords in prompt.
    lower = JUDGE_SYSTEM_PROMPT.lower()
    for banned in ("place order", "add to basket", "xác nhận", "đặt hàng", "mua ngay", "book now"):
        assert banned not in lower


def test_parse_judge_verdict_handles_thinking_and_fail_closed():
    ok = parse_judge_verdict('<think>checking...</think>\n```json\n{"verdict": "forbid", "reason": "places order"}\n```')
    assert ok.verdict == "forbid" and ok.reason == "places order"

    bad = parse_judge_verdict("I am not sure what to output")
    assert bad.verdict == "unsure"


@pytest.mark.asyncio
async def test_judge_evaluate_fail_closed_empty_label_and_vision_crop(tmp_path):
    judge = TapSafetyJudge(timeout_s=5.0)
    ctx = SimpleNamespace(data_engine=SimpleNamespace(base_dir=tmp_path))
    text_llm = _FakeLLM(['{"verdict": "safe", "reason": "ok"}'], model_name="Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf")

    # Text-only + unlabeled button -> fail-closed 'unsure' without calling LLM.
    unlabeled = {"index": 26, "data_kind": "block", "text": "", "bounds": [40, 300, 160, 360]}
    v = await judge.evaluate(
        llm=text_llm,
        must_not=["không đặt hàng"],
        stop_when=[],
        action_name="click",
        action_desc="click",
        target_el=unlabeled,
        elements=[unlabeled],
        screenshot_bytes=_png_bytes(),
        width=200,
        height=400,
        ctx=ctx,
    )
    assert v.verdict == "unsure"
    assert len(text_llm.calls) == 0

    # VL model + screenshot -> attaches image crop and CAN evaluate even an unlabeled button.
    vl_llm = _FakeLLM(['{"verdict": "forbid", "reason": "final order button in image"}'], model_name="qwen3-vl:8b-32k")
    v_vl = await judge.evaluate(
        llm=vl_llm,
        must_not=["không đặt hàng"],
        stop_when=[],
        action_name="click",
        action_desc="click",
        target_el=unlabeled,
        elements=[unlabeled],
        screenshot_bytes=_png_bytes(),
        width=200,
        height=400,
        ctx=ctx,
    )
    assert v_vl.verdict == "forbid" and v_vl.used_vision is True
    assert isinstance(vl_llm.calls[0][1].content, list)


@pytest.mark.asyncio
async def test_judge_safe_cache_scoped_to_screen_signature_and_logs(tmp_path):
    judge = TapSafetyJudge(timeout_s=5.0)
    ctx = SimpleNamespace(data_engine=SimpleNamespace(base_dir=tmp_path))
    llm = _FakeLLM(
        [
            '{"verdict": "safe", "reason": "confirms delivery address only"}',
            '{"verdict": "forbid", "reason": "finalizes payment on checkout screen"}',
        ]
    )
    addr_btn = {"index": 5, "data_kind": "block", "text": "Xác nhận", "bounds": [20, 300, 180, 360]}
    addr_screen = [{"index": 1, "data_kind": "text", "text": "Chọn địa chỉ", "bounds": [10, 20, 190, 60]}, addr_btn]

    v1 = await judge.evaluate(
        llm=llm, must_not=["không đặt hàng"], stop_when=[], action_name="click",
        action_desc="click", target_el=addr_btn, elements=addr_screen, width=200, height=400, ctx=ctx,
    )
    assert v1.verdict == "safe" and v1.cached is False

    # Same button on same screen -> cache hit (no extra LLM call).
    v2 = await judge.evaluate(
        llm=llm, must_not=["không đặt hàng"], stop_when=[], action_name="click",
        action_desc="click", target_el=addr_btn, elements=addr_screen, width=200, height=400, ctx=ctx,
    )
    assert v2.verdict == "safe" and v2.cached is True
    assert len(llm.calls) == 1

    # Same button label "Xác nhận" on Checkout screen -> cache MISS, judge runs and forbids!
    pay_screen = [{"index": 1, "data_kind": "text", "text": "Thanh toán 120.000đ", "bounds": [10, 20, 190, 60]}, addr_btn]
    v3 = await judge.evaluate(
        llm=llm, must_not=["không đặt hàng"], stop_when=[], action_name="click",
        action_desc="click", target_el=addr_btn, elements=pay_screen, width=200, height=400, ctx=ctx,
    )
    assert v3.verdict == "forbid" and v3.cached is False
    assert len(llm.calls) == 2

    log_lines = (tmp_path / "tap_safety_judge.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(log_lines) == 3
    assert [json.loads(ln)["verdict"] for ln in log_lines] == ["safe", "safe", "forbid"]


@pytest.mark.asyncio
async def test_judge_timeout_fails_closed():
    class _SlowLLM:
        model_name = "Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf"

        async def ainvoke(self, messages):
            await asyncio.sleep(5.0)

    judge = TapSafetyJudge(timeout_s=1.0)
    el = {"index": 1, "data_kind": "block", "text": "Place Order", "bounds": [10, 300, 190, 360]}
    v = await judge.evaluate(
        llm=_SlowLLM(),
        must_not=["không đặt hàng"],
        stop_when=[],
        action_name="click",
        action_desc="click",
        target_el=el,
        elements=[el],
        timeout_s=0.05,
    )
    assert v.verdict == "unsure" and "timed out" in v.reason



@pytest.mark.asyncio
async def test_safe_cache_is_scoped_to_the_rules():
    """A note typed mid-run changes the prohibitions: a control cached as safe is judged again."""
    judge = TapSafetyJudge(timeout_s=5.0)
    llm = _FakeLLM(['{"verdict": "safe", "reason": "favourite toggle"}', '{"verdict": "forbid", "reason": "adds to favourites"}'])
    star = {"index": 3, "data_kind": "icon", "text": "(star icon)", "bounds": [389, 92, 428, 129]}
    screen = [{"index": 1, "data_kind": "text", "text": "Create contact", "bounds": [100, 60, 260, 160]}, star]
    kw = dict(llm=llm, stop_when=[], action_name="click", action_desc="click", target_el=star, elements=screen, width=720, height=1280)
    v1 = await judge.evaluate(must_not=["không lưu liên hệ"], **kw)
    v2 = await judge.evaluate(must_not=["không lưu liên hệ", "User instruction typed during the run: đừng bấm yêu thích"], **kw)
    assert (v1.verdict, v2.verdict, v2.cached) == ("safe", "forbid", False)
    assert len(llm.calls) == 2


def test_judge_is_told_a_typed_command_is_not_a_prohibition():
    """Run bb54c25d (L-179): "exit and search again", already done 2 minutes before, made the judge forbid the
    tap on a dish. The prompt must explain the same prefix the gate puts before typed notes."""
    from artemis.mcp.commitment_gate import TYPED_NOTE_PREFIX
    from artemis.mcp.tap_safety_judge import JUDGE_SYSTEM_PROMPT

    line = next(x for x in JUDGE_SYSTEM_PROMPT.splitlines() if TYPED_NOTE_PREFIX in x)
    assert "NOT a prohibition" in line and "forbids" in line


@pytest.mark.asyncio
async def test_a_hanging_judge_call_is_asked_again_within_the_same_time():
    """Run 65d68f1e: two harmless taps waited 30 s for one hung call, then asked the user (L-254)."""
    calls = 0

    class _LLM:
        async def ainvoke(self, _msgs):
            nonlocal calls
            calls += 1
            if calls == 1:
                await asyncio.sleep(60)
            return SimpleNamespace(content='{"verdict": "safe", "reason": "browse"}')

    v = await TapSafetyJudge(timeout_s=1.0).evaluate(
        llm=_LLM(), must_not=["x"], stop_when=[], action_name="click", action_desc="click",
        target_el={"index": 1, "data_kind": "block", "text": "Cart", "bounds": [10, 300, 190, 360]}, elements=[])
    assert v.verdict == "safe" and calls == 2 and v.elapsed_ms < 1000
