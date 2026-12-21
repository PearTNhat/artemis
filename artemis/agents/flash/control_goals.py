"""Verify explicit control goals against ordered observations (L-234)."""

from __future__ import annotations

import re

from artemis.agents.flash.control_states import (
    _CONTROL_KINDS,
    _STATE_WORDS,
    _kind,
    _label,
    control_state,
    evidence_parts,
)


def _words(text: str) -> str:
    from artemis.mcp.action_executor import _fold

    return " ".join(re.findall(r"[^\W_]+", _fold(text)))


_EXPLICIT_SWITCH = re.compile(
    r"(?:(?:then )?(?:keep|leave|turn|toggle|set) .+ (?:on|off)|turn (?:on|off) .+)"
)


def _requested_states(goal: str, label: str, kind: str) -> list[str]:
    if not label or f" {label} " not in f" {goal} ":
        return []
    rest = f" {goal} ".replace(f" {label} ", " ", 1).split()
    states = ("on", "off") if kind == "switch" else ("checked", "unchecked")
    terms = {word: state for state in states for word in _STATE_WORDS[state]}
    grammar = {"turn", "keep", "leave", "set", "toggle", "the", "to", "is", "then", "and",
               "again", "roi", "sau", "do", "giu", "o", "trang", "thai", "cong", "tac", kind}
    if any(word not in terms and word not in grammar for word in rest):
        return []
    return [terms[word] for word in rest if word in terms]


def verify_control_goals(
    goals: list[str], evidence: list[str] | None, current: list[dict] | None
) -> tuple[str, str] | None:
    history: dict[tuple[str, str], list[str]] = {}
    shown: dict[tuple[str, str], list[str | None]] = {}
    for entry in evidence or ():
        parts = evidence_parts(entry)
        if parts:
            label, kind, value = parts
            events = history.setdefault((_words(label), kind), [])
            if value == "unknown":
                events.clear()
            else:
                events.append(value)
    for el in current or ():
        if isinstance(el, dict) and _kind(el) in _CONTROL_KINDS and _label(el):
            key = (_words(_label(el)), _kind(el))
            shown.setdefault(key, []).append(control_state(el))

    requested: dict[tuple[str, str], list[str]] = {}
    for goal in goals or ():
        text = _words(goal)
        matches = {k: seq for k in history.keys() | shown.keys() if (seq := _requested_states(text, *k))}
        if not matches and _EXPLICIT_SWITCH.fullmatch(text):
            return "control_unverified", f"No observed control state for '{goal}'. Verify that control first."
        if len(matches) > 1:
            return "control_unverified", f"Multiple controls match '{goal}'. Verify the intended row."
        for key, seq in matches.items():
            steps = requested.setdefault(key, [])
            for value in seq:
                if not steps or steps[-1] != value:
                    steps.append(value)

    for key, sequence in requested.items():
        label, kind = key
        events = history.get(key, [])
        visible = shown.get(key, [])
        if len(visible) > 1 or visible == [None]:
            return "control_unverified", f"Cannot identify one readable {kind} for '{label}'. Verify the intended row."
        final = visible[0] if visible else (events[-1] if events else None)
        if final is None:
            return "control_unverified", f"Verify the current state of '{label}' before reporting completion."
        if final != sequence[-1]:
            return "mismatch", f"'{label}' must end {sequence[-1]}, but its last verified state is {final}"
        if len(sequence) > 1:
            remaining = iter(events)
            for state in sequence:
                if state not in remaining:
                    return "control_unverified", (
                        f"Missing observed changes for '{label}' in order: {' → '.join(sequence)}. "
                        "Check the state after each separate tap."
                    )
    return None
