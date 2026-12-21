"""What a tap did to on/off controls, said in one line (L-232).

Run 5f3f6dc6 (Settings, "turn Dark theme on, then off"): the SVG said ``data-state="on"`` / ``"off"`` every turn,
but the tap result only listed new OCR labels ("New: (close icon), Display s Dark theme…"). Flash Lite never
connected the two, tapped the switch six times and asked the user it was stuck. The tap result now names the
control and its state before and after, so the model reads the effect where it reads the outcome.

Also: a tap that leaves the page body empty (only the top bar, the rest blank) most often caught a page still
loading; the run read such a screen as "no switch here" and went off course.
"""

from __future__ import annotations

from typing import Any

_CONTROL_KINDS = ("switch", "checkbox", "radio")
_ON = {"on", "checked", "selected"}
_OFF = {"off", "unchecked", "unselected"}


def _kind(el: dict) -> str:
    return str(el.get("data_kind") or el.get("kind") or "").lower()


def control_state(el: dict) -> str | None:
    """'on' / 'off' for a switch, 'checked' / 'unchecked' for a checkbox or radio; None when unread."""
    if not isinstance(el, dict) or _kind(el) not in _CONTROL_KINDS:
        return None
    words = set(f"{el.get('data_state') or ''} {el.get('state') or ''}".lower().split())
    if el.get("checked") is True or el.get("selected") is True:
        words.add("checked")
    on = bool(words & _ON)
    off = bool(words & _OFF)
    if on == off:
        return None
    if _kind(el) == "switch":
        return "on" if on else "off"
    return "checked" if on else "unchecked"


def _label(el: dict) -> str:
    return " ".join(str(el.get("text") or el.get("label") or el.get("content_desc") or "").split())


def _center(el: dict) -> tuple[float, float] | None:
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return None


def _same_control(before: dict, after: list[dict]) -> dict | None:
    """The control of ``after`` that is ``before``: same kind and label, nearest when the label repeats."""
    kind, label, at = _kind(before), _label(before).casefold(), _center(before)
    same = [e for e in after if isinstance(e, dict) and _kind(e) == kind and _label(e).casefold() == label]
    if not same:
        return None
    if len(same) == 1 or at is None:
        return same[0] if len(same) == 1 else None
    return min(same, key=lambda e: abs((_center(e) or at)[0] - at[0]) + abs((_center(e) or at)[1] - at[1]))


def _name(el: dict) -> str:
    lab = _label(el)
    return f"'{lab}' {_kind(el)}" if lab else _kind(el)


def control_change_note(
    tapped_indexes: list[int], elements_before: list[dict] | None, elements_after: list[dict] | None
) -> str:
    """One line on the tapped controls (state before → after) and any other control that changed; '' if none."""
    before = [e for e in elements_before or [] if isinstance(e, dict)]
    after = [e for e in elements_after or [] if isinstance(e, dict)]
    if not before or not after:
        return ""
    parts: list[str] = []
    seen: set[int] = set()
    taps: dict[int, int] = {}
    for idx in tapped_indexes:
        taps[idx] = taps.get(idx, 0) + 1
    for idx, count in taps.items():
        el = next((e for e in before if e.get("index") == idx), None)
        was = control_state(el) if el else None
        if was is None:
            continue
        seen.add(id(el))
        now_el = _same_control(el, after)
        now = control_state(now_el) if now_el else None
        times = f" (tapped {count} times)" if count > 1 else ""
        if now is None:
            parts.append(f"[{idx}] {_name(el)} was {was}; its state is not readable now{times} (not a failure)")
        elif now == was:
            parts.append(f"[{idx}] {_name(el)}: still {now}{times}")
        else:
            parts.append(f"[{idx}] {_name(el)}: {was} → {now}{times}")
    others = []
    for el in before:
        was = control_state(el)
        if was is None or id(el) in seen:
            continue
        now_el = _same_control(el, after)
        now = control_state(now_el) if now_el else None
        if now is not None and now != was:
            others.append(f"{_name(el)} {was} → {now}")
    if others:
        parts.append("also " + ", ".join(others[:3]))
    return f" Control state: {'; '.join(parts)}." if parts else ""


def empty_body_note(elements_after: list[dict] | None, screen_height: int | None) -> str:
    """The page under the top bar shows nothing at all: most often still loading."""
    if not screen_height or not elements_after:
        return ""  # nothing read at all is a capture problem, not a page seen loading
    body = [
        e for e in elements_after
        if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
        and e["bounds"][1] > screen_height * 0.15 and e["bounds"][3] < screen_height * 0.95
        and "status-bar" not in str(e.get("data_state") or "")
    ]
    if body:
        return ""
    return (" The page below the top bar is empty: it may still be loading. Use wait_for_screen_change before "
            "deciding that something is missing.")


CONTROL_EVIDENCE = "control_state:"


def control_changes(
    tapped_indexes: list[int], elements_before: list[dict] | None, elements_after: list[dict] | None
) -> list[tuple[str, str, str]]:
    """(label, kind, new state) of every tapped control the screen shows in a new state."""
    before = [e for e in elements_before or [] if isinstance(e, dict)]
    after = [e for e in elements_after or [] if isinstance(e, dict)]
    out = []
    for idx in dict.fromkeys(tapped_indexes):
        el = next((e for e in before if e.get("index") == idx), None)
        was = control_state(el) if el else None
        now_el = _same_control(el, after) if was is not None else None
        now = control_state(now_el) if now_el else None
        if now is not None and now != was and _label(el):
            out.append((_label(el), _kind(el), now))
    return out


def control_evidence(changes: list[tuple[str, str, str]]) -> list[str]:
    """Completion evidence the system records itself: a control it saw switched (L-232)."""
    return [f"{CONTROL_EVIDENCE}{label}|{kind}|{state}" for label, kind, state in changes]


_OPPOSITE = {"on": "off", "off": "on", "checked": "unchecked", "unchecked": "checked"}


def control_state_covered(on_screen: str, past_evidence: list[str] | None) -> bool:
    """``on_screen`` names a control and a state the system saw it reach in this run ("Dark theme switch: on").

    A state reached at an earlier step is not on the final screen (the goal was "on, then off"), so the
    completion check refused the true report (run a5bf4568)."""
    import re

    from artemis.mcp.action_executor import _fold

    words = set(re.findall(r"[^\W_]+", _fold(str(on_screen or ""))))
    text = " ".join(_fold(str(on_screen or "")).split())
    for ev in past_evidence or ():
        if not str(ev).startswith(CONTROL_EVIDENCE):
            continue
        label, _kind_, state = str(ev)[len(CONTROL_EVIDENCE):].split("|", 2)
        synonyms = {state} | ({"enabled", "bat"} if state == "on" else set()) | (
            {"disabled", "tat"} if state == "off" else set())
        if " ".join(_fold(label).split()) in text and words & synonyms and _OPPOSITE[state] not in words:
            return True
    return False
