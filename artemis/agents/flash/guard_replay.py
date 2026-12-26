"""Runs the tap guards again on a recorded screen, without a phone and without a model.

Only guards that decide from one screen and the memory named in :func:`guard_memory` are run. The others are listed in
``UNSUPPORTED`` so that a replay says what it did not check. Every decision is the guard's first answer on that screen:
"the same call again goes through" is not replayed.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any

from artemis.agents.flash.tap_targets import from_pixels
from artemis.agents.flash.typed_field_guard import typing_target_note

SUPPORTED = (
    "typing_target", "mis_aimed_tap", "own_query_field_tap", "query_drift_tap", "nameless_card_tap", "only_readable_card",
)

UNSUPPORTED = {
    "rule_check_tap": "asks the model",
    "tap_under_banner": "swipes on the phone",
    "typing_behind_offer": "closes the panel on the phone",
    "unsourced_text": "asks the model",
    "system_permission_tap": "reads the focused window of the phone",
    "unpicked_form_option": "needs the form memory",
    "clipped_bottom_retap": "needs the taps before",
    "wrong_group_pick_tap": "needs the form memory",
    "declined_option_tap": "needs the answers on the cards",
    "unasked_add_tap": "asks the user",
    "unasked_comparable_item": "asks the model and the user",
    "pending_form_selections": "needs the form memory",
    "pending_form_extras": "needs the form memory",
    "required_field_tap": "needs the form memory",
    "unasked_form_tap": "needs the form memory",
    "old_cart_tap": "asks the user",
    "dead_end_tap": "needs the screens before",
}


def guard_memory(runner: Any, state: Any) -> dict[str, Any]:
    """What the supported guards remember from earlier turns."""
    device = getattr(getattr(runner, "ctx", None), "device", None)
    return {
        "width": getattr(device, "device_width", None),
        "height": getattr(device, "device_height", None),
        "scrollable": getattr(state, "screen_scrollable", None),
        "swipe_stalled": bool(getattr(getattr(runner, "executor", None), "last_swipe_stalled", False)),
        "typed": list(getattr(getattr(runner, "executor", None), "_typed_values", None) or []),
        "user_words": runner._user_words(),
        "picked": sorted(getattr(runner, "_chosen_pick_items", None) or []),
        "asks_user": bool(getattr(runner, "user_choice_enabled", False)),
    }


def _runner_with(memory: dict[str, Any]) -> Any:
    from artemis.agents.flash.runner import FlashRunner

    runner = object.__new__(FlashRunner)
    words = list(memory.get("user_words") or [])
    runner.goal, runner._user_given_texts = (words[0] if words else ""), words[1:]
    runner.user_choice_enabled = bool(memory.get("asks_user", True))
    runner._chosen_pick_items = set(memory.get("picked") or [])
    runner.ctx = SimpleNamespace(
        device=SimpleNamespace(device_width=memory["width"], device_height=memory["height"]), data_engine=None)
    runner.executor = SimpleNamespace(
        _typed_values=list(memory.get("typed") or []), last_swipe_stalled=bool(memory.get("swipe_stalled")))
    return runner


def decide(name: str, args: dict[str, Any], elements: list[dict[str, Any]], memory: dict[str, Any]) -> dict[str, Any]:
    """``outcome`` is ``sent``, ``moved`` (with ``to``) or ``stopped``; ``guard`` and ``note`` say who and why."""
    runner, args, elements = _runner_with(memory), copy.deepcopy(args), copy.deepcopy(elements)
    args = from_pixels(name, args, elements, memory["width"], memory["height"])
    state = SimpleNamespace(indexed_elements=elements, screen_scrollable=memory.get("scrollable"))
    runner._redirect_note = None
    checks = {
        "typing_target": lambda: typing_target_note(name, args, elements, memory["width"], memory["height"]),
        "mis_aimed_tap": lambda: runner._mis_aimed_tap(name, args, elements, state),
        "own_query_field_tap": lambda: runner._own_query_field_tap(name, args, elements, state),
        "query_drift_tap": lambda: runner._query_drift_tap(name, args, elements, state),
        "nameless_card_tap": lambda: runner._nameless_card_tap(name, args, elements, state),
        "only_readable_card": lambda: runner._only_readable_card_tap(name, args, elements, state),
    }
    moved_by = None
    for guard in SUPPORTED:
        note = checks[guard]()
        if note:
            return {"outcome": "stopped", "guard": guard, "note": note}
        if runner._redirect_note and moved_by is None:
            moved_by = guard
    if moved_by:
        return {"outcome": "moved", "to": args.get("target"), "guard": moved_by, "note": runner._redirect_note}
    return {"outcome": "sent"}
