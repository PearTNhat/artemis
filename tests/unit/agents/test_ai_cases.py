"""The scoring of ``scripts/ai_cases.py`` (no model is called)."""

from collections import Counter
import json
from pathlib import Path
import re
import sys

from langchain_core.messages import HumanMessage

ROOT = Path(__file__).parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import ai_cases  # noqa: E402


def test_a_small_difference_is_no_difference():
    assert ai_cases.verdict((4, 8), (6, 8)) == "same"
    assert ai_cases.verdict((0, 8), (8, 8)) == "BETTER"
    assert ai_cases.verdict((20, 20), (10, 20)) == "WORSE"
    assert ai_cases.chance(3, 8, 3, 8) == 1.0


def test_a_control_that_breaks_is_seen_in_the_sum():
    case = {"case": "x:1", "group": "g", "why": "w", "good": "^ask", "control": True}
    text = ai_cases.report([(case, {"now": Counter({"ask_user": 8}), "B": Counter({"click [1]": 8})})])
    assert "WORSE" in text and "0/8 right (0%)  1 WORSE" in text


def test_a_hint_goes_after_the_screen_and_only_where_it_applies():
    turn = {"messages": [HumanMessage('<rect data-kind="drag-handle"/>')], "tools": []}
    hinted = ai_cases.with_hint(turn, {"text": "T", "when": "drag-handle"})
    assert hinted["messages"][-1].content.endswith("\n\nT") and not turn["messages"][-1].content.endswith("T")
    assert ai_cases.with_hint(turn, {"text": "T", "when": "scrim"}) is None


def test_every_case_can_be_read():
    cases = json.loads(ai_cases.CASES.read_text(encoding="utf-8"))
    assert len({(c["case"], str(c.get("goal"))) for c in cases}) == len(cases) >= 20 and any(c.get("control") for c in cases)
    for c in cases:
        assert re.compile(c["good"]) and re.fullmatch(r"[0-9a-f]{8}:\d+", c["case"]) and c["why"]


def test_another_goal_on_the_same_screen():
    turn = {"messages": [HumanMessage('GOAL: buy "tea"'), HumanMessage([{"type": "text", "text": 'rule: buy "tea"'}])], "tools": []}
    other = ai_cases.with_goal(turn, 'buy "tea"', "open deals")
    assert other["messages"][0].content == "GOAL: open deals" and other["messages"][1].content[0]["text"] == "rule: open deals"
