# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Offline unit tests for KE_HOACH_CONTEXT_FLASH (P0, P1, P2, P3, P5)."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
import pytest

from artemis.agents.flash.history_context import (
    PrefixStabilityTracker,
    ScreenMemoryTracker,
    build_frozen_history_observation,
    compact_frozen_history_if_needed,
    detect_situational_tail_hints,
    enrich_tool_outcome,
    estimate_message_tokens,
    extract_screen_identity,
    measure_system_and_tools_tokens,
    serialize_message_for_cache_probe,
)
from artemis.agents.flash.runner import FlashRunner
from artemis.config.agent import FlashHistoryConfig, FlashProfileConfig
from artemis.memory.transcript import TranscriptLedger


def _b64_bytes(tag: bytes) -> str:
    return base64.b64encode(b"FAKEJPEG:" + tag).decode("utf-8")


# ---------------------------------------------------------------------------
# P0: Prefix stability probe + token breakdown + offline Ollama /api/chat probe
# ---------------------------------------------------------------------------


def test_prefix_stability_tracker_detects_appends_and_image_mutations():
    tracker = PrefixStabilityTracker()
    sys_msg = SystemMessage(content="System prompt")
    obs1 = HumanMessage(
        content=[
            {"type": "text", "text": "# STEP 1"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_b64_bytes(b'img1')}"}},
        ]
    )
    r1 = tracker.check([sys_msg, obs1])
    assert r1.status == "initial"

    # Appending AI + Tool + new obs keeps prefix 100% stable.
    ai1 = AIMessage(content="tapping", tool_calls=[{"name": "click", "args": {"target": 1}, "id": "c1", "type": "tool_call"}])
    tm1 = ToolMessage(
        tool_call_id="c1",
        name="get_step_screenshot",
        content=[{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_b64_bytes(b'step1')}"}}],
    )
    obs2 = HumanMessage(content=[{"type": "text", "text": "# CURRENT"}])
    r2 = tracker.check([sys_msg, obs1, ai1, tm1, obs2])
    assert r2.status == "appended_only"
    assert r2.stable_msgs == 2
    assert r2.first_diff_idx is None

    # Mutating an image inside an earlier ToolMessage must break prefix at idx=3.
    tm1_mutated = ToolMessage(
        tool_call_id="c1",
        name="get_step_screenshot",
        content=[{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_b64_bytes(b'step1_DIFF')}"}}],
    )
    r3 = tracker.check([sys_msg, obs1, ai1, tm1_mutated, obs2])
    assert r3.status == "prefix_broken"
    assert r3.first_diff_idx == 3
    assert r3.first_diff_role == "tool"


def test_measure_system_and_tools_tokens_reports_separate_estimates():
    stats = measure_system_and_tools_tokens(
        "A" * 400,
        [{"name": "click", "description": "Tap element", "parameters": {"type": "object"}}],
    )
    assert stats["system_tokens_est"] == 100
    assert stats["tools_count"] == 1
    assert stats["tools_tokens_est"] > 0
    assert stats["static_prefix_tokens_est"] == stats["system_tokens_est"] + stats["tools_tokens_est"]


def test_offline_probe_prefix_cache_scrub_vs_frozen():
    from scripts.probe_prefix_cache import build_turn_prompts_from_steps, run_probe

    steps = []
    for i in range(1, 11):
        steps.append(
            {
                "step_number": i,
                "step_id": f"s-{i}",
                "_pre_b64": _b64_bytes(f"frame_{i}".encode()),
                "operator_raw_thinking": f"Step {i} thought",
                "action_taken": {"action": "click", "args": {"target": 1, "target_description": f"Btn {i}"}},
                "last_execution_result": {"result": "Tapped at [100, 200]"},
            }
        )

    captured_payloads = []

    def fake_post(base_url, payload):
        captured_payloads.append(payload)
        return {
            "prompt_eval_count": 250 + len(payload["messages"]) * 20,
            "prompt_eval_duration": 50_000_000,
            "eval_count": 30,
            "total_duration": 100_000_000,
        }

    scrub_prompts = build_turn_prompts_from_steps(
        steps, mode="scrub", image_scrub_depth=3, image_scrub_depth_relaxed=6
    )
    frozen_prompts = build_turn_prompts_from_steps(steps, mode="frozen")

    scrub_rows = run_probe(scrub_prompts, mode="scrub", model="qwen3-vl:8b-32k", base_url="http://mock", post_fn=fake_post)
    frozen_rows = run_probe(frozen_prompts, mode="frozen", model="qwen3-vl:8b-32k", base_url="http://mock", post_fn=fake_post)

    # Under scrub, XML scrub breaks prefix on turn 2 and image scrub breaks at depth 6.
    assert any(r.prefix_status == "prefix_broken" for r in scrub_rows[1:])
    # Under frozen, every turn after turn 1 is strictly append-only.
    assert all(r.prefix_status == "appended_only" for r in frozen_rows[1:])
    # Tools schema is always included in Ollama /api/chat payload.
    assert len(captured_payloads) == 20
    assert "tools" in captured_payloads[0] and captured_payloads[0]["options"]["num_ctx"] == 32768


# ---------------------------------------------------------------------------
# P1: Screen identity, real element labels, frozen ledger staging & invariants
# ---------------------------------------------------------------------------


def test_extract_screen_identity_skips_systemui_and_edit_fields():
    elements = [
        {"package": "com.android.systemui", "text": "12:30", "bounds": [20, 10, 200, 40], "clickable": False},
        {"package": "com.google.android.contacts", "text": "Create contact", "bounds": [120, 80, 500, 140], "clickable": False},
        {"package": "com.google.android.contacts", "text": "Search", "bounds": [120, 150, 900, 210], "editable": True, "class": "android.widget.EditText"},
    ]
    title, pkg = extract_screen_identity({"elements": elements, "width": 1000, "height": 1000})
    assert title == "Create contact"
    assert pkg == "com.google.android.contacts"

    # Clickable navigation icon ("Navigate up") or ImageButton must NEVER become the title.
    no_title_els = [
        {
            "package": "com.google.android.contacts",
            "text": "",
            "content-desc": "Navigate up",
            "class": "android.widget.ImageButton",
            "bounds": [0, 72, 140, 200],
            "clickable": True,
        },
        {"package": "com.google.android.contacts", "text": "", "bounds": [0, 80, 1000, 900], "clickable": False},
    ]
    t2, p2 = extract_screen_identity(None, no_title_els)
    assert t2 == ""
    assert p2 == "com.google.android.contacts"


def test_enrich_tool_outcome_adds_real_labels_and_transitions():
    els_before = [
        {"text": "Name", "class": "android.widget.EditText"},
        {"text": "Save", "class": "android.widget.Button"},
        {"text": "", "class": "android.widget.ImageButton", "is_icon": True},
    ]
    els_after = [
        {"text": "Nhu Ton", "class": "android.widget.TextView"},
        {"text": "Call", "class": "android.widget.Button"},
    ]

    msg_click = enrich_tool_outcome(
        "click",
        {"target": 2},
        "Tapped at [744, 88] (normalized).",
        target_semantics={"target_text": "Save"},
        elements_before=els_before,
        elements_after=els_after,
        pre_screen=("Create contact", "com.google.android.contacts"),
        post_screen=("Nhu Ton", "com.google.android.contacts"),
        status="success",
    )
    assert msg_click == 'Tapped "Save" [2] at [744, 88] (normalized). → screen "Nhu Ton"'

    msg_unlabeled = enrich_tool_outcome(
        "click",
        {"target": 3},
        "Tapped at [100, 100] (normalized). (no visible change)",
        target_semantics={},
        elements_before=els_before,
        elements_after=els_before,
        pre_screen=("Settings", "com.android.settings"),
        post_screen=("Settings", "com.android.settings"),
        status="success",
    )
    assert msg_unlabeled == "Tapped (icon) [3] at [100, 100] (normalized). (no visible change)"

    msg_input = enrich_tool_outcome(
        "input_text",
        {"target": 1, "text": "Nhu"},
        "Typed 'Nhu' at [300, 400] (normalized).",
        target_semantics={"target_text": "Name"},
        elements_before=els_before,
        status="success",
    )
    assert msg_input == 'Typed \'Nhu\' into "Name" [1] at [300, 400] (normalized).'


def test_transcript_ledger_frozen_mode_handles_multi_message_tail_and_preserves_refs():
    ledger = TranscriptLedger(frozen_history=True)
    ledger.set_static_prefix([SystemMessage(content="SYS")])

    tail1 = HumanMessage(content=[{"type": "text", "text": "# CURRENT OBSERVATION\n--- Current Screenshot ---"}])
    tail2 = HumanMessage(content=[{"type": "text", "text": "Extra notice tail"}])
    hist_obs = build_frozen_history_observation(1, "T+00:05", "Contacts", "com.android.contacts")

    ai = AIMessage(content="open", tool_calls=[{"name": "click", "args": {"target": 1}, "id": "tc1", "type": "tool_call"}])
    tm = ToolMessage(tool_call_id="tc1", name="click", content='Tapped "Add" [1] at [500, 500]')

    # Multi-message tail before AIMessage must all be replaced cleanly while keeping ai & tm by identity.
    ledger.stage_turn([tail1, tail2, ai, tm], history_observation=hist_obs)
    ledger.commit_staged(step_key="step-1")

    rendered_h = ledger.rendered_history_messages()
    assert rendered_h[0].content == "SYS"
    assert rendered_h[1] is hist_obs
    assert rendered_h[2] is ai
    assert rendered_h[3] is tm
    assert not ledger._compressor._tracked  # scrub edge never runs in frozen mode


def test_flash_runner_frozen_mode_prefix_invariant_across_special_branches(tmp_path, monkeypatch):
    """Full offline reactive-loop test covering: success, no-effect, burst,
    look_at_screen, silent turn, user guidance, autopilot notice, and completion."""
    from artemis.agents.flash import runner as runner_mod

    # Ensure frozen config is active for this test run.
    runner_mod_cfg = FlashProfileConfig(
        history=FlashHistoryConfig(mode="frozen", budget_tokens=50000),
        element_list="compact",
    )

    monkeypatch.setattr(
        runner_mod,
        "load_agent_config",
        lambda: SimpleNamespace(
            flash=runner_mod_cfg,
            memory=SimpleNamespace(
                runtime=SimpleNamespace(retry_limit=1, max_concurrency=1, flush_timeout_s=5.0),
                transcript=SimpleNamespace(
                    image_scrub_depth=3,
                    pending_grace_steps=3,
                    xml_scrub_depth=1,
                    image_scrub_depth_relaxed=6,
                    context_budget_tokens=80000,
                    start_ratio=0.35,
                ),
                chunking=None,
            ),
        ),
    )

    fake_elements_a = [
        {"text": "Contacts", "center": [200, 100], "bounds": [100, 70, 500, 130], "package": "com.contacts", "clickable": False},
        {"text": "Create", "center": [500, 800], "bounds": [400, 760, 600, 840], "package": "com.contacts", "clickable": True},
        {"text": "DisabledBtn", "center": [500, 900], "bounds": [400, 860, 600, 940], "package": "com.contacts", "clickable": True},
    ]
    fake_elements_b = [
        {"text": "New Contact", "center": [200, 100], "bounds": [100, 70, 500, 130], "package": "com.contacts", "clickable": False},
        {"text": "Save", "center": [800, 100], "bounds": [700, 70, 900, 130], "package": "com.contacts", "clickable": True},
    ]

    async def fake_capture(ctx, state, controller, skip_settling=False):
        state.indexed_elements = list(fake_elements_a)
        state.indexed_points = [el["center"] for el in fake_elements_a]
        state.screen_scrollable = False
        ctx.last_raw_observation = {"elements": list(fake_elements_a), "width": 1000, "height": 1000}
        return None, b"FAKEJPEG_INIT", '[1] "Contacts"\n[2] "Create"\n[3] "DisabledBtn"'

    monkeypatch.setattr(runner_mod, "capture_screenshot_and_parse_ui", fake_capture)
    monkeypatch.setattr(runner_mod, "UnifiedMobileController", lambda ctx: MagicMock())

    ctx = MagicMock()
    ctx.agent_config = None
    ctx.execution_setup = SimpleNamespace(video_recording_tools_enabled=False)
    ctx.data_engine = SimpleNamespace(
        base_dir=tmp_path,
        current_session_id="sess-frozen",
        current_step_id="step-0",
        session_start_time=None,
        allocate_step_id=lambda: "step-alloc",
        record_step=lambda **kw: "step-rec",
        record_trace=lambda **kw: None,
    )

    runner = FlashRunner(ctx, "Create contact")

    # Fake executor responding deterministically per tool call.
    call_idx = 0

    async def fake_execute(name, args, tc_id, state, index_elements=None, skip_observe=False, verify_live_target=False):
        nonlocal call_idx
        call_idx += 1
        if name == "click" and args.get("target") == 3:
            return SimpleNamespace(
                status="success",
                text_summary="Tapped at [500, 900] (normalized). (no visible change)",
                screenshot_bytes=b"FAKEJPEG_INIT",
                ui_elements_text='[1] "Contacts"\n[2] "Create"\n[3] "DisabledBtn"',
                metadata={"no_effect": True, "ineffective_tap": True, "target_semantics": {"target_text": "DisabledBtn"}},
            )
        state.indexed_elements = list(fake_elements_b)
        state.indexed_points = [el["center"] for el in fake_elements_b]
        ctx.last_raw_observation = {"elements": list(fake_elements_b), "width": 1000, "height": 1000}
        return SimpleNamespace(
            status="success",
            text_summary="Tapped at [500, 800] (normalized).",
            screenshot_bytes=b"FAKEJPEG_B",
            ui_elements_text='[1] "New Contact"\n[2] "Save"',
            metadata={"no_effect": False, "ineffective_tap": False, "target_semantics": {"target_text": "Create"}},
        )

    runner.executor.execute = fake_execute

    # Scripted replies covering: (1) no-effect tap, (2) silent turn, (3) look_at_screen, (4) burst click + wait, (5) completed.
    scripted = [
        AIMessage(content="try disabled", tool_calls=[{"name": "click", "args": {"target": 3}, "id": "t1", "type": "tool_call"}]),
        AIMessage(content=""),  # silent turn -> triggers _NO_TOOL_CALL_NOTICE on next tail
        AIMessage(content="check screen", tool_calls=[{"name": "look_at_screen", "args": {}, "id": "t3", "type": "tool_call"}]),
        AIMessage(
            content="open and save",
            tool_calls=[
                {"name": "click", "args": {"target": 2}, "id": "t4a", "type": "tool_call"},
                {"name": "click", "args": {"target": 2}, "id": "t4b", "type": "tool_call"},
            ],
        ),
        AIMessage(
            content="done",
            tool_calls=[{"name": "report_task_status", "args": {"status": "completed", "explanation": "Done"}, "id": "t5", "type": "tool_call"}],
        ),
    ]

    recorded_prompts: list[list] = []
    prefix_statuses: list[str] = []
    # Inject a user guidance file right before turn 2 so its body persists in history.
    guidance_file = tmp_path / "injected_instruction.json"

    async def fake_invoke(llm, tools, messages):
        recorded_prompts.append(list(messages))
        if getattr(runner, "_turn_prefix_check", None) is not None:
            prefix_statuses.append(runner._turn_prefix_check.status)
        idx = len(recorded_prompts) - 1
        if idx == 0:
            guidance_file.write_text('{"instruction": "Use phone 0912345678"}', encoding="utf-8")
        return scripted[idx]

    runner._invoke_model = fake_invoke
    runner._init_llm = lambda: MagicMock()

    state = SimpleNamespace(
        indexed_elements=list(fake_elements_a),
        indexed_points=[el["center"] for el in fake_elements_a],
        screen_scrollable=False,
        latest_screenshot=None,
    )

    result = asyncio.run(runner.run(state))
    assert result["status"] == "completed"
    assert len(recorded_prompts) == 5
    # Bug #1 regression check: runner's own PrefixStabilityTracker checks messages[:turn_base],
    # so Turn 1 is "initial" and Turns 2..5 MUST all report "appended_only" (never "prefix_broken").
    assert prefix_statuses[0] == "initial"
    assert all(st == "appended_only" for st in prefix_statuses[1:]), f"Got statuses: {prefix_statuses}"

    # Verify strict prefix invariant (S + H of turn n is byte-identical prefix of turn n+1)
    # and ensure NO images or UI lists ever enter H.
    for i in range(len(recorded_prompts) - 1):
        prev_prefix = [serialize_message_for_cache_probe(m) for m in recorded_prompts[i][:-1]]
        curr_prefix = [serialize_message_for_cache_probe(m) for m in recorded_prompts[i + 1][: len(prev_prefix)]]
        assert curr_prefix == prev_prefix, f"Prefix broke between turn {i+1} and turn {i+2}"

    final_history = recorded_prompts[-1][1:-1]  # H without S and without Tail
    for msg in final_history:
        text = str(getattr(msg, "content", ""))
        assert "--- Visible UI Elements ---" not in text
        assert "--- Current Screenshot ---" not in text
        if isinstance(msg.content, list):
            assert all(b.get("type") not in ("image_url", "image") for b in msg.content if isinstance(b, dict))

    # User guidance body persisted into frozen history H, and real element label appeared in ToolMessage.
    joined_hist = "\n".join(str(m.content) for m in final_history)
    assert "Use phone 0912345678" in joined_hist
    assert '"DisabledBtn" [3]' in joined_hist
    assert '"Create" [2]' in joined_hist


# ---------------------------------------------------------------------------
# P2: ScreenMemoryTracker (A -> B -> Back -> A persistence)
# ---------------------------------------------------------------------------


def test_screen_memory_persists_across_a_b_back_a():
    mem = ScreenMemoryTracker()
    screen_a = {"elements": [{"text": "Screen A", "package": "com.app", "center": [100, 100], "bounds": [0, 0, 200, 200]}]}
    screen_b = {"elements": [{"text": "Screen B", "package": "com.app", "center": [100, 100], "bounds": [0, 0, 200, 200]}]}
    screen_c = {"elements": [{"text": "Screen C", "package": "com.app", "center": [100, 100], "bounds": [0, 0, 200, 200]}]}

    # 1. Tap button on A with no effect.
    mem.note_action_outcome(
        "click",
        {"target": 1},
        pre_raw=screen_a,
        post_raw=screen_a,
        pre_elements=screen_a["elements"],
        post_elements=screen_a["elements"],
        target_semantics={"target_text": "BrokenBtn"},
        no_effect=True,
        ineffective_tap=True,
    )
    # 2. Tap link on A -> goes to B.
    mem.note_action_outcome(
        "click",
        {"target": 1},
        pre_raw=screen_a,
        post_raw=screen_b,
        pre_elements=screen_a["elements"],
        post_elements=screen_b["elements"],
        target_semantics={"target_text": "DeadLink"},
        no_effect=False,
        ineffective_tap=False,
    )
    # Screen B has no failed actions yet.
    assert mem.format_tail_notice(screen_b) is None

    # 3. Press BACK on B -> returns to A.
    mem.note_action_outcome(
        "press_key",
        {"key": "BACK"},
        pre_raw=screen_b,
        post_raw=screen_a,
        pre_elements=screen_b["elements"],
        post_elements=screen_a["elements"],
        target_semantics=None,
        no_effect=False,
        ineffective_tap=False,
    )

    notice_a = mem.format_tail_notice(screen_a)
    assert notice_a is not None
    assert 'click "BrokenBtn" [1]' in notice_a
    assert 'click "DeadLink" (dead end, went Back)' in notice_a
    # Unrelated screen C stays clean.
    assert mem.format_tail_notice(screen_c) is None


# ---------------------------------------------------------------------------
# P3: Deterministic 80-turn history budget compaction
# ---------------------------------------------------------------------------


def test_frozen_history_80_turns_stays_under_budget_and_slides_only_on_compaction():
    ledger = TranscriptLedger(frozen_history=True)
    ledger.set_static_prefix([SystemMessage(content="SYS")])
    tracker = PrefixStabilityTracker()
    budget = 1600
    compactions = 0
    prefix_slides = 0

    for step in range(1, 81):
        if compact_frozen_history_if_needed(ledger, budget_tokens=budget):
            compactions += 1

        tail = HumanMessage(content=[{"type": "text", "text": f"# CURRENT OBSERVATION [T+{step:02d}:00]\n--- Current Screenshot ---"}])
        prompt = ledger.render([tail])

        # Verify total frozen history H + tail stays bounded cleanly.
        h_tokens = estimate_message_tokens(ledger.rendered_history_messages())
        assert h_tokens <= budget + 600  # allows current half before next compaction

        chk = tracker.check(prompt[:-1])  # S + H prefix check
        if chk.status == "prefix_broken":
            prefix_slides += 1

        from artemis.agents.operator.prompts import render_user_instruction

        hist_obs = build_frozen_history_observation(
            step,
            f"T+{step:02d}:00",
            "Settings",
            "com.android.settings",
            extra_lines=[render_user_instruction("Keep Wi-Fi on", offset_label=f"T+{step:02d}:00")]
            if step == 3
            else None,
        )
        ai = AIMessage(
            content=f"step {step} reasoning about tapping item {step}",
            tool_calls=[{"name": "click", "args": {"target": 1}, "id": f"c_{step}", "type": "tool_call"}],
        )
        tm = ToolMessage(tool_call_id=f"c_{step}", name="click", content=f'Tapped "Item {step}" [1] at [500, 500]')
        ledger.stage_turn([tail, ai, tm], history_observation=hist_obs)
        ledger.commit_staged(step_key=f"k_{step}")

    assert compactions >= 1
    assert prefix_slides == compactions
    # Preserved instruction from step 3 survives inside compacted frozen blocks.
    frozen_text = "\n".join(str(b.content) for b in ledger.frozen_blocks)
    assert "Keep Wi-Fi on" in frozen_text


# ---------------------------------------------------------------------------
# P5: Recall tool static omission + situational tail hints + Pro isolation
# ---------------------------------------------------------------------------


def test_recall_tools_can_be_omitted_statically_and_situational_hints_match_ui(monkeypatch):
    from artemis.agents.flash import runner as runner_mod

    cfg = FlashProfileConfig(
        history=FlashHistoryConfig(
            mode="frozen",
            include_recall_tools=False,
            situational_hints_in_tail=True,
        )
    )
    monkeypatch.setattr(
        runner_mod,
        "load_agent_config",
        lambda: SimpleNamespace(
            flash=cfg,
            memory=SimpleNamespace(
                runtime=SimpleNamespace(retry_limit=1, max_concurrency=1, flush_timeout_s=3.0),
                transcript=SimpleNamespace(),
                chunking=None,
            ),
        ),
    )
    monkeypatch.setattr(runner_mod, "UnifiedMobileController", lambda ctx: MagicMock())

    ctx = MagicMock()
    ctx.agent_config = None
    ctx.execution_setup = SimpleNamespace(video_recording_tools_enabled=False)
    ctx.data_engine = SimpleNamespace(base_dir=Path("/tmp"), current_session_id="s1")

    runner = FlashRunner(ctx, "Test goal")
    tool_names = {t.name for t in runner._get_tools()}
    assert "search_history" not in tool_names
    assert "replay_steps" not in tool_names
    assert "get_step_screenshot" not in tool_names

    sys_prompt = runner._render_system_prompt(runner._get_tools())
    # Section 3 in frozen mode documents # STEP, [Compressed history], ○ ring, crop & tried notices.
    assert '# STEP n [T+mm:ss] screen: "<title>"' in sys_prompt
    assert "[Compressed history]" in sys_prompt
    assert "Marked ○" not in sys_prompt  # SVG-only prompt: no screenshot marks or crops
    assert "Previous Screenshot Crop" not in sys_prompt
    assert "[Already tried on this screen" in sys_prompt
    assert "Action Execution Result" in sys_prompt
    assert "--- Historical Visual Transition ---" not in sys_prompt
    assert "[Era N |" not in sys_prompt
    # Transient UI / click_sequence and In-feed ads ALWAYS remain in system prompt; only Chat & messaging toggles.
    assert "Time-Sensitive Tasks & Transient UI" in sys_prompt
    assert "In-Feed Ads & Fake Close Buttons" in sys_prompt
    assert "Chat & messaging" not in sys_prompt

    from artemis.agents.operator.prompts import render_user_instruction

    # Strictly structural match: single bottom composer (cy >= 720) with >=2 content nodes above + right button.
    hints = detect_situational_tail_hints(
        [
            {"text": "Hello", "bounds": [40, 200, 500, 260], "clickable": False},
            {"text": "Hi there", "bounds": [400, 300, 900, 360], "clickable": False},
            {"text": "", "editable": True, "class": "android.widget.EditText", "bounds": [30, 860, 820, 940]},
            {"text": "→", "clickable": True, "bounds": [840, 860, 960, 940]},
        ],
    )
    assert any("Bottom composer bar" in h for h in hints)
    # Multi-field form (e.g., Contacts where an EditText has an adjacent clear button) must NOT trigger!
    assert detect_situational_tail_hints(
        [
            {"text": "Title", "bounds": [40, 120, 300, 170], "clickable": False},
            {"text": "Detail", "bounds": [40, 190, 300, 230], "clickable": False},
            {"text": "First", "editable": True, "class": "android.widget.EditText", "bounds": [40, 300, 900, 370]},
            {"text": "Last", "editable": True, "class": "android.widget.EditText", "bounds": [30, 760, 820, 830]},
            {"text": "X", "clickable": True, "bounds": [840, 760, 940, 830]},
        ]
    ) == []
    # Top/mid search bar (cy < 720) must NOT trigger!
    assert detect_situational_tail_hints(
        [
            {"text": "Item", "bounds": [40, 100, 400, 150], "clickable": False},
            {"text": "Item2", "bounds": [40, 160, 400, 210], "clickable": False},
            {"text": "", "editable": True, "class": "android.widget.EditText", "bounds": [30, 520, 820, 600]},
            {"text": "Go", "clickable": True, "bounds": [840, 520, 960, 600]},
        ]
    ) == []
    del render_user_instruction


def _make_jpeg_bytes(width: int = 400, height: int = 800, rect: tuple[int, int, int, int] | None = None, color=(20, 200, 40)) -> bytes:
    import io
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (width, height), (245, 245, 245))
    if rect is not None:
        ImageDraw.Draw(img).rectangle(list(rect), fill=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def test_p2_v4_visual_hints_missed_coord_tap_and_small_pixel_diff_crop(monkeypatch, tmp_path):
    """Covers P2 v4:
    1) Coordinate tap with no effect draws hollow ring ○ at [x, y] on tail image + notice;
       index tap with no effect does NOT draw ring.
    2) Local pixel change with unchanged XML appends bbox to ToolMessage + attaches
       ephemeral pre-action crop on next tail (preserving strict S+H prefix stability);
       XML change does NOT attach crop.
    """
    import asyncio
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import FlashRunner

    cfg = FlashProfileConfig(
        history=FlashHistoryConfig(mode="frozen", visual_hints=True, visual_hint_max_area_ratio=0.15)
    )
    monkeypatch.setattr(
        runner_mod,
        "load_agent_config",
        lambda: SimpleNamespace(
            flash=cfg,
            memory=SimpleNamespace(
                runtime=SimpleNamespace(retry_limit=1, max_concurrency=1, flush_timeout_s=3.0),
                transcript=SimpleNamespace(),
                chunking=None,
            ),
        ),
    )

    img_clean = _make_jpeg_bytes(400, 800)
    # Small 40x40 colored indicator toggle inside normalized ~[500, 500, 600, 550] (tiny fraction < 15%).
    img_toggled = _make_jpeg_bytes(400, 800, rect=(200, 400, 240, 440), color=(0, 180, 0))
    elements_same = [
        {"index": 1, "text": "Options", "bounds": [100, 90, 500, 140], "center": [300, 115], "clickable": False, "package": "com.app"},
        {"index": 2, "text": "Agree", "bounds": [150, 390, 600, 450], "center": [375, 420], "clickable": True, "package": "com.app"},
    ]
    elements_next = [
        {"index": 1, "text": "DoneScreen", "bounds": [100, 90, 500, 140], "center": [300, 115], "clickable": False, "package": "com.app"},
        {"index": 2, "text": "Finish", "bounds": [150, 390, 600, 450], "center": [375, 420], "clickable": True, "package": "com.app"},
    ]

    async def fake_capture(ctx, state, controller, skip_settling=False):
        state.indexed_elements = list(elements_same)
        state.indexed_points = [el["center"] for el in elements_same]
        ctx.last_raw_observation = {"elements": list(elements_same), "width": 400, "height": 800}
        return None, img_clean, '[1] "Options"\n[2] "Agree"'

    monkeypatch.setattr(runner_mod, "capture_screenshot_and_parse_ui", fake_capture)
    monkeypatch.setattr(runner_mod, "UnifiedMobileController", lambda ctx: MagicMock())

    ctx = MagicMock()
    ctx.agent_config = None
    ctx.execution_setup = SimpleNamespace(video_recording_tools_enabled=False)
    ctx.data_engine = None

    runner = FlashRunner(ctx, "Test P2 v4")

    step_calls = 0

    async def fake_execute(name, args, tc_id, state, index_elements=None, skip_observe=False, verify_live_target=False):
        nonlocal step_calls
        step_calls += 1
        if step_calls == 1:
            # 1) Raw coordinate tap with no visible change -> should draw ring on Turn 2 tail.
            return SimpleNamespace(
                status="success",
                text_summary="Tapped at [240, 520] (normalized). (no visible change)",
                screenshot_bytes=img_clean,
                ui_elements_text='[1] "Options"\n[2] "Agree"',
                metadata={"no_effect": True},
            )
        if step_calls == 2:
            # 2) Index tap with small local pixel change while XML unchanged -> crop on Turn 3 tail!
            return SimpleNamespace(
                status="success",
                text_summary="Tapped at [375, 420] (normalized).",
                screenshot_bytes=img_toggled,
                ui_elements_text='[1] "Options"\n[2] "Agree"',
                metadata={"no_effect": False, "target_semantics": {"target_text": "Agree"}},
            )
        # 3) Index tap that changes XML -> no missed ring, no diff crop!
        state.indexed_elements = list(elements_next)
        state.indexed_points = [el["center"] for el in elements_next]
        ctx.last_raw_observation = {"elements": list(elements_next), "width": 400, "height": 800}
        return SimpleNamespace(
            status="success",
            text_summary="Tapped at [375, 420] (normalized).",
            screenshot_bytes=img_toggled,
            ui_elements_text='[1] "DoneScreen"\n[2] "Finish"',
            metadata={"no_effect": False, "target_semantics": {"target_text": "Agree"}},
        )

    runner.executor.execute = fake_execute

    scripted = [
        AIMessage(content="tap coord", tool_calls=[{"name": "click", "args": {"target": [240, 520], "target_description": "dot"}, "id": "t1", "type": "tool_call"}]),
        AIMessage(content="tap checkbox", tool_calls=[{"name": "click", "args": {"target": 2}, "id": "t2", "type": "tool_call"}]),
        AIMessage(content="next screen", tool_calls=[{"name": "click", "args": {"target": 2}, "id": "t3", "type": "tool_call"}]),
        AIMessage(content="done", tool_calls=[{"name": "report_task_status", "args": {"status": "completed", "explanation": "ok"}, "id": "t4", "type": "tool_call"}]),
    ]
    from artemis.llm.reliability import FailureCategory, LLMPermanentError

    recorded: list[list] = []
    statuses: list[str] = []
    injected_malformed = False
    reask_tail_texts: list[str] = []

    async def fake_invoke(llm, tools, messages):
        nonlocal injected_malformed
        if len(recorded) == 1 and not injected_malformed:
            # First invocation of Turn 2: capture first attempt, then raise MALFORMED_OUTPUT to force re-ask.
            injected_malformed = True
            err = LLMPermanentError(
                "bad json",
                failure=SimpleNamespace(category=FailureCategory.MALFORMED_OUTPUT, user_message="bad json", message="bad json"),
            )
            raise err
        recorded.append(list(messages))
        if len(recorded) == 2:
            reask_tail_texts.extend(
                b["text"] for b in messages[-1].content if isinstance(b, dict) and b.get("type") == "text"
            )
        if runner._turn_prefix_check is not None:
            statuses.append(runner._turn_prefix_check.status)
        return scripted[len(recorded) - 1]

    runner._invoke_model = fake_invoke
    runner._init_llm = lambda: MagicMock()

    state = SimpleNamespace(
        indexed_elements=list(elements_same),
        indexed_points=[el["center"] for el in elements_same],
        screen_scrollable=False,
        latest_screenshot=None,
    )
    res = asyncio.run(runner.run(state))
    assert res["status"] == "completed"
    assert injected_malformed is True
    assert statuses == ["initial", "appended_only", "appended_only", "appended_only"]

    # Turn 2 re-ask tail STILL keeps missed-tap notice after malformed retry!
    t2_tail = recorded[1][-1]
    t2_texts = [b["text"] for b in t2_tail.content if isinstance(b, dict) and b.get("type") == "text"]
    assert any("Marked ○ at [240, 520]" in txt for txt in t2_texts)
    assert any("Marked ○ at [240, 520]" in txt for txt in reask_tail_texts)

    # Turn 3 ToolMessage carries pixel change bbox, and Turn 3 tail has pre-action crop + NO Marked ○.
    t3_texts = [b["text"] for b in recorded[2][-1].content if isinstance(b, dict) and b.get("type") == "text"]
    t3_imgs = [b for b in recorded[2][-1].content if isinstance(b, dict) and b.get("type") == "image_url"]
    assert not any("Marked ○" in txt for txt in t3_texts)
    assert any("Previous Screenshot Crop" in txt for txt in t3_texts)
    assert len(t3_imgs) == 2  # current screenshot + pre-action diff crop
    hist_t3 = "\n".join(str(m.content) for m in recorded[2][1:-1])
    assert "pixels changed in" in hist_t3 and "element list unchanged" in hist_t3

    # Turn 4 tail (after XML changed) has ONLY 1 screenshot and NO diff crop or ring.
    t4_imgs = [b for b in recorded[3][-1].content if isinstance(b, dict) and b.get("type") == "image_url"]
    assert len(t4_imgs) == 1
    # History H in final turn never retains any crop image or tail hint.
    for msg in recorded[3][1:-1]:
        if isinstance(msg.content, list):
            assert all(b.get("type") not in ("image_url", "image") for b in msg.content if isinstance(b, dict))


def test_p3_compaction_filters_transient_human_notices_and_keeps_ai_note_excerpt():
    import io
    from PIL import Image
    from artemis.agents.flash.history_context import (
        _summarize_frozen_turn_deterministically,
        crop_changed_region_bytes,
    )
    from artemis.agents.operator.prompts import render_user_instruction

    real_user_line = render_user_instruction("Do not delete contacts", offset_label="T+01:23")
    assert real_user_line == 'User instruction (T+01:23): "Do not delete contacts"'

    hist = HumanMessage(
        content=[
            {"type": "text", "text": '# STEP 4 [T+01:25] screen: "Settings" (com.app)'},
            {"type": "text", "text": real_user_line},
            {"type": "text", "text": "[Autopilot] skipped conflicting step"},
            {"type": "text", "text": "[No tool call detected] Please pick an action"},
        ]
    )
    ai = AIMessage(
        content="Milestones: open Settings -> tap Save\nSecond line not needed",
        tool_calls=[{"name": "click", "args": {"target": 2}, "id": "c4", "type": "tool_call"}],
    )
    tm = ToolMessage(tool_call_id="c4", name="click", content='Tapped "Save" [2] at [500, 800]')
    line, preserved = _summarize_frozen_turn_deterministically([hist, ai, tm], 4)
    assert preserved == [real_user_line]
    assert "Milestones: open Settings -> tap Save" in line

    # Also verify crop_changed_region_bytes scales down proportionally to model_image.max_side.
    big_shot = _make_jpeg_bytes(1080, 2400)
    cropped = crop_changed_region_bytes(big_shot, [400, 400, 600, 600], padding_norm=0, max_side=1280)
    assert cropped is not None
    cw, ch = Image.open(io.BytesIO(cropped)).size
    # 216x480 region scaled by 1280/2400 -> ~115x256 (NOT full 216x480!).
    assert cw < 150 and ch < 300


def test_pro_transcript_ledger_default_unaffected():
    ledger = TranscriptLedger()
    assert ledger._frozen_history is False
    ledger.set_static_prefix([SystemMessage(content="PRO SYS")])
    obs1 = HumanMessage(
        content=[
            {"type": "text", "text": "# CURRENT OBSERVATION"},
            {"type": "text", "text": "--- Visible UI Elements ---\n[1] \"OK\""},
        ]
    )
    obs2 = HumanMessage(content=[{"type": "text", "text": "# CURRENT OBSERVATION 2"}])
    ledger.stage_turn([obs1, AIMessage(content="a")])
    ledger.commit_staged(step_key="s1")
    ledger.stage_turn([obs2, AIMessage(content="b")])
    ledger.commit_staged(step_key="s2")
    ledger.render([HumanMessage(content=[{"type": "text", "text": "tail"}])])
    # Pro default still scrubs old UI element lists at depth 1.
    assert "--- Visible UI Elements ---" not in str(ledger.active_messages[0].content)


def test_screen_identity_ignores_keyboard_package_and_button_labels():
    """Device run 77a686fc: an open keyboard named the screen's package and a
    pinned confirm button's label became the title. Both must be ignored."""
    app, ime = "com.example.app", "com.example.keyboard"
    els = [
        {"class": "android.widget.FrameLayout", "bounds": "[0,0][720,1280]", "package": app},
        {"text": "", "content-desc": "Navigate up", "clickable": True, "bounds": "[8,64][104,160]", "package": app},
        {"class": "android.widget.Button", "clickable": True, "bounds": "[520,70][680,150]", "package": app},
        {"text": "Confirm", "class": "android.widget.TextView", "bounds": "[540,85][660,135]", "package": app},
        {"text": "Field", "class": "android.widget.EditText", "editable": True, "bounds": "[100,400][600,470]", "package": app},
        {"class": "android.widget.FrameLayout", "bounds": "[0,800][720,1280]", "package": ime},
        {"text": "q", "clickable": True, "bounds": "[0,900][70,980]", "package": ime},
    ]
    raw = {"width": 720, "height": 1280, "elements": els}
    assert extract_screen_identity(raw) == ("", app)
    els.append({"text": "Heading", "class": "android.widget.TextView", "bounds": "[120,85][450,135]", "package": app})
    assert extract_screen_identity(raw) == ("Heading", app)


def test_screen_identity_keeps_toolbar_title_right_below_status_bar():
    """Device run 77a686fc: the toolbar title sat at top=43 (0-1000) and was dropped."""
    app = "com.example.app"
    els = [
        {"class": "android.widget.FrameLayout", "bounds": "[0,0][720,1280]", "package": app},
        {"text": "12:00", "bounds": "[20,5][120,45]", "package": "com.android.systemui"},
        {"text": "Create item", "class": "android.widget.TextView", "bounds": "[110,55][350,165]", "package": app},
    ]
    assert extract_screen_identity({"width": 720, "height": 1280, "elements": els}) == ("Create item", app)


def _png_with_box(box_px=None, size=(720, 1280)):
    import io as _io

    from PIL import Image, ImageDraw

    img = Image.new("RGB", size, "white")
    if box_px:
        ImageDraw.Draw(img).rectangle(box_px, fill="black")
    buf = _io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_pixel_change_ignores_blinking_caret_but_keeps_control_change():
    """Device run 77a686fc: an 8x41 (0-1000) text caret produced a pixel-change hint."""
    from artemis.agents.flash.history_context import compute_pixel_change_bbox

    before = _png_with_box()
    caret = _png_with_box((127, 600, 131, 650))  # ~6 px wide caret in a field
    assert compute_pixel_change_bbox(before, caret) is None

    checkbox = _png_with_box((300, 600, 340, 640))  # a toggled control
    res = compute_pixel_change_bbox(before, checkbox)
    assert res is not None
    bbox, area = res
    assert 400 <= bbox[0] <= 420 and 460 <= bbox[1] <= 475 and area < 0.01


def test_swipe_at_edge_counts_as_no_effect_and_is_remembered_per_screen():
    """Device run ad2d9dc8: three 'swipe down' at the TOP edge on the same screen never
    reached the 'Already tried' notice (only '(no visible change)' was recognized)."""
    from artemis.agents.flash.runner import _action_had_no_effect

    edge_msg = (
        "No visible change after swiping down (finger down): already at the TOP edge — "
        "content further DOWN needs direction='up'."
    )
    assert _action_had_no_effect(edge_msg, {})
    assert _action_had_no_effect("No visible change after swiping up: this screen has no scrollable container.", None)
    assert _action_had_no_effect("Tapped at [1, 2] (normalized). (no visible change)", {})
    assert _action_had_no_effect("Pressed key", {"no_effect": True})
    assert not _action_had_no_effect('Swiped up (finger up): the page moved toward its BOTTOM. New: "A".', {})

    screen = {"elements": [{"text": "Item A", "bounds": [0, 100, 1000, 200], "package": "com.example"}]}
    mem = ScreenMemoryTracker()
    mem.note_action_outcome(
        "swipe",
        {"direction": "down"},
        pre_raw=screen,
        post_raw=screen,
        pre_elements=screen["elements"],
        post_elements=screen["elements"],
        target_semantics=None,
        no_effect=_action_had_no_effect(edge_msg, {}),
        ineffective_tap=False,
    )
    notice = mem.format_tail_notice(screen)
    assert notice is not None and "swipe down" in notice
