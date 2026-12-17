"""Unit tests for SVG-only CommitmentGateMixin and FlashRunner gate integration (L-132)."""

from __future__ import annotations

import base64
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from PIL import Image, ImageDraw
import pytest

from artemis.agents.flash import runner as runner_mod
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_rules import UserRules
from artemis.mcp.action_executor import McpActionExecutor
from artemis.mcp.commitment_gate import region_pixels_changed
from artemis.mcp.action_types import ActionResult


def _make_screen(bg=(245, 245, 245), *, box=None, box_color=(20, 140, 60), clock_color=(0, 0, 0)) -> bytes:
    img = Image.new("RGB", (200, 400), color=bg)
    draw = ImageDraw.Draw(img)
    # Status bar clock at top-left
    draw.rectangle([5, 5, 45, 20], fill=clock_color)
    if box is not None:
        draw.rectangle(box, fill=box_color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class _FakeJudgeLLM:
    def __init__(self, replies):
        self._replies = list(replies)
        self.model_name = "Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf"
        self.calls = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        return SimpleNamespace(content=self._replies.pop(0))


def _make_executor(live_shots: list[bytes] | None = None):
    shots = list(live_shots or [_make_screen(box=(20, 320, 180, 380))])
    shot_idx = {"i": 0}

    async def _shot_b64(timeout=5.0):
        idx = min(shot_idx["i"], len(shots) - 1)
        shot_idx["i"] += 1
        return base64.b64encode(shots[idx]).decode("ascii")

    session = SimpleNamespace(
        started=True,
        call=AsyncMock(return_value=ActionResult.success("click", "clicked")),
        observe=AsyncMock(return_value=Mock(ok=True, elements=[], hierarchy_ok=True, screenshot_path=None, elements_text="", scrollable=False, timings={})),
        screenshot_b64=AsyncMock(side_effect=_shot_b64),
        ui_hierarchy=AsyncMock(side_effect=AssertionError("XML ui_hierarchy must NEVER be called by commitment gate")),
    )
    ctx = SimpleNamespace(
        device=SimpleNamespace(device_width=200, device_height=400),
        data_engine=None,
    )
    ex = McpActionExecutor.__new__(McpActionExecutor)
    ex.ctx = ctx
    ex.controller = SimpleNamespace()
    ex.actuator = SimpleNamespace(controller=ex.controller, extensions=lambda: [])
    ex.agent_name = "validator"
    ex._session = session
    ex._last_point_action = None
    ex._ineffective_taps = []
    ex._typed_values = []
    ex._unfixed_typed_mismatches = {}
    ex._typed_mismatch_history = {}
    ex._workflow_end_guard = None
    ex._last_elements_signature = None
    ex._last_image_hash = None
    ex._scroll_edge_hint = None
    ex._fresh_screen_unscrolled = True
    ex._same_image_dhash = 4
    ex.task_goal = ""
    ex.commitment_mode = "allow"
    ex.safety_judge_llm = None
    ex.safety_judge_rules = None
    ex.safety_judge_timeout_s = 10.0
    ex.confirm_tap_handler = None
    ex.pre_screenshot_bytes = shots[0]
    ex._safety_judge = None
    ex._judge_forbid_refusals = {}
    return ex, session


def _state(elements):
    return SimpleNamespace(
        indexed_elements=elements,
        indexed_points=[el["center"] for el in elements],
        latest_screenshot=None,
    )


def test_region_pixels_changed_ignores_clock_outside_target_bounds():
    pre = _make_screen(box=(20, 320, 180, 380), box_color=(20, 140, 60), clock_color=(0, 0, 0))
    clock_changed = _make_screen(box=(20, 320, 180, 380), box_color=(20, 140, 60), clock_color=(255, 0, 0))
    button_changed = _make_screen(box=(20, 320, 180, 380), box_color=(220, 30, 30), clock_color=(0, 0, 0))

    assert region_pixels_changed(pre, clock_changed, (20, 320, 180, 380), 200, 400) is False
    assert region_pixels_changed(pre, button_changed, (20, 320, 180, 380), 200, 400) is True


def test_region_pixels_changed_catches_same_bg_text_and_icon_swaps_without_false_positives():
    from PIL import Image, ImageChops, ImageDraw

    def _to_jpg(im: Image.Image, q: int = 85) -> bytes:
        buf = BytesIO()
        im.save(buf, format="JPEG", quality=q)
        return buf.getvalue()

    def _draw_btn(label: str, *, bg=(16, 150, 72), fg=(255, 255, 255), outline=(12, 125, 58)) -> Image.Image:
        im = Image.new("RGB", (540, 240), (248, 250, 252))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((40, 80, 500, 170), radius=12, fill=bg, outline=outline, width=2)
        # Draw bold synthetic glyph blocks representing text of different shapes/lengths
        x0 = 180 if label == "A" else 130
        count = 4 if label == "A" else 9
        for i in range(count):
            gx = x0 + i * 28
            if label == "A":
                d.rectangle((gx, 108, gx + 14, 142), fill=fg)
            else:
                d.ellipse((gx, 106, gx + 18, 144), fill=fg)
        return im

    box = (40, 80, 500, 170)
    pre_im = _draw_btn("A")
    pre_jpg = _to_jpg(pre_im)

    # 1. Same green background, only text changed -> MUST catch!
    text_swapped = _to_jpg(_draw_btn("B"))
    assert region_pixels_changed(pre_jpg, text_swapped, box, 540, 240) is True

    # 2. Same white background with outline, only text changed -> MUST catch!
    w_pre = _to_jpg(_draw_btn("A", bg=(255, 255, 255), fg=(15, 23, 42), outline=(148, 163, 184)))
    w_post = _to_jpg(_draw_btn("B", bg=(255, 255, 255), fg=(220, 38, 38), outline=(148, 163, 184)))
    assert region_pixels_changed(w_pre, w_post, box, 540, 240) is True

    # 3. 1px subpixel jitter -> MUST allow!
    jitter_1px = _to_jpg(ImageChops.offset(pre_im, 0, 1))
    assert region_pixels_changed(pre_jpg, jitter_1px, box, 540, 240) is False

    # 4. JPEG re-compression noise -> MUST allow!
    assert region_pixels_changed(pre_jpg, _to_jpg(pre_im, q=55), box, 540, 240) is False

    # 5. Thin blinking caret inside an empty input box -> MUST allow!
    empty_pre = Image.new("RGB", (540, 240), (255, 255, 255))
    d1 = ImageDraw.Draw(empty_pre)
    d1.rounded_rectangle(box, radius=10, fill=(255, 255, 255), outline=(59, 130, 246), width=2)
    empty_live = empty_pre.copy()
    d2 = ImageDraw.Draw(empty_live)
    d2.line((62, 100, 62, 150), fill=(37, 99, 235), width=3)
    assert region_pixels_changed(_to_jpg(empty_pre), _to_jpg(empty_live), box, 540, 240) is False

    # 6. Small icon button swapping '+' to '×' inside outlined box -> MUST catch!
    icon_box = (200, 80, 268, 128)
    ic_pre = Image.new("RGB", (540, 240), (255, 255, 255))
    dp = ImageDraw.Draw(ic_pre)
    dp.rounded_rectangle(icon_box, radius=8, fill=(241, 245, 249), outline=(203, 213, 225), width=2)
    dp.line((223, 104, 245, 104), fill=(15, 23, 42), width=4)
    dp.line((234, 93, 234, 115), fill=(15, 23, 42), width=4)

    ic_live = Image.new("RGB", (540, 240), (255, 255, 255))
    dl = ImageDraw.Draw(ic_live)
    dl.rounded_rectangle(icon_box, radius=8, fill=(241, 245, 249), outline=(203, 213, 225), width=2)
    dl.line((224, 94, 244, 114), fill=(220, 38, 38), width=4)
    dl.line((224, 114, 244, 94), fill=(220, 38, 38), width=4)
    assert region_pixels_changed(_to_jpg(ic_pre), _to_jpg(ic_live), icon_box, 540, 240) is True


@pytest.mark.asyncio
async def test_forbid_mode_blocks_top_right_save_and_allows_safe_step(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    save_box = [130, 20, 190, 50]
    company_box = [20, 330, 180, 380]
    els = [
        {"index": 1, "data_kind": "block", "text": "Save", "bounds": save_box, "center": [160, 35]},
        {"index": 2, "data_kind": "outline", "text": "Company", "bounds": company_box, "center": [100, 355]},
    ]
    screen = _make_screen(box=tuple(save_box))
    ex, session = _make_executor([screen, screen])
    ex.commitment_mode = "forbid"
    ex.safety_judge_rules = UserRules(must_not=["không được lưu danh bạ"], no_commitment=True, confirmed=True)
    ex.safety_judge_llm = _FakeJudgeLLM(
        [
            '{"verdict": "safe", "reason": "focuses Company field only"}',
            '{"verdict": "forbid", "reason": "saves the contact"}',
        ]
    )

    # Bottom outline field "Company" is allowed (not falsely blocked as a sticky bottom CTA).
    res_ok = await ex.execute("click", {"target": 2}, "c1", _state(els), index_elements=els)
    assert res_ok.status == "success"
    assert session.call.await_count == 1

    # Top-right "Save" button IS caught and blocked (no XML called).
    res_blk = await ex.execute("click", {"target": 1}, "c2", _state(els), index_elements=els)
    assert res_blk.status == "error" and "Commitment block" in res_blk.text_summary
    assert session.call.await_count == 1
    session.ui_hierarchy.assert_not_called()


@pytest.mark.asyncio
async def test_ask_mode_forbid_skips_card_on_first_try_and_asks_on_second(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    btn = {"index": 1, "data_kind": "block", "text": "Place Order", "bounds": [20, 320, 180, 380], "center": [100, 350]}
    screen = _make_screen(box=(20, 320, 180, 380))
    ex, session = _make_executor([screen, screen])
    ex.commitment_mode = "ask"
    ex.safety_judge_rules = UserRules(must_not=["không đặt hàng"], no_commitment=True, confirmed=True)
    ex.safety_judge_llm = _FakeJudgeLLM(
        [
            '{"verdict": "forbid", "reason": "places final order"}',
            '{"verdict": "forbid", "reason": "places final order"}',
        ]
    )
    asked = []

    async def fake_confirm(**kw):
        asked.append(kw)
        return True, None  # User grants one-shot approval on 2nd attempt

    ex.confirm_tap_handler = fake_confirm

    # 1st attempt on clear forbid -> refused immediately with NO user card!
    r1 = await ex.execute("click", {"target": 1}, "c1", _state([btn]), index_elements=[btn])
    assert r1.status == "error" and len(asked) == 0
    session.call.assert_not_called()

    # 2nd attempt on same forbidden button -> asks user on card; user approves once.
    r2 = await ex.execute("click", {"target": 1}, "c2", _state([btn]), index_elements=[btn])
    assert r2.status == "success" and len(asked) == 1
    assert session.call.await_count == 1


@pytest.mark.asyncio
async def test_ask_mode_unsure_one_shot_approval_is_never_always_allowed(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    btn = {"index": 1, "data_kind": "block", "text": "Confirm", "bounds": [20, 320, 180, 380], "center": [100, 350]}
    screen = _make_screen(box=(20, 320, 180, 380))
    ex, session = _make_executor([screen, screen])
    ex.commitment_mode = "ask"
    ex.safety_judge_rules = UserRules(must_not=["không đặt hàng"], no_commitment=True, confirmed=True)
    ex.safety_judge_llm = _FakeJudgeLLM(
        [
            '{"verdict": "unsure", "reason": "generic confirm button"}',
            '{"verdict": "unsure", "reason": "generic confirm button"}',
        ]
    )
    asked = []

    async def fake_confirm(**kw):
        asked.append(kw)
        return True, None

    ex.confirm_tap_handler = fake_confirm

    r1 = await ex.execute("click", {"target": 1}, "c1", _state([btn]), index_elements=[btn])
    assert r1.status == "success" and len(asked) == 1
    # Second tap on the same unsure button MUST ask again (no always-allow).
    r2 = await ex.execute("click", {"target": 1}, "c2", _state([btn]), index_elements=[btn])
    assert r2.status == "success" and len(asked) == 2


@pytest.mark.asyncio
async def test_custom_must_not_checks_switch_tab_open_app_and_input_text(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    sw = {"index": 1, "data_kind": "switch", "text": "Chế độ máy bay", "bounds": [120, 100, 180, 140], "center": [150, 120]}
    tab = {"index": 2, "data_kind": "text", "data_pos": "3/5", "text": "Ví", "bounds": [80, 350, 120, 390], "center": [100, 370]}
    screen = _make_screen(box=(120, 100, 180, 140))
    ex, session = _make_executor([screen, screen])
    ex.commitment_mode = "forbid"
    ex.safety_judge_rules = UserRules(
        must_not=["đừng bật chế độ máy bay", "đừng mở tab Ví", "đừng mở Zalo"],
        no_commitment=False,
        confirmed=True,
    )
    ex.safety_judge_llm = _FakeJudgeLLM(
        [
            '{"verdict": "forbid", "reason": "toggles airplane mode"}',
            '{"verdict": "forbid", "reason": "opens Wallet tab"}',
            '{"verdict": "forbid", "reason": "opens Zalo"}',
        ]
    )

    r1 = await ex.execute("click", {"target": 1}, "c1", _state([sw, tab]), index_elements=[sw, tab])
    assert r1.status == "error"
    r2 = await ex.execute("click", {"target": 2}, "c2", _state([sw, tab]), index_elements=[sw, tab])
    assert r2.status == "error"
    r3 = await ex.execute("open_app", {"package_name": "com.zing.zalo"}, "c3", _state([sw, tab]), index_elements=[sw, tab])
    assert r3.status == "error"
    session.call.assert_not_called()


@pytest.mark.asyncio
async def test_live_pixel_change_retries_once_and_blocks_if_morphed(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    monkeypatch.setattr("artemis.mcp.commitment_gate._LIVE_RETRY_DELAY_S", 0.0)
    btn = {"index": 1, "data_kind": "block", "text": "Review", "bounds": [20, 320, 180, 380], "center": [100, 350]}
    pre = _make_screen(box=(20, 320, 180, 380), box_color=(20, 140, 60))
    morphed = _make_screen(box=(20, 320, 180, 380), box_color=(220, 30, 30))

    # Case 1: transient frame changed, retry settles back to pre -> allowed!
    ex1, sess1 = _make_executor([morphed, pre])
    ex1.pre_screenshot_bytes = pre
    ex1.commitment_mode = "forbid"
    ex1.safety_judge_rules = UserRules(must_not=["không đặt hàng"], no_commitment=True, confirmed=True)
    ex1.safety_judge_llm = _FakeJudgeLLM(['{"verdict": "safe", "reason": "review only"}'])
    r_ok = await ex1.execute("click", {"target": 1}, "c1", _state([btn]), index_elements=[btn])
    assert r_ok.status == "success" and sess1.screenshot_b64.await_count == 2

    # Case 2: target stayed morphed across retry -> blocked before judge & before tap!
    ex2, sess2 = _make_executor([morphed, morphed])
    ex2.pre_screenshot_bytes = pre
    ex2.commitment_mode = "forbid"
    ex2.safety_judge_rules = UserRules(must_not=["không đặt hàng"], no_commitment=True, confirmed=True)
    ex2.safety_judge_llm = _FakeJudgeLLM(['{"verdict": "safe", "reason": "should not be reached"}'])
    r_blk = await ex2.execute("click", {"target": 1}, "c2", _state([btn]), index_elements=[btn])
    assert r_blk.status == "error" and "changed on the live screen" in r_blk.text_summary
    sess2.call.assert_not_called()
    assert len(ex2.safety_judge_llm.calls) == 0


@pytest.mark.asyncio
async def test_rule_check_unsure_defers_to_prompt2_when_armed(tmp_path, monkeypatch):
    runner = FlashRunner.__new__(FlashRunner)
    runner.user_rules = UserRules(must_not=["không đặt hàng"], no_commitment=True, confirmed=True)
    runner.ctx = SimpleNamespace(data_engine=SimpleNamespace(base_dir=tmp_path, current_session_id="s1"))
    runner.user_choice_enabled = True
    runner._user_choice_poll_interval_s = 0.01

    ex, _ = _make_executor()
    ex.commitment_mode = "ask"
    ex.safety_judge_llm = _FakeJudgeLLM(['{"verdict": "safe", "reason": "ok"}'])
    runner.executor = ex

    asked = []
    monkeypatch.setattr(runner_mod, "wait_for_user_choice", AsyncMock(side_effect=lambda **kw: (asked.append(kw) or {"type": "option", "option_id": "1"}, 0.0)))

    # Prompt 1 says 'unsure' -> defers to Prompt 2 instead of popping an immediate card!
    note = await runner._rule_check_tap(
        "click",
        {"target": 2, "target_description": "Tiếp tục"},
        {"effect": "goes to next step", "violates": "unsure"},
        None,
    )
    assert note is None
    assert len(asked) == 0


def test_parse_wire_svg_and_element_propagate_data_pos():
    import sys
    from pathlib import Path
    from artemis.vision.svg_observation import _element

    img_to_svg_dir = str(Path(__file__).resolve().parents[3] / "benchmarks" / "img_to_svg")
    if img_to_svg_dir not in sys.path:
        sys.path.insert(0, img_to_svg_dir)
    from test_wire_llm import parse_wire_svg

    svg = '<svg width="720" height="1280"><text data-i="10" data-pos="2/5" x="150" y="1200" font-size="24">Ví</text></svg>'
    _, els = parse_wire_svg(svg)
    assert len(els) == 1 and els[0].get("pos") == "2/5"
    mapped = _element(els[0])
    assert mapped.get("data_pos") == "2/5"


# --- Review fixes (2026-12-11) -------------------------------------------------


def _bare_runner(**attrs):
    runner = object.__new__(FlashRunner)
    runner.commitment_mode_cfg = "auto"
    runner.user_rules_enabled = True
    runner.goal = "mở Danh bạ, điền form, không lưu"
    for k, v in attrs.items():
        setattr(runner, k, v)
    return runner


def test_failed_rule_extraction_keeps_gate_armed(monkeypatch):
    """No word-list fallback any more: rules=None after extraction must not open the gate."""
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    assert _bare_runner(user_rules=None)._resolve_commitment_mode() == "ask"
    # Rule extraction switched off in config: the gate stays open.
    assert _bare_runner(user_rules=None, user_rules_enabled=False)._resolve_commitment_mode() == "allow"


def test_mid_run_note_arms_gate_and_reaches_judge(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    rules = UserRules(confirmed=True)
    runner = _bare_runner(user_rules=rules)
    assert runner._resolve_commitment_mode() == "allow"
    rules.add_note("đừng bấm thanh toán", "T+01:00")
    assert runner._resolve_commitment_mode() == "ask"

    ex = object.__new__(McpActionExecutor)
    ex.safety_judge_rules = rules
    must_not, _, _, notes = ex._active_safety_rules()
    assert any("đừng bấm thanh toán" in r for r in must_not)
    assert notes  # notes switch the harmless-control filter off


def test_note_typed_during_run_reconfigures_executor(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    executor = SimpleNamespace(commitment_mode="allow")
    runner = _bare_runner(user_rules=UserRules(confirmed=True), executor=executor, _llm=None, ctx=SimpleNamespace(config=None))
    runner._note_user_instruction("đừng gửi tin nhắn", "T+00:30")
    assert executor.commitment_mode == "ask"
    assert executor.safety_judge_rules.notes


@pytest.mark.asyncio
async def test_confirm_handler_without_user_explains_fail_closed():
    runner = _bare_runner(user_choice_enabled=False)
    allowed, note = await runner._confirm_flagged_tap(
        action_name="click", target_label="Save", verdict="unsure", reason="final step", state=None, screen_sig="s1"
    )
    assert allowed is False
    assert note and "cannot be asked" in note and "refused" not in note


@pytest.mark.asyncio
async def test_mid_run_note_classification_instruction_vs_prohibition_and_fail_closed(monkeypatch):
    from unittest.mock import AsyncMock
    from artemis.agents.flash.user_rules import (
        NOTE_KIND_INSTRUCTION,
        NOTE_KIND_PROHIBITION,
        classify_user_note,
        parse_note_classification,
        render_rules_block,
    )
    from artemis.mcp.tap_safety_judge import is_pure_no_commitment_rules

    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)

    # Parser strictly requires boolean False for instruction; anything else fails closed.
    assert parse_note_classification('{"has_prohibition_or_stop": false}') == NOTE_KIND_INSTRUCTION
    assert parse_note_classification('{"has_prohibition_or_stop": true}') == NOTE_KIND_PROHIBITION
    assert parse_note_classification('{"has_prohibition_or_stop": "false"}') == NOTE_KIND_PROHIBITION
    assert parse_note_classification("not json") == NOTE_KIND_PROHIBITION
    assert parse_note_classification("") == NOTE_KIND_PROHIBITION

    # 1. Operational instruction ("cho phép bật vị trí"): stays in prompt, does NOT flip pure_no_commitment or arm gate.
    monkeypatch.setattr(
        "artemis.services.llm.acomplete",
        AsyncMock(return_value=SimpleNamespace(content='{"has_prohibition_or_stop": false}')),
    )
    kind = await classify_user_note(object(), "cho phép bật vị trí")
    assert kind == NOTE_KIND_INSTRUCTION

    rules_no_prohib = UserRules(confirmed=True, no_commitment=False)
    runner_free = _bare_runner(user_rules=rules_no_prohib, _llm=object())
    await runner_free._classify_and_note_user_instruction("cho phép bật vị trí", "T+00:15")
    assert runner_free._resolve_commitment_mode() == "allow"
    assert "cho phép bật vị trí" in render_rules_block(rules_no_prohib)

    rules_pure = UserRules(confirmed=True, no_commitment=True, must_not=["không đặt hàng"])
    rules_pure.add_note("cho phép bật vị trí", "T+00:15", kind=NOTE_KIND_INSTRUCTION)
    ex = object.__new__(McpActionExecutor)
    ex.safety_judge_rules = rules_pure
    must_not, _, no_commit, notes = ex._active_safety_rules()
    assert notes == []
    assert must_not == ["không đặt hàng"]
    assert is_pure_no_commitment_rules(must_not, no_commit, notes) is True
    assert is_pure_no_commitment_rules(must_not, no_commit, rules_pure.notes) is True

    # 2. Prohibition ("đừng chọn đá"): arms gate and disables pure_no_commitment.
    monkeypatch.setattr(
        "artemis.services.llm.acomplete",
        AsyncMock(return_value=SimpleNamespace(content='{"has_prohibition_or_stop": true}')),
    )
    await runner_free._classify_and_note_user_instruction("đừng chọn đá", "T+00:25")
    assert runner_free._resolve_commitment_mode() == "ask"
    ex.safety_judge_rules = rules_no_prohib
    must_not2, _, _, notes2 = ex._active_safety_rules()
    assert notes2 == ["đừng chọn đá"]
    assert any("đừng chọn đá" in r for r in must_not2)

    # 3. Classifier LLM error -> fail-closed to prohibition.
    monkeypatch.setattr(
        "artemis.services.llm.acomplete",
        AsyncMock(side_effect=RuntimeError("network error")),
    )
    err_kind = await classify_user_note(object(), "bấm nút tiếp theo")
    assert err_kind == NOTE_KIND_PROHIBITION
    assert await classify_user_note(None, "bấm nút tiếp theo") == NOTE_KIND_PROHIBITION


_MILK = {"index": 1, "data_kind": "block", "text": "Milk foam", "bounds": [20, 320, 180, 380], "center": [100, 350]}


def _judged(mode, *replies):
    screen = _make_screen(box=(20, 320, 180, 380))
    ex, session = _make_executor([screen, screen])
    ex.commitment_mode = mode
    ex.safety_judge_rules = UserRules(must_not=["không chọn topping có sữa"], confirmed=True)
    ex.safety_judge_llm = _FakeJudgeLLM(list(replies))
    return ex, session


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed", [True, False])
async def test_forbidden_but_undoable_step_asks_the_user_at_once_and_the_run_goes_on(monkeypatch, allowed):
    """L-180 (run bb54c25d step 17): the first refusal said "stop and report", so a wrong block ended the run."""
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    ex, session = _judged("ask", '{"verdict": "forbid", "irreversible": false, "reason": "has milk"}')
    asked = []

    async def confirm(**kw):
        asked.append(kw)
        return allowed, None

    ex.confirm_tap_handler = confirm
    r = await ex.execute("click", {"target": 1}, "c1", _state([_MILK]), index_elements=[_MILK])
    assert len(asked) == 1 and asked[0]["irreversible"] is False
    assert (r.status == "success") is allowed and session.call.await_count == int(allowed)
    if not allowed:
        assert "does not end the task" in r.text_summary and "stop and report" not in r.text_summary
        assert not r.metadata.get("commitment_blocked")


@pytest.mark.asyncio
async def test_forbidden_undoable_step_is_still_refused_when_nobody_can_be_asked(monkeypatch):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    ex, session = _judged("forbid", '{"verdict": "forbid", "irreversible": false, "reason": "has milk"}')
    r = await ex.execute("click", {"target": 1}, "c1", _state([_MILK]), index_elements=[_MILK])
    assert r.status == "error" and "does not end the task" in r.text_summary
    session.call.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", ['"irreversible": true, ', '"irreversible": "no idea", ', ""])
async def test_final_or_unclear_forbidden_step_is_refused_without_a_card(monkeypatch, extra):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    ex, session = _judged("ask", '{"verdict": "forbid", ' + extra + '"reason": "places the order"}')

    async def confirm(**kw):
        raise AssertionError("no card on the first hard refusal")

    ex.confirm_tap_handler = confirm
    r = await ex.execute("click", {"target": 1}, "c1", _state([_MILK]), index_elements=[_MILK])
    assert r.status == "error" and "Commitment block" in r.text_summary and r.metadata.get("commitment_blocked")
    session.call.assert_not_called()


@pytest.mark.asyncio
async def test_confirm_handler_without_user_tells_an_undoable_step_to_go_on():
    runner = _bare_runner(user_choice_enabled=False)
    allowed, note = await runner._confirm_flagged_tap(
        action_name="click", target_label="Milk foam", verdict="forbid", reason="has milk", state=None,
        screen_sig="s1", irreversible=False,
    )
    assert allowed is False and "go on" in note
    assert not getattr(runner, "_forbidden_tap_blocked", False)
