"""Tap decisions with a known answer, on real screens: what should be sent, stopped or moved (``scripts/replay_guards.py``).

Half of the cases are ordinary taps, so a guard that stops too much shows here. ``open`` marks a case the guards still
get wrong; it must stay wrong until the mark is taken off, so that a fix is seen.
"""

import json
from pathlib import Path
import re

import pytest

from artemis.agents.flash.guard_replay import SUPPORTED, UNSUPPORTED, decide

ROOT = Path(__file__).parents[3]
BOOK = json.loads((ROOT / "tests/fixtures/guard_cases/cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", BOOK["cases"], ids=lambda c: c["id"])
def test_a_tap_with_a_known_answer(case):
    screen = BOOK["screens"][case["screen"]]
    got = decide(case["name"], case["args"], screen["elements"], screen["memory"])
    right = (got["outcome"], got.get("to")) == (case["expect"], case.get("to"))
    assert right is not bool(case.get("open")), f"{case['why']}: {got}"


def test_every_guard_of_the_runner_is_replayed_or_named_as_not_replayed():
    source = (ROOT / "artemis/agents/flash/runner.py").read_text(encoding="utf-8")
    guards = set(re.findall(r'declined_guard_name = "(\w+)"', source))
    assert guards and guards <= {*SUPPORTED, *UNSUPPORTED}
