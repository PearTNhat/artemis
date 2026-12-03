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

"""turns.jsonl: one line per Flash turn, controlled by AI I/O debug setting."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from artemis.agents.flash.runner import FlashRunner
from artemis.utils import turn_log


def _runner(tmp_path):
    runner = FlashRunner.__new__(FlashRunner)
    runner._llm = SimpleNamespace(model="gemini-3.5-flash-lite")
    runner.ctx = SimpleNamespace(data_engine=SimpleNamespace(base_dir=tmp_path))
    runner.compact_list = True
    runner.media_resolution = "low"
    runner._turn_timing = {"llm_s": 2.0, "prep_s": 0.1}
    return runner


def _response():
    return SimpleNamespace(usage_metadata={
        "input_tokens": 1000, "output_tokens": 50,
        "input_token_details": {"cache_read": 600}, "output_token_details": {"reasoning": 30},
    })


def _click_result():
    return SimpleNamespace(
        status="success", text_summary="Clicked [18] 'Pho'.",
        metadata={"code": "ok", "target_coordinates": [145, 100], "no_effect": False,
                  "timed_out": False, "action_s": 0.8, "observe_s": 0.5},
    )


def test_disabled_by_default_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_log, "is_ai_io_debug_enabled", lambda: False)
    runner = _runner(tmp_path)
    runner._start_turn_record(1, _response(), "[1] \"x\" 0,0,1,1")
    assert runner._turn_rec is None
    runner._write_turn_record(runner._turn_timing, 3.0, 0.8, 0.5)
    assert not (tmp_path / "turns.jsonl").exists()


def test_enabled_writes_one_line_per_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_log, "is_ai_io_debug_enabled", lambda: True)
    runner = _runner(tmp_path)
    runner._start_turn_record(1, _response(), "[1] \"x\" 0,0,1,1")
    runner._turn_rec["actions"].append(turn_log.action_entry("click", {"target": 18}, _click_result()))
    runner._write_turn_record(runner._turn_timing, 3.6, 0.8, 0.5)

    lines = (tmp_path / "turns.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["turn"] == 1 and rec["model"] == "gemini-3.5-flash-lite"
    assert rec["llm_s"] == 2.0 and rec["in_tok"] == 1000 and rec["cached_tok"] == 600
    assert rec["out_tok"] == 50 and rec["reasoning_tok"] == 30
    assert rec["list_format"] == "compact" and rec["media_resolution"] == "low"
    assert rec["total_s"] == 3.6 and rec["other_s"] == 0.2
    action = rec["actions"][0]
    assert action == {"tool": "click", "args": {"target": 18}, "status": "success", "code": "ok",
                      "tap_0_1000": [145, 100], "action_s": 0.8, "observe_s": 0.5,
                      "msg": "Clicked [18] 'Pho'."}
    assert runner._turn_rec is None


def test_ai_io_debug_controls_turn_log(monkeypatch):
    monkeypatch.setattr(turn_log, "is_ai_io_debug_enabled", lambda: False)
    assert not turn_log.turn_log_enabled()
    monkeypatch.setattr(turn_log, "is_ai_io_debug_enabled", lambda: True)
    assert turn_log.turn_log_enabled()


def test_long_text_is_cut_and_no_effect_is_kept():
    result = SimpleNamespace(status="success", text_summary="x" * 500,
                             metadata={"no_effect": True})
    entry = turn_log.action_entry("input_text", {"text": "y" * 400}, result)
    assert len(entry["args"]["text"]) == 161 and len(entry["msg"]) == 161
    assert entry["no_effect"] is True


def test_append_never_raises(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert turn_log.append_turn(blocker / "sub", {"turn": 1}) is None
    assert turn_log.append_turn(None, {"turn": 1}) is None


def test_final_summary_wait_caps_the_shutdown_flush(monkeypatch):
    """The step-summary flush only runs once the task is over: bounded by the Flash knob."""
    from types import SimpleNamespace

    from artemis.config.agent import FlashHistoryConfig, FlashProfileConfig, MemoryRuntimeConfig

    assert FlashProfileConfig().final_summary_wait_s == 3.0
    assert MemoryRuntimeConfig().flush_timeout_s == 30.0
    captured = {}

    class _Summarizer:
        def __init__(self, ctx, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr("artemis.agents.flash.runner.VisualStepSummarizer", _Summarizer)
    ctx = MagicMock()
    ctx.step_memory = None
    # VisualStepSummarizer only runs when Flash history mode is scrub (frozen skips it).
    ctx.agent_config = SimpleNamespace(
        flash=FlashProfileConfig(history=FlashHistoryConfig(mode="scrub")),
        user_choice_enabled=True,
    )
    runner = FlashRunner(ctx, "goal")
    assert captured["flush_timeout_s"] == min(runner.memory_runtime_cfg.flush_timeout_s, runner.final_summary_wait_s)
    assert captured["flush_timeout_s"] <= 3.0


def test_silent_turn_logged_and_carried_to_next_step(tmp_path, monkeypatch):
    """Silent turns write to turns.jsonl and carry their llm/prep time to the next step."""
    import asyncio
    from types import SimpleNamespace
    from langchain_core.messages import AIMessage

    monkeypatch.setattr(turn_log, "is_ai_io_debug_enabled", lambda: True)

    recorded_steps = []
    engine = SimpleNamespace(
        base_dir=tmp_path,
        current_session_id="sess-1",
        current_step_id=None,
        allocate_step_id=lambda: setattr(engine, "current_step_id", len(recorded_steps) + 1),
        record_step=lambda **kw: recorded_steps.append(kw) or f"step-{len(recorded_steps)}",
    )
    ctx = MagicMock()
    ctx.data_engine = engine
    ctx.step_memory = None
    ctx.transcript_ledger = None
    ctx.device = SimpleNamespace(device_width=1080, device_height=2400)

    runner = FlashRunner.__new__(FlashRunner)
    runner.ctx = ctx
    runner.goal = "test"
    runner.max_silent_turns = 5
    runner.compact_list = True
    runner.media_resolution = "low"
    runner.model_image_cfg = SimpleNamespace(max_side=768)
    runner.user_choice_enabled = False
    runner.summarizer = None
    runner.final_summary_wait_s = 1.0
    runner._llm = SimpleNamespace(model="qwen3-vl:4b-32k")
    runner.controller = MagicMock()
    runner.executor = SimpleNamespace(action_tool_names=set())
    runner.fast_burst = False

    async def _prep(state, tools_decl):
        ledger = MagicMock()
        ledger.elapsed_label.return_value = "00:00"
        ledger.render.return_value = []
        ledger.last_turn_silent = False
        return ledger, b"img", "[1] 'ok'"

    responses = [
        AIMessage(
            content="thinking without tool",
            usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
        ),
        AIMessage(
            content="",
            tool_calls=[{"id": "tc1", "name": "report_task_status", "args": {"status": "completed", "explanation": "done"}}],
            usage_metadata={"input_tokens": 120, "output_tokens": 15, "total_tokens": 135},
        ),
    ]

    async def _invoke(llm, tools, messages):
        return responses.pop(0)

    async def _no_injected(_label):
        return None, None

    async def _no_probe(*a, **kw):
        return None

    async def _noop():
        return None

    runner._prepare_conversation = _prep
    runner._read_injected_instruction = _no_injected
    runner._build_tail = lambda *a, **kw: "tail"
    runner._invoke_model = _invoke
    runner._probe_unseen_content = _no_probe
    runner._flush_history_jobs = _noop
    runner._record_llm_trace = lambda *a, **kw: None
    runner._notify_history_jobs = lambda *a, **kw: None
    runner._reset_user_choice_state = lambda: None
    runner._init_user_choice_mode_file = lambda: None

    state = SimpleNamespace(screen_scrollable=False, latest_screenshot=None)
    result = asyncio.run(runner._run_reactive_loop(state, runner._llm, [], [], None))
    assert result["status"] == "completed"

    # Both turn 1 (silent) and turn 2 (report_task_status) must appear in turns.jsonl
    lines = [json.loads(line) for line in (tmp_path / "turns.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["turn"] for r in lines] == [1, 2]
    assert lines[0].get("silent") is True
    assert lines[0]["actions"] == []
    assert "silent" not in lines[1]

    # The final step in SQLite must have both turn 2's llm_s and turn 1's silent_llm_s
    assert len(recorded_steps) == 1
    timing = recorded_steps[0]["extra_metadata"]["timing"]
    assert timing["silent_turns"] == 1
    assert timing["silent_llm_s"] >= 0.0
    assert timing["llm_s"] >= 0.0


def test_action_entry_keeps_guard_and_form_probe_metadata():
    guard = {"guard": "unasked_comparable_item", "matched_index": 14, "reason": "adjacent_row_match"}
    probe = {"scrolled": 2, "back": 2, "stop_reason": "did_not_move"}
    result = SimpleNamespace(
        status="error",
        text_summary="Tap not sent",
        metadata={"guard": guard, "form_probe": probe},
    )
    entry = turn_log.action_entry("click", {"target": 37}, result)
    assert entry["guard"] == guard
    assert entry["form_probe"] == probe
