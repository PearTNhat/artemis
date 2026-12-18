"""Guard: a tap on the input field that still holds what the agent typed, sent as if it were a result.

Run fc0fc166 (Grab): after typing a search, the results screen keeps the query in its search field at the
top. The model tapped that field twice as "<query> search result", which reopened the search editor, then
picked a result again: a loop. A tap on an input whose text contains a value the agent typed is refused
once with what the element is; the same tap sent again goes through (editing the query is legitimate).
App-agnostic: it reads only the element's input-ness and the agent's own typed values.
"""

from __future__ import annotations

from typing import Any


def _fold(text: Any) -> str:
    from artemis.mcp.action_executor import _fold as fold

    return fold(" ".join(str(text or "").split()))


def own_query_field_note(
    name: str,
    target: Any,
    target_el: dict | None,
    is_input: bool,
    typed_values: list[str] | None,
    refused: set,
) -> str | None:
    """The refusal text, or None. ``refused`` remembers (target, field text) already refused once."""
    if name not in ("click", "long_press") or not isinstance(target_el, dict) or not is_input:
        return None
    shown = _fold(target_el.get("text") or "")
    if not shown:
        return None
    typed = [_fold(v) for v in (typed_values or []) if len(_fold(v)) >= 3]
    hit = next((v for v in typed if v in shown), None)
    if hit is None:
        return None
    key = (target, shown)
    if key in refused:
        return None
    refused.add(key)
    text = " ".join(str(target_el.get("text") or "").split())
    return (
        f"Tap not sent: [{target}] is the input field that still holds what you typed ('{text}'), not a "
        "result. Tapping it reopens editing. The results are the rows below it: tap one of those by its "
        "index. If you really want to edit what you typed, send the same action again."
    )


def query_drift_note(
    name: str,
    target: Any,
    row_text: str,
    typed_values: list[str] | None,
    refused: set,
    screen_text: str = "",
) -> str | None:
    """A tap on a suggestion / result row that drops a word of what the agent typed (run acd1d347).

    The agent typed "trà sữa maycha"; the suggestion list offered "Trà Sữa Matcha", "Trà Sữa Sacha";
    the model tapped the first one and went on with another product. A row that shares some words
    with the typed query but misses one of them (>= 3 letters) is refused once, naming the missing
    words; tapping again goes through (the app may spell the name differently). Only while the query
    is still shown on the screen (search field / "results for ..."): inside a shop the menu rows never
    repeat the shop's name.
    """
    if name not in ("click", "long_press"):
        return None
    row = _fold(row_text)
    if not row:
        return None
    row_words = set(row.split())
    screen = _fold(screen_text)
    for value in reversed(typed_values or []):
        words = [w for w in _fold(value).split() if len(w) >= 3]
        if len(words) < 2:
            continue
        if _fold(value) not in screen:
            return None
        # spacing differs between what was typed and the app's name: "maycha" is "May Cha" (run 17c78cf3)
        row_joined = row.replace(" ", "")
        present = [w for w in words if w in row_words or w in row or w in row_joined]
        missing = [w for w in words if w not in present]
        if not present or not missing:
            return None
        key = (target, row)
        if key in refused:
            return None
        refused.add(key)
        shown = " ".join(str(row_text or "").split())
        return (
            f"Tap not sent: [{target}] reads '{shown}', which does not contain "
            f"{', '.join(repr(w) for w in missing)} from what you typed ('{value}'). It is a different "
            "name. Look for a row that contains every word; if there is none, search the exact words "
            "(press_key ENTER, or the row that repeats your whole query). If this row really is the one "
            "the user means, send the same action again."
        )
    return None
