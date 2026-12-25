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

"""Unit tests for Flash human-in-the-loop choice (P1)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_choice import (
    CHOICE_ANSWER_FILENAME,
    PENDING_CHOICE_FILENAME,
    SYSTEM_AUTO_LABEL_PICK,
    SYSTEM_AUTO_LABEL_STUCK,
    build_pending_choice_payload,
    clear_user_choice_files,
    read_pending_choice,
    wait_for_user_choice,
    write_choice_answer,
    write_user_choice_mode,
)
from artemis.agents.validator.tool_declarations import ToolExecutionResult
from artemis.config import AgentGlobalConfig, FlashUserChoiceConfig, load_agent_config
from artemis.context import ArtemisContext
from artemis.data_engine.engine import DataEngine
from artemis.graph.state import State
from artemis.memory.chunking import build_action_ledger
from artemis.runtime import trace_store
from artemis.sdk.builders.agent_config_builder import AgentConfigBuilder


def _make_context(tmp_path: Path | None = None, *, user_choice_enabled: bool = True) -> Mock:
    ctx = Mock(spec=ArtemisContext)
    ctx.llm_config = Mock()
    mock_llm_cfg = Mock()
    mock_llm_cfg.model = "gemini-2.5-flash"
    mock_llm_cfg.temperature = 0.1
    ctx.llm_config.get_agent.return_value = mock_llm_cfg
    ctx.device = Mock()
    ctx.device.device_width = 1080
    ctx.device.device_height = 2400
    ctx.adb_client = None
    ctx.driver = Mock()
    ctx.actuator = None
    ctx.step_memory = None
    ctx.execution_setup = None
    ctx.user_choice_enabled = user_choice_enabled
    ctx.ask_on_choice = None
    ctx.ask_when_stuck = None
    ctx.agent_config = None
    if tmp_path is not None:
        engine = Mock()
        engine.base_dir = tmp_path
        engine.current_session_id = "sess-test-1"
        engine.current_step_id = 1
        engine.session_start_time = 1000.0
        engine._published = []
        engine._publish = lambda evt, data: engine._published.append((evt, data))
        engine.allocate_step_id = lambda: 1
        engine._recorded_steps = []

        def _record_step(**kwargs):
            step_id = len(engine._recorded_steps) + 1
            engine._recorded_steps.append({"step_number": step_id, "timestamp": 1001.0, **kwargs})
            return step_id

        engine.record_step = _record_step
        engine.record_trace = Mock()
        ctx.data_engine = engine
    else:
        ctx.data_engine = None
    return ctx


# ---------------------------------------------------------------------------
# P1.1 Config tests
# ---------------------------------------------------------------------------


def test_config_backward_compatibility_and_jsonc_files():
    old_cfg = AgentGlobalConfig.model_validate({"flash": {"max_turns": 10}})
    assert old_cfg.flash.user_choice == FlashUserChoiceConfig()
    assert old_cfg.flash.user_choice.enabled is True
    assert old_cfg.flash.user_choice.ask_on_choice is True
    assert old_cfg.flash.user_choice.ask_when_stuck is True
    assert old_cfg.flash.user_choice.stuck_after_no_progress_turns == 2
    assert old_cfg.flash.user_choice.max_options == 8

    repo_root = Path(__file__).resolve().parents[3]
    for name in ("artemis.jsonc", "artemis.qwen.jsonc", "artemis.gemini.jsonc"):
        cfg = load_agent_config(repo_root / "config" / name)
        assert cfg.flash.user_choice.enabled is True
        assert cfg.flash.user_choice.max_options == 8


def test_agent_config_builder_user_choice_overrides():
    builder = AgentConfigBuilder()
    builder.with_flash_user_choice(enabled=False, ask_on_choice=False, ask_when_stuck=True)
    cfg = builder.build(validate_profiles=False)
    assert cfg.flash.user_choice.enabled is False
    assert cfg.flash.user_choice.ask_on_choice is False
    assert cfg.flash.user_choice.ask_when_stuck is True


# ---------------------------------------------------------------------------
# P1.3 & P1.6 user_choice.py & SSE events
# ---------------------------------------------------------------------------


def test_build_pending_choice_payload_system_options():
    pick = build_pending_choice_payload(
        choice_id="c_1",
        session_id="s1",
        kind="pick_item",
        question="Which item?",
        options=[{"id": "1", "label": "Item A"}, {"id": "2", "label": "Item B"}],
    )
    assert [o["id"] for o in pick["options"]] == ["1", "2", "auto", "custom", "manual"]
    assert pick["options"][2]["label"] == SYSTEM_AUTO_LABEL_PICK

    stuck = build_pending_choice_payload(
        choice_id="c_2",
        session_id="s1",
        kind="stuck",
        question="What next?",
        options=[{"id": "1", "label": "Open menu"}],
    )
    assert stuck["options"][1]["label"] == SYSTEM_AUTO_LABEL_STUCK


@pytest.mark.asyncio
async def test_wait_for_user_choice_answers_mismatch_injected_and_events(tmp_path, monkeypatch):
    monkeypatch.setattr(trace_store, "TRACES_DIR", str(tmp_path))
    sid = "sess-choice-1"
    trace_dir = tmp_path / sid
    trace_store.init_trace(sid, "goal", "flash")

    published: list[tuple[str, dict]] = []
    engine = SimpleNamespace(_publish=lambda evt, data: published.append((evt, data)))

    # 1. Option answer (preceded by mismatched choice_id that must be ignored)
    async def driver_option():
        while read_pending_choice(trace_dir) is None:
            await asyncio.sleep(0.01)
        pending = read_pending_choice(trace_dir)
        status_during = trace_store.read_status(sid)
        assert status_during["status"] == "running"
        assert status_during["awaiting_user"] is True
        assert status_during["pending_choice"]["choice_id"] == pending["choice_id"]

        # Wrong choice_id ignored
        write_choice_answer(trace_dir, {"choice_id": "wrong_id", "type": "auto"})
        await asyncio.sleep(0.05)
        assert read_pending_choice(trace_dir) is not None

        # Valid option
        write_choice_answer(
            trace_dir, {"choice_id": pending["choice_id"], "type": "option", "option_id": "2"}
        )

    task = asyncio.create_task(driver_option())
    ans, waited_s = await wait_for_user_choice(
        trace_dir=trace_dir,
        session_id=sid,
        kind="pick_item",
        question="Pick one",
        options=[{"id": "1", "label": "A"}, {"id": "2", "label": "B", "detail": "100k"}],
        data_engine=engine,
        poll_interval_s=0.01,
    )
    await task
    assert ans["type"] == "option"
    assert ans["option_id"] == "2"
    assert ans["label"] == "B"
    assert waited_s >= 0.0
    assert not (trace_dir / PENDING_CHOICE_FILENAME).exists()
    assert not (trace_dir / CHOICE_ANSWER_FILENAME).exists()
    status_after = trace_store.read_status(sid)
    assert status_after["status"] == "running"
    assert status_after["awaiting_user"] is False
    assert published[0][0] == "user_choice_requested"
    assert published[0][1]["session_id"] == sid
    assert published[-1][0] == "user_choice_resolved"
    assert published[-1][1]["session_id"] == sid

    # 2. auto, custom, manual, and injected_instruction -> custom
    for payload, expected_type in [
        ({"type": "auto"}, "auto"),
        ({"type": "custom", "text": "cheapest"}, "custom"),
        ({"type": "manual"}, "manual"),
    ]:
        async def _send(p=payload):
            while read_pending_choice(trace_dir) is None:
                await asyncio.sleep(0.01)
            cid = read_pending_choice(trace_dir)["choice_id"]
            write_choice_answer(trace_dir, {"choice_id": cid, **p})

        t = asyncio.create_task(_send())
        res, _ = await wait_for_user_choice(
            trace_dir=trace_dir,
            session_id=sid,
            kind="pick_item",
            question="Pick",
            options=[{"id": "1", "label": "A"}, {"id": "2", "label": "B"}],
            poll_interval_s=0.01,
        )
        await t
        assert res["type"] == expected_type

    async def _send_injected():
        while read_pending_choice(trace_dir) is None:
            await asyncio.sleep(0.01)
        (trace_dir / "injected_instruction.json").write_text(
            json.dumps({"instruction": "pick the blue one", "status": "pending"}), encoding="utf-8"
        )

    t_inj = asyncio.create_task(_send_injected())
    res_inj, _ = await wait_for_user_choice(
        trace_dir=trace_dir,
        session_id=sid,
        kind="pick_item",
        question="Pick",
        options=[{"id": "1", "label": "A"}, {"id": "2", "label": "B"}],
        poll_interval_s=0.01,
    )
    await t_inj
    assert res_inj["type"] == "custom"
    assert res_inj["text"] == "pick the blue one"


@pytest.mark.asyncio
async def test_wait_for_user_choice_long_wait_and_cancellation_cleanup(tmp_path, monkeypatch):
    monkeypatch.setattr(trace_store, "TRACES_DIR", str(tmp_path))
    sid = "sess-cancel"
    trace_dir = tmp_path / sid
    trace_dir.mkdir(parents=True)
    # Deliberately NO status.json: wait_for_user_choice must not create one.

    wait_task = asyncio.create_task(
        wait_for_user_choice(
            trace_dir=trace_dir,
            session_id=sid,
            kind="stuck",
            question="Stuck?",
            options=[{"id": "1", "label": "Retry"}],
            poll_interval_s=0.01,
        )
    )
    # Wait several poll cycles -> must keep waiting, never auto-timeout
    await asyncio.sleep(0.15)
    assert not wait_task.done()
    assert read_pending_choice(trace_dir) is not None
    assert not (trace_dir / "status.json").exists()

    wait_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await wait_task

    assert not (trace_dir / PENDING_CHOICE_FILENAME).exists()
    assert not (trace_dir / CHOICE_ANSWER_FILENAME).exists()


# ---------------------------------------------------------------------------
# P1.4 & P1.4b FlashRunner behavior
# ---------------------------------------------------------------------------


def test_tool_bound_only_when_enabled():
    with patch("artemis.controllers.unified_controller.get_driver"):
        r_on = FlashRunner(_make_context(user_choice_enabled=True), goal="g")
        r_off = FlashRunner(_make_context(user_choice_enabled=False), goal="g")
    assert "ask_user_choice" in [t.name for t in r_on._get_tools()]
    assert "ask_user_choice" not in [t.name for t in r_off._get_tools()]


@pytest.mark.asyncio
async def test_runner_burst_switches_text_only_validation_antirepeat_and_compression(tmp_path):
    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="Buy headphones")
    runner._user_choice_poll_interval_s = 0.01
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", '[1] "Tai nghe A" 0,0,10,10'))
    runner.executor.execute = AsyncMock(
        return_value=ToolExecutionResult(
            tool_call_id="tc_click", tool_name="click", status="success", text_summary="Clicked."
        )
    )
    runner._capture_post_screenshot = AsyncMock(return_value=b"AFTER_CLICK")

    state = State.initial("Buy headphones")
    state.latest_screenshot = "shot.jpg"

    # 1. User switch off for pick_item -> error, no wait, burst aborted
    write_user_choice_mode(tmp_path, ask_on_choice=False, ask_when_stuck=True)
    msgs: list = []
    turn = runner._TurnRecord() if hasattr(runner, "_TurnRecord") else None
    from artemis.agents.flash.runner import _TurnRecord

    turn = _TurnRecord()
    res, _, _, _ = await runner._process_tool_calls(
        [
            {"name": "ask_user_choice", "args": {"kind": "pick_item", "question": "Which?", "options": [{"label": "A"}, {"label": "B"}]}, "id": "tc1"},
            {"name": "click", "args": {"target": 1}, "id": "tc2"},
        ],
        state, msgs, "thinking", {"prompt_tokens": 10}, b"PRE", "xml", 0, turn,
    )
    assert res is None
    assert len(msgs) == 2
    assert msgs[0].status == "error" and "Choose yourself" in msgs[0].content
    assert msgs[1].status == "error" and "skipped" in msgs[1].content.lower()

    # 2. User switch off for stuck -> error with report_task_status instruction
    write_user_choice_mode(tmp_path, ask_on_choice=True, ask_when_stuck=False)
    msgs = []
    await runner._process_tool_calls(
        [{"name": "ask_user_choice", "args": {"kind": "stuck", "question": "Stuck?", "options": [{"label": "Open menu"}]}, "id": "tc1"}],
        state, msgs, "thinking", {"prompt_tokens": 10}, b"PRE", "xml", 0, _TurnRecord(),
    )
    assert msgs[0].status == "error" and "Do not tap at random" in msgs[0].content

    # 3. Text-only turn under image_on_demand -> error + _force_image=True
    write_user_choice_mode(tmp_path, ask_on_choice=True, ask_when_stuck=True)
    runner.image_on_demand = True
    runner._text_only_turn = True
    runner._force_image = False
    msgs = []
    await runner._process_tool_calls(
        [
            {"name": "ask_user_choice", "args": {"kind": "stuck", "question": "Stuck?", "options": [{"label": "Open menu"}]}, "id": "tc1"},
            {"name": "click", "args": {"target": 1}, "id": "tc2"},
        ],
        state, msgs, "thinking", {"prompt_tokens": 10}, b"PRE", "xml", 0, _TurnRecord(),
    )
    assert runner._force_image is True
    assert msgs[0].status == "error" and "not seen the screenshot" in msgs[0].content
    assert msgs[1].status == "error" and "skipped" in msgs[1].content.lower()
    runner.image_on_demand = False
    runner._text_only_turn = False

    # 4. Validation: pick_item with 1 option -> error; stuck with 1 option -> valid
    msgs = []
    await runner._process_tool_calls(
        [{"name": "ask_user_choice", "args": {"kind": "pick_item", "question": "Which?", "options": [{"label": "Only one"}]}, "id": "tc1"}],
        state, msgs, "thinking", {"prompt_tokens": 10}, b"PRE", "xml", 0, _TurnRecord(),
    )
    assert msgs[0].status == "error" and "at least 2" in msgs[0].content

    # 5. Valid pick_item wait + burst skip + _force_image + durable history + anti-repeat
    async def answer_first():
        while read_pending_choice(tmp_path) is None:
            await asyncio.sleep(0.01)
        cid = read_pending_choice(tmp_path)["choice_id"]
        write_choice_answer(tmp_path, {"choice_id": cid, "type": "option", "option_id": "1"})

    runner._turn_timing = {"prep_s": 0.1, "llm_s": 0.2}
    runner._turn_timing_pending = True
    runner._force_image = False
    t_ans = asyncio.create_task(answer_first())
    msgs = []
    turn_ok = _TurnRecord()
    await runner._process_tool_calls(
        [
            {
                "name": "ask_user_choice",
                "args": {
                    "kind": "pick_item",
                    "question": "Pick headphone?",
                    "options": [
                        {"label": "Tai nghe A", "detail": "199k"},
                        {"label": "Tai nghe B", "detail": "349k"},
                    ],
                },
                "id": "tc_ask",
            },
            {"name": "click", "args": {"target": 1}, "id": "tc_tap"},
        ],
        state, msgs, "asking user", {"prompt_tokens": 10}, b"PRE", "xml", 0, turn_ok,
    )
    await t_ans
    assert len(msgs) == 2
    assert msgs[0].status == "success"
    assert "Tai nghe A" in msgs[0].content and "199k" in msgs[0].content
    assert "target_text=" not in msgs[0].content
    assert msgs[1].status == "error" and "ended to ask the user" in msgs[1].content
    assert runner._force_image is True
    assert runner._turn_ended_by_user_choice is True
    assert "user_wait_s" in runner._turn_timing
    assert len(turn_ok.step_keys) == 1

    # Verify chunking keeps Asked user (...) verbatim
    ledger_text = build_action_ledger(ctx.data_engine._recorded_steps, session_start=1000.0)
    assert 'Asked user (pick_item): "Pick headphone?" -> User chose option 1: "Tai nghe A" (199k)' in ledger_text

    # Anti-repeat: re-asking exact same labels before any action is blocked
    msgs = []
    await runner._process_tool_calls(
        [
            {
                "name": "ask_user_choice",
                "args": {
                    "kind": "pick_item",
                    "question": "Pick headphone?",
                    "options": [{"label": "tai nghe a..."}, {"label": "TAI NGHE B"}],
                },
                "id": "tc_repeat",
            }
        ],
        state, msgs, "asking again", {"prompt_tokens": 10}, b"PRE", "xml", 0, _TurnRecord(),
    )
    assert msgs[0].status == "error" and "You just asked this" in msgs[0].content

    # After a successful device action, asking again is allowed
    msgs = []
    await runner._process_tool_calls(
        [{"name": "click", "args": {"target": 1}, "id": "tc_act"}],
        state, msgs, "clicking", {"prompt_tokens": 10}, b"PRE", "xml", 0, _TurnRecord(),
    )
    assert runner._acted_since_last_choice is True

    async def answer_stuck_single():
        while read_pending_choice(tmp_path) is None:
            await asyncio.sleep(0.01)
        cid = read_pending_choice(tmp_path)["choice_id"]
        write_choice_answer(tmp_path, {"choice_id": cid, "type": "auto"})

    t_stuck = asyncio.create_task(answer_stuck_single())
    msgs = []
    await runner._process_tool_calls(
        [{"name": "ask_user_choice", "args": {"kind": "stuck", "question": "Try?", "options": [{"label": "Open menu"}]}, "id": "tc_s1"}],
        state, msgs, "stuck", {"prompt_tokens": 10}, b"PRE", "xml", 0, _TurnRecord(),
    )
    await t_stuck
    assert msgs[0].status == "success"
    assert "ONLY those: 'Open menu'" in msgs[0].content
    assert runner._controlled_try is True
    assert runner._try_budget == 2


@pytest.mark.asyncio
async def test_max_turns_does_not_count_answered_choice_and_turns_jsonl_unique(tmp_path, monkeypatch):
    monkeypatch.setenv("ARTEMIS_DEBUG_AI_IO", "true")
    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="g", max_turns=2)
    runner._user_choice_poll_interval_s = 0.01
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", '[1] "Item" 0,0,10,10'))
    runner.executor.execute = AsyncMock(
        return_value=ToolExecutionResult(
            tool_call_id="tc", tool_name="click", status="success", text_summary="Clicked."
        )
    )
    runner._capture_post_screenshot = AsyncMock(return_value=b"AFTER")

    bound_tools_seen: list[list[str]] = []
    responses = [
        AIMessage(
            content="Asking user.",
            tool_calls=[
                {
                    "name": "ask_user_choice",
                    "args": {"kind": "stuck", "question": "How?", "options": [{"label": "Step A"}]},
                    "id": "tc_ask",
                }
            ],
        ),
        AIMessage(
            content="Acting on answer.",
            tool_calls=[{"name": "click", "args": {"target": 1}, "id": "tc_click"}],
        ),
        AIMessage(
            content="Reporting.",
            tool_calls=[{"name": "report_task_status", "args": {"status": "completed", "explanation": "done"}, "id": "tc_done"}],
        ),
    ]

    async def fake_invoke(llm, current_tools, messages):
        bound_tools_seen.append([t.name for t in current_tools])
        return responses.pop(0)

    runner._invoke_model = fake_invoke

    async def answer_task():
        while read_pending_choice(tmp_path) is None:
            await asyncio.sleep(0.01)
        cid = read_pending_choice(tmp_path)["choice_id"]
        write_choice_answer(tmp_path, {"choice_id": cid, "type": "option", "option_id": "1"})

    ans_fut = asyncio.create_task(answer_task())
    with patch("artemis.agents.flash.runner.capture_screenshot_and_parse_ui", AsyncMock(return_value=("s.jpg", b"INIT", "xml0"))):
        result = await runner.run(State.initial("g"))
    await ans_fut

    assert result["status"] == "completed"
    # Turn 1 (ask) did NOT consume counted_turns -> Turn 2 still had click (not report_only), Turn 3 was final report_only
    assert "click" in bound_tools_seen[0]
    assert "click" in bound_tools_seen[1]
    assert bound_tools_seen[2] == ["report_task_status"]

    turn_lines = [
        json.loads(line)
        for line in (tmp_path / "turns.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert [rec["turn"] for rec in turn_lines] == [1, 2, 3]
    assert "user_wait_s" in turn_lines[0]


def test_controlled_try_budget_and_no_progress_detector(tmp_path):
    from artemis.agents.flash.runner import _TurnRecord

    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="g")

    # 1. Helper / wait turns must NOT trigger no_progress
    notices: list[str] = []
    for _ in range(3):
        t = _TurnRecord(interaction_tools=[], device_actions_called=False)
        runner._update_turn_choice_progress(
            turn=t, before_bytes=b"A", before_xml="x", after_bytes=b"A", after_xml="x", pending_notices=notices
        )
    assert notices == []

    # 2. Controlled try with 3 steps -> budget 6; helper/wait doesn't consume; 6 device actions exhausts
    runner._controlled_try = True
    runner._allowed_stuck_steps = ["S1", "S2", "S3"]
    runner._try_budget = 6
    runner._update_turn_choice_progress(
        turn=_TurnRecord(device_actions_called=False),
        before_bytes=b"A", before_xml="x", after_bytes=b"A", after_xml="x", pending_notices=notices,
    )
    assert runner._try_budget == 6
    for i in range(6):
        runner._update_turn_choice_progress(
            turn=_TurnRecord(interaction_tools=["click"], device_actions_called=True),
            before_bytes=b"A", before_xml=f"x{i}", after_bytes=b"B", after_xml=f"x{i+1}", pending_notices=notices,
        )
    assert runner._controlled_try is False
    assert any("6 turns the user allowed" in n for n in notices)

    # 3. Backtrack (click -> press_key BACK -> click -> press_key BACK) triggers notice even if screen changed
    notices.clear()
    runner._no_progress_turns = 0
    runner._update_turn_choice_progress(
        turn=_TurnRecord(interaction_tools=["click"], device_actions_called=True),
        before_bytes=b"A", before_xml="x1", after_bytes=b"B", after_xml="x2", pending_notices=notices,
    )
    assert runner._no_progress_turns == 0
    runner._update_turn_choice_progress(
        turn=_TurnRecord(interaction_tools=["press_key"], device_actions_called=True, backtrack_called=True),
        before_bytes=b"B", before_xml="x2", after_bytes=b"A", after_xml="x1", pending_notices=notices,
    )
    assert runner._no_progress_turns == 1
    runner._update_turn_choice_progress(
        turn=_TurnRecord(interaction_tools=["press_key"], device_actions_called=True, backtrack_called=True),
        before_bytes=b"B", before_xml="x2", after_bytes=b"A", after_xml="x1", pending_notices=notices,
    )
    assert runner._no_progress_turns == 2
    assert any("No progress for 2 turns" in n and "kind='stuck'" in n for n in notices)

    # 4. Controlled try active + 2 no-progress turns -> stronger notice
    notices.clear()
    runner._no_progress_turns = 0
    runner._controlled_try = True
    runner._allowed_stuck_steps = ["S1", "S2", "S3"]
    runner._try_budget = 6
    for _ in range(2):
        runner._update_turn_choice_progress(
            turn=_TurnRecord(interaction_tools=["click"], device_actions_called=True, had_no_effect=True),
            before_bytes=b"A", before_xml="x", after_bytes=b"A", after_xml="x", pending_notices=notices,
        )
    assert any("The steps the user allowed did not help" in n for n in notices)


# ---------------------------------------------------------------------------
# P1.7 DataEngine orphan cleanup
# ---------------------------------------------------------------------------


def test_data_engine_start_session_cleans_orphan_choice_files(tmp_path):
    from artemis.context import DeviceContext, ExecutionSetup

    sid = "11111111-1111-1111-1111-111111111111"
    session_dir = tmp_path / sid
    session_dir.mkdir(parents=True)
    (session_dir / PENDING_CHOICE_FILENAME).write_text("{}", encoding="utf-8")
    (session_dir / CHOICE_ANSWER_FILENAME).write_text("{}", encoding="utf-8")

    ctx = ArtemisContext(
        device=DeviceContext(device_id="dev-1"),
        execution_setup=ExecutionSetup(traces_path=tmp_path),
    )
    engine = DataEngine(ctx)
    engine.start_session("test goal", session_id=sid)

    assert not (session_dir / PENDING_CHOICE_FILENAME).exists()
    assert not (session_dir / CHOICE_ANSWER_FILENAME).exists()


def test_device_lock_does_not_expire_while_pid_alive_and_llm_timeout_only_wraps_llm(tmp_path, monkeypatch):
    """P1.6: DeviceExecutionLock keeps live PID locks indefinitely; invoke_llm_with_timeout_message only wraps LLM calls."""
    import artemis.agents.flash.runner as runner_mod
    from artemis.runtime.device_lock import DeviceExecutionLock

    monkeypatch.setattr("artemis.runtime.device_lock.get_temp_dir", lambda name="": tmp_path / name)
    lock = DeviceExecutionLock(device_id="dev-long-wait", session_id="sess-wait", ingress="mcp")
    lock.acquire(timeout=2)
    assert lock.path.exists()
    try:
        payload = json.loads(lock.path.read_text(encoding="utf-8"))
        # Simulate an old acquired_at (> 1 hour ago) with the current live process PID
        payload["acquired_at"] = "2020-01-01T00:00:00+00:00"
        lock.path.write_text(json.dumps(payload), encoding="utf-8")
        # Stale check must NOT evict the lock while owner PID is still alive
        assert lock._remove_stale_lock() is False
        assert lock.path.exists()
    finally:
        lock.release()

    # Wait for user choice calls FlashRunner._handle_ask_user_choice without going through
    # invoke_llm_with_timeout_message (the LLM wrapper is only used inside _invoke_model).
    import inspect

    handle_src = inspect.getsource(runner_mod.FlashRunner._handle_ask_user_choice)
    invoke_src = inspect.getsource(runner_mod.FlashRunner._invoke_model)
    assert "invoke_llm_with_timeout_message" not in handle_src
    assert "invoke_llm_with_timeout_message" in invoke_src


@pytest.mark.asyncio
async def test_wait_tools_do_not_unlock_repeat_choice_and_release_loop_preserved(tmp_path):
    """Review fixes: wait_* does not set _acted_since_last_choice, and injected release_loop is preserved."""
    from artemis.agents.flash.runner import _TurnRecord
    from artemis.agents.flash.user_choice import set_cli_choice_prompt

    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="Monitor updates")
    runner._user_choice_poll_interval_s = 0.01
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", '[1] "OK" 0,0,10,10'))

    async def fake_wait_execute(**kwargs):
        return ToolExecutionResult(
            tool_call_id=kwargs["tool_call_id"],
            tool_name=kwargs["name"],
            status="success",
            text_summary="No screen change within timeout.",
        )

    runner.executor.execute = AsyncMock(side_effect=fake_wait_execute)
    runner._capture_post_screenshot = AsyncMock(return_value=b"SAME")

    # Test injected_instruction with release_loop=True while waiting for user choice
    async def inject_release():
        while read_pending_choice(tmp_path) is None:
            await asyncio.sleep(0.01)
        (tmp_path / "injected_instruction.json").write_text(
            json.dumps({"instruction": "Finish now", "release_loop": True, "status": "pending"}),
            encoding="utf-8",
        )

    inj_task = asyncio.create_task(inject_release())
    msgs: list[ToolMessage] = []
    set_cli_choice_prompt(None)
    _, img, xml, seq = await runner._process_tool_calls(
        [
            {
                "name": "ask_user_choice",
                "args": {"kind": "pick_item", "question": "Which?", "options": [{"label": "A"}, {"label": "B"}]},
                "id": "tc_ask_1",
            }
        ],
        State.initial("Monitor updates"),
        msgs,
        "thinking",
        {},
        b"PRE",
        '[1] "A" 0,0,10,10',
        0,
        _TurnRecord(),
    )
    await inj_task
    assert runner._acted_since_last_choice is False
    assert "stop any continuous/monitoring loop" in msgs[0].content
    assert "[release_loop]" in ctx.data_engine._recorded_steps[-1]["extra_metadata"]["injected_instruction"]

    # Execute wait_for_screen_change (succeeds) -> must NOT unlock repeating identical ask_user_choice
    msgs_wait: list[ToolMessage] = []
    _, img, xml, seq = await runner._process_tool_calls(
        [{"name": "wait_for_screen_change", "args": {"timeout_s": 5}, "id": "tc_wait"}],
        State.initial("Monitor updates"),
        msgs_wait,
        "waiting",
        {},
        img,
        xml,
        seq,
        _TurnRecord(),
    )
    assert runner._acted_since_last_choice is False

    msgs_repeat: list[ToolMessage] = []
    await runner._process_tool_calls(
        [
            {
                "name": "ask_user_choice",
                "args": {"kind": "pick_item", "question": "Which?", "options": [{"label": "A"}, {"label": "B"}]},
                "id": "tc_ask_2",
            }
        ],
        State.initial("Monitor updates"),
        msgs_repeat,
        "retry",
        {},
        img,
        xml,
        seq,
        _TurnRecord(),
    )
    assert msgs_repeat[0].status == "error"
    assert "You just asked this" in msgs_repeat[0].content


@pytest.mark.asyncio
async def test_executor_repeated_tap_sets_structured_ineffective_tap_flag(tmp_path):
    """Review fix #2: McpActionExecutor returns metadata['ineffective_tap']=True without fragile text matching."""
    from unittest.mock import MagicMock

    from artemis.agents.flash.runner import _TurnRecord
    from artemis.mcp.action_executor import McpActionExecutor

    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    executor = McpActionExecutor(ctx)
    executor._session_or_start = AsyncMock(return_value=MagicMock())
    executor._last_point_action = {
        "raw_name": "click",
        "target_coordinates": [500, 500],
        "screen_unchanged": True,
    }
    res = await executor.execute(
        name="click",
        args={"target": [505, 505], "target_description": "Same icon"},
        tool_call_id="tc_rep",
        state=State.initial("g"),
    )
    assert res.status == "error"
    assert res.metadata["ineffective_tap"] is True

    # FlashRunner uses metadata['ineffective_tap'] even with arbitrary wording
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="g")
    runner.executor.execute = AsyncMock(
        return_value=ToolExecutionResult(
            tool_call_id="tc_rep",
            tool_name="click",
            status="error",
            text_summary="Custom localized rejection text without keywords.",
            metadata={"ineffective_tap": True},
        )
    )
    turn = _TurnRecord()
    msgs: list[ToolMessage] = []
    await runner._process_tool_calls(
        [{"name": "click", "args": {"target": [505, 505]}, "id": "tc_rep"}],
        State.initial("g"),
        msgs,
        "",
        {},
        b"PRE",
        '[1] "A" 0,0,10,10',
        0,
        turn,
    )
    assert turn.had_ineffective_tap is True


@pytest.mark.asyncio
async def test_cli_standalone_and_daemon_interactive_choice_handlers(tmp_path):
    """P4 CLI fix: standalone TTY prompt handler and daemon interactive waiter resolve choices cleanly."""
    from rich.console import Console

    from artemis.agents.flash.user_choice import (
        format_pending_choice_prompt,
        parse_choice_input,
        set_cli_choice_prompt,
    )
    from artemis.interfaces.cli.commands.run import _wait_daemon_with_interactive_choices

    # 1. Standalone CLI prompt hook unblocks wait_for_user_choice via choice_answer.json
    captured_prompts: list[str] = []

    def fake_prompt(pending: dict) -> str:
        captured_prompts.append(format_pending_choice_prompt(pending))
        return "2"

    set_cli_choice_prompt(fake_prompt)
    try:
        answer, _ = await wait_for_user_choice(
            trace_dir=tmp_path,
            session_id="cli-sess-1",
            kind="pick_item",
            question="Chon mon nao?",
            options=[{"id": "1", "label": "Com tam"}, {"id": "2", "label": "Pho bo"}],
            poll_interval_s=0.01,
        )
    finally:
        set_cli_choice_prompt(None)

    assert answer["type"] == "option"
    assert answer["option_id"] == "2"
    assert answer["label"] == "Pho bo"
    assert captured_prompts and "2. Pho bo" in captured_prompts[0]

    # 2. Daemon mode detects awaiting choice, submits via CLI input, then completes
    submitted: list[tuple[str, dict]] = []
    pending_obj = build_pending_choice_payload(
        choice_id="c-cli-daemon",
        session_id="sess-d",
        kind="pick_item",
        question="Pick size",
        options=[{"id": "1", "label": "M"}, {"id": "2", "label": "L"}],
    )
    sessions_seq = [
        {"session_id": "sess-d", "status": "running"},
        {"session_id": "sess-d", "status": "running"},
        {"session_id": "sess-d", "status": "completed"},
    ]
    pending_state = {"val": pending_obj}

    def fake_submit(sid: str, payload: dict, base_url: str | None = None) -> bool:
        submitted.append((sid, payload))
        pending_state["val"] = None
        return True

    res = _wait_daemon_with_interactive_choices(
        "sess-d",
        base_url="http://127.0.0.1:7860",
        console=Console(quiet=True),
        interactive_tty=True,
        get_session_fn=lambda sid, base_url=None: sessions_seq.pop(0) if len(sessions_seq) > 1 else sessions_seq[0],
        get_status_fn=lambda base_url=None: {},
        get_pending_fn=lambda sid, base_url=None: pending_state["val"],
        submit_choice_fn=fake_submit,
        format_prompt_fn=format_pending_choice_prompt,
        parse_input_fn=parse_choice_input,
        poll_interval=0.01,
        stdin_readline_fn=lambda _prompt: "auto",
    )
    assert res["status"] == "completed"
    assert len(submitted) == 1
    assert submitted[0][1]["type"] == "auto"

    # 3. CLI prompt text polish checks (proper accents + manual instructions)
    formatted = format_pending_choice_prompt(pending_obj)
    assert "[làm xong trên điện thoại rồi gõ m/manual]" in formatted
    assert "[nhập chữ bất kỳ]" in formatted


@pytest.mark.asyncio
async def test_cli_no_ask_user_daemon_flags_unbounded_wait_and_stop_event_cleanup(tmp_path):
    """CLI fixes 1-3: --no-ask-user/non-TTY daemon flags, timeout paused while awaiting user, and stop_event stops stdin thread."""
    import threading
    import time
    from rich.console import Console

    from artemis.agents.flash.user_choice import (
        format_pending_choice_prompt,
        parse_choice_input,
        set_cli_choice_prompt,
    )
    from artemis.interfaces.cli.commands.run import (
        _resolve_daemon_user_choice_flags,
        _wait_daemon_with_interactive_choices,
    )

    # Fix 1: --no-ask-user or non-TTY forces ask_on_choice=False, ask_when_stuck=False
    assert _resolve_daemon_user_choice_flags(
        no_ask_user=True, ask_on_choice=True, ask_when_stuck=True, stdin_isatty=True
    ) == (False, False)
    assert _resolve_daemon_user_choice_flags(
        no_ask_user=False, ask_on_choice=True, ask_when_stuck=True, stdin_isatty=False
    ) == (False, False)
    assert _resolve_daemon_user_choice_flags(
        no_ask_user=False, ask_on_choice=True, ask_when_stuck=False, stdin_isatty=True
    ) == (True, False)

    # Fix 2: Time spent awaiting user choice does NOT count toward daemon timeout
    fake_now = {"t": 0.0}
    pending_box = {
        "val": build_pending_choice_payload(
            choice_id="c-long-cli",
            session_id="sess-long",
            kind="pick_item",
            question="Wait indefinitely?",
            options=[{"id": "1", "label": "Yes"}, {"id": "2", "label": "No"}],
        )
    }
    ticks = {"n": 0}

    def fake_session(sid: str, base_url: str | None = None):
        return {"session_id": sid, "status": "completed" if ticks["n"] >= 4 else "running"}

    def fake_sleep(dt: float) -> None:
        ticks["n"] += 1
        # Simulate 1000s passing while awaiting user input vs 1s during active running
        fake_now["t"] += 1000.0 if pending_box["val"] is not None else 1.0
        if ticks["n"] == 3:
            pending_box["val"] = None

    res_long = _wait_daemon_with_interactive_choices(
        "sess-long",
        base_url="http://127.0.0.1:7860",
        console=Console(quiet=True),
        interactive_tty=False,
        get_session_fn=fake_session,
        get_status_fn=lambda base_url=None: {},
        get_pending_fn=lambda sid, base_url=None: pending_box["val"],
        submit_choice_fn=lambda *_a, **_kw: True,
        format_prompt_fn=format_pending_choice_prompt,
        parse_input_fn=parse_choice_input,
        timeout=10.0,
        poll_interval=1.0,
        clock_fn=lambda: fake_now["t"],
        sleep_fn=fake_sleep,
    )
    assert res_long["status"] == "completed"

    # Active running time without pending choice still respects timeout
    fake_now["t"] = 0.0
    res_to = _wait_daemon_with_interactive_choices(
        "sess-timeout",
        base_url="http://127.0.0.1:7860",
        console=Console(quiet=True),
        interactive_tty=False,
        get_session_fn=lambda sid, base_url=None: {"session_id": sid, "status": "running"},
        get_status_fn=lambda base_url=None: {},
        get_pending_fn=lambda sid, base_url=None: None,
        submit_choice_fn=lambda *_a, **_kw: True,
        format_prompt_fn=format_pending_choice_prompt,
        parse_input_fn=parse_choice_input,
        timeout=10.0,
        poll_interval=6.0,
        clock_fn=lambda: fake_now["t"],
        sleep_fn=lambda dt: fake_now.__setitem__("t", fake_now["t"] + dt),
    )
    assert res_to["status"] == "timeout"

    # Fix 3: 2-arg standalone CLI prompt exits promptly via stop_event when resolved externally
    exited = threading.Event()

    def slow_stdin_prompt(pending: dict, stop_event: threading.Event) -> str | None:
        while not stop_event.is_set():
            time.sleep(0.02)
        exited.set()
        return None

    async def inject_external():
        while read_pending_choice(tmp_path) is None:
            await asyncio.sleep(0.01)
        (tmp_path / "injected_instruction.json").write_text(
            json.dumps({"instruction": "Resolved from Web UI", "status": "pending"}),
            encoding="utf-8",
        )

    set_cli_choice_prompt(slow_stdin_prompt)
    try:
        inj = asyncio.create_task(inject_external())
        ans, _ = await wait_for_user_choice(
            trace_dir=tmp_path,
            session_id="cli-stop-event",
            kind="pick_item",
            question="Pick",
            options=[{"id": "1", "label": "A"}, {"id": "2", "label": "B"}],
            poll_interval_s=0.01,
        )
        await inj
    finally:
        set_cli_choice_prompt(None)

    assert ans["text"] == "Resolved from Web UI"
    assert exited.is_set()


# --- Structural "comparable items" hint -------------------------------------

_SVG_KIND = {"RadioButton": "radio", "CheckBox": "checkbox", "Switch": "switch", "ImageView": "image",
             "Button": "block", "EditText": "outline"}


def _el(text, bounds, cls="android.widget.TextView", **extra):
    """An element as the SVG observation gives it (``data_kind`` / ``data_state`` / flags); the old
    accessibility-style arguments (``cls``, ``checked="true"``) are mapped onto it."""
    short = str(cls).rsplit(".", 1)[-1]
    kind = extra.pop("data_kind", None) or _SVG_KIND.get(short, "text")
    checked = str(extra.pop("checked", "")).lower() == "true"
    extra.pop("checkable", None)
    el = {"text": text, "bounds": list(bounds), "class": cls, "data_kind": kind, **extra}
    if kind in ("radio", "checkbox", "switch"):
        el["data_state"] = "checked" if checked else "unchecked"
    if checked:
        el["checked"] = True
    return el


def test_find_comparable_items_detects_two_column_product_grid():
    """SVG: a 2-column grid of product cards (thumbnail above, name below); prices are not names."""
    from artemis.agents.flash.user_choice import find_comparable_items

    names = ["Wireless earbuds model alpha", "Wireless earbuds model beta", "Over-ear headphones gamma", "Sport neckband delta"]
    els = [_el("Search results", (0, 100, 1080, 180))]
    for i, name in enumerate(names):
        x, y = 20 + 530 * (i % 2), 250 + 700 * (i // 2)
        els.append(_el("", (x, y, x + 500, y + 500), data_kind="image"))
        els.append(_el(name, (x, y + 515, x + 500, y + 570)))
        els.append(_el("125.000", (x, y + 580, x + 180, y + 620)))  # price: not the name
    texts = find_comparable_items(els, 1080, 2400)
    assert texts == names


def test_find_comparable_items_ignores_single_row_tabs_and_short_labels():
    from artemis.agents.flash.user_choice import find_comparable_items

    tabs = [
        _el("Recommended for you today", (0, 300, 360, 360)),
        _el("Best sellers of this week", (360, 300, 720, 360)),
        _el("New arrivals for this season", (720, 300, 1080, 360)),
    ]
    assert find_comparable_items(tabs, 1080, 2400) == []  # one row only

    short = [_el(t, (0, y, 1080, y + 80)) for t, y in (("Wi-Fi", 200), ("Bluetooth", 300), ("Display", 400))]
    assert find_comparable_items(short, 1080, 2400) == []

    ocr = [
        _el("Wireless earbuds model alpha 5.3", (20, y, 530, y + 80), is_ocr=True)
        for y in (600, 1300, 2000)
    ]
    assert find_comparable_items(ocr, 1080, 2400) == []


def test_comparable_items_notice_mentions_tool_and_examples():
    from artemis.agents.flash.user_choice import comparable_items_notice

    text = comparable_items_notice(["Item one long name", "Item two long name", "Item three long name", "x" * 80])
    assert "ask_user_choice" in text and "pick_item" in text
    assert "(4:" in text and "'Item one long name'" in text
    assert "'" + "x" * 60 + "'" in text  # every candidate is listed, not only a few examples (L-179)


def test_comparable_items_notice_never_quotes_developer_ids():
    from artemis.agents.flash.user_choice import comparable_items_notice, looks_like_identifier

    ids = ["dd_module_product_card_0", "dd_module_product_card_1", "com.app:id/item_title"]
    assert all(looks_like_identifier(t) for t in ids)
    assert not looks_like_identifier("Wireless earbuds model alpha")
    text = comparable_items_notice(ids)
    assert "dd_module" not in text and "item_title" not in text
    assert "screenshot" in text and "(3)" in text


def test_card_title_is_the_name_not_the_tag_or_the_rating_line():
    """SVG list rows: thumbnail left, a small tag line, the name (larger type), a rating line."""
    from artemis.agents.flash.user_choice import find_comparable_items

    els = []
    for i, name in enumerate(["Cable alpha fast charge", "Cable beta braided long", "Cable gamma short spare"]):
        y = 400 + 420 * i
        els.append(_el("", (40, y, 400, y + 360), data_kind="image"))
        els.append(_el("Sponsored", (440, y, 640, y + 34)))  # tag: smaller type
        els.append(_el(name, (440, y + 44, 1040, y + 96)))
        els.append(_el("4.9 (780) ratings", (440, y + 110, 800, y + 144)))
    assert find_comparable_items(els, 1080, 2400) == [
        "Cable alpha fast charge", "Cable beta braided long", "Cable gamma short spare"]


# --- form_options: radio / checkbox groups ----------------------------------

def test_form_options_validation_allows_full_group_and_multi_select():
    from artemis.agents.flash.user_choice import validate_ask_user_choice_args

    opts = [{"label": f"Topping {i}", "detail": f"+{i}.000"} for i in range(1, 15)]
    ok, err, norm = validate_ask_user_choice_args(
        {"kind": "form_options", "question": "Toppings?", "options": opts, "multi_select": True, "max_select": 3},
        max_options=8,
    )
    assert ok, err
    assert len(norm["options"]) == 14  # whole group, not capped at 8
    assert norm["multi_select"] is True and norm["max_select"] == 3
    ok, _, norm = validate_ask_user_choice_args(
        {"kind": "form_options", "question": "Size?", "options": opts[:3]}, max_options=8
    )
    assert ok and norm["multi_select"] is False


def test_multi_answer_validation_and_cli_parse():
    from artemis.agents.flash.user_choice import (
        _validate_answer_for_pending,
        build_pending_choice_payload,
        parse_choice_input,
    )

    pending = build_pending_choice_payload(
        choice_id="c1", session_id="s", kind="form_options", question="Toppings?",
        options=[{"id": "1", "label": "Cheese"}, {"id": "2", "label": "Egg"}, {"id": "3", "label": "Bacon"}],
        multi_select=True, max_select=2,
    )
    ok = _validate_answer_for_pending({"choice_id": "c1", "type": "options", "option_ids": ["1", "3"]}, pending)
    assert ok["labels"] == ["Cheese", "Bacon"]
    assert _validate_answer_for_pending({"choice_id": "c1", "type": "options", "option_ids": ["1", "2", "3"]}, pending) is None
    assert _validate_answer_for_pending({"choice_id": "c1", "type": "options", "option_ids": ["9"]}, pending) is None
    assert parse_choice_input("1, 3", pending) == {"choice_id": "c1", "type": "options", "option_ids": ["1", "3"]}
    assert parse_choice_input("2", pending)["type"] == "option"

    single = dict(pending, multi_select=False)
    assert _validate_answer_for_pending({"choice_id": "c1", "type": "options", "option_ids": ["1"]}, single) is None
    assert parse_choice_input("1,3", single)["type"] == "custom"


def test_find_selectable_group_radio_checkbox_and_row_labels():
    from artemis.agents.flash.user_choice import find_selectable_group

    radios = [
        _el(t, (40, y, 1000, y + 80), cls="android.widget.RadioButton", checkable="true",
            checked="true" if i == 0 else "false")
        for i, (t, y) in enumerate((("Size M", 600), ("Size L", 700), ("Size XL", 800)))
    ]
    multi, labels = find_selectable_group(radios)
    assert multi is False and labels == ["Size M (selected)", "Size L", "Size XL"]

    boxes = [_el("", (900, y, 980, y + 60), cls="android.widget.CheckBox", checkable="true") for y in (1000, 1100)]
    names = [_el("Extra cheese", (40, 1005, 600, 1055)), _el("Fried egg", (40, 1105, 600, 1155))]
    multi, labels = find_selectable_group(boxes + names)
    assert multi is True and labels == ["Extra cheese", "Fried egg"]

    toggles = [_el(t, (40, y, 1000, y + 80), cls="android.widget.Switch", checkable="true") for t, y in (("Wi-Fi", 300), ("Bluetooth", 400))]
    assert find_selectable_group(toggles) == (None, [])


def test_selectable_group_notice_teaches_form_options():
    from artemis.agents.flash.user_choice import selectable_group_notice

    text = selectable_group_notice(True, ["Extra cheese", "Fried egg"])
    assert "form_options" in text and "multi_select=true" in text and "EVERY option" in text


def test_completion_refused_while_users_pick_is_open():
    from artemis.agents.flash.runner import FlashRunner

    r = FlashRunner.__new__(FlashRunner)
    r._open_choice_kind = None
    r._open_choice_rejections = 0
    msgs: list = []
    calls = [{"id": "a", "name": "report_task_status"}, {"id": "b", "name": "click"}]
    assert r._reject_completion_with_open_choice({"status": "completed"}, "a", calls, 0, msgs) is False

    r._open_choice_kind = "pick_item"
    assert r._reject_completion_with_open_choice({"status": "failed"}, "a", calls, 0, msgs) is False
    assert r._reject_completion_with_open_choice({"status": "completed"}, "a", calls, 0, msgs) is True
    assert len(msgs) == 2 and "not picked yet" in msgs[0].content and msgs[1].tool_call_id == "b"
    assert r._reject_completion_with_open_choice({"status": "completed"}, "a", calls, 0, []) is True
    # Never trap the model: the third attempt goes through.
    assert r._reject_completion_with_open_choice({"status": "completed"}, "a", calls, 0, []) is False


def test_user_answer_summary_wording():
    from artemis.agents.flash.user_choice import user_answer_summary

    assert user_answer_summary({"type": "option", "option_id": "2", "label": "Cable B"}) == "2. Cable B"
    assert user_answer_summary({"type": "options", "labels": ["Cheese", "Egg"]}) == "Cheese, Egg"
    assert "xem thêm" in user_answer_summary({"type": "custom", "text": "xem thêm"})


@pytest.mark.asyncio
async def test_repeated_answered_question_reaches_user_again_after_two_refusals(tmp_path, monkeypatch):
    """Run d312b243: after a custom answer the 8B model re-asked the same question for
    10 turns, each refused with 'Act on it'. Two refusals, then the user sees it again."""
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import _TurnRecord
    from artemis.agents.flash.user_choice import choice_signature

    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="Turn on Bold text")
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", '[1] "A" 0,0,10,10'))
    shown: list = []

    async def fake_wait(**kwargs):
        shown.append(kwargs)
        return None, 0.0

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    options = [{"label": "Scroll down further"}, {"label": "Check other settings"}]
    runner._last_answered_choice_key = choice_signature("stuck", options)
    runner._last_answered_choice_summary = 'custom instruction: "scroll up"'
    runner._acted_since_last_choice = False
    call = {"name": "ask_user_choice", "args": {"kind": "stuck", "question": "How?", "options": options}}

    for i in range(2):
        msgs: list = []
        await runner._process_tool_calls(
            [{**call, "id": f"tc{i}"}], State.initial("g"), msgs, "t", {}, b"PRE", "xml", 0, _TurnRecord()
        )
        assert msgs[0].status == "error" and "call a device action tool now" in msgs[0].content
    assert not shown
    try:
        await runner._process_tool_calls(
            [{**call, "id": "tc3"}], State.initial("g"), [], "t", {}, b"PRE", "xml", 0, _TurnRecord()
        )
    except Exception:
        pass
    assert shown and "could not act on your previous answer" in shown[0]["reason"]


def test_requested_literal_inside_another_requested_value_is_not_counted_present(tmp_path):
    """Run e60b1cec: a value seen only inside another requested value (there "Pham" inside
    the email) passed the L-058 completion check. Same shape with two extracted literals:
    a phone number that only appears inside the email address."""
    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal='Save phone "0987654321" and email "0987654321@example.com"')
    runner.executor._typed_values = ["0987654321@example.com"]
    state = State.initial("g")
    state.indexed_elements = [{"text": "0987654321@example.com", "center": [1, 1]}]
    assert runner._consume_missing_requested_literals(state, '[1] "0987654321@example.com"') == ["0987654321"]

    runner2 = None
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner2 = FlashRunner(ctx, goal='Save phone "0987654321" and email "0987654321@example.com"')
    runner2.executor._typed_values = ["0987654321", "0987654321@example.com"]
    assert runner2._consume_missing_requested_literals(state, "") == []


def test_quoted_values_missing_at_completion_are_reminded_once(tmp_path):
    """Run e60b1cec: the contact was saved as "Tuan" only and reported complete. Quoted values
    are reminded once (L-078) and the email holding "pham" does not count as "Pham"."""
    goal = ('Create a contact with First name "Tuan", Last name "Pham", Phone "0987654321" '
            'and Email "tuan.pham@example.com", then save it.')
    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal=goal)
    runner.executor._typed_values = ["tuan", "0987654321", "tuan.pham@example.com"]
    state = State.initial("g")
    state.indexed_elements = [
        {"text": "Tuan", "center": [1, 1]},
        {"text": "0987654321", "center": [1, 2]},
        {"text": "tuan.pham@example.com", "center": [1, 3]},
    ]
    assert runner._consume_missing_requested_literals(state, "") == []
    assert runner._consume_missing_requested_literals(state, "", quoted=True) == ["Pham"]
    assert runner._consume_missing_requested_literals(state, "", quoted=True) == []  # once


def _declined_runner(text):
    from artemis.agents.flash.runner import FlashRunner

    r = FlashRunner.__new__(FlashRunner)
    r._declined_choice = {
        "text": text,
        "options": [
            {"id": "1", "label": "Trà Sữa Nọng Nguyễn Thị Định"},
            {"id": "2", "label": "Trà Sữa HongKong Baley"},
        ],
        "refused": False,
    }
    return r


def test_tap_on_an_option_the_user_declined_is_refused_once():
    """acd44f36: the user answered 'wrong screen, go back', the model tapped option 1 anyway."""
    r = _declined_runner("bạn đang đi vào sai cái rồi phải chọn food mới đúng hãy back về đi")
    args = {"target": [303, 300], "target_description": "Trà Sữa Nọng Nguyễn Thị Định option"}

    note = r._declined_option_tap("click", args, [], None)
    assert note and "did not pick" in note and "back về đi" in note
    assert r._declined_option_tap("click", args, [], None) is None  # never trap the model
    # Going back is not a tap on an option.
    assert _declined_runner("back").__class__._declined_option_tap(
        _declined_runner("back"), "press_key", {"key": "BACK"}, [], None
    ) is None


def test_option_named_by_the_users_own_words_stays_tappable():
    by_number = _declined_runner("chọn cái số 2 nhé")
    assert by_number._declined_option_tap(
        "click", {"target": 7}, [{"index": 7, "text": "Trà Sữa HongKong Baley"}], None
    ) is None
    by_name = _declined_runner("lấy Trà Sữa Nọng Nguyễn Thị Định")
    assert by_name._declined_option_tap(
        "click", {"target_description": "Trà Sữa Nọng Nguyễn Thị Định"}, [], None
    ) is None


@pytest.mark.asyncio
async def test_wait_for_user_choice_persists_history_ledger_on_resolve_and_cancel(tmp_path, monkeypatch):
    from artemis.agents.flash.user_choice import (
        USER_CHOICES_FILENAME,
        read_user_choice_history,
    )

    monkeypatch.setattr(trace_store, "TRACES_DIR", str(tmp_path))
    sid = "sess-history-1"
    trace_dir = tmp_path / sid
    trace_store.init_trace(sid, "goal", "flash")

    published: list[tuple[str, dict]] = []
    engine = SimpleNamespace(_publish=lambda evt, data: published.append((evt, data)))

    # 1. Resolved confirm_rules question with source='mcp'
    async def driver_resolve():
        while read_pending_choice(trace_dir) is None:
            await asyncio.sleep(0.01)
        pending = read_pending_choice(trace_dir)
        write_choice_answer(
            trace_dir,
            {
                "choice_id": pending["choice_id"],
                "type": "custom",
                "text": "Không được lưu liên hệ",
                "source": "mcp",
            },
        )

    t1 = asyncio.create_task(driver_resolve())
    ans, waited = await wait_for_user_choice(
        trace_dir=trace_dir,
        session_id=sid,
        kind="confirm_rules",
        question="Kiểm tra lại yêu cầu trước khi chạy?",
        options=[{"id": "1", "label": "Đúng, bắt đầu chạy"}],
        reason="PHẢI LÀM:\n• điền tên",
        data_engine=engine,
        poll_interval_s=0.01,
    )
    await t1
    assert ans["source"] == "mcp"
    assert waited >= 0.0

    # 2. Cancelled confirm_tap question
    t2 = asyncio.create_task(
        wait_for_user_choice(
            trace_dir=trace_dir,
            session_id=sid,
            kind="confirm_tap",
            question="Cho bấm Save?",
            options=[{"id": "1", "label": "Cho bấm"}, {"id": "2", "label": "Không bấm"}],
            reason="Luật của bạn: không lưu",
            data_engine=engine,
            poll_interval_s=0.01,
        )
    )
    while read_pending_choice(trace_dir) is None:
        await asyncio.sleep(0.01)
    t2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t2

    # History ledger persists across cleanups
    assert (trace_dir / USER_CHOICES_FILENAME).is_file()
    records = read_user_choice_history(trace_dir)
    assert len(records) == 2
    assert records[0]["kind"] == "confirm_rules"
    assert records[0]["status"] == "resolved"
    assert records[0]["reason"] == "PHẢI LÀM:\n• điền tên"
    assert records[0]["answer"]["source"] == "mcp"
    assert "Không được lưu liên hệ" in records[0]["answer_summary"]
    assert records[1]["kind"] == "confirm_tap"
    assert records[1]["status"] == "cancelled"
    assert records[1]["answer"]["type"] == "cancelled"

    resolved_events = [data for evt, data in published if evt == "user_choice_resolved"]
    assert len(resolved_events) == 2
    assert resolved_events[0]["record"]["choice_id"] == records[0]["choice_id"]
    assert resolved_events[1]["record"]["status"] == "cancelled"


def test_trace_82c523b8_selectable_group_no_false_positives_and_keeps_sugar_ice_form():
    """Real UI snapshots from trace 82c523b8 (Turn 4, 9, 17 must not trigger
    selectable_group_notice; Turn 14 Sugar/Ice form must still be detected)."""
    from artemis.agents.flash.user_choice import find_selectable_group

    W, H = 1280, 2772

    def px(l, t, r, b):
        return (l * W // 1000, t * H // 1000, r * W // 1000, b * H // 1000)

    # Turn 4: Grab Food home with Ad merchant cards & right-edge action buttons [22], [23]
    turn4_els = [
        _el("What shall we deliver?", px(162, 149, 588, 176)),
        _el("Popular Restaurants", px(40, 432, 515, 475)),
        _el("Ad   Cơm Tấm Phúc Lộc Thọ - Nguyễn Duy Trinh", px(362, 501, 873, 525)),
        _el("Ad", px(372, 506, 406, 521)),
        _el("88.000", px(40, 796, 164, 819)),
        _el("Combo Cơm Sườn Bì Chả & Canh", px(40, 824, 319, 871)),
        _el("Ad   Cháo Sườn Phong - Đường Số 5", px(362, 924, 873, 947)),
        _el("Ad", px(372, 928, 406, 944)),
        _el("", px(873, 485, 995, 541), cls="android.view.ViewGroup", is_icon=True),
        _el("", px(873, 908, 995, 964), cls="android.view.ViewGroup", is_icon=True),
    ]
    assert find_selectable_group(turn4_els, width=W, height=H) == (None, [])

    # Turn 9: Store header + COMBO card + For You grid with '+' buttons [28], [30] and OCR [29]
    turn9_els = [
        _el("Today's Offer", px(40, 488, 353, 531)),
        _el("COMBO 5 LY 135K, 135.000", px(30, 540, 970, 698)),
        _el("135.000", px(355, 591, 496, 614)),
        _el("For You", px(40, 726, 210, 769)),
        _el("", px(40, 68, 142, 115), cls="android.view.ViewGroup", is_icon=True),
        _el("", px(825, 623, 946, 679), cls="android.view.ViewGroup", is_icon=True),
        _el("Sundaverongrabmore", px(337, 915, 459, 970), is_ocr=True),
        _el("", px(837, 915, 959, 970), cls="android.view.ViewGroup", is_icon=True),
    ]
    assert find_selectable_group(turn9_els, width=W, height=H) == (None, [])

    # Turn 17: Merchant menu after adding item (filter button + '+' buttons + OCR titles)
    turn17_els = [
        _el("Today's Offer", px(71, 137, 293, 160)),
        _el("Vegetarian", px(629, 137, 807, 160)),
        _el("1", px(391, 428, 406, 449)),
        _el("27.000", px(40, 510, 158, 533)),
        _el("33.000", px(40, 809, 164, 832)),
        _el("", px(40, 68, 142, 115), cls="android.view.ViewGroup", is_icon=True),
        _el("", px(847, 129, 969, 176), cls="android.view.ViewGroup", is_icon=True),
        _el("", px(837, 410, 959, 467), cls="android.view.ViewGroup", is_icon=True),
        _el("", px(337, 689, 459, 746), cls="android.view.ViewGroup", is_icon=True),
        _el("", px(837, 689, 959, 746), cls="android.view.ViewGroup", is_icon=True),
        _el("SUNDAVERSIO", px(172, 408, 369, 448), is_ocr=True),
        _el("Basketolltem", px(121, 922, 381, 938), is_ocr=True),
    ]
    assert find_selectable_group(turn17_els, width=W, height=H) == (None, [])

    # Turn 14: Sugar/Ice customization sheet must still be detected as a selectable group.
    turn14_els = [
        _el("Đường", px(40, 463, 185, 507)),
        _el("Optional, max 1", px(713, 473, 939, 493)),
        _el("100 % Ngọt", px(172, 521, 393, 549)),
        _el("50% Ngọt", px(172, 572, 362, 601)),
        _el("Đá", px(40, 648, 101, 692)),
        _el("Optional, max 1", px(713, 658, 939, 678)),
        _el("Đá Bình Thường", px(172, 706, 478, 734)),
        _el("Ít Đá", px(172, 757, 261, 786)),
        _el("Đá Riêng", px(172, 809, 342, 837)),
        _el("Không Đá", px(172, 861, 359, 889)),
        _el("Toppings", px(40, 937, 251, 970)),
        _el("", px(30, 507, 152, 558), data_kind="radio"),
        _el("", px(30, 558, 152, 615), data_kind="radio"),
        _el("", px(30, 692, 152, 743), data_kind="radio"),
        _el("", px(30, 743, 152, 795), data_kind="radio"),
        _el("", px(30, 795, 152, 847), data_kind="radio"),
        _el("", px(30, 847, 152, 903), data_kind="radio"),
    ]
    multi, labels = find_selectable_group(turn14_els, width=W, height=H)
    assert multi is True  # two groups (Đường, Đá)
    assert labels == ["100 % Ngọt", "50% Ngọt", "Đá Bình Thường", "Ít Đá", "Đá Riêng", "Không Đá"]


def test_extract_form_groups_splits_headers_verbatim_rules_details_and_horizontal_row():
    """Lỗi 3A: split multi-group forms cleanly using geometry + verbatim rule digits only."""
    from artemis.agents.flash.user_choice import (
        extract_form_groups,
        infer_group_selection_mode,
        selectable_group_notice,
    )

    assert infer_group_selection_mode("Pick 1") == (False, 1)
    assert infer_group_selection_mode("Optional, max 16") == (True, 16)
    assert infer_group_selection_mode("Pick 2") == (True, 2)
    assert infer_group_selection_mode("Optional") == (True, None)

    W, H = 1280, 2772

    def px(l, t, r, b):
        return (l * W // 1000, t * H // 1000, r * W // 1000, b * H // 1000)

    # Real Grab Turn 13 (9420ce72): Mức Đá (Pick 1) + Topping (Optional, max 16) + cut-off row [29]/[19]
    turn13_els = [
        _el("Mức Đá", px(40, 511, 205, 555)),
        _el("Pick 1", px(853, 521, 939, 541)),
        _el("Đá vừa", px(172, 569, 306, 597)),
        _el("Đá ít", px(172, 620, 260, 648)),
        _el("Đá riêng", px(172, 672, 332, 700)),
        _el("Không đá", px(172, 724, 355, 752)),
        _el("Topping", px(40, 800, 228, 843)),
        _el("Optional, max 16", px(693, 809, 939, 829)),
        _el("Bánh flan", px(172, 857, 351, 885)),
        _el("+8.000", px(800, 858, 939, 884)),
        _el("Trân châu đường đen", px(172, 909, 580, 937)),
        _el("+7.000", px(807, 909, 939, 936)),
        _el("Trân châu trắng 3Q", px(172, 960, 543, 970)),
        _el("+7.000", px(807, 961, 939, 970)),
        _el("", px(30, 555, 152, 606), data_kind="radio"),
        _el("", px(30, 606, 152, 658), data_kind="radio"),
        _el("", px(30, 658, 152, 709), data_kind="radio"),
        _el("", px(30, 709, 152, 766), data_kind="radio"),
        _el("", px(30, 843, 152, 895), data_kind="checkbox"),
        _el("", px(30, 895, 152, 946), data_kind="checkbox"),
        _el("", px(30, 946, 152, 970), data_kind="checkbox"),
    ]
    groups = extract_form_groups(turn13_els, width=W, height=H)
    assert len(groups) == 2
    assert groups[0]["title"] == "Mức Đá"
    assert groups[0]["rule"] == "Pick 1"
    assert groups[0]["multi_select"] is False
    assert groups[0]["max_select"] == 1
    assert [o["label"] for o in groups[0]["options"]] == [
        "Đá vừa",
        "Đá ít",
        "Đá riêng",
        "Không đá",
    ]
    assert groups[1]["title"] == "Topping"
    assert groups[1]["rule"] == "Optional, max 16"
    assert groups[1]["multi_select"] is True
    assert groups[1]["max_select"] == 16
    assert groups[1]["options"] == [
        {"label": "Bánh flan", "detail": "+8.000"},
        {"label": "Trân châu đường đen", "detail": "+7.000"},
        {"label": "Trân châu trắng 3Q", "detail": "+7.000"},
    ]
    notice = selectable_group_notice(True, ["Đá vừa", "Đá ít"], groups=groups)
    assert "Mức Đá (Pick 1)" in notice and "Topping (Optional, max 16)" in notice

    # Horizontal row group (S / M / L) directly below a left-aligned header + rule
    horiz_els = [
        _el("Size", px(40, 380, 140, 420)),
        _el("Pick 1", px(850, 390, 940, 410)),
        _el("S", px(40, 435, 180, 490), data_kind="block"),
        _el("M", px(200, 435, 340, 490), data_kind="block"),
        _el("L", px(360, 435, 500, 490), data_kind="block"),
    ]
    h_groups = extract_form_groups(horiz_els, width=W, height=H)
    assert len(h_groups) == 1
    assert h_groups[0]["title"] == "Size"
    assert h_groups[0]["multi_select"] is False
    assert [o["label"] for o in h_groups[0]["options"]] == ["S", "M", "L"]

    # Feeds / menus must stay clean (0 false positives on extract_form_groups)
    assert extract_form_groups(
        [
            _el("Today's Offer", px(71, 137, 293, 160)),
            _el("Vegetarian", px(629, 137, 807, 160)),
            _el("88.000", px(40, 796, 164, 819)),
        ],
        width=W,
        height=H,
    ) == []


def test_grouped_form_options_validation_empty_skip_and_summary():
    """Grouped form_options validation, per-group constraints, blank optional skip, and summary."""
    from artemis.agents.flash.user_choice import (
        parse_choice_input,
        user_answer_summary,
        validate_ask_user_choice_args,
        validate_choice_selection,
    )

    ok, err, norm = validate_ask_user_choice_args(
        {
            "kind": "form_options",
            "question": "Chọn mức đá và topping",
            "options": [
                {"label": "Đá vừa", "group": "Mức Đá", "group_rule": "Pick 1"},
                {"label": "Đá ít", "group": "Mức Đá", "group_rule": "Pick 1"},
                {
                    "label": "Bánh flan",
                    "detail": "+8.000",
                    "group": "Topping",
                    "group_rule": "Optional, max 2",
                },
                {
                    "label": "Trân châu trắng 3Q",
                    "detail": "+7.000",
                    "group": "Topping",
                    "group_rule": "Optional, max 2",
                },
                {
                    "label": "Thạch dừa",
                    "detail": "+5.000",
                    "group": "Topping",
                    "group_rule": "Optional, max 2",
                },
            ],
        }
    )
    assert ok, err
    assert len(norm["groups"]) == 2
    assert norm["groups"][0]["multi_select"] is False
    assert norm["groups"][1]["multi_select"] is True
    assert norm["groups"][1]["max_select"] == 2

    pending = build_pending_choice_payload(
        choice_id="c-grp",
        session_id="sess-grp",
        kind="form_options",
        question=norm["question"],
        options=norm["options"],
        multi_select=norm["multi_select"],
        groups=norm["groups"],
    )

    # Picking 2 radio options in Mức Đá is rejected
    bad_radio, bad_err = validate_choice_selection(
        {"choice_id": "c-grp", "type": "options", "option_ids": ["1", "2"]},
        pending,
    )
    assert bad_radio is None and "chỉ được chọn 1" in (bad_err or "")

    # Picking >2 toppings in Topping (max 2) is rejected
    bad_cap, cap_err = validate_choice_selection(
        {"choice_id": "c-grp", "type": "options", "option_ids": ["1", "3", "4", "5"]},
        pending,
    )
    assert bad_cap is None and "tối đa 2" in (cap_err or "")

    # Leaving Topping unselected while picking Mức Đá (no default skip) succeeds
    only_ice, err_ice = validate_choice_selection(
        {"choice_id": "c-grp", "type": "options", "option_ids": ["1"]},
        pending,
    )
    assert err_ice is None and only_ice is not None
    assert user_answer_summary(only_ice) == "Mức Đá -> 1. Đá vừa"

    # Picking across both groups works via parse_choice_input and produces scoped summary
    parsed = parse_choice_input("1; 3, 5", pending)
    assert parsed == {"choice_id": "c-grp", "type": "options", "option_ids": ["1", "3", "5"]}
    ok_both, err_both = validate_choice_selection(parsed, pending)
    assert err_both is None and ok_both is not None
    assert user_answer_summary(ok_both) == (
        "Mức Đá -> 1. Đá vừa; Topping -> 3. Bánh flan, 5. Thạch dừa"
    )


@pytest.mark.asyncio
async def test_form_probe_across_scrolls_and_visual_tick_reminder(tmp_path, monkeypatch):
    """Auto-scroll form probe gathers hidden groups below fold and adds visual-tick reminder."""
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import _TurnRecord

    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    ctx.device = SimpleNamespace(device_width=1280, device_height=2772)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="Đặt trà sữa")

    W, H = 1280, 2772

    def px(l, t, r, b):
        return (l * W // 1000, t * H // 1000, r * W // 1000, b * H // 1000)

    screen1_els = [
        _el("Mức Đá", px(40, 511, 205, 555)),
        _el("Pick 1", px(853, 521, 939, 541)),
        _el("Đá vừa", px(172, 569, 306, 597)),
        _el("Đá ít", px(172, 620, 260, 648)),
        _el("", px(30, 555, 152, 606), data_kind="radio"),
        _el("", px(30, 606, 152, 658), data_kind="radio"),
    ]
    screen2_els = [
        _el("Topping", px(40, 200, 228, 243)),
        _el("Optional, max 16", px(693, 209, 939, 229)),
        _el("Bánh flan", px(172, 257, 351, 285)),
        _el("+8.000", px(800, 258, 939, 284)),
        _el("Trân châu trắng 3Q", px(172, 309, 543, 337)),
        _el("+7.000", px(807, 309, 939, 336)),
        _el("", px(30, 243, 152, 295), data_kind="radio"),
        _el("", px(30, 295, 152, 346), data_kind="radio"),
    ]

    state = State.initial("Đặt trà sữa")
    state.screen_scrollable = True
    state.indexed_elements = screen1_els
    state.latest_screenshot = str(tmp_path / "shot.png")

    swipe_down_calls = 0
    applied_clicks: list[dict] = []

    async def fake_execute(name, args, tc_id, st, **_kwargs):
        nonlocal swipe_down_calls
        if name == "click":
            applied_clicks.append(dict(args))
            return ToolExecutionResult(
                tool_call_id=tc_id, tool_name="click", status="success", text_summary="Tapped."
            )
        assert name == "swipe"
        if args.get("direction") == "down":
            swipe_down_calls += 1
            if swipe_down_calls == 1:
                st.indexed_elements = screen2_els
                return ToolExecutionResult(
                    tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="Swiped down."
                )
            return ToolExecutionResult(
                tool_call_id=tc_id,
                tool_name="swipe",
                status="success",
                text_summary="Reached the BOTTOM edge.",
            )
        st.indexed_elements = screen1_els
        return ToolExecutionResult(
            tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="Swiped up."
        )

    runner.executor.execute = fake_execute
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", '[1] "A" 0,0,10,10'))
    monkeypatch.setattr(
        runner_mod,
        "observe",
        AsyncMock(return_value=(SimpleNamespace(ok=True, screenshot_path=state.latest_screenshot), None)),
    )

    captured_wait_kwargs: dict = {}

    async def fake_wait(**kwargs):
        captured_wait_kwargs.update(kwargs)
        return (
            {
                "choice_id": "c-probe",
                "type": "options",
                "option_ids": ["1"],
                "labels": ["Đá vừa"],
                "group_selections": [
                    {"id": "g1", "title": "Mức Đá", "rule": "Pick 1", "option_ids": ["1"], "labels": ["Đá vừa"]},
                    {"id": "g2", "title": "Topping", "rule": "Optional, max 16", "option_ids": [], "labels": []},
                ],
            },
            0.2,
        )

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)

    msgs: list = []
    call = {
        "id": "tc-form",
        "name": "ask_user_choice",
        "args": {
            "kind": "form_options",
            "question": "Chọn tuỳ chọn",
            "options": [
                {"label": "Đá vừa", "group": "Mức Đá", "group_rule": "Pick 1"},
                {"label": "Đá ít", "group": "Mức Đá", "group_rule": "Pick 1"},
            ],
        },
    }
    await runner._process_tool_calls(
        [call], state, msgs, "t", {}, b"PRE", "xml", 0, _TurnRecord()
    )
    assert runner._turn_ended_by_user_choice is True
    assert swipe_down_calls == 2  # swiped once for Topping, stopped cleanly at BOTTOM edge
    assert [g["title"] for g in captured_wait_kwargs["groups"]] == ["Mức Đá", "Topping"]
    assert [o["label"] for o in captured_wait_kwargs["options"]] == [
        "Đá vừa",
        "Đá ít",
        "Bánh flan",
        "Trân châu trắng 3Q",
    ]
    assert len(applied_clicks) == 1 and applied_clicks[0].get("target_description") == "Đá vừa"
    tool_content = msgs[0].content
    # this phone has no picture to show the tick, and a tap alone proves nothing (L-276)
    assert "NOT confirmed: " in tool_content and "Đá vừa" in tool_content.split("NOT confirmed: ")[1]
    assert "Topping -> (none chosen: leave unselected)" in tool_content


def test_extract_form_groups_ignores_top_bar_back_button_beside_pinned_title():
    from artemis.agents.flash.user_choice import extract_form_groups

    els = [
        _el("COMBO 3 LY SIGNATURE MAYCHA", (162, 75, 837, 109)),
        _el("", (40, 68, 142, 115), data_kind="icon"),  # Back button at 6.8%
        _el("Chọn Ly 2", (40, 471, 254, 515)),
        _el("Pick 1", (853, 481, 939, 501)),
        _el("Triple Luck Choco M", (172, 529, 565, 557)),
        _el("", (30, 515, 152, 566), data_kind="radio"),
        _el("Triple Luck Choco L", (172, 580, 552, 608)),
        _el("", (30, 566, 152, 618), data_kind="radio"),
    ]
    groups = extract_form_groups(els, width=1000, height=1000)
    assert len(groups) == 1
    assert groups[0]["title"] == "Chọn Ly 2"
    labels = [o["label"] for o in groups[0]["options"]]
    assert "COMBO 3 LY SIGNATURE MAYCHA" not in labels
    assert labels == ["Triple Luck Choco M", "Triple Luck Choco L"]

    # Custom options starting at 10% height (below the 9% top bar cutoff) are kept.
    high_els = [
        _el("", (40, 65, 142, 88), data_kind="icon"),
        _el("Option Near Top A", (172, 102, 500, 130)),
        _el("", (30, 95, 152, 140), data_kind="radio"),
        _el("Option Near Top B", (172, 152, 500, 180)),
        _el("", (30, 145, 152, 190), data_kind="radio"),
    ]
    high_groups = extract_form_groups(high_els, width=1000, height=1000)
    assert [o["label"] for g in high_groups for o in g["options"]] == [
        "Option Near Top A",
        "Option Near Top B",
    ]


@pytest.mark.asyncio
async def test_probe_merges_same_title_missing_rule_and_split_headerless_tail(tmp_path, monkeypatch):
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import FlashRunner

    # Screen 1: Đá (Optional, max 1) + Toppings (Optional, max 19) start
    screen1 = [
        _el("Đá", (40, 300, 120, 340)),
        _el("Optional, max 1", (713, 310, 939, 330)),
        _el("Đá Bình Thường", (172, 360, 478, 390)),
        _el("", (30, 350, 152, 400), data_kind="radio"),
        _el("Ít Đá", (172, 412, 261, 442)),
        _el("", (30, 402, 152, 452), data_kind="radio"),
        _el("Toppings", (40, 500, 250, 540)),
        _el("Optional, max 19", (693, 510, 939, 530)),
        _el("Trân Châu Hoàng Kim", (172, 560, 500, 590)),
        _el("", (30, 550, 152, 600), data_kind="radio"),
        _el("Bánh Flan", (172, 612, 380, 642)),
        _el("", (30, 602, 152, 652), data_kind="radio"),
    ]
    # Screen 2: Đá clipped its rule ("Optional, max 1" missing), followed by Toppings continuation
    screen2 = [
        _el("Đá", (40, 150, 120, 190)),
        _el("Đá Bình Thường", (172, 210, 478, 240)),
        _el("", (30, 200, 152, 250), data_kind="radio"),
        _el("Ít Đá", (172, 262, 261, 292)),
        _el("", (30, 252, 152, 302), data_kind="radio"),
        _el("Toppings", (40, 350, 250, 390)),
        _el("Optional, max 19", (693, 360, 939, 380)),
        _el("Trân Châu Hoàng Kim", (172, 410, 500, 440)),
        _el("", (30, 400, 152, 450), data_kind="radio"),
        _el("Bánh Flan", (172, 462, 380, 492)),
        _el("", (30, 452, 152, 502), data_kind="radio"),
        _el("Trân Châu Đen", (172, 514, 420, 544)),
        _el("", (30, 504, 152, 554), data_kind="radio"),
    ]
    # Screen 3: Headerless tail of Toppings split across 2 vertical clusters (gap > 2.5*h)
    screen3 = [
        _el("Thạch Sợi", (172, 180, 400, 210)),
        _el("", (30, 170, 152, 220), data_kind="radio"),
        _el("Sương Sáo", (172, 232, 380, 262)),
        _el("", (30, 222, 152, 272), data_kind="radio"),
        _el("Combo 6 Topping", (172, 550, 450, 580)),
        _el("", (30, 540, 152, 590), data_kind="radio"),
        _el("Trân Châu Matcha", (172, 602, 460, 632)),
        _el("", (30, 592, 152, 642), data_kind="radio"),
    ]

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(
        device=SimpleNamespace(device_width=1000, device_height=1000, device_id="t"),
        tmp_path=tmp_path,
    )
    runner.controller = None
    runner._user_choice_max_form_options = 60
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", "[]"))
    monkeypatch.setattr(
        runner_mod,
        "observe",
        AsyncMock(return_value=(SimpleNamespace(ok=True, screenshot_path=str(tmp_path / "shot.png")), None)),
    )
    state = SimpleNamespace(
        screen_scrollable=True,
        indexed_elements=screen1,
        latest_screenshot=str(tmp_path / "shot.png"),
        ui_change_history=[],
    )
    swipes = 0

    async def fake_execute(name, args, tc_id, st):
        nonlocal swipes
        if args["direction"] == "down":
            swipes += 1
            if swipes == 1:
                st.indexed_elements = screen2
                return ToolExecutionResult(tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="Scrolled down.")
            if swipes == 2:
                st.indexed_elements = screen3
                return ToolExecutionResult(tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="Scrolled down.")
            return ToolExecutionResult(tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="No visible change; already at BOTTOM.")
        st.indexed_elements = screen1
        return ToolExecutionResult(tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="Scrolled up.")

    runner.executor = SimpleNamespace(execute=fake_execute)
    args = {
        "kind": "form_options",
        "question": "Chọn?",
        "options": [{"label": "Đá Bình Thường", "group": "Đá", "group_rule": "Optional, max 1"}],
    }
    await runner._collect_form_groups_across_scrolls(state, args, "tc_merge")
    assert [g["title"] for g in args["groups"]] == ["Đá", "Toppings"]
    ice_opts = [o["label"] for o in args["options"] if o.get("group") == "Đá"]
    top_opts = [o["label"] for o in args["options"] if o.get("group") == "Toppings"]
    assert ice_opts == ["Đá Bình Thường", "Ít Đá"]
    assert top_opts == ["Trân Châu Hoàng Kim", "Bánh Flan", "Trân Châu Đen", "Thạch Sợi", "Sương Sáo", "Combo 6 Topping", "Trân Châu Matcha"]


def test_selectable_group_notice_tracks_group_titles_separately():
    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.user_choice_enabled = True
    runner._default_ask_on_choice = True
    runner._default_ask_when_stuck = True
    runner.ctx = SimpleNamespace(data_engine=None, device=SimpleNamespace(device_width=1000, device_height=1000))

    ly1 = [
        _el("Chọn Ly 1", (40, 488, 248, 531)),
        _el("Pick 1", (853, 497, 939, 518)),
        _el("Triple Luck Choco M", (172, 545, 565, 573)),
        _el("", (30, 531, 152, 583), data_kind="radio"),
        _el("Triple Luck Choco L", (172, 597, 552, 625)),
        _el("", (30, 583, 152, 634), data_kind="radio"),
    ]
    ly3 = [
        _el("Chọn Ly 3", (40, 488, 248, 531)),
        _el("Pick 1", (853, 497, 939, 518)),
        _el("Triple Luck Choco M", (172, 545, 565, 573)),
        _el("", (30, 531, 152, 583), data_kind="radio"),
        _el("Triple Luck Choco L", (172, 597, 552, 625)),
        _el("", (30, 583, 152, 634), data_kind="radio"),
    ]
    notices1: list[str] = []
    runner._add_comparable_items_hint(SimpleNamespace(indexed_elements=ly1), notices1)
    assert len(notices1) == 1
    # Same group title stays suppressed; different group title with identical options fires again.
    notices_repeat: list[str] = []
    runner._add_comparable_items_hint(SimpleNamespace(indexed_elements=ly1), notices_repeat)
    assert notices_repeat == []
    notices3: list[str] = []
    runner._add_comparable_items_hint(SimpleNamespace(indexed_elements=ly3), notices3)
    assert len(notices3) == 1 and "Chọn Ly 3" in notices3[0]


def test_find_comparable_items_ignores_social_feed_unlabeled_icon_row():
    from artemis.agents.flash.user_choice import find_comparable_items

    # A social feed post has an action toolbar (Like / Comment / Share icons side-by-side
    # within <28% width) above OCR caption lines — must NOT falsely trigger pick_item.
    feed_els = [
        _el("", (40, 420, 110, 465), cls="android.widget.ImageView", is_icon=True),
        _el("", (140, 420, 210, 465), cls="android.widget.ImageView", is_icon=True),
        _el("", (240, 420, 310, 465), cls="android.widget.ImageView", is_icon=True),
        _el("Sunny weekend coffee walk with friends", (40, 480, 700, 505), is_ocr=True, ocr_virtual=True),
        _el("", (40, 820, 110, 865), cls="android.widget.ImageView", is_icon=True),
        _el("", (140, 820, 210, 865), cls="android.widget.ImageView", is_icon=True),
        _el("Trying a new pastry recipe at home today", (40, 880, 720, 905), is_ocr=True, ocr_virtual=True),
    ]
    assert find_comparable_items(feed_els, 1000, 1000) == []


@pytest.mark.asyncio
async def test_probe_merges_shared_option_tail_into_last_group_not_dropped_by_earlier_group(tmp_path, monkeypatch):
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import FlashRunner

    # Screen k: Chọn Ly 1 (full 4 options) + Chọn Ly 2 (header + first 3 options; 'Oreo Mint L' still below fold)
    screen1 = [
        _el("Chọn Ly 1", (40, 120, 254, 155)),
        _el("Pick 1", (853, 125, 939, 145)),
        _el("Triple Luck Choco M", (172, 170, 565, 198)),
        _el("", (30, 160, 152, 205), data_kind="radio"),
        _el("Triple Luck Choco L", (172, 220, 552, 248)),
        _el("", (30, 210, 152, 255), data_kind="radio"),
        _el("Oreo Mint M", (172, 270, 500, 298)),
        _el("", (30, 260, 152, 305), data_kind="radio"),
        _el("Oreo Mint L", (172, 320, 500, 348)),
        _el("", (30, 310, 152, 355), data_kind="radio"),
        _el("Chọn Ly 2", (40, 460, 254, 495)),
        _el("Pick 1", (853, 465, 939, 485)),
        _el("Triple Luck Choco M", (172, 510, 565, 538)),
        _el("", (30, 500, 152, 545), data_kind="radio"),
        _el("Triple Luck Choco L", (172, 560, 552, 588)),
        _el("", (30, 550, 152, 595), data_kind="radio"),
        _el("Oreo Mint M", (172, 610, 500, 638)),
        _el("", (30, 600, 152, 645), data_kind="radio"),
    ]
    # Screen k+1: header 'Chọn Ly 2' scrolled off top; top headerless cluster has
    # Oreo Mint M + Oreo Mint L (which already exist in Chọn Ly 1, NOT in Chọn Ly 2's partial list!).
    screen2 = [
        _el("Oreo Mint M", (172, 130, 500, 158)),
        _el("", (30, 120, 152, 165), data_kind="radio"),
        _el("Oreo Mint L", (172, 180, 500, 208)),
        _el("", (30, 170, 152, 215), data_kind="radio"),
        _el("Chọn Ly 3", (40, 460, 254, 495)),
        _el("Pick 1", (853, 465, 939, 485)),
        _el("Triple Luck Choco M", (172, 510, 565, 538)),
        _el("", (30, 500, 152, 545), data_kind="radio"),
        _el("Triple Luck Choco L", (172, 560, 552, 588)),
        _el("", (30, 550, 152, 595), data_kind="radio"),
    ]
    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000, device_id="t"), tmp_path=tmp_path)
    runner.controller = None
    runner._user_choice_max_form_options = 60
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", "[]"))
    monkeypatch.setattr(
        runner_mod,
        "observe",
        AsyncMock(return_value=(SimpleNamespace(ok=True, screenshot_path=str(tmp_path / "s.png")), None)),
    )
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=screen1, latest_screenshot=str(tmp_path / "s.png"), ui_change_history=[])
    swipes = 0

    async def fake_execute(name, args, tc_id, st, **_kwargs):
        nonlocal swipes
        if args["direction"] == "down":
            swipes += 1
            if swipes == 1:
                st.indexed_elements = screen2
                return ToolExecutionResult(tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="Scrolled down.")
            return ToolExecutionResult(tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="No visible change.")
        st.indexed_elements = screen1
        return ToolExecutionResult(tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="Scrolled up.")

    runner.executor = SimpleNamespace(execute=fake_execute)
    args = {
        "kind": "form_options",
        "question": "Chọn?",
        "options": [{"label": "Triple Luck Choco M", "group": "Chọn Ly 1", "group_rule": "Pick 1"}],
    }
    await runner._collect_form_groups_across_scrolls(state, args, "tc_shared_tail")
    assert [g["title"] for g in args["groups"]] == ["Chọn Ly 1", "Chọn Ly 2", "Chọn Ly 3"]
    ly2_opts = [o["label"] for o in args["options"] if o.get("group") == "Chọn Ly 2"]
    assert ly2_opts == ["Triple Luck Choco M", "Triple Luck Choco L", "Oreo Mint M", "Oreo Mint L"]


@pytest.mark.asyncio
async def test_probe_drops_headerless_subset_repeat_when_header_clipped(tmp_path, monkeypatch):
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import FlashRunner

    # Screen 1: full group Chọn Ly 2 (4 options)
    screen1 = [
        _el("", (40, 110, 142, 155), data_kind="radio"),  # pinned icon at 11%
        _el("Chọn Ly 2", (40, 300, 254, 344)),
        _el("Pick 1", (853, 310, 939, 330)),
        _el("Option A", (172, 360, 400, 390)),
        _el("", (30, 350, 152, 400), data_kind="radio"),
        _el("Option B", (172, 412, 400, 442)),
        _el("", (30, 402, 152, 452), data_kind="radio"),
        _el("Option C", (172, 464, 400, 494)),
        _el("", (30, 454, 152, 504), data_kind="radio"),
        _el("Option D", (172, 516, 400, 546)),
        _el("", (30, 506, 152, 556), data_kind="radio"),
    ]
    # Screen 2 after scroll: header "Chọn Ly 2" clipped off under pinned bar while A, B, C stay visible;
    # pinned icon stays at identical bounds (40, 110, 142, 155) and Chọn Ly 3 is below.
    screen2 = [
        _el("", (40, 110, 142, 155), data_kind="radio"),
        _el("Option A", (172, 120, 400, 150)),
        _el("", (30, 110, 152, 160), data_kind="radio"),
        _el("Option B", (172, 172, 400, 202)),
        _el("", (30, 162, 152, 212), data_kind="radio"),
        _el("Option C", (172, 224, 400, 254)),
        _el("", (30, 214, 152, 264), data_kind="radio"),
        _el("Chọn Ly 3", (40, 480, 254, 524)),
        _el("Pick 1", (853, 490, 939, 510)),
        _el("Option X", (172, 540, 400, 570)),
        _el("", (30, 530, 152, 580), data_kind="radio"),
        _el("Option Y", (172, 592, 400, 622)),
        _el("", (30, 582, 152, 632), data_kind="radio"),
    ]
    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000, device_id="t"), tmp_path=tmp_path)
    runner.controller = None
    runner._user_choice_max_form_options = 60
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", "[]"))
    monkeypatch.setattr(
        runner_mod,
        "observe",
        AsyncMock(return_value=(SimpleNamespace(ok=True, screenshot_path=str(tmp_path / "s.png")), None)),
    )
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=screen1, latest_screenshot=str(tmp_path / "s.png"), ui_change_history=[])
    swipes = 0

    async def fake_execute(name, args, tc_id, st, **_kwargs):
        nonlocal swipes
        if args["direction"] == "down":
            swipes += 1
            if swipes == 1:
                st.indexed_elements = screen2
                return ToolExecutionResult(tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="Scrolled down.")
            return ToolExecutionResult(tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="No visible change.")
        st.indexed_elements = screen1
        return ToolExecutionResult(tool_call_id=tc_id, tool_name="swipe", status="success", text_summary="Scrolled up.")

    runner.executor = SimpleNamespace(execute=fake_execute)
    args = {
        "kind": "form_options",
        "question": "Chọn?",
        "options": [{"label": "Option A", "group": "Chọn Ly 2", "group_rule": "Pick 1"}],
    }
    await runner._collect_form_groups_across_scrolls(state, args, "tc_repeat")
    titles = [g["title"] for g in args["groups"]]
    assert titles == ["Chọn Ly 2", "Chọn Ly 3"]
    assert all(t.strip() for t in titles)


def test_unasked_comparable_item_tap_and_intermediate_stop_guards():
    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.user_choice_enabled = True
    runner._default_ask_on_choice = True
    runner._default_ask_when_stuck = True
    runner.ctx = SimpleNamespace(data_engine=None, device=SimpleNamespace(device_width=1000, device_height=1000))
    runner.executor = SimpleNamespace(commitment_mode="ask")
    runner._pending_comparable_pick = ["Trà Sữa Kem Trứng Khè M, 33.000", "Trà Sữa Truyền Thống M, 22.000"]

    els = [
        _el("Trà Sữa Kem Trứng Khè M, 33.000", (40, 195, 959, 340), index=5),
        _el("", (857, 278, 979, 334), cls="android.widget.Button", index=19),
    ]
    st = SimpleNamespace(indexed_elements=els)
    tap = {"target": 19, "target_description": "Add button for Trà Sữa Kem Trứng Khè M"}
    for _ in range(3):  # a resend is no answer of the user (L-254)
        assert runner._unasked_comparable_item_tap("click", tap, els, st) is not None
        assert runner._last_guard_event["matched_item"] == runner._pending_comparable_pick[0]


@pytest.mark.asyncio
async def test_form_probe_writes_trace_snapshots_and_guard_telemetry(tmp_path, monkeypatch):
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import FlashRunner, _TurnRecord
    from artemis.utils import ai_io_logger

    monkeypatch.setattr(ai_io_logger, "is_ai_io_debug_enabled", lambda: True)

    screen1 = [
        _el("Đá", (40, 200, 120, 240)),
        _el("Pick 1", (853, 210, 939, 230)),
        _el("Ít Đá", (172, 260, 300, 290)),
        _el("", (30, 250, 152, 300), data_kind="radio"),
        _el("Không Đá", (172, 312, 340, 342)),
        _el("", (30, 302, 152, 352), data_kind="radio"),
    ]
    screen2 = [
        _el("Không Đá", (172, 112, 340, 142)),  # last row of screen1, scrolled up: the anchor
        _el("Toppings", (40, 200, 250, 240)),
        _el("Optional, max 5", (693, 210, 939, 230)),
        _el("Thạch Chocolate", (172, 260, 480, 290)),
        _el("", (30, 250, 152, 300), data_kind="radio"),
        _el("Trân Châu Đen", (172, 312, 420, 342)),
        _el("", (30, 302, 152, 352), data_kind="radio"),
    ]

    init_shot = tmp_path / "init.png"
    init_shot.write_bytes(b"INITPNG")

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.user_choice_enabled = True
    runner._default_ask_on_choice = True
    runner._default_ask_when_stuck = True
    runner.goal = "Đặt trà sữa"
    runner.fast_burst = False
    runner.summarizer = None
    runner.controller = None
    runner._user_choice_max_form_options = 60
    runner._turn_rec = {"turn": 1, "actions": []}
    runner.ctx = SimpleNamespace(
        device=SimpleNamespace(device_width=1000, device_height=1000, device_id="t"),
        data_engine=SimpleNamespace(base_dir=tmp_path, current_session_id="sess_trace"),
        last_raw_observation=None,
    )
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", "[]"))
    monkeypatch.setattr(
        runner_mod,
        "observe",
        AsyncMock(return_value=(SimpleNamespace(ok=True, screenshot_path=str(init_shot)), None)),
    )
    state = SimpleNamespace(
        screen_scrollable=True,
        indexed_elements=screen1,
        latest_screenshot=str(init_shot),
        ui_change_history=[],
    )
    down_swipes = 0

    async def fake_execute(name, args, tc_id, st, **_kwargs):
        nonlocal down_swipes
        if args["direction"] == "down":
            down_swipes += 1
            if down_swipes == 1:
                st.indexed_elements = screen2
                return ToolExecutionResult(
                    tool_call_id=tc_id,
                    tool_name="swipe",
                    status="success",
                    text_summary="Scrolled down.",
                    screenshot_bytes=b"JPEG_DOWN_1",
                )
            return ToolExecutionResult(
                tool_call_id=tc_id,
                tool_name="swipe",
                status="success",
                text_summary="did not move when swiped",
                screenshot_bytes=b"JPEG_DOWN_2",
            )
        st.indexed_elements = screen1
        return ToolExecutionResult(
            tool_call_id=tc_id,
            tool_name="swipe",
            status="success",
            text_summary="Scrolled up.",
            screenshot_bytes=b"JPEG_BACK_1",
        )

    runner.executor = SimpleNamespace(
        execute=fake_execute,
        commitment_mode="ask",
        action_tool_names=frozenset({"click", "swipe"}),
    )
    runner._capture_post_screenshot = AsyncMock(return_value=None)
    runner._record_action_step = lambda *a, **kw: "step-1"
    runner._wf = None
    runner._loop_guard = None
    args = {
        "kind": "form_options",
        "question": "Chọn?",
        "options": [{"label": "Ít Đá", "group": "Đá", "group_rule": "Pick 1"}],
    }
    await runner._collect_form_groups_across_scrolls(state, args, "tc_trace")

    probe_file = tmp_path / "form_probe" / "tc_trace" / "probe.json"
    assert probe_file.is_file()
    probe_data = json.loads(probe_file.read_text(encoding="utf-8"))
    assert probe_data["stop_reason"] == "did_not_move"
    assert probe_data["scrolled"] == 1 and probe_data["back"] == 1
    assert [s["step"] for s in probe_data["steps"]] == ["initial", "down_1", "down_2", "back_1"]
    assert (tmp_path / "form_probe" / "tc_trace" / "step_down_1.jpg").read_bytes() == b"JPEG_DOWN_1"

    # Guard refusal on _execute_and_record_action puts structured 'guard' in _turn_rec and ai_io.log
    runner._pending_comparable_pick = ["Ô Long Sữa Rang XL, 39.000"]
    menu_els = [
        _el("Ô Long Sữa Rang XL, 39.000", (40, 868, 959, 970), index=14),
        _el("", (900, 919, 980, 955), cls="android.widget.Button", index=37, is_icon=True),
    ]
    state.indexed_elements = menu_els
    msgs: list = []
    monkeypatch.setattr(runner_mod, "wait_for_user_choice", AsyncMock(return_value=({"type": "auto"}, 0.0)))
    runner._user_choice_trace_dir = lambda: tmp_path
    await runner._execute_and_record_action(
        "click",
        {"target": 37, "target_description": "Add button"},
        "tc_guard",
        state,
        msgs,
        "",
        {},
        b"IMG",
        "[]",
        0,
        _TurnRecord(),
        index_elements=menu_els,
    )
    assert runner._turn_rec["actions"][-1]["guard"]["guard"] == "unasked_comparable_item"
    assert runner._turn_rec["actions"][-1]["guard"]["matched_index"] == 14

    # The user let the AI choose: the retry is sent, and another advisory guard pauses it once (L-225).
    runner.executor.execute = AsyncMock(return_value=ToolExecutionResult(
        tool_call_id="retry", tool_name="click", status="success", text_summary="Tapped."
    ))
    async def pending_refusal(*args, **kwargs):
        runner._last_guard_event = {"guard": "pending_form_selections", "context": "cta"}
        return "Pending picks"

    monkeypatch.setattr(runner, "_pending_picks_refusal", pending_refusal)
    for tc in ("paused", "retry"):
        await runner._execute_and_record_action(
            "click", {"target": 37, "target_description": "Add button"}, tc, state,
            msgs, "", {}, b"IMG", "[]", 0, _TurnRecord(), index_elements=menu_els,
        )
    assert [msg.tool_call_id for msg in msgs] == ["tc_guard", "paused", "retry"]
    runner.executor.execute.assert_awaited_once()
    assert runner._turn_rec["actions"][-1]["guard_advice"] == ["pending_form_selections"]

    # L-106: a tap a local guard refused never reached the device; LoopGuard must
    # not count it (its STOP_AT=3 stopped runs before a guard's own cap released).
    noted: list = []
    runner._loop_guard = SimpleNamespace(note=lambda *a, **k: noted.append(a), stop_reason=None)
    runner.ctx.last_raw_observation = {"elements": []}
    runner._mis_aimed_tap = lambda *a, **k: "Tap not sent: test refusal."
    for i in range(3):
        await runner._execute_and_record_action(
            "click",
            {"target": 37, "target_description": "Add button"},
            f"tc_guard_{i}",
            state,
            msgs,
            "",
            {},
            b"IMG",
            "[]",
            0,
            _TurnRecord(),
            index_elements=menu_els,
        )
    assert noted == []
    runner._loop_guard = None
    del runner._mis_aimed_tap

    ai_log_text = (tmp_path / "ai_io.log").read_text(encoding="utf-8")
    assert "DIAGNOSTIC | Form Probe (tc_trace)" in ai_log_text
    assert "stop_reason=did_not_move" in ai_log_text
    assert "Choice Merge (tc_trace)" in ai_log_text
    assert (tmp_path / "form_probe" / "tc_trace" / "choice_merge.json").is_file()
    assert "Guard blocked click (unasked_comparable_item)" in ai_log_text


def test_merge_form_options_strips_stale_id_drops_group_title_and_inherits_required():
    from artemis.agents.flash.user_choice import extract_form_groups, merge_form_options_across_screens

    # Reproduce b95ea0d0 Turn 30: parent header 'Delivery instructions' (required) sits
    # immediately above child header 'Hand it to me' (no options in between), which owns
    # 'Meet at lobby' and 'Other'.
    els = [
        _el("Delivery instructions *", (40, 566, 507, 599)),
        _el("Hand it to me", (233, 647, 496, 674)),
        _el("Meet at lobby", (81, 722, 807, 749)),
        _el("", (807, 707, 928, 764), data_kind="radio"),
        _el("Other", (81, 778, 807, 805)),
        _el("", (807, 764, 928, 820), data_kind="radio"),
        # Another headed group so form validation keeps the screen groups:
        _el("Block / floor *", (40, 200, 350, 235)),
        _el("A1", (81, 260, 200, 290)),
        _el("", (807, 250, 928, 300), data_kind="radio"),
        _el("A2", (81, 320, 200, 350)),
        _el("", (807, 310, 928, 360), data_kind="radio"),
    ]
    groups = extract_form_groups(els, width=1000, height=1000)
    by_title = {g["title"]: g for g in groups}
    assert "Hand it to me" in by_title
    assert by_title["Hand it to me"]["rule"] == "required"

    # AI mistakenly emitted child header 'Hand it to me' as an option with id='1'.
    ai_base = [
        {"id": "1", "label": "Meet at lobby", "group": "Hand it to me"},
        {"id": "2", "label": "Other", "group": "Hand it to me"},
        {"id": "1", "label": "Hand it to me", "group": "Delivery instructions", "group_rule": "required"},
        {"id": "1", "label": "Delivery instructions", "group": "Extra", "group_rule": "Optional"},
    ]
    merged = merge_form_options_across_screens(ai_base, groups, max_options=40)
    labels = [o["label"] for o in merged]
    ids = [o["id"] for o in merged]
    assert "Hand it to me" not in labels
    assert len(ids) == len(set(ids)) == len(merged)

    # A sibling group separated by options must NOT inherit required from an earlier group.
    sib_els = [
        _el("Size *", (40, 100, 200, 140)),
        _el("Medium", (172, 160, 280, 190)),
        _el("", (30, 150, 152, 200), data_kind="radio"),
        _el("Large", (172, 212, 280, 242)),
        _el("", (30, 202, 152, 252), data_kind="radio"),
        _el("Note", (40, 300, 200, 340)),
        _el("Cutlery", (172, 360, 300, 390)),
        _el("", (30, 350, 152, 400), data_kind="radio"),
        _el("Napkins", (172, 412, 300, 442)),
        _el("", (30, 402, 152, 452), data_kind="radio"),
    ]
    sib_groups = {g["title"]: g for g in extract_form_groups(sib_els, width=1000, height=1000)}
    assert sib_groups["Size"]["rule"] == "required"
    assert sib_groups["Note"]["rule"] == ""


def test_post_tap_overlay_dismiss_detected_only_when_ocr_becomes_xml():
    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    ok_res = ToolExecutionResult(tool_call_id="t1", tool_name="click", status="success", text_summary="Tapped at [350, 160].")

    # Pre-screen: 'What shall we deliver?' was OCR-only behind an overlay popup; post-screen reveals XML node.
    pre_ocr = [_el("What shall we deliver?", (162, 154, 585, 172), index=5, is_ocr=True)]
    post_xml = [_el("What shall we deliver?", (162, 150, 585, 195), index=1, is_ocr=False)]
    note = runner._post_tap_overlay_dismiss_note("click", {"target": 5}, pre_ocr, post_xml, ok_res, SimpleNamespace())
    assert note is not None and "dismissed an overlay/popup" in note

    # Normal XML tab/filter refreshing in place (already XML before tap) must NOT trigger.
    pre_xml = [_el("Delivery", (162, 154, 400, 190), index=5, is_ocr=False)]
    post_tab = [_el("Delivery", (162, 154, 400, 190), index=5, is_ocr=False)]
    assert runner._post_tap_overlay_dismiss_note("click", {"target": 5}, pre_xml, post_tab, ok_res, SimpleNamespace()) is None


@pytest.mark.asyncio
async def test_pick_item_memory_custom_match_and_labeled_basket_allowed(tmp_path, monkeypatch):
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import FlashRunner, _TurnRecord

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.user_choice_enabled = True
    runner._default_ask_on_choice = True
    runner._default_ask_when_stuck = True
    runner.image_on_demand = False
    runner._text_only_turn = False
    runner.summarizer = None
    runner._wf = None
    runner.ctx = SimpleNamespace(
        data_engine=SimpleNamespace(base_dir=tmp_path, current_session_id="s_pick"),
        device=SimpleNamespace(device_width=1000, device_height=1000),
        transcript_ledger=None,
    )
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", "[]"))
    runner._record_user_choice_step = lambda **kw: "step-uc"
    runner._turn_rec = {"turn": 1, "actions": []}
    runner.executor = SimpleNamespace(commitment_mode="allow")
    monkeypatch.setattr(
        runner_mod,
        "observe",
        AsyncMock(return_value=(SimpleNamespace(ok=True, screenshot_path=None), None)),
    )

    state = SimpleNamespace(screen_scrollable=False, indexed_elements=[], latest_screenshot=None)

    # First ask shows Item A and B; user chooses 'manual' ("Xem thêm").
    answers = iter([
        ({"choice_id": "c1", "type": "manual"}, 0.1),
        ({"choice_id": "c2", "type": "custom", "text": "Trà Sữa Kem Trứng Khè M"}, 0.1),
    ])
    captured_options: list = []

    async def fake_wait(**kwargs):
        captured_options.append(kwargs["options"])
        return next(answers)

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)

    msgs1: list = []
    await runner._handle_ask_user_choice(
        args={
            "kind": "pick_item",
            "question": "Chọn món?",
            "options": [
                {"id": "1", "label": "Trà Sữa Kem Trứng Khè M", "detail": "33.000"},
                {"id": "2", "label": "Trà Sữa Truyền Thống M", "detail": "22.000"},
            ],
        },
        tc_id="tc_p1",
        tool_calls=[{"id": "tc_p1", "name": "ask_user_choice", "args": {}}],
        idx=0,
        state=state,
        messages=msgs1,
        raw_text="",
        step_token_usage={},
        pre_screenshot_bytes=b"PRE",
        xml_list="[]",
        turn=_TurnRecord(),
    )

    # the step window finds the card and what was applied for it by these two (L-327)
    logged = runner._turn_rec["actions"][-1]
    assert (logged["tool"], logged.get("call"), logged.get("step")) == ("ask_user_choice", "tc_p1", "step-uc")

    # Second ask on scrolled list includes old options PLUS new options, and user types 'Trà Sữa Kem Trứng Khè M'.
    msgs2: list = []
    runner._acted_since_last_choice = True
    await runner._handle_ask_user_choice(
        args={
            "kind": "pick_item",
            "question": "Chọn món tiếp?",
            "options": [
                {"id": "1", "label": "Ô Long Sữa Rang M", "detail": "27.000"},
                {"id": "2", "label": "Ô Long Sữa Rang L", "detail": "33.000"},
            ],
        },
        tc_id="tc_p2",
        tool_calls=[{"id": "tc_p2", "name": "ask_user_choice", "args": {}}],
        idx=0,
        state=state,
        messages=msgs2,
        raw_text="",
        step_token_usage={},
        pre_screenshot_bytes=b"PRE",
        xml_list="[]",
        turn=_TurnRecord(),
    )
    second_labels = [o["label"] for o in captured_options[1]]
    assert "Trà Sữa Kem Trứng Khè M" in second_labels and "Ô Long Sữa Rang M" in second_labels
    assert "do not run a new search" in msgs2[0].content

    # Subsequent tap on chosen item's '+' button must pass (not re-blocked!).
    runner._pending_comparable_pick = ["Trà Sữa Kem Trứng Khè M, 33.000", "Ô Long Sữa Rang XL, 39.000"]
    menu_els = [
        _el("Trà Sữa Kem Trứng Khè M, 33.000", (40, 204, 959, 349), index=12),
        _el("", (857, 287, 979, 344), cls="android.view.View", is_icon=True, index=28),
        _el("Ô Long Sữa Rang XL, 39.000", (40, 868, 959, 970), index=14),
        _el("Basket", (200, 919, 320, 945), index=37, is_ocr=True),
    ]
    st2 = SimpleNamespace(indexed_elements=menu_els)
    assert runner._unasked_comparable_item_tap(
        "click", {"target": 28, "target_description": "plus button for Trà Sữa Kem Trứng Khè M"}, menu_els, st2
    ) is None
    # Labeled 'Basket' overlapping item [14] at bottom must NOT trigger item-row inference.
    assert runner._unasked_comparable_item_tap(
        "click", {"target": 37, "target_description": "Basket button"}, menu_els, st2
    ) is None


def test_pending_form_selections_verify_tick_and_block_unselected_cta_once():
    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    runner._pending_form_selections = [
        {"group": "Đường", "label": "50% Ngọt", "verified": False, "seen": False, "no_effect_near_bottom": False},
        {"group": "Đá", "label": "Không Đá", "verified": False, "seen": False, "no_effect_near_bottom": False},
        {"group": "Toppings", "label": "Thạch Chocolate", "verified": False, "seen": False, "no_effect_near_bottom": False},
    ]

    pre_els = [
        _el("50% Ngọt", (172, 572, 362, 601), index=9),
        _el("", (30, 558, 152, 615), cls="android.view.View", is_icon=True, index=20),
        _el("Không Đá", (172, 861, 359, 889), index=15),
        _el("", (30, 847, 152, 903), cls="android.view.View", is_icon=True, index=24),
        _el("Add to Basket-33.000", (303, 922, 698, 938), index=25, is_ocr=True),
    ]
    # After clicking '50% Ngọt', a small indicator element appears inside its control column; 'Không Đá' had no effect.
    post_els_after_sugar = [
        _el("50% Ngọt", (172, 572, 362, 601), index=9),
        _el("tick", (71, 577, 111, 596), index=8),
        _el("Không Đá", (172, 861, 359, 889), index=15),
        _el("", (30, 847, 152, 903), cls="android.view.View", is_icon=True, index=24),
        _el("Add to Basket-33.000", (303, 922, 698, 938), index=25, is_ocr=True),
    ]
    runner._update_form_selection_evidence(
        pre_els,
        post_els_after_sugar,
        "click",
        {"target": 20, "target_description": "50% Ngọt"},
        ToolExecutionResult(tool_call_id="t1", tool_name="click", status="success", text_summary="Tapped."),
        SimpleNamespace(),
    )
    assert runner._pending_form_selections[0]["verified"] is True

    bottom_note = runner._update_form_selection_evidence(
        post_els_after_sugar,
        post_els_after_sugar,
        "click",
        {"target": 24, "target_description": "Không Đá"},
        ToolExecutionResult(tool_call_id="t2", tool_name="click", status="success", text_summary="Tapped. (no visible change)"),
        SimpleNamespace(),
    )
    assert bottom_note is not None and "scroll gently" in bottom_note

    # Clicking 'Add to Basket' blocks once because Không Đá failed near bottom and Thạch Chocolate was never seen.
    guard_msg = runner._check_pending_form_selections_guard(
        "click", {"target": 25, "target_description": "Add to Basket"}, SimpleNamespace(indexed_elements=post_els_after_sugar), context="cta"
    )
    assert guard_msg is not None and "Không Đá" in guard_msg and "Thạch Chocolate" in guard_msg
    # L-104: 'Thạch Chocolate' was never seen, so the CTA stays refused even after
    # the screen moved; only the hard cap releases it.
    st_same = SimpleNamespace(indexed_elements=post_els_after_sugar)
    assert runner._check_pending_form_selections_guard("click", {"target": 25}, st_same, context="cta") is not None
    moved = post_els_after_sugar + [_el("Thêm ghi chú", (40, 700, 400, 730), index=40)]
    st_moved = SimpleNamespace(indexed_elements=moved)
    assert runner._check_pending_form_selections_guard("click", {"target": 25}, st_moved, context="cta") is not None
    released = [runner._check_pending_form_selections_guard("click", {"target": 25}, st_moved, context="cta") for _ in range(3)]
    assert None in released


# --- L-096 follow-up: form-selection evidence, overlay note, custom pick matching ---


def _through_policy(runner, call, name, args, els):
    """A guard's refusal as the runner applies it: guard_policy pauses a guess once, a resend runs (L-227)."""
    runner._guard_advice = {}
    runner._last_guard_event = None
    return runner._guard_response(call(), name, args, els)


def _escape_request(items, matched):
    from artemis.mcp.action_executor import _fold

    return {"items": list(items), "matched": matched, "list_key": frozenset(_fold(it).strip() for it in items)}


def _sel_runner():
    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    return runner


def _pending(*labels):
    return [
        {"group": "G", "label": lb, "verified": False, "seen": False, "no_effect_near_bottom": False}
        for lb in labels
    ]


def _ok(summary="Tapped."):
    return ToolExecutionResult(tool_call_id="t", tool_name="click", status="success", text_summary=summary)


def _form(dy=0):
    return [
        _el("Ít Đá", (172, 500 + dy, 300, 530 + dy), index=1),
        _el("", (60, 500 + dy, 110, 530 + dy), cls="android.view.View", is_icon=True, index=2),
        _el("Đá Riêng", (172, 560 + dy, 320, 590 + dy), index=3),
        _el("", (60, 560 + dy, 110, 590 + dy), cls="android.view.View", is_icon=True, index=4),
        _el("Add to Basket", (300, 920, 700, 940), index=5),
    ]


def test_scroll_never_verifies_form_selection():
    runner = _sel_runner()
    runner._pending_form_selections = _pending("Ít Đá")
    # Every node shifted by the scroll: the checkbox looks "new" by position but
    # the label moved too, so nothing may be verified.
    runner._update_form_selection_evidence(
        _form(0), _form(-200), "swipe", {"direction": "down"}, _ok("Scrolled down."), SimpleNamespace()
    )
    sel = runner._pending_form_selections[0]
    assert sel["seen"] is True and sel["verified"] is False


def test_tap_with_new_indicator_beside_unmoved_label_verifies():
    runner = _sel_runner()
    runner._pending_form_selections = _pending("Ít Đá")
    post = _form(0) + [_el("", (70, 505, 100, 525), index=9)]
    runner._update_form_selection_evidence(
        _form(0), post, "click", {"target": 2, "target_description": "Ít Đá"}, _ok(), SimpleNamespace()
    )
    assert runner._pending_form_selections[0]["verified"] is True


def test_visible_but_untapped_selection_blocks_cta_once():
    runner = _sel_runner()
    runner._pending_form_selections = _pending("Ít Đá")
    # Seen on screen, never tapped: must still be caught before the bottom CTA.
    runner._update_form_selection_evidence(
        _form(0), _form(0), "swipe", {"direction": "up"}, _ok("Scrolled up."), SimpleNamespace()
    )
    st = SimpleNamespace(indexed_elements=_form(0))
    msg = runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta")
    assert msg is not None and "Ít Đá" in msg and "never tapped" in msg
    # L-103: a resend on the same screen does not skip a pick that was never
    # tapped (run 62a3f568); only the hard cap releases an unchanged screen.
    assert runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta") is not None
    released = [
        runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta") for _ in range(4)
    ]
    assert None in released


def test_tapped_pick_without_tick_blocks_cta_once():
    runner = _sel_runner()
    runner._pending_form_selections = _pending("Ít Đá")
    runner._pending_form_selections[0].update(seen=True, tapped=True)
    st = SimpleNamespace(indexed_elements=_form(0))
    cta = {"target": 5}

    def check():
        return runner._check_pending_form_selections_guard("click", cta, st, context="cta")

    msg = _through_policy(runner, check, "click", cta, st.indexed_elements)
    assert msg is not None and "no tick seen" in msg
    assert _through_policy(runner, check, "click", cta, st.indexed_elements) is None  # resent: runs with a note


def test_leaving_the_form_clears_pending_selections():
    runner = _sel_runner()
    runner._pending_form_selections = _pending("Ít Đá")
    basket = [
        _el("Order summary", (40, 160, 400, 182), index=1),
        _el("Total", (60, 819, 154, 845), index=2),
        _el("Review address", (300, 912, 700, 931), index=3),
    ]
    runner._update_form_selection_evidence(
        _form(0), basket, "click", {"target": 5, "target_description": "Add to Basket"}, _ok(), SimpleNamespace()
    )
    assert runner._pending_form_selections == []
    st = SimpleNamespace(indexed_elements=basket)
    assert runner._check_pending_form_selections_guard("click", {"target": 3}, st, context="cta") is None


def test_scrolling_labels_away_does_not_clear_pending_selections():
    runner = _sel_runner()
    runner._pending_form_selections = _pending("Ít Đá")
    lower = [_el("Toppings", (40, 100, 250, 130), index=1), _el("Add to Basket", (300, 920, 700, 940), index=5)]
    runner._update_form_selection_evidence(
        _form(0), lower, "swipe", {"direction": "down"}, _ok("Scrolled down."), SimpleNamespace()
    )
    assert len(runner._pending_form_selections) == 1


def test_overlay_note_not_given_when_tap_opened_search_input():
    runner = _sel_runner()
    pre = [_el("What shall we deliver?", (162, 154, 585, 172), index=5, is_ocr=True)]
    # Search page: same placeholder in an input field near the same spot.
    post_input = [_el("What shall we deliver?", (162, 150, 585, 195), index=1, cls="android.widget.EditText")]
    assert runner._post_tap_overlay_dismiss_note("click", {"target": 5}, pre, post_input, _ok(), SimpleNamespace()) is None
    # Keyboard up: the tap opened text entry.
    post_kbd = [
        _el("What shall we deliver?", (162, 150, 585, 195), index=1),
        _el("q", (0, 700, 100, 760), index=2, is_keyboard=True),
    ]
    assert runner._post_tap_overlay_dismiss_note("click", {"target": 5}, pre, post_kbd, _ok(), SimpleNamespace()) is None


def test_custom_pick_matching_is_exact_or_unique():
    from artemis.mcp.action_executor import _fold

    runner = _sel_runner()
    pool = [
        {"label": "Trà Sữa Kem Trứng Khè M", "detail": "33.000"},
        {"label": "Trà Sữa Kem Trứng Khè L, 39.000"},
        {"label": "Trà Sữa Truyền Thống M"},
        {"label": "Ô Long Sữa Rang XL"},
    ]
    f = lambda t: _fold(t).strip()  # noqa: E731
    assert runner._match_custom_pick(f("Trà Sữa Kem Trứng Khè M"), pool) == "Trà Sữa Kem Trứng Khè M"
    assert runner._match_custom_pick(f("trà sữa kem trứng khè l"), pool) == "Trà Sữa Kem Trứng Khè L, 39.000"
    assert runner._match_custom_pick(f("Ô Long Sữa Rang"), pool) == "Ô Long Sữa Rang XL"  # unique partial
    assert runner._match_custom_pick(f("Trà Sữa Kem Trứng Khè"), pool) is None  # M and L: ambiguous
    assert runner._match_custom_pick(f("không lấy Trà Sữa Truyền Thống M, cho xem loại khác"), pool) is None
    assert runner._match_custom_pick(f("tôi muốn xem thêm loại khác"), pool) is None


def test_cta_tap_with_chosen_rows_scrolled_away_still_clears_pending():
    runner = _sel_runner()
    runner._pending_form_selections = _pending("Ít Đá")
    # Form scrolled to its end: the chosen row is not on screen when the CTA is tapped.
    form_end = [
        _el("Toppings", (40, 100, 250, 130), index=1),
        _el("Sương Sáo", (172, 300, 320, 330), index=2),
        _el("Add to Basket", (300, 920, 700, 940), index=5),
    ]
    basket = [_el("Order summary", (40, 160, 400, 182), index=1), _el("Total", (60, 819, 154, 845), index=2)]
    runner._update_form_selection_evidence(
        form_end, basket, "click", {"target": 5, "target_description": "Add to Basket"}, _ok(), SimpleNamespace()
    )
    assert runner._pending_form_selections == []


def _sheet_form():
    # f173365e: 'Size L' row (y 838-866) sits under a pinned bottom sheet the tree does not list.
    return [
        _el("Size M", (172, 786, 300, 814), index=14),
        _el("Size L", (172, 838, 287, 866), index=15),
        _el("", (30, 824, 152, 880), cls="android.view.View", is_icon=True, index=26),
        _el("TOPPING", (40, 914, 247, 957), index=24),
        _el("Add to Basket - 27.000", (307, 922, 692, 937), index=30, is_ocr=True),
    ]


def _no_effect(pt):
    return ToolExecutionResult(
        tool_call_id="t", tool_name="click", status="success",
        text_summary=f"Tapped at {pt} (normalized). (no visible change)",
        metadata={"target_coordinates": pt},
    )


def test_retap_on_clipped_bottom_row_refused_once_via_any_index():
    runner = _sel_runner()
    els = _sheet_form()
    st = SimpleNamespace(indexed_elements=els, screen_scrollable=True)
    runner._track_clipped_bottom_tap("click", _no_effect([91, 852]), {"target_coordinates": [91, 852]}, els, els, st)
    # Same row through the label's index (other x) is refused with a scroll hint.
    msg = runner._clipped_bottom_retap("click", {"target": 15, "target_description": "Size L"}, els, st)
    assert msg is not None and "direction='down'" in msg
    # Refused once: a resend passes (the executor still blocks the exact same point).
    assert runner._clipped_bottom_retap("click", {"target": 26}, els, st) is None
    # Another row, higher up, is untouched.
    runner._track_clipped_bottom_tap("click", _no_effect([91, 852]), {"target_coordinates": [91, 852]}, els, els, st)
    assert runner._clipped_bottom_retap("click", {"target": 14}, els, st) is None


def test_clipped_row_memory_cleared_by_scroll_and_ignored_when_not_scrollable():
    runner = _sel_runner()
    els = _sheet_form()
    st = SimpleNamespace(indexed_elements=els, screen_scrollable=True)
    runner._track_clipped_bottom_tap("click", _no_effect([91, 852]), {"target_coordinates": [91, 852]}, els, els, st)
    scrolled = ToolExecutionResult(tool_call_id="s", tool_name="swipe", status="success", text_summary="Scrolled down.")
    runner._track_clipped_bottom_tap("swipe", scrolled, {}, els, els, st)
    assert runner._clipped_bottom_retap("click", {"target": 15}, els, st) is None

    flat = SimpleNamespace(indexed_elements=els, screen_scrollable=False)
    runner._track_clipped_bottom_tap("click", _no_effect([91, 852]), {"target_coordinates": [91, 852]}, els, els, flat)
    assert runner._clipped_bottom_retap("click", {"target": 15}, els, flat) is None


def test_tap_on_under_bar_row_refused_before_any_miss():
    runner = _sel_runner()
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    els = [
        _el("Trà Lựu Nho Mẫu Đơn Đá Xay L", (172, 2265, 760, 2423), index=16, under_bar=True),
        _el("", (30, 2265, 152, 2423), cls="android.view.View", is_icon=True, index=29, under_bar=True),
        _el("Add to Basket - 42.000", (386, 2545, 893, 2610), index=30),
    ]
    st = SimpleNamespace(indexed_elements=els, screen_scrollable=True)
    msg = runner._clipped_bottom_retap("click", {"target": 29}, els, st)
    assert msg is not None and "under a bar" in msg
    assert runner._clipped_bottom_retap("click", {"target": 29}, els, st) is None  # once
    # A sequence whose first tap hits the covered label is refused too (by coordinates).
    seq = {"sequence": [[364, 845], [500, 930]]}
    assert runner._clipped_bottom_retap("click_sequence", seq, els, st) is not None
    # The bar's own button is a real tap.
    assert runner._clipped_bottom_retap("click", {"target": 30}, els, st) is None


# --- L-100: form choice memory (app jumps to a group, re-asks, unseen picks, pick escape) ---


def _drink_form_runner():
    runner = _sel_runner()
    runner._form_memory = {
        "groups": [
            {"title": "Size", "options": ["Size M", "Size L"], "chosen": ["Size L"]},
            {"title": "Đá", "options": ["Ít Đá", "Đá Riêng", "Không Đá"], "chosen": ["Ít Đá"]},
            {"title": "Toppings", "options": ["Sương Sáo", "Thạch Chocolate", "Trân Châu"], "chosen": ["Trân Châu"]},
        ],
        "auto_answered": set(),
    }
    runner._pending_form_selections = [
        {"group": "Size", "label": "Size L", "verified": True, "seen": True, "no_effect_near_bottom": False},
        {"group": "Đá", "label": "Ít Đá", "verified": False, "seen": False, "no_effect_near_bottom": False},
        {"group": "Toppings", "label": "Trân Châu", "verified": False, "seen": False, "no_effect_near_bottom": False},
    ]
    return runner


def _top_of_form():
    return [
        _el("Trà Sữa", (40, 100, 400, 130), index=1),
        _el("Size", (40, 200, 200, 230), index=2),
        _el("Size M", (172, 260, 300, 290), index=3),
        _el("Size L", (172, 320, 300, 350), index=4),
        _el("Add to Basket", (300, 920, 700, 940), index=5),
    ]


def test_cta_jump_to_missing_group_keeps_form_memory_but_cart_clears_it():
    runner = _drink_form_runner()
    # Bottom CTA tapped; the app scrolls to the 'Đá' group, which still needs a pick.
    jumped = [
        _el("Đá", (40, 150, 200, 180), index=1),
        _el("Đá Riêng", (172, 260, 320, 290), index=2),
        _el("Không Đá", (172, 320, 320, 350), index=3),
        _el("Add to Basket", (300, 920, 700, 940), index=5),
    ]
    runner._update_form_selection_evidence(
        _top_of_form(), jumped, "click", {"target": 5, "target_description": "Add to Basket"}, _ok(), SimpleNamespace()
    )
    assert len(runner._pending_form_selections) == 3 and runner._form_memory is not None
    # A cart repeats only the picked options: that is not the form.
    cart = [
        _el("Order summary", (40, 160, 400, 182), index=1),
        _el("Size L", (60, 300, 300, 330), index=2),
        _el("Ít Đá", (60, 340, 300, 370), index=3),
        _el("Total", (60, 819, 154, 845), index=4),
    ]
    runner._update_form_selection_evidence(
        jumped, cart, "click", {"target": 5, "target_description": "Add to Basket"}, _ok(), SimpleNamespace()
    )
    assert runner._pending_form_selections == [] and runner._form_memory is None


def test_form_reminder_names_unseen_picks_with_direction_only():
    runner = _drink_form_runner()
    note = runner._form_choice_reminder(_top_of_form())
    assert note is not None
    assert "Đá → 'Ít Đá' (below: swipe direction='down')" in note
    assert "Toppings → 'Trân Châu' (below" in note
    assert "Size L" not in note  # verified
    # A seen-but-unticked pick gets no scroll hint.
    runner._pending_form_selections[1]["seen"] = True
    note = runner._form_choice_reminder(_top_of_form())
    assert "Đá → 'Ít Đá'; Toppings" in note and note.count("swipe") == 1
    # Not shown on screens that are not the form.
    assert runner._form_choice_reminder([_el("Order summary", (40, 160, 400, 182))]) is None


def _reask_args(*groups):
    opts = []
    for title, labels in groups:
        opts += [{"label": lb, "group": title} for lb in labels]
    return {"kind": "form_options", "options": opts}


def test_form_reask_auto_answer_once_then_card():
    runner = _drink_form_runner()
    args = _reask_args(("Đá", ["Ít Đá", "Đá Riêng", "Không Đá"]))
    decision, msg = runner._form_reask_decision(args, _top_of_form())
    assert decision == "auto" and "'Ít Đá'" in msg
    assert runner._form_reask_decision(args, _top_of_form()) == ("card", "already_auto_answered")
    # Groups never asked before are a new question.
    assert runner._form_reask_decision(_reask_args(("Ghi chú", ["Ít ngọt", "Nhiều ngọt"])), [])[0] == "new"


def test_form_reask_matches_by_options_and_shows_card_for_empty_or_disabled():
    runner = _drink_form_runner()
    # Header renamed / missing: matched by option overlap.
    args = _reask_args(("", ["Sương Sáo", "Trân Châu"]))
    assert runner._form_reask_decision(args, [])[0] == "auto"

    runner = _drink_form_runner()
    runner._form_memory["groups"][2]["chosen"] = []
    assert runner._form_reask_decision(_reask_args(("Toppings", ["Sương Sáo"])), []) == ("card", "group_left_empty")

    runner = _drink_form_runner()
    disabled = [_el("Ít Đá", (172, 260, 300, 290), index=3, enabled="false")]
    assert runner._form_reask_decision(_reask_args(("Đá", ["Ít Đá", "Không Đá"])), disabled) == (
        "card",
        "chosen_option_disabled",
    )


@pytest.mark.parametrize("first", ["cta", "complete"])
@pytest.mark.parametrize("tapped", [True, False])
def test_form_cta_and_completion_have_independent_refusals(first, tapped):
    runner = _sel_runner()
    runner._pending_form_selections = _pending("A")
    runner._pending_form_selections[0].update(seen=tapped, tapped=tapped)
    state = SimpleNamespace(indexed_elements=_form())

    def check(context):
        if context == "cta":
            return _through_policy(
                runner,
                lambda: runner._check_pending_form_selections_guard("click", {"target": 5}, state, context=context),
                "click", {"target": 5}, state.indexed_elements,
            )
        return runner._check_pending_form_selections_guard(
            "report_task_status", {"status": "completed"}, state, context=context
        )

    for _ in range(1 if tapped else runner._FORM_UNSEEN_MAX_REFUSALS):
        assert check(first)
    assert check(first) is None
    assert check("complete" if first == "cta" else "cta")


def test_unseen_pick_blocks_cta_until_the_hard_cap():
    runner = _drink_form_runner()
    st = SimpleNamespace(indexed_elements=_top_of_form())
    first = runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta")
    assert first is not None and "(below: swipe direction='down')" in first
    assert runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta") is not None
    # Same screen again: still refused (resending is not looking for it) ...
    assert runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta") is not None
    # ... until the hard cap, so an unreadable form never traps the run.
    assert runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta") is not None
    assert runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta") is None

    # L-104: moving the screen does not release it (run ec488adf scrolled the wrong way).
    runner = _drink_form_runner()
    for _ in range(2):
        assert runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta") is not None
    moved = SimpleNamespace(indexed_elements=_top_of_form()[2:])
    assert runner._check_pending_form_selections_guard("click", {"target": 5}, moved, context="cta") is not None


def test_click_sequence_through_learned_clipped_row_is_refused():
    runner = _sel_runner()
    els = _sheet_form()
    st = SimpleNamespace(indexed_elements=els, screen_scrollable=True)
    runner._track_clipped_bottom_tap("click", _no_effect([91, 852]), {"target_coordinates": [91, 852]}, els, els, st)
    msg = runner._clipped_bottom_retap("click_sequence", {"sequence": [[500, 300], [230, 850]]}, els, st)
    assert msg is not None and "direction='down'" in msg


@pytest.mark.asyncio
async def test_resent_unasked_pick_opens_system_card_and_auto_frees_the_list(monkeypatch):
    from artemis.agents.flash import runner as runner_mod

    runner = _sel_runner()
    runner.user_choice_enabled = True
    runner._default_ask_on_choice = True
    runner._default_ask_when_stuck = True
    runner.ctx = SimpleNamespace(data_engine=None, device=SimpleNamespace(device_width=1000, device_height=1000))
    runner._user_choice_trace_dir = lambda: "/tmp"
    runner._diagnostic_log_target = lambda: (None, None)
    items = ["Trà Sữa Kem Trứng Khè M, 33.000", "Trà Sữa Truyền Thống M, 22.000"]
    runner._pending_comparable_pick = list(items)
    els = [_el(items[0], (40, 195, 959, 340), index=5), _el(items[1], (40, 360, 959, 500), index=6)]
    st = SimpleNamespace(indexed_elements=els, latest_screenshot=None)
    shown: list = []
    answers = [{"type": "option", "label": items[1], "labels": [items[1]]}, {"type": "auto"}]

    async def fake_wait(**kwargs):
        shown.append(kwargs)
        return answers[len(shown) - 1], 0.0

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    tap = {"target": 5, "target_description": "Trà Sữa Kem Trứng Khè M"}
    assert runner._unasked_comparable_item_tap("click", tap, els, st) is not None
    runner._pick_escape_request = _escape_request(items, items[0])  # the card the system shows (L-100)
    note = await runner._open_pick_escape_card(st)
    assert shown[0]["kind"] == "pick_item"
    assert [o["label"] for o in shown[0]["options"]] == [*items, "Xem thêm lựa chọn"]
    assert "Trà Sữa Truyền Thống M" in note
    # The user's pick passes; the other item is refused with where the pick is (L-203), and only the
    # third tap against the answer asks again; 'auto' frees the list for good.
    other = {"target": 6, "target_description": "Trà Sữa Truyền Thống M"}
    assert runner._unasked_comparable_item_tap("click", other, els, st) is None
    for _ in range(2):
        refusal = runner._unasked_comparable_item_tap("click", tap, els, st)
        assert "already chose 'Trà Sữa Truyền Thống M'" in refusal and "is on this screen" in refusal and "[6]" not in refusal
        assert runner._pick_escape_request is None
    assert runner._unasked_comparable_item_tap("click", tap, els, st) is not None
    assert runner._pick_escape_request is not None
    note = await runner._open_pick_escape_card(st)
    assert "Bạn đã chọn" in shown[1]["reason"]
    assert "lets you choose" in note
    assert runner._unasked_comparable_item_tap("click", tap, els, st) is None


@pytest.mark.asyncio
async def test_answered_pick_list_is_not_asked_again_and_names_the_pick(monkeypatch):
    """Run c56058f0 (L-203): two-column grid, '+' on each picture, name under it. The user picked the
    right card; the model kept tapping the left '+', and every tap opened the same pick card (4 cards)."""
    from artemis.agents.flash import runner as runner_mod

    runner = _sel_runner()
    runner.user_choice_enabled = True
    runner._default_ask_on_choice = True
    runner._default_ask_when_stuck = True
    runner.ctx = SimpleNamespace(data_engine=None, device=SimpleNamespace(device_width=1280, device_height=2772))
    runner._user_choice_trace_dir = lambda: "/tmp"
    runner._diagnostic_log_target = lambda: (None, None)
    items = ["COMBO 5 LY BEST", "Trà Sữa Trân Châu Phô", "COMBO 3 LY TRÁI CÂY", "Milo Dầm Trân Châu Hồ"]
    runner._pending_comparable_pick = list(items)
    els = [
        _el("", (85, 484, 597, 910), index=11, data_kind="image"),
        _el("", (460, 782, 564, 884), index=12, data_kind="block"),
        _el("", (683, 427, 1280, 910), index=10, data_kind="image"),
        _el("", (1102, 782, 1202, 884), index=13, data_kind="block"),
        _el("Trà Sữa Trân Châu Phô", (53, 960, 420, 1000), index=14),
        _el("COMBO 5 LY BEST", (693, 960, 960, 1000), index=15),
        _el("COMBO 3 LY TRÁI CÂY", (53, 1900, 420, 1940), index=25),
        _el("Milo Dầm Trân Châu Hồ", (693, 1900, 1000, 1940), index=26),
    ]
    st = SimpleNamespace(indexed_elements=els, latest_screenshot=None)
    shown: list = []

    async def fake_wait(**kwargs):
        shown.append(kwargs)
        return {"type": "option", "label": items[0], "labels": [items[0]]}, 0.0

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    tap = {"target": 12, "target_description": "add Trà Sữa Trân Châu Phô Mai to cart"}
    assert runner._unasked_comparable_item_tap("click", tap, els, st) is not None
    runner._pick_escape_request = _escape_request(items, items[1])  # the card the system shows (L-100)
    note = await runner._open_pick_escape_card(st)
    assert len(shown) == 1 and "'COMBO 5 LY BEST' is on this screen" in note and "[13]" not in note
    # Tapping the other item again: refused with the pick's place, no new card.
    for _ in range(2):
        refusal = runner._unasked_comparable_item_tap("click", tap, els, st)
        assert "already chose 'COMBO 5 LY BEST'" in refusal and "never from this message" in refusal
        assert runner._pick_escape_request is None
    # The pick itself (its '+' or its name) passes.
    assert runner._unasked_comparable_item_tap("click", {"target": 13, "target_description": "add COMBO 5 LY BEST"}, els, st) is None
    assert runner._unasked_comparable_item_tap("click", {"target": 15}, els, st) is None
    # The third tap against the answer asks once more; a new pick replaces the old one.
    assert runner._unasked_comparable_item_tap("click", tap, els, st) is not None
    assert runner._pick_escape_request is not None

    async def fake_wait_change(**kwargs):
        shown.append(kwargs)
        return {"type": "option", "label": items[1], "labels": [items[1]]}, 0.0

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait_change)
    note = await runner._open_pick_escape_card(st)
    assert len(shown) == 2 and "Bạn đã chọn 'COMBO 5 LY BEST'" in shown[1]["reason"]
    assert "'Trà Sữa Trân Châu Phô' is on this screen" in note
    assert runner._unasked_comparable_item_tap("click", tap, els, st) is None
    refusal = runner._unasked_comparable_item_tap("click", {"target": 13, "target_description": "add COMBO 5 LY BEST"}, els, st)
    assert refusal and "already chose 'Trà Sữa Trân Châu Phô'" in refusal


@pytest.mark.asyncio
async def test_reasked_form_is_answered_from_memory_then_shown(tmp_path, monkeypatch):
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import _TurnRecord

    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="Order a milk tea")
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", '[1] "A" 0,0,10,10'))
    shown: list = []

    async def fake_wait(**kwargs):
        shown.append(kwargs)
        return None, 0.0

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    mem_runner = _drink_form_runner()
    runner._form_memory = mem_runner._form_memory
    runner._pending_form_selections = mem_runner._pending_form_selections
    args = {"question": "Chọn đá?", **_reask_args(("Đá", ["Ít Đá", "Đá Riêng"]))}
    msgs: list = []
    await runner._process_tool_calls(
        [{"name": "ask_user_choice", "args": args, "id": "tc1"}], State.initial("g"), msgs, "t", {}, b"PRE", "xml", 0, _TurnRecord()
    )
    assert msgs[0].status == "success" and "Not asked again" in msgs[0].content and not shown
    assert len(runner._pending_form_selections) == 3
    try:
        await runner._process_tool_calls(
            [{"name": "ask_user_choice", "args": args, "id": "tc2"}], State.initial("g"), [], "t", {}, b"PRE", "xml", 0, _TurnRecord()
        )
    except Exception:
        pass
    assert shown and shown[0]["kind"] == "form_options"


def test_unseen_refusal_does_not_use_up_the_no_tick_refusal():
    runner = _drink_form_runner()
    st = SimpleNamespace(indexed_elements=_top_of_form())
    assert runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta") is not None
    # Both picks tapped but no tick seen: the CTA is still refused once.
    for sel in runner._pending_form_selections:
        sel["seen"] = True
        sel["tapped"] = True
    def check():
        return runner._check_pending_form_selections_guard("click", {"target": 5}, st, context="cta")

    msg = _through_policy(runner, check, "click", {"target": 5}, st.indexed_elements)
    assert msg is not None and "no tick seen" in msg
    assert _through_policy(runner, check, "click", {"target": 5}, st.indexed_elements) is None


def test_auto_answer_is_once_per_group_and_tied_option_sets_are_not_guessed():
    runner = _drink_form_runner()
    assert runner._form_reask_decision(_reask_args(("Đá", ["Ít Đá", "Không Đá"])), [])[0] == "auto"
    # Another group asked for the first time still gets the stored answer.
    assert runner._form_reask_decision(_reask_args(("Toppings", ["Trân Châu", "Sương Sáo"])), [])[0] == "auto"
    assert runner._form_reask_decision(_reask_args(("Đá", ["Ít Đá"])), [])[1] == "already_auto_answered"

    runner = _drink_form_runner()
    runner._form_memory["groups"].append(
        {"title": "Toppings ly 2", "options": ["Sương Sáo", "Thạch Chocolate", "Trân Châu"], "chosen": ["Sương Sáo"]}
    )
    assert runner._form_reask_decision(_reask_args(("", ["Sương Sáo", "Trân Châu"])), [])[0] == "new"


# --- L-101: the system lifts a covered row itself (the model swiped the wrong way) ---


def _covered_combo(dy=0, under=True):
    return [
        _el("Choco Mint The-Mát L", (221, 2168 + dy, 774, 2246 + dy), index=18),
        _el("Oreo Mint (Đá Đập) The Mát M", (221, 2311 + dy, 973, 2389 + dy), index=20, **({"under_bar": True} if under else {})),
        _el("", (39, 2272 + dy, 195, 2415 + dy), cls="android.view.View", is_icon=True, index=33, **({"under_bar": True} if under else {})),
        _el("Add to Basket - 95.000", (387, 2545, 892, 2610), index=24),
    ]


class _LiftExecutor:
    def __init__(self, moved):
        self.calls = []
        self.moved = moved

    async def execute(self, name, args, tc_id, state, **kw):
        self.calls.append((name, dict(args)))
        if self.moved:
            state.indexed_elements = [dict(e, index=e["index"] + 100) for e in _covered_combo(-500, under=False)]
            return ToolExecutionResult(tool_call_id=tc_id, tool_name=name, status="success",
                                       text_summary="Scrolled down: the page moved toward its BOTTOM.")
        return ToolExecutionResult(tool_call_id=tc_id, tool_name=name, status="success",
                                   text_summary="The screen did not move when swiped (down).",
                                   metadata={"screen_unchanged": True})



@pytest.mark.asyncio
async def test_refused_tap_on_covered_row_is_lifted_by_the_system():
    runner = _sel_runner()
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    runner._diagnostic_log_target = lambda: (None, None)
    runner.executor = _LiftExecutor(moved=True)
    els = _covered_combo()
    st = SimpleNamespace(indexed_elements=els, screen_scrollable=True)
    assert runner._clipped_bottom_retap("click", {"target": 33}, els, st) is not None
    note = await runner._lift_covered_row("click", {"target": 33}, els, st, "tc1")
    # Always the direction that lifts content (page toward its bottom), never the model's guess.
    assert runner.executor.calls[0][0] == "swipe" and runner.executor.calls[0][1] == {"direction": "down"}
    assert "'Oreo Mint (Đá Đập) The Mát M' is now [120]" in note
    assert "the control you aimed at is now [133]" in note and "NEW index" in note
    assert runner.ctx._form_probe_swipe_override is None


@pytest.mark.asyncio
async def test_row_lift_reports_when_the_page_cannot_move_and_skips_fixed_screens():
    runner = _sel_runner()
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    runner._diagnostic_log_target = lambda: (None, None)
    runner.executor = _LiftExecutor(moved=False)
    els = _covered_combo()
    note = await runner._lift_covered_row("click", {"target": 33}, els, SimpleNamespace(indexed_elements=els, screen_scrollable=True), "tc1")
    assert note is not None and "did not move" in note
    runner.executor = _LiftExecutor(moved=True)
    fixed = SimpleNamespace(indexed_elements=els, screen_scrollable=False)
    assert await runner._lift_covered_row("click", {"target": 33}, els, fixed, "tc2") is None
    assert runner.executor.calls == []


# --- L-103: run 62a3f568 — options repeated across groups, untapped picks, typed answers ---


def _two_topping_groups():
    runner = _sel_runner()
    runner._form_memory = {
        "groups": [
            {"title": "Chọn Topping ly 1", "options": ["Sợi Pha Lê", "Trân Châu Trắng"], "chosen": ["Sợi Pha Lê"]},
            {"title": "Chọn Topping ly 2", "options": ["Sợi Pha Lê", "Trân Châu Trắng"], "chosen": ["Trân Châu Trắng"]},
        ],
        "auto_answered": set(),
    }
    runner._pending_form_selections = [
        {"group": "Chọn Topping ly 1", "label": "Sợi Pha Lê", "verified": False, "seen": False, "no_effect_near_bottom": False},
        {"group": "Chọn Topping ly 2", "label": "Trân Châu Trắng", "verified": False, "seen": False, "no_effect_near_bottom": False},
    ]
    return runner


def _cup1_toppings():
    return [
        _el("Chọn Topping ly 1", (40, 260, 435, 303), index=7),
        _el("Sợi Pha Lê", (172, 317, 374, 345), index=9),
        _el("Trân Châu Trắng", (172, 420, 490, 448), index=13),
        _el("", (30, 303, 152, 354), cls="android.view.View", is_icon=True, index=41),
        _el("", (30, 406, 152, 458), cls="android.view.View", is_icon=True, index=43),
        _el("Add to Basket", (300, 918, 700, 941), index=50),
    ]


def test_pick_of_another_group_is_refused_once_in_this_group():
    runner = _two_topping_groups()
    els = _cup1_toppings()
    st = SimpleNamespace(indexed_elements=els)
    # The user's cup-1 pick passes; cup 2's 'Trân Châu Trắng' tapped under cup 1 is refused.
    assert runner._wrong_group_pick_tap("click", {"target": 41}, els, st) is None
    seq = {"targets": [41, 43]}

    def tap():
        return runner._wrong_group_pick_tap("click_sequence", seq, els, st)

    note = _through_policy(runner, tap, "click_sequence", seq, els)
    assert note and "'Chọn Topping ly 1'" in note and "'Chọn Topping ly 2'" in note
    assert _through_policy(runner, tap, "click_sequence", seq, els) is None  # insisted: runs with a note


def test_label_under_another_group_title_is_not_counted_for_this_pick():
    runner = _two_topping_groups()
    els = _cup1_toppings()
    runner._update_form_selection_evidence(
        els, els, "click_sequence", {"targets": [41, 43]}, _ok("Tapped in sequence."), SimpleNamespace()
    )
    cup1, cup2 = runner._pending_form_selections
    assert cup1["seen"] and cup1.get("tapped")
    assert not cup2["seen"] and not cup2.get("tapped")  # the visible one belongs to cup 1


@pytest.mark.asyncio
async def test_typed_answer_naming_no_item_keeps_the_list_guarded(monkeypatch):
    from artemis.agents.flash import runner as runner_mod

    runner = _sel_runner()
    runner.user_choice_enabled = True
    runner._default_ask_on_choice = True
    runner._default_ask_when_stuck = True
    runner.ctx = SimpleNamespace(data_engine=None, device=SimpleNamespace(device_width=1000, device_height=1000))
    runner._user_choice_trace_dir = lambda: "/tmp"
    runner._diagnostic_log_target = lambda: (None, None)
    runner._note_user_instruction = lambda *a, **k: None
    items = ["Trà sữa MayCha - Nguyễn Duy Trinh", "Trà sữa Sunday Basic - Nguyễn Duy Trinh"]
    runner._pending_comparable_pick = list(items)
    els = [_el(items[0], (40, 195, 959, 340), index=5), _el(items[1], (40, 360, 959, 500), index=6)]
    st = SimpleNamespace(indexed_elements=els, latest_screenshot=None)

    async def fake_wait(**kwargs):
        return {"type": "custom", "text": "cho tôi thêm lựa chọn nữa"}, 0.0

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    tap = {"target": 5, "target_description": items[0]}
    assert runner._unasked_comparable_item_tap("click", tap, els, st) is not None
    runner._pick_escape_request = _escape_request(items, items[0])  # the card the system shows (L-100)
    note = await runner._open_pick_escape_card(st)
    assert "did not pick any of these items" in note
    assert runner._unasked_comparable_item_tap("click", tap, els, st) is not None  # still guarded


def test_row_whose_group_title_scrolled_off_belongs_to_the_group_before_the_next_title():
    """Reviewer 2026-12-03: cup 1's title is off the top, cup 2's title is below."""
    runner = _two_topping_groups()
    els = [
        _el("Trân Châu Trắng", (172, 120, 490, 148), index=3),
        _el("Chọn Topping ly 2", (40, 600, 435, 643), index=7),
        _el("Trân Châu Trắng", (172, 700, 490, 728), index=9),
    ]
    assert runner._owning_form_group(els[0], els) == runner._label_fold("Chọn Topping ly 1")
    assert runner._owning_form_group(els[2], els) == runner._label_fold("Chọn Topping ly 2")
    runner._update_form_selection_evidence(els, els, "swipe", {"direction": "down"}, _ok("Scrolled."), SimpleNamespace())
    assert runner._pending_form_selections[1]["seen"]  # only via the row under cup 2's title


def test_refused_sequence_lift_names_every_unsent_tap():
    """L-104, run ec488adf turn 9: three picks in one sequence, the third under the bar."""
    runner = _sel_runner()
    new_list = [
        _el("Trà Nho Mẫu Đơn Giã Tay L", (172, 90, 640, 118), index=4),
        _el("Sợi Pha Lê", (172, 440, 374, 468), index=12),
        _el("Pudding Trứng Sữa", (172, 600, 539, 628), index=15),
    ]
    note = runner._lifted_sequence_note(
        {
            "sequence": [[90, 339], [90, 689], [90, 843]],
            "target_descriptions": ["Trà Nho Mẫu Đơn Giã Tay L", "Sợi Pha Lê checkbox", "Hạt Nổ Phô Mai"],
        },
        new_list,
    )
    assert "none of the 3 taps" in note
    assert "[4]" in note and "[12]" in note
    assert "'Hạt Nổ Phô Mai' → not on this screen now" in note


# --- L-105: run 6f8514ba — a 538‰ model swipe skipped the pick 'Trà Lựu Đỏ Thạch Dừa M' ---


def test_model_swipe_is_anchored_while_form_picks_are_pending():
    runner = _two_topping_groups()
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    els = [
        _el("Chọn Topping ly 1", (40, 260, 435, 303), index=7),
        _el("Sợi Pha Lê", (172, 317, 374, 345), index=9),
        _el("Trân Châu Trắng", (172, 520, 490, 548), index=13),
        _el("Sợi Pha Lê", (172, 880, 374, 908), index=20, under_bar=True),
    ]
    ov = runner._form_swipe_override("swipe", {"direction": "down"}, els)
    # Anchor = lowest clear form row (520), may rise to the top form row (260): 260 - 40 margin.
    assert ov["max_span_norm"] == 220 and ov["anchor_text"] == "Trân Châu Trắng"
    assert runner._form_swipe_override("click", {"target": 3}, els) is None
    assert runner._form_swipe_override("swipe", {"direction": "down", "start": [500, 800], "end": [500, 200]}, els) is None
    # The anchor still on screen: fine; gone: rows may have been skipped.
    assert runner._form_swipe_overshoot_note(ov, [_el("Trân Châu Trắng", (172, 290, 490, 318))]) is None
    note = runner._form_swipe_overshoot_note(ov, [_el("Phô Mai Tươi", (172, 290, 490, 318))])
    assert note and "'Trân Châu Trắng'" in note and "direction='up'" in note
    for sel in runner._pending_form_selections:
        sel["verified"] = True
    assert runner._form_swipe_override("swipe", {"direction": "down"}, els) is None


def test_name_in_several_groups_without_a_title_on_screen_is_no_evidence():
    runner = _two_topping_groups()
    els = [_el("Trân Châu Trắng", (172, 420, 490, 448), index=13)]
    runner._update_form_selection_evidence(els, els, "swipe", {"direction": "down"}, _ok("Scrolled."), SimpleNamespace())
    assert not runner._pending_form_selections[1]["seen"]


def test_typed_pick_of_an_item_not_on_the_card_lets_the_tap_through():
    """Run 2bb503e0: the user typed 'Khăn choàng len' (further down the list) on the pick_item card; after
    scrolling to it the unasked-item guard refused the tap and asked again."""
    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    runner._reset_user_choice_state()
    runner.user_choice_enabled = True
    runner._default_ask_on_choice = True
    runner._default_ask_when_stuck = True
    runner.ctx = SimpleNamespace(data_engine=None, device=SimpleNamespace(device_width=720, device_height=1280))
    runner._pending_comparable_pick = ["Áo khoác gió", "Dép quai ngang", "Khăn choàng len"]
    els = [_el("Khăn choàng len", (40, 960, 270, 990), index=16), _el("Dép quai ngang", (390, 560, 600, 590), index=12)]
    st = SimpleNamespace(indexed_elements=els)
    assert runner._unasked_comparable_item_tap("click", {"target": 16}, els, st) is not None
    runner._chosen_pick_items = {"khan choang len"}
    assert runner._unasked_comparable_item_tap("click", {"target": 16}, els, st) is None
    runner._chosen_pick_items = {"khan len"}  # part of the name
    assert runner._unasked_comparable_item_tap("click", {"target": 16}, els, st) is None
    assert runner._unasked_comparable_item_tap("click", {"target": 12}, els, st) is not None  # another item


def test_sequence_order_does_not_hide_a_tap_that_replaces_the_users_pick():
    """L-228: the guard stopped at the first suspicious target, so [43, 62] passed on a resend while
    [62, 43] stayed refused. Every target is checked and a protected one wins."""
    runner = _two_topping_groups()
    runner._form_memory["groups"].append(
        {"title": "Chọn Ly 1", "options": ["Trà Đào", "Trà Vải"], "chosen": ["Trà Đào"], "multi_select": False}
    )
    runner._form_memory["notes_at_answer"] = 0
    runner.user_rules = SimpleNamespace(notes=[])
    runner._pending_form_selections.append(
        {"group": "Chọn Ly 2", "label": "Trà Vải", "verified": False, "seen": False, "no_effect_near_bottom": False}
    )
    els = _cup1_toppings() + [
        _el("Chọn Ly 1", (40, 560, 435, 600), index=60),
        _el("Trà Đào", (172, 620, 374, 650), index=61),
        _el("Trà Vải", (172, 700, 374, 730), index=62),
    ]
    st = SimpleNamespace(indexed_elements=els)
    for order in ([43, 62], [62, 43]):
        seq = {"targets": order}

        def tap():
            return runner._wrong_group_pick_tap("click_sequence", seq, els, st)

        for _ in range(3):
            note = _through_policy(runner, tap, "click_sequence", seq, els)
            assert note and "would replace" in note and "[62]" in note


def test_cta_in_a_click_sequence_by_index_is_guarded():
    """L-228: click_sequence(targets=[5]) skipped the pending-form guard; only coordinates were read."""
    runner = _sel_runner()
    runner._pending_form_selections = _pending("Ít Đá")
    runner._pending_form_selections[0].update(seen=True, tapped=True)
    els = _form(0) + [_el("Add to Basket", (100, 900, 900, 980), index=9)]
    st = SimpleNamespace(indexed_elements=els)
    for name, args in (
        ("click", {"target": 9}),
        ("click_sequence", {"targets": [2, 9]}),
        ("click_sequence", {"sequence": [[500, 920], [300, 400]]}),
    ):
        runner._form_selection_refused = set()
        assert runner._check_pending_form_selections_guard(name, args, st, context="cta"), (name, args)
    assert runner._check_pending_form_selections_guard("click_sequence", {"targets": [2]}, st, context="cta") is None


def test_unseen_cap_is_per_set_of_picks():
    """L-228: four refusals spent while pick A was missing must not release a CTA that still misses pick B."""
    runner = _sel_runner()
    runner._pending_form_selections = _pending("A", "B")
    st = SimpleNamespace(indexed_elements=_form(0) + [_el("Add", (100, 900, 900, 980), index=9)])

    def check():
        return runner._check_pending_form_selections_guard("click", {"target": 9}, st, context="cta")

    for _ in range(runner._FORM_UNSEEN_MAX_REFUSALS):
        assert check()
    assert check() is None
    runner._pending_form_selections[0]["verified"] = True  # A applied, B still missing: a new budget
    assert check()


def test_tap_targets_reads_every_shape():
    from artemis.agents.flash.tap_targets import tap_targets

    els = [_el("Row", (0, 600, 1000, 640), index=3), _el("Btn", (100, 900, 900, 980), index=9)]
    got = tap_targets("click_sequence", {"sequence": [[500, 620], 9]}, els, 1000, 1000)
    assert [t.index for t in got] == [3, 9] and got[0].point == (500.0, 620.0)
    assert [t.index for t in tap_targets("click", {"target": [500, 940]}, els, 1000, 1000)] == [9]
    assert [t.index for t in tap_targets("click", {"target": [9]}, els, 1000, 1000)] == [9]
    assert tap_targets("swipe", {"direction": "down"}, els, 1000, 1000) == []


def test_sequence_with_back_icon_and_cta_is_held_as_a_cta():
    """L-229: [exit icon, CTA] was judged an exit (pause once, then passes) and the CTA's protection was lost."""
    runner = _sel_runner()
    runner._pending_form_selections = _pending("A")  # never seen: protected at the CTA
    els = _form(0) + [
        _el("Add", (100, 900, 900, 980), index=5),
        {"index": 7, "data_kind": "icon", "text": "(close icon)", "bounds": [20, 40, 90, 110]},
    ]
    st = SimpleNamespace(indexed_elements=els)
    for order in ([7, 5], [5, 7]):
        runner._form_unseen_refusals = {}
        runner._last_guard_event = None
        note = runner._check_pending_form_selections_guard("click_sequence", {"targets": order}, st, context="cta")
        assert note and "Pressing Back" not in note
        assert runner._last_guard_event.get("unapplied_user_choice") is True


def test_wrong_group_guard_resolves_coordinates():
    """L-229: click_sequence(sequence=[[x, y]]) on a row that replaces the user's pick passed the guard."""
    runner = _two_topping_groups()
    runner._form_memory["groups"].append(
        {"title": "Chọn Ly 1", "options": ["Trà Đào", "Trà Vải"], "chosen": ["Trà Đào"], "multi_select": False}
    )
    runner._form_memory["notes_at_answer"] = 0
    runner.user_rules = SimpleNamespace(notes=[])
    runner._pending_form_selections.append(
        {"group": "Chọn Ly 2", "label": "Trà Vải", "verified": False, "seen": False, "no_effect_near_bottom": False}
    )
    els = _cup1_toppings() + [_el("Chọn Ly 1", (40, 560, 435, 600), index=60), _el("Trà Vải", (172, 700, 374, 730), index=62)]
    st = SimpleNamespace(indexed_elements=els)
    note = runner._wrong_group_pick_tap("click_sequence", {"sequence": [[273, 715]]}, els, st)
    assert note and "would replace" in note and "[62]" in note


def test_checkbox_near_the_bottom_tapped_by_point_is_not_a_cta():
    """L-229: a point in the bottom 15% was taken as the CTA even on a known checkbox row."""
    runner = _sel_runner()
    runner._pending_form_selections = _pending("A")
    els = _form(0) + [{"index": 8, "data_kind": "checkbox", "text": "Thêm đá", "bounds": [20, 870, 600, 910]}]
    st = SimpleNamespace(indexed_elements=els)
    assert runner._check_pending_form_selections_guard("click", {"target": 8}, st, context="cta") is None
    assert runner._check_pending_form_selections_guard("click", {"target": [55, 890]}, st, context="cta") is None
    # a bottom point over nothing known still counts as the CTA
    assert runner._check_pending_form_selections_guard("click", {"target": [500, 995]}, st, context="cta")


def test_policy_sees_index_then_coordinates_on_the_same_button_as_one_resend():
    """L-229: the model resent the paused tap by coordinates and was paused a second time."""
    runner = _sel_runner()
    runner._pending_form_selections = _pending("A")
    runner._pending_form_selections[0].update(seen=True, tapped=True)  # a guess: pause once
    els = _form(0) + [_el("Add", (100, 900, 900, 980), index=9)]
    st = SimpleNamespace(indexed_elements=els)

    def send(args):
        return _through_policy(
            runner, lambda: runner._check_pending_form_selections_guard("click", args, st, context="cta"), "click", args, els
        )

    assert send({"target": 9})
    assert send({"target": [500, 960]}) is None


@pytest.mark.asyncio
async def test_a_tap_past_an_unasked_form_shows_the_card_and_never_reaches_the_phone(tmp_path, monkeypatch):
    """L-248: the model taps the bottom button; the system shows the card itself, one reply per tool call."""
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.runner import _TurnRecord

    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    ctx.device = SimpleNamespace(device_width=1280, device_height=2772)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="Đặt trà sữa")
    els = [
        {"index": 1, "data_kind": "text", "bold": True, "text": "Topping", "bounds": [49, 1409, 459, 1480]},
        {"index": 2, "data_kind": "checkbox", "text": "Thạch xoài", "bounds": [84, 1545, 152, 1612]},
        {"index": 3, "data_kind": "checkbox", "text": "Thạch đào", "bounds": [84, 1688, 152, 1756]},
        {"index": 4, "data_kind": "checkbox", "text": "Sương sáo", "bounds": [84, 1832, 152, 1899]},
        {"index": 5, "data_kind": "block", "bold": True, "pinned_bar": True, "text": "Thêm vào giỏ",
         "bounds": [82, 2489, 1202, 2668]},
    ]
    state = State.initial("Đặt trà sữa")
    state.screen_scrollable = False
    state.indexed_elements = els
    state.latest_screenshot = str(tmp_path / "shot.png")
    sent = []

    async def fake_execute(name, args, tc_id, st, **_kwargs):
        sent.append((name, args))
        return ToolExecutionResult(tool_call_id=tc_id, tool_name=name, status="success", text_summary="ok")

    runner.executor.execute = fake_execute
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", "xml"))
    monkeypatch.setattr(runner_mod, "observe", AsyncMock(return_value=(SimpleNamespace(ok=True, screenshot_path=None), None)))
    cards = []

    async def fake_wait(**kwargs):
        cards.append(kwargs)
        assert not any(o["label"] == "Không thêm gì" for o in kwargs["options"])
        return {"choice_id": "c", "type": "options", "option_ids": [], "labels": []}, 0.1

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    calls = [{"id": "a", "name": "click", "args": {"target": 5}}, {"id": "b", "name": "click", "args": {"target": 1}}]
    msgs: list = []
    await runner._process_tool_calls(calls, state, msgs, "t", {}, b"PRE", "xml", 0, _TurnRecord())
    assert [o["label"] for o in cards[0]["options"]][:3] == ["Thạch xoài", "Thạch đào", "Sương sáo"]
    assert sent == []  # neither the button nor a tick
    assert [(m.tool_call_id, m.name) for m in msgs] == [("a", "click"), ("b", "click")]
    assert "tick nothing" in msgs[0].content
    assert await runner._system_ask_args("click", {"target": 5}, state, els) is None


_SHOP_PAGES = [
    ["Shop Alpha Central", "Shop Beta Riverside", "Shop Gamma Station"],
    ["Shop Gamma Station", "Shop Delta Market", "Shop Epsilon Harbour"],
    ["Shop Epsilon Harbour", "Shop Zeta Garden", "Shop Eta Museum"],
]


def _shop_runner(tmp_path, monkeypatch, answers, must_do=(), broken_swipe=False, pages=None):
    """A phone showing a list of shops, one page per swipe; ``answers``: what the user picks on each card."""
    from artemis.agents.flash import commitment_gate, list_memory
    from artemis.agents.flash import runner as runner_mod
    from artemis.agents.flash.svg_choice import ListRow
    from artemis.agents.flash.user_rules import UserRules

    pages = pages or _SHOP_PAGES
    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    ctx.device = SimpleNamespace(device_width=1280, device_height=2772)
    with patch("artemis.controllers.unified_controller.get_driver"):
        runner = FlashRunner(ctx, goal="order a drink")
    runner.user_rules = UserRules(must_do=list(must_do))
    runner._resolve_safety_judge_llm = lambda: None  # the model cannot be asked

    def els(page):
        return [{"index": 1, "data_kind": "text", "text": "Nearby places", "bounds": [40, 200, 700, 260]}] + [
            {"index": 10 + i, "data_kind": "text", "text": t, "bounds": [450, 600 + 500 * i, 1150, 660 + 500 * i]}
            for i, t in enumerate(pages[page])]

    state = State.initial("order a drink")
    state.indexed_elements = els(0)
    state.latest_screenshot = str(tmp_path / "shot.png")
    log: list = []
    at = [0]

    async def fake_execute(name, args, tc_id, st, **_kwargs):
        if name == "click":
            log.append(("open", next(e["text"] for e in st.indexed_elements if e["index"] == args["target"])))
            st.indexed_elements = [{"index": 1, "data_kind": "text", "text": "Menu", "bounds": [40, 200, 700, 260]}]
        else:
            log.append(("swipe", args["direction"]))
            if broken_swipe:
                return ToolExecutionResult(tool_call_id=tc_id, tool_name=name, status="error", text_summary="adb")
            at[0] = min(len(pages) - 1, max(0, at[0] + (1 if args["direction"] == "down" else -1)))
            st.indexed_elements = els(at[0])
        return ToolExecutionResult(tool_call_id=tc_id, tool_name=name, status="success", text_summary="ok")

    async def fake_wait(**kw):
        log.append(("card", [o["label"] for o in kw["options"]]))
        want = answers.pop(0)
        hit = next(o for o in kw["options"] if want in o["label"])
        return {"choice_id": "c", "type": "option", "option_id": hit["id"], "label": hit["label"]}, 0.1

    runner.executor.execute = fake_execute
    runner._reobserve_after_resume = AsyncMock(return_value=(b"POST", "xml"))
    monkeypatch.setattr(runner_mod, "observe", AsyncMock(return_value=(SimpleNamespace(ok=False), None)))
    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    monkeypatch.setattr(commitment_gate, "_wait_for_user_choice_fn", lambda: fake_wait)
    monkeypatch.setattr(list_memory, "list_rows", lambda e, w, h: [ListRow(x["text"]) for x in e if x["index"] >= 10])

    async def ask():
        runner._see_screen(state)  # the runner does this every turn
        msgs: list = []
        call = {"id": "a", "name": "ask_user_choice", "args": {
            "kind": "pick_item", "question": "Which shop?", "reason": "several fit",
            "options": [{"label": t, "index": 10 + i} for i, t in enumerate(pages[0][:2])]}}
        await runner._process_tool_calls([call], state, msgs, "t", {}, b"PRE", "xml", 0, runner_mod._TurnRecord())
        return msgs[0].content

    return runner, ask, log


def _cards(log):
    return [x for kind, x in log if kind == "card"]


@pytest.mark.asyncio
async def test_show_more_scrolls_and_shows_the_card_again_without_the_model(tmp_path, monkeypatch):
    """L-250: "Xem thêm" went back to the model, which had to swipe and ask again."""
    _, ask, log = _shop_runner(tmp_path, monkeypatch, ["Xem thêm", "Zeta"])
    text = await ask()
    cards = _cards(log)
    assert cards[0] == [*_SHOP_PAGES[0], "Xem thêm lựa chọn"]
    assert len(cards) == 2 and {"Shop Delta Market", "Shop Zeta Garden", *_SHOP_PAGES[0]} <= set(cards[1])
    assert log[-1] == ("open", "Shop Zeta Garden") and "Shop Zeta Garden" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("reply,cards", [({"item": None, "more": True}, 2), ({"item": None, "more": False}, 1), (None, 1)])
async def test_typed_show_more_works_like_the_button(tmp_path, monkeypatch, reply, cards):
    """Run 1a916c5c: "xem thêm vài món nữa đi" went to the model, whose own swipes jumped over rows."""
    from artemis.agents.flash import runner as runner_mod

    runner, ask, log = _shop_runner(tmp_path, monkeypatch, ["Zeta"])
    runner._ask_pick_model = AsyncMock(return_value=reply)
    runner._classify_and_note_user_instruction = AsyncMock()
    runner._judge_list = AsyncMock(return_value="ask")  # its own question, see test_flash_list_choice
    pick = runner_mod.wait_for_user_choice

    async def first_typed(**kw):
        if not _cards(log):
            log.append(("card", [o["label"] for o in kw["options"]]))
            return {"choice_id": "c", "type": "custom", "text": "xem thêm vài món nữa đi"}, 0.1
        return await pick(**kw)

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", first_typed)
    await ask()
    assert len(_cards(log)) == cards and (("swipe", "down") in log) is (cards == 2)
    assert runner._ask_pick_model.await_count == 1


@pytest.mark.asyncio
async def test_show_more_disappears_only_at_the_end_of_the_list(tmp_path, monkeypatch):
    _, ask, log = _shop_runner(tmp_path, monkeypatch, ["Xem thêm", "Xem thêm", "Alpha"])
    await ask()
    cards = _cards(log)
    assert "Xem thêm lựa chọn" in cards[1] and "Xem thêm lựa chọn" not in cards[2] and len(cards[2]) == 7
    assert log[-1] == ("open", "Shop Alpha Central")  # scrolled back from the end
    _, ask, log = _shop_runner(tmp_path, monkeypatch, ["Xem thêm"], broken_swipe=True)
    assert "Scroll it down" in await ask()  # a failed swipe proves no end: the model takes over
    assert len(_cards(log)) == 1


@pytest.mark.asyncio
async def test_another_page_met_while_scrolling_is_not_mixed_into_the_list(tmp_path, monkeypatch):
    runner, ask, log = _shop_runner(tmp_path, monkeypatch, ["Xem thêm"])
    plain = runner.executor.execute

    async def leaves(name, args, tc_id, st, **kw):
        res = await plain(name, args, tc_id, st, **kw)
        st.indexed_elements = [{"index": 10 + i, "data_kind": "text", "text": t, "bounds": [450, 700 + 500 * i, 1150, 760 + 500 * i]}
                               for i, t in enumerate(["Advert one is here", "Advert two is here"])]
        return res

    runner.executor.execute = leaves
    await ask()
    assert len(_cards(log)) == 1 and not any("Advert" in x for x in runner._list_labels())


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,opened,kept", [("Đổi", True, False), ("Giữ cả hai", True, True), ("Quay lại", False, True)])
async def test_a_conflict_with_the_goal_is_settled_before_the_item_is_opened(tmp_path, monkeypatch, answer, opened, kept):
    """L-250: the shop was opened first, so "go back" had to leave it and the list was forgotten."""
    runner, ask, log = _shop_runner(tmp_path, monkeypatch, ["Beta", answer], must_do=["Shop Omega drinks"])
    text = await ask()
    assert [k for k, _ in log[:2]] == ["card", "card"] and len(_cards(log)[1]) == 3
    assert (("open", "Shop Beta Riverside") in log) is opened
    assert ("Shop Omega drinks" in runner.user_rules.must_do) is kept
    assert any("Beta" in ln for ln in runner.user_rules.must_do) is opened
    if not opened:
        assert "Shop Omega drinks" in text and runner._list_labels()  # the list is still there to pick from


@pytest.mark.asyncio
async def test_going_back_reopens_the_earlier_pick_when_the_list_has_it(tmp_path, monkeypatch):
    runner, ask, log = _shop_runner(tmp_path, monkeypatch, ["Beta", "Quay lại"], must_do=["Shop Omega drinks"])
    runner._latest_pick = "Shop Alpha Central"
    await ask()
    assert log[-1] == ("open", "Shop Alpha Central") and runner._latest_pick == "Shop Alpha Central"
