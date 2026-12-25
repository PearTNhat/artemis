"""A required ``note`` argument on device actions: the model's own memory of each step.

The prompt asks for a note before every tool call, but small models answer with a bare call, so the frozen
history held actions without reasons. A required argument gets filled where a prompt sentence does not. The note
stays in the assistant message (history) and is removed before the action runs.
"""

from __future__ import annotations

import json
from typing import Any

from artemis.core.tool_declaration import ToolDeclaration

NOTE_ARG = "note"
NOTE_ACTIONS = frozenset({"click", "click_sequence", "long_press", "input_text", "swipe", "press_key", "manage_app"})
NOTE_PARAM: dict[str, Any] = {
    "type": "string",
    "description": (
        "At most 20 words, in the language of the objective: why this step, and any value to remember. Do not just "
        "name the action: it is in the other arguments. This step has not run yet: never write it as done."
    ),
}


def with_step_note(decl: ToolDeclaration) -> ToolDeclaration:
    """The declaration with ``note`` as its first, required parameter."""
    fn = decl.get("function", {})
    params = json.loads(json.dumps(fn.get("parameters") or {"type": "object", "properties": {}}))
    params["properties"] = {NOTE_ARG: dict(NOTE_PARAM), **(params.get("properties") or {})}
    params["required"] = [NOTE_ARG, *(r for r in params.get("required") or [] if r != NOTE_ARG)]
    return ToolDeclaration(fn.get("name", ""), fn.get("description", ""), params)


def without_step_note(name: str, args: Any) -> Any:
    """The arguments the action runs with. The caller's dict is left alone: it is the history's copy."""
    if name not in NOTE_ACTIONS or not isinstance(args, dict) or NOTE_ARG not in args:
        return args
    return {k: v for k, v in args.items() if k != NOTE_ARG}


def step_note_of(tool_calls: Any) -> str:
    """The first note among a turn's tool calls, on one line; empty when there is none."""
    for tc in tool_calls or []:
        name, args = (tc.get("name"), tc.get("args")) if isinstance(tc, dict) else (None, None)
        if str(name or "").split(":")[-1] in NOTE_ACTIONS and isinstance(args, dict):
            note = " ".join(str(args.get(NOTE_ARG) or "").split())
            if note:
                return note
    return ""


def has_no_missing_note(tool_calls: Any) -> bool:
    """The turn has calls, and each one of a kind that carries a note has its own."""
    calls = [tc for tc in tool_calls or [] if isinstance(tc, dict)]
    return bool(calls) and all(
        step_note_of([tc]) for tc in calls if str(tc.get("name") or "").split(":")[-1] in NOTE_ACTIONS)


def text_with_note(text: str, tool_call: Any) -> str:
    """What a step shows as the model's words: the turn's free text, then this call's own note."""
    note = step_note_of([tool_call])
    if not note or note in " ".join(text.split()):
        return text
    return f"{text.rstrip()}\n{note}" if text.strip() else note
