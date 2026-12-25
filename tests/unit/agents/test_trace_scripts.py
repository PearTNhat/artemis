"""The offline trace tools: the run scorecard and the turn replay."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


score, replay, guards = _load("score_runs"), _load("replay_turn"), _load("replay_guards")


def _turn(guard=None, status="error"):
    return {"actions": [{"status": status, "guard": {"guard": guard} if guard else None}]}


def test_a_guard_loop_needs_refusals_with_nothing_sent_in_between():
    stuck = [_turn("a"), _turn("b"), _turn("a"), _turn("a")]
    assert score.guard_report(stuck)[1] == ["a x3"]
    moving = [_turn("a"), _turn("a"), _turn(status="success"), _turn("a")]
    counts, loops = score.guard_report(moving)
    assert counts == {"a": 3} and loops == []


def test_a_pick_is_missing_only_on_a_screen_that_shows_the_others():
    card = [{"kind": "form_options", "answer": {"type": "options", "labels": ["Size M", "Thạch dừa vi", "Six kinds"]}}]
    assert score.missing_picks(card, ["Size M", "Thạch dừa vị", "Total"]) == ["Six kinds"]
    assert score.missing_picks(card, ["Delivery address"]) == []


def test_what_the_model_wanted_is_not_what_happened(tmp_path):
    (tmp_path / "rule_checks.jsonl").write_text("\\n".join(
        '{"action": "click", "target": "%d", "effect": "opens the food section"}' % n for n in (2, 9)))
    turns = [{"actions": [{"tool": "click", "args": {"target": 2}, "status": "error", "guard": {"guard": "target_moved"}}]},
             {"actions": [{"tool": "click", "args": {"target": 9}, "status": "success"}]}]
    refused, sent = score.first_taps(tmp_path, turns, {("click", "9"): [["Food", "Nearby"]]})
    assert "NOT SENT (target_moved)" in refused and "on screen" not in refused
    assert "sent" in sent and "then on screen: Food, Nearby" in sent


def test_applied_without_a_tick_is_reported():
    event = {"event": "tapped", "kind": "checkbox", "tick": None, "label": "X"}
    assert score.false_applied([{"applied": ["G: 'X'"], "events": [event]}]) == ["X"]
    assert score.false_applied([{"applied": ["G: 'X'"], "events": [{**event, "tick": "filled"}]}]) == []
    assert score.false_applied([{"applied": [], "events": [event]}]) == []


def test_a_recorded_turn_is_read_and_only_its_rules_are_replaced():
    from artemis.utils import ai_io_logger

    assert "INPUT ĐƯA VÀO AI" in Path(ai_io_logger.__file__).read_text(encoding="utf-8")
    line = "=" * 80
    log = "\n".join([
        line, "🧠 [2] INPUT ĐƯA VÀO AI (Prompt) | Turn 2 | Session x", "-" * 80, "• Tools khả dụng (2): click, swipe",
        "[Message 1 | system]:", "ROLE\n# 1. EACH TURN\nold rules\n# 8. OBJECTIVE\nbuy tea", "-" * 40,
        "[Message 2 | human]:", '<text data-i="7" x="1">Food</text>', "-" * 40, line, ""])
    tools, messages = replay.recorded_input(log, 2)
    assert tools == ["click", "swipe"] and [r for r, _ in messages] == ["system", "human"]
    turn = {"messages": replay.rebuilt_messages(messages), "options": replay.options_of(messages[0][1]),
            "tools": replay.current_tools(tools, {})}
    system = replay.as_of_today(turn)["messages"][0].content
    assert "old rules" not in system and "# 5. RULES" in system and system.endswith("# 8. OBJECTIVE\nbuy tea")
    assert replay.named(7, messages[1][1]) == "Food"


NOTED = 'Fill the "note" argument of every action. carries rule_check: say what the tap does'


def test_a_rebuilt_turn_keeps_roles_call_ids_and_the_note():
    call = '[{"name": "click", "args": {"target": 7, "note": "open it"}, "id": "c1", "type": "tool_call"}]'
    system, reply, result, screen = replay.rebuilt_messages(
        [("system", NOTED), ("AIMessageChunk", f"\n\n  Tool Calls: {call}"), ("tool", "Tapped"), ("human", "screen")])
    assert [m.type for m in (system, reply, result, screen)] == ["system", "ai", "tool", "human"]
    assert result.tool_call_id == reply.tool_calls[0]["id"] == "c1" and reply.tool_calls[0]["args"]["note"] == "open it"

    options = replay.options_of(NOTED)
    click, sequence = replay.current_tools(["click", "click_sequence"], options)
    assert {"note", "rule_check"} <= set(click["function"]["parameters"]["required"])
    assert "note" in sequence["function"]["parameters"]["required"]
    assert 'Fill the "note" argument' in replay.current_rules(["click"], options)
    assert "note" not in replay.current_tools(["click"], replay.options_of("old prompt"))[0]["function"]["parameters"]["required"]


def test_a_missing_note_shows_in_the_answer():
    turn = {"messages": replay.rebuilt_messages([("human", '<text data-i="7" x="1">Food</text>')]),
            "tools": replay.current_tools(["click"], {"has_step_note": True})}
    call = {"name": "click", "id": "c"}
    answer = lambda args: replay.decision(type("R", (), {"tool_calls": [{**call, "args": args}]}), turn)
    assert answer({"target": 7, "note": "why"}) == "click [7] Food"
    assert answer({"target": 7}) == "click [7] Food (no note)"


def test_a_turn_that_never_finished_is_named():
    events = [{"turn": 1, "event": "model_requested"}, {"turn": 1, "event": "turn_finished"},
              {"turn": 2, "event": "model_requested"}]
    assert score.cut_short(events) == ["turn 2 stopped after model_requested"] and score.cut_short(events[:2]) == []


def _tapped(label, tick, kind="checkbox"):
    return {"event": "tapped", "group": "Topping", "label": label, "kind": kind, "tick": tick}


def test_a_form_is_proved_by_the_ticks_read_not_by_what_was_reported():
    def level(total, *events):
        found = score.form_evidence([{"total_count": total, "applied_count": total, "events": list(events)}])[0]
        return found["level"], found["tapped"], found["ticked"]

    already = {"event": "already_selected", "group": "Size", "label": "M"}
    assert level(2, already, _tapped("Pearl", "filled")) == ("VERIFIED", 1, 2)
    assert level(1, _tapped("Pearl", None), _tapped("Pearl", "filled")) == ("VERIFIED", 2, 1)
    assert level(1, _tapped("Pearl", "cleared")) == ("CONTRADICTED", 1, 0)
    assert level(6, *[_tapped(str(n), "filled") for n in range(5)]) == ("UNKNOWN", 5, 5)
    assert level(1, _tapped("On", "cleared", kind="chip")) == ("UNKNOWN", 1, 0)
    assert score.form_evidence([{"total_count": 0, "events": []}]) == []


def test_a_box_the_user_unticked_is_proved_by_being_empty():
    """L-337: "cleared" is right when the user asked for it."""
    def level(total, *events):
        found = score.form_evidence([{"total_count": total, "events": list(events)}])[0]
        return found["level"], found["ticked"], found["empty"]

    off = {**_tapped("Straw", "cleared"), "off": True}
    assert level(1, _tapped("Pearl", "filled"), off) == ("VERIFIED", 1, [])
    assert level(1, _tapped("Pearl", "filled"), {**off, "tick": "filled"}) == ("CONTRADICTED", 1, [])
    assert level(1, _tapped("Pearl", "filled"), {**off, "tick": None}) == ("UNKNOWN", 1, [])
    assert level(1, _tapped("Pearl", "cleared"), off)[0] == "CONTRADICTED"


def test_a_recorded_tap_is_replayed_only_on_the_screen_it_was_aimed_at():
    screen = {"width": 1000, "height": 2000}
    elements = [{"index": 4, "bounds": [100, 200, 300, 260]}]
    aimed = lambda point, target=4: guards._aimed_here({"args": {"target": target}, "coordinates": point}, elements, screen)  # noqa: E731
    assert aimed([200, 115])
    assert not aimed([200, 600]) and not aimed([200, 115], target=5) and not aimed(None)


def test_a_decision_changed_only_when_what_happens_to_the_tap_changed():
    old = {"a:1": {"outcome": "sent"}, "a:2": {"outcome": "stopped", "guard": "g", "note": "x"}, "gone:1": {"outcome": "sent"}}
    new = {"a:1": {"outcome": "moved", "to": 3, "guard": "q"}, "a:2": {"outcome": "stopped", "guard": "g", "note": "y"},
           "new:1": {"outcome": "stopped", "guard": "g"}}
    assert guards.changed(old, new) == ["a:1"]


def test_only_taps_decided_twice_count_as_unchanged():
    """L-338: 3 taps in both, 1 of them changed, 1 new, 1 gone, 1 that failed."""
    sent, stopped = {"outcome": "sent"}, {"outcome": "stopped", "guard": "g"}
    old = {"a:1": sent, "a:2": sent, "a:3": sent, "gone:1": sent, "a:4": sent}
    new = {"a:1": sent, "a:2": sent, "a:3": stopped, "new:1": sent, "a:4": {"outcome": "error"}}
    assert guards.compare(old, new) == {
        "unchanged": ["a:1", "a:2"], "changed": ["a:3"], "added": ["new:1"], "removed": ["gone:1"], "error": ["a:4"]}


def test_a_picture_seen_in_two_turns_keeps_the_memory_of_each(tmp_path):
    """L-339: the same picture, but the user has answered in between."""
    (tmp_path / "requests").mkdir()
    for turn, typed in ((5, []), (6, ["tea"])):
        body = {"turn": turn, "screen": {"image": "same", "elements": [{"index": 1}], "memory": {"typed": typed}}}
        (tmp_path / "requests" / f"turn_{turn:03d}.json").write_text(json.dumps(body))
    (tmp_path / "turns.jsonl").write_text("\n".join(
        json.dumps({"turn": t, "actions": [{"step": f"step{t}"}]}) for t in (5, 6)))
    kept = guards.KeptScreens(tmp_path)
    assert kept.of("step5", None, "same")["memory"]["typed"] == []
    assert kept.of("step6", None, "same")["memory"]["typed"] == ["tea"]
    assert kept.of("step5", None, "other") is None and kept.of("unknown", None, "same") is None
