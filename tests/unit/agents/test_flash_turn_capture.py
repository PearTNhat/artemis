"""A turn's request is kept whole, and every call can be followed from the model to its result."""

import base64
import json
from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
import pytest

from artemis.agents.flash.runner import FlashRunner
from artemis.utils import turn_capture, turn_log

PICTURE = base64.b64encode(b"jpeg bytes").decode()


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_log, "is_ai_io_debug_enabled", lambda: True)
    monkeypatch.setattr(turn_capture, "is_ai_io_debug_enabled", lambda: True)
    r = FlashRunner.__new__(FlashRunner)
    r._llm = SimpleNamespace(model="gemini-x")
    r.ctx = SimpleNamespace(data_engine=SimpleNamespace(base_dir=tmp_path))
    r.history_cfg = SimpleNamespace(require_step_note=True, situational_hints_in_tail=True)
    r.history_mode = "frozen"
    r._turn_timing = {}
    return r


def _events(tmp_path):
    return [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]


def test_a_request_is_read_back_exactly_as_it_was_sent(runner, tmp_path):
    call = {"name": "click", "args": {"target": 7}, "id": "c1", "type": "tool_call"}
    messages = [
        SystemMessage("rules"),
        AIMessage("", tool_calls=[call], additional_kwargs={"signature": "abc"}),
        ToolMessage("Tapped", tool_call_id="c1", name="click"),
        HumanMessage([{"type": "text", "text": "screen"}, {"type": "image", "base64": PICTURE, "mime_type": "image/jpeg"},
                      {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + PICTURE}}]),
    ]
    tools = [{"type": "function", "function": {"name": "click", "parameters": {"required": ["note"]}}}]
    runner._capture_request(3, messages, tools)

    path = turn_capture.request_path(tmp_path, 3)
    assert PICTURE not in path.read_text()
    assert len(list(path.parent.glob("*.img"))) == 1
    back = turn_capture.load_request(path)
    assert back["messages"] == messages and back["tools"] == tools
    assert back["options"]["has_step_note"] and back["options"]["history_mode"] == "frozen"


def test_a_run_cancelled_while_the_model_thinks_still_shows_that_turn(runner, tmp_path):
    runner._capture_request(9, [SystemMessage("rules")], [])
    assert not (tmp_path / "turns.jsonl").exists()
    assert [(e["turn"], e["event"]) for e in _events(tmp_path)] == [(9, "model_requested")]


def test_nothing_is_kept_when_debug_is_off(runner, tmp_path, monkeypatch):
    monkeypatch.setattr(turn_log, "is_ai_io_debug_enabled", lambda: False)
    runner._capture_request(1, [SystemMessage("rules")], [])
    runner._note_event("model_replied", turn=1)
    assert list(tmp_path.iterdir()) == []


def test_a_model_reply_lists_the_ids_its_results_carry():
    reply = AIMessage("", tool_calls=[{"name": "click", "args": {}, "id": "c1"}, {"name": "swipe", "args": {}, "id": "c2"}])
    assert turn_log.call_heads(reply) == [{"call": "c1", "tool": "click"}, {"call": "c2", "tool": "swipe"}]
