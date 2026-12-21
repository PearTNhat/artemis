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


def _covers(words: list[str], row: str) -> list[str]:
    """The typed words found in ``row`` (folded), spacing-insensitive ("maycha" in "May Cha")."""
    row_words = set(row.split())
    joined = row.replace(" ", "")
    return [w for w in words if w in row_words or w in row or w in joined]


def query_drift_verdict(
    name: str,
    target: Any,
    row_text: str,
    typed_values: list[str] | None,
    refused: set,
    screen_text: str = "",
    other_rows: list[tuple[int, str]] | None = None,
) -> dict | None:
    """A tap on a suggestion / result row that drops a word of what the agent typed (runs acd1d347, 4a244be7).

    The agent typed "trà sữa maycha"; the suggestion list offered "Trà Sữa Maycha", "Trà Sữa Matcha",
    "Trà Sữa Sacha"; the model tapped "Trà Sữa Matcha" and went on with another product. Judged only while
    the query is still shown on the screen (search field): inside a shop the menu rows never repeat it.

    - No other row on the screen holds every typed word: the tap goes through (``None``); the app may
      spell the name differently and there is nothing better to tap (L-219).
    - Exactly one other row reads the whole query and nothing more (spacing aside): the tap is moved onto
      it, ``{"action": "redirect", "index", "row", "note"}`` -- no AI turn spent (L-219).
    - Otherwise the tap is refused once, naming the rows that do hold every word,
      ``{"action": "refuse", "note"}``; sent again it goes through.
    """
    if name not in ("click", "long_press"):
        return None
    row = _fold(row_text)
    if not row:
        return None
    screen = _fold(screen_text)
    for value in reversed(typed_values or []):
        query = _fold(value)
        words = [w for w in query.split() if len(w) >= 3]
        if len(words) < 2:
            continue
        if query not in screen:
            return None
        present = _covers(words, row)
        missing = [w for w in words if w not in present]
        if not present or not missing:
            return None
        key = (target, row)
        if key in refused:
            return None
        full = [
            (i, " ".join(str(t or "").split()))
            for i, t in other_rows or []
            if i != target and _fold(t) and len(_covers(words, _fold(t))) == len(words)
        ]
        if not full:
            return None
        shown = " ".join(str(row_text or "").split())
        q_flat = query.replace(" ", "")
        exact = [(i, t) for i, t in full if _fold(t).replace(" ", "") == q_flat]
        if len(exact) == 1:
            idx, txt = exact[0]
            return {
                "action": "redirect",
                "index": idx,
                "row": txt,
                "note": (
                    f"System moved your tap from [{target}] '{shown}' (it lacks "
                    f"{', '.join(repr(w) for w in missing)} of what you typed, '{value}') to [{idx}] '{txt}', "
                    "the row that reads your whole query."
                ),
            }
        refused.add(key)
        listed = ", ".join(f"[{i}] '{t}'" for i, t in full[:4])
        return {
            "action": "refuse",
            "note": (
                f"Tap not sent: [{target}] reads '{shown}', which does not contain "
                f"{', '.join(repr(w) for w in missing)} from what you typed ('{value}'). It is a different "
                f"name. These rows hold every word: {listed}; tap the one the user means. If [{target}] "
                "really is the one the user means, send the same action again."
            ),
        }
    return None
