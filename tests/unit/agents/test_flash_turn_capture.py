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


def test_a_call_that_took_another_way_out_still_gets_a_result(runner, tmp_path):
    """Run 2e915bc2 turn 5: the question to the user was in ``turns.jsonl`` but had no ``action_done``."""
    done = SimpleNamespace(status="error", metadata={"guard": {"guard": "nameless_card_tap"}})
    runner._turn_rec = {"turn": 5}
    runner._note_event("action_done", call="c1", tool="click", status=done.status, **turn_log.guard_field(done))
    runner._note_unrecorded_results([
        AIMessage("", tool_calls=[]),
        ToolMessage("Tap not sent", tool_call_id="c1", name="click", status="error"),
        ToolMessage("User chose 3", tool_call_id="c2", name="ask_user_choice"),
        ToolMessage("Action skipped", tool_call_id="c3", name="swipe", status="error"),
    ])
    events = _events(tmp_path)
    assert [(e["turn"], e["call"], e["status"]) for e in events] == [(5, "c1", "error"), (5, "c2", "success"), (5, "c3", "error")]
    assert events[0]["guard"] == "nameless_card_tap" and "guard" not in events[1]


def test_the_screen_the_model_saw_is_kept_with_what_the_guards_remember(runner, tmp_path):
    runner.goal, runner._user_given_texts, runner._chosen_pick_items = "find tea", ["less sugar"], {"shop b"}
    runner.ctx.device = SimpleNamespace(device_width=1280, device_height=2772)
    runner.executor = SimpleNamespace(_typed_values=["tea"], last_swipe_stalled=False)
    state = SimpleNamespace(indexed_elements=[{"index": 1, "text": "Tea", "bounds": [0, 0, 9, 9]}], screen_scrollable=True)
    runner._capture_request(2, [SystemMessage("rules")], [], state, b"jpeg bytes")
    screen = turn_capture.load_request(turn_capture.request_path(tmp_path, 2))["screen"]
    assert screen["elements"] == state.indexed_elements
    assert screen["image"] == _events(tmp_path)[0]["image"] == turn_capture.picture_name(b"jpeg bytes")
    assert screen["memory"] == {
        "width": 1280, "height": 2772, "scrollable": True, "swipe_stalled": False, "typed": ["tea"],
        "user_words": ["find tea", "less sugar"], "picked": ["shop b"], "asks_user": False}
