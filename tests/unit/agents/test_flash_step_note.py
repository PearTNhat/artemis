"""The required ``note`` argument: declared, kept in history, never passed to the device action."""

from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from artemis.agents.flash.history_context import _summarize_frozen_turn_deterministically
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.step_note import has_no_missing_note, step_note_of, text_with_note, without_step_note
from artemis.config.agent import FlashHistoryConfig


def _runner(armed: bool) -> FlashRunner:
    r = FlashRunner.__new__(FlashRunner)
    r.ctx = SimpleNamespace(actuator=None, data_engine=None, execution_setup=None)
    r.goal, r.user_rules, r.history_mode = "mở cài đặt", None, "frozen"
    r.history_cfg = FlashHistoryConfig(require_step_note=armed, include_recall_tools=False)
    return r


def _params(r: FlashRunner) -> dict:
    return {t.name: t["function"]["parameters"] for t in r._get_tools()}


def test_note_is_required_on_device_actions_only():
    params = _params(_runner(True))
    for name in ("click", "input_text", "swipe", "press_key", "manage_app"):
        assert params[name]["required"][0] == "note"
        assert "note" in params[name]["properties"]
    assert "note" not in params["report_task_status"]["properties"]


def test_off_leaves_tools_and_prompt_as_before():
    assert all("note" not in p.get("properties", {}) for p in _params(_runner(False)).values())
    assert "Before any tool call write a short note" in _runner(False)._render_system_prompt([])
    on = _runner(True)._render_system_prompt([])
    assert 'Fill the "note" argument of every action' in on and "Before any tool call write" not in on


def test_note_leaves_the_action_but_stays_in_history():
    call = {"name": "click", "args": {"note": "Search opened; pick the shop.", "target": 4}, "id": "1"}
    assert without_step_note("click", call["args"]) == {"target": 4}
    assert call["args"]["note"] and step_note_of([call]) == "Search opened; pick the shop."
    # another tool's own argument of that name is not ours
    assert without_step_note("ask_user_choice", {"note": "x"}) == {"note": "x"}


def test_compressed_history_keeps_the_note():
    turn = [
        HumanMessage(content='# STEP 3 [T+00:20] screen: "Results"'),
        AIMessage(content="", tool_calls=[{"name": "click", "args": {"note": "Cheapest is B 190.000", "target": 2}, "id": "1"}]),
        ToolMessage(content="Tapped B", tool_call_id="1"),
    ]
    line, _ = _summarize_frozen_turn_deterministically(turn, 3)
    assert "note: Cheapest is B 190.000" in line


def test_each_step_shows_its_own_note():
    first = {"name": "click", "args": {"note": "Open search", "target": 1}}
    second = {"name": "input_text", "args": {"note": "Type the name", "text": "x"}}
    assert [text_with_note("", c) for c in (first, second)] == ["Open search", "Type the name"]
    assert text_with_note("Results are up.", first) == "Results are up.\nOpen search"
    assert text_with_note("Open search", first) == "Open search"
    assert text_with_note("hi", {"name": "report_task_status", "args": {}}) == "hi"


def test_a_turn_that_needs_no_note_is_not_reported_as_missing_one():
    """Run 409329d1: after a question to the user the model was told that its turn had no note."""
    ask = {"name": "ask_user_choice", "args": {"question": "Which shop?"}}
    bare = {"name": "click", "args": {"target": 1}}
    noted = {"name": "click", "args": {"note": "Search opened.", "target": 1}}
    assert has_no_missing_note([ask]) and has_no_missing_note([noted]) and has_no_missing_note([ask, noted])
    assert not has_no_missing_note([bare]) and not has_no_missing_note([ask, bare]) and not has_no_missing_note([])


def test_every_action_of_a_turn_needs_its_own_note():
    noted = {"name": "click", "args": {"note": "Search opened.", "target": 1}}
    bare = [{"name": "input_text", "args": {"text": "x"}}, {"name": "press_key", "args": {"key": "ENTER"}}]
    assert not has_no_missing_note([noted, *bare])


def test_the_note_is_for_the_purpose_not_for_what_the_system_reports():
    note = _params(_runner(True))["click"]["properties"]["note"]["description"]
    for text in (note, _runner(True)._render_system_prompt([])):
        assert "why this step" in text and "language of the objective" in text and "last step" not in text
