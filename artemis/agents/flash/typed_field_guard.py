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


def _suggestion_lines(elements: Any, query: list[str]) -> list[list[dict]]:
    """The rows of the suggestions under a search box, each as its texts from left to right. The search under way tells
    them, not an icon: rows of one line of text at one left edge, evenly spaced, each with a word of the query. The rows
    of results have a picture or more lines."""
    seen = [e for e in elements or [] if isinstance(e, dict) and not e.get("is_keyboard") and not e.get("editable")
            and str(e.get("data_kind") or "") != "input"
            and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
    photos = [e["bounds"] for e in seen if e.get("data_kind") == "image"]
    lines: list[list[dict]] = []
    for e in sorted((e for e in seen if str(e.get("text") or "").strip()), key=lambda e: e["bounds"][1] + e["bounds"][3]):
        mid = (e["bounds"][1] + e["bounds"][3]) / 2
        if lines and any(o["bounds"][1] <= mid <= o["bounds"][3] for o in lines[-1]):
            lines[-1].append(e)
        else:
            lines.append([e])

    runs: list[list[tuple[list[dict], str]]] = [[]]
    for line in lines:
        line = sorted(line, key=lambda e: e["bounds"][0])
        icon = str(line[0].get("text")) if line[0].get("data_kind") == "icon" else ""
        texts = line[1:] if icon else line
        while texts and texts[-1].get("data_kind") == "icon":
            texts = texts[:-1]  # the arrow that puts the suggestion in the box
        tall = max((t["bounds"][3] - t["bounds"][1] for t in texts), default=0)
        mid = _middle(texts) if texts else 0
        row = (texts, icon)
        whole = (
            bool(texts) and all(t.get("data_kind") == "text" for t in texts)
            and all(b["bounds"][0] - a["bounds"][2] <= tall for a, b in zip(texts, texts[1:]))
            and (not icon or texts[0]["bounds"][0] - line[0]["bounds"][2] <= 3 * tall)
            and not any(p[1] <= mid <= p[3] for p in photos)
        )
        last = runs[-1][-1] if runs[-1] else None
        same_icon = bool(icon) and (last is None or last[1] == icon)
        about = any(_covers([w], _fold(" ".join(str(t.get("text")) for t in texts))) for w in query)
        if not whole or not (same_icon or about):
            runs.append([])
            continue
        if last and abs(last[0][0]["bounds"][0] - texts[0]["bounds"][0]) > tall / 2:
            runs.append([])
        runs[-1].append(row)
    return [texts for run in runs if _is_suggestion_run(run) for texts, _ in run]


def _middle(texts: list[dict]) -> float:
    return (min(t["bounds"][1] for t in texts) + max(t["bounds"][3] for t in texts)) / 2


def _is_suggestion_run(run: list[tuple[list[dict], str]]) -> bool:
    if len(run) >= 2 and all(icon for _, icon in run):
        return True
    steps = [_middle(b[0]) - _middle(a[0]) for a, b in zip(run, run[1:])]
    return len(run) >= 3 and max(steps) <= 1.4 * min(steps)  # a name and its details are closer than two names


def added_words_verdict(target_el: dict, elements: Any, typed_values: list[str] | None, screen_text: str,
                        user_texts: list[str], refused: set) -> dict | None:
    """A tap on a search suggestion that narrows the search to something the user never named (run b221a7f3: "trà sữa"
    typed, "Trà Sữa Maycha" tapped, only that brand was left). Same answers as :func:`query_drift_verdict`."""
    def words(line: list[dict]) -> str:
        return " ".join(" ".join(str(t.get("text") or "").split()) for t in line)

    screen = _fold(screen_text)
    value = next((v for v in reversed(typed_values or []) if _fold(v) and _fold(v) in screen), None)
    if value is None:
        return None
    query = _fold(value)
    lines = _suggestion_lines(elements, query.split())
    own = next((line for line in lines if target_el in line), None)
    if own is None:
        return None
    row = _fold(words(own))
    if len(_covers(query.split(), row)) < len(query.split()):
        return None
    asked = " ".join(_fold(t) for t in user_texts)
    added = [w for t in own for w in str(t.get("text") or "").split()
             if len(_fold(w)) >= 2 and _fold(w) not in query.split() and not _covers([_fold(w)], asked)]
    key = ("added", row)
    if not added or key in refused:
        return None
    named = " ".join(added)
    plain = [line for line in lines if _fold(words(line)).replace(" ", "") == query.replace(" ", "")]
    if len(plain) == 1:
        index = plain[0][0]["index"]
        return {"action": "redirect", "index": index, "row": words(plain[0]), "note": (
            f"System moved your tap from '{words(own)}' to [{index}] '{words(plain[0])}': the user never asked for "
            f"'{named}', and that row searches only for it.")}
    refused.add(key)
    return {"action": "refuse", "note": (
        f"Tap not sent: '{words(own)}' searches only for '{named}', which the user never asked for. Search what you typed "
        f"('{value}') as it is: press_key ENTER. If the user does want '{named}', send the same action again.")}


#: kinds that are never a text box: a tap on them presses or ticks something
_NOT_A_BOX = frozenset({"checkbox", "radio", "switch", "icon", "slider", "drag-handle", "nav-bar", "keyboard"})


def typing_target_note(
    name: str, args: dict[str, Any] | None, elements: list[dict[str, Any]] | None, width: int, height: int
) -> str | None:
    """Refuse ``input_text`` aimed at something that is surely not a text box (run 37370bba step 80: the note was
    "typed" at the form's main button, which put the item in the basket). ``input_text`` taps its target first, so
    the target is pressed. Only clear cases: a control kind that is never a box, or the wide action button pinned
    at the bottom of the screen. An undetected box (a search bar read as a block) is never refused."""
    if name != "input_text" or not isinstance(args, dict):
        return None
    idx = args.get("target")
    if not isinstance(idx, int) or isinstance(idx, bool):
        return None
    el = next((e for e in elements or () if isinstance(e, dict) and e.get("index") == idx), None)
    if el is None or el.get("editable"):
        return None
    kind = str(el.get("data_kind") or el.get("kind") or "").lower()
    if kind == "input":
        return None
    label = str(el.get("text") or el.get("content_desc") or "").strip()
    flags = set(str(el.get("data_state") or "").split())
    bottom_bar = (
        el.get("pinned_bar") and el.get("bold") and label
        and not el.get("focused") and not el.get("low_contrast")
        and not flags.intersection({"focused", "low-contrast", "empty"})
    )
    if kind not in _NOT_A_BOX and not bottom_bar:
        return None
    what = "the action button pinned at the bottom" if bottom_bar else f"a {kind or 'control'}"
    return (
        f"Not typed: [{idx}] '{label[:60]}' is {what}, not a text box; typing taps the target first, so it would "
        "press it. Find the text box by its hint or the title above it (scroll to it if it is not on screen) and "
        "type into that box."
    )
