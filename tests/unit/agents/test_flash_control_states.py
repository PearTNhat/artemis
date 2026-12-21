"""L-232: the tap result names a control's state before → after (run 5f3f6dc6, Settings Dark theme)."""

from __future__ import annotations

import json
from pathlib import Path

from artemis.agents.flash.control_states import control_change_note, control_state, empty_body_note
from artemis.agents.flash.history_context import enrich_tool_outcome

_FIX = json.loads(
    (Path(__file__).parents[2] / "fixtures" / "svg_choice" / "settings_dark_theme_switch_5f3f6dc6.json").read_text()
)
ON, OFF, LOADING = _FIX["switch_on"], _FIX["switch_off"], _FIX["loading"]
SIZE = (720, 1280)


def test_tap_on_the_switch_reports_its_state_change():
    out = enrich_tool_outcome("click", {"target": 5}, "Tapped at [878, 205] (normalized).",
                              elements_before=ON, elements_after=OFF, screen_size=SIZE)
    assert "Control state: [5] 'Dark theme' switch: on → off." in out


def test_same_switch_by_point_and_twice_in_a_sequence():
    out = enrich_tool_outcome("click", {"target": [878, 205]}, "Tapped at [878, 205] (normalized).",
                              elements_before=OFF, elements_after=ON, screen_size=SIZE)
    assert "off → on" in out
    seq = enrich_tool_outcome("click_sequence", {"targets": [5, 5]}, "Tapped in sequence.",
                              elements_before=OFF, elements_after=OFF, screen_size=SIZE)
    assert "[5] 'Dark theme' switch: still off (tapped 2 times)" in seq


def test_no_claim_when_the_screen_after_was_not_read():
    out = enrich_tool_outcome("click", {"target": 5}, "Tapped at [878, 205] (normalized).",
                              elements_before=ON, elements_after=ON, screen_size=SIZE, fresh_after=False)
    assert "Control state" not in out


def test_unreadable_after_is_not_a_failure_and_empty_body_says_loading():
    out = enrich_tool_outcome("click", {"target": 5}, "Tapped at [878, 205] (normalized).",
                              elements_before=ON, elements_after=LOADING, screen_size=SIZE)
    assert "state is not readable now" in out and "not a failure" in out
    assert "may still be loading" in out
    assert empty_body_note(ON, 1280) == ""


def test_state_words_by_kind():
    assert control_state({"data_kind": "switch", "data_state": "on"}) == "on"
    assert control_state({"data_kind": "checkbox", "data_state": "unchecked disabled"}) == "unchecked"
    assert control_state({"data_kind": "radio", "checked": True}) == "checked"
    assert control_state({"data_kind": "text", "data_state": "on"}) is None
    assert control_change_note([9], ON, OFF) == " Control state: also 'Dark theme' switch on → off."


def test_a_state_reached_earlier_covers_the_completion_check():
    """Run a5bf4568: 'Dark theme switch: on' was refused because the final screen shows it off again."""
    from artemis.agents.flash.control_states import control_state_covered
    from artemis.agents.flash.history_context import tapped_control_evidence

    ev = tapped_control_evidence("click", {"target": 5}, OFF, ON, SIZE)
    ev += tapped_control_evidence("click", {"target": [878, 205]}, ON, OFF, SIZE)
    assert ev == ["control_state:Dark theme|switch|on", "control_state:Dark theme|switch|off"]
    assert control_state_covered("Dark theme switch: on", ev)
    assert control_state_covered("Dark theme: OFF", ev)
    assert not control_state_covered("Dark theme switch: on", ev[1:])  # never seen on
    assert not control_state_covered("Battery saver: on", ev)
    assert not control_state_covered("Dark theme on → off", ev)  # both states named: not one claim
    assert tapped_control_evidence("click", {"target": 5}, ON, ON, SIZE) == []
