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
    assert "[5] 'Dark theme' switch: still off (tapped 2 times; states between the taps were not read)" in seq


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


def test_completion_check_reads_the_final_state_first():
    """L-233: 'Dark theme switch: on' was accepted on a screen showing it off, because it had been on once."""
    from artemis.agents.flash.control_states import control_state_verdict
    from artemis.agents.flash.history_context import tapped_control_evidence

    ev = tapped_control_evidence("click", {"target": 5}, OFF, ON, SIZE)
    ev += tapped_control_evidence("click", {"target": [878, 205]}, ON, OFF, SIZE)
    assert ev == ["control_state:Dark theme|switch|on", "control_state:Dark theme|switch|off"]
    # on the final screen (shows off): the screen decides, history never overrides it
    ok, why = control_state_verdict("Dark theme switch: on", ev, OFF)
    assert not ok and "shows off on the screen now" in why and "not_on_screen" in why
    assert control_state_verdict("Dark theme: OFF", ev, OFF) == (True, "")
    # off screen: only the LAST state seen counts
    assert control_state_verdict("Dark theme switch: off", ev, LOADING) == (True, "")
    assert control_state_verdict("Dark theme switch: on", ev, LOADING)[0] is False
    # a longer name, another control, both states named: not this claim
    assert control_state_verdict("Dark theme schedule: on", ev, LOADING) is None
    assert control_state_verdict("Battery saver: on", ev, LOADING) is None
    assert control_state_verdict("Dark theme on → off", ev, LOADING) is None
    assert tapped_control_evidence("click", {"target": 5}, ON, ON, SIZE) == []


def test_the_store_keeps_the_last_state_of_each_control():
    from artemis.agents.flash.completion_evidence import CompletionEvidenceMixin

    m = CompletionEvidenceMixin()
    for st in ("on", "off", "on"):
        m._record_control_evidence([f"control_state:Dark theme|switch|{st}"])
    assert m._acted_evidence == ["control_state:Dark theme|switch|on"]


def test_a_twin_of_the_tapped_switch_is_not_taken_for_it():
    """L-233: the tapped 'Alerts' left the screen; the other 'Alerts' (already on) was read as its new state."""
    from artemis.agents.flash.control_states import control_change_note, control_changes

    before = [
        {"index": 1, "text": "Alerts", "data_kind": "switch", "data_state": "off", "bounds": [560, 200, 680, 260]},
        {"index": 2, "text": "Alerts", "data_kind": "switch", "data_state": "on", "bounds": [560, 600, 680, 660]},
    ]
    after = [{"index": 1, "text": "Alerts", "data_kind": "switch", "data_state": "on", "bounds": [560, 600, 680, 660]}]
    assert control_changes([1], before, after) == []
    assert "not readable now" in control_change_note([1], before, after)
    # the twin that stays in place is still matched to itself
    moved = [dict(before[0], data_state="on"), before[1]]
    assert control_changes([1], before, moved) == [("Alerts", "switch", "on")]


def test_verify_completion_checks_end_to_end():
    from types import SimpleNamespace

    from artemis.agents.flash.user_rules import verify_completion_checks

    ev = ["control_state:Dark theme|switch|on", "control_state:Dark theme|switch|off"]
    st = SimpleNamespace(indexed_elements=OFF)

    def check(on_screen):
        return verify_completion_checks(
            [{"wanted": "Keep Dark theme ON", "on_screen": on_screen, "match": "yes"}],
            ["Keep Dark theme ON"], xml_list="", state=st, past_evidence=ev,
        )

    refused = check("Dark theme switch: on")
    assert refused and refused[0] == "ungrounded" and "shows off on the screen now" in refused[1]
    assert check("Dark theme switch: off") is None
