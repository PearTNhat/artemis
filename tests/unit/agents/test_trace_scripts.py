"""The offline trace tools: the run scorecard and the turn replay."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


score, replay = _load("score_runs"), _load("replay_turn")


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
    system = replay.with_current_rules(tools, messages)[0][1]
    assert "old rules" not in system and "# 5. RULES" in system and system.endswith("# 8. OBJECTIVE\nbuy tea")
    assert replay.named(7, messages[1][1]) == "Food"
