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


_NEAR_PX = 60  # a control that repeats its label is matched only near where it was


def _same_control(before: dict, after: list[dict], before_all: list[dict] | None = None) -> dict | None:
    """The control of ``after`` that is ``before``: same kind and label. When the label repeats (before or
    after), only one near its old place counts; an unsure match is None, never a neighbour (L-233: the
    tapped 'Alerts' left the screen and the other 'Alerts' was taken for it)."""
    kind, label, at = _kind(before), _label(before).casefold(), _center(before)

    def same(e: Any) -> bool:
        return isinstance(e, dict) and _kind(e) == kind and _label(e).casefold() == label

    cands = [e for e in after if same(e)]
    twins = [e for e in before_all or [] if same(e)]
    if label and len(cands) == 1 and len(twins) <= 1:
        return cands[0]
    if at is None:
        return None
    near = [e for e in cands if (c := _center(e)) and abs(c[0] - at[0]) <= _NEAR_PX and abs(c[1] - at[1]) <= _NEAR_PX]
    if len(near) != 1:
        return None
    # A tie cannot identify which of the two controls survived (L-234).
    c = _center(near[0])
    for twin in twins:
        t = _center(twin)
        if twin is not before and t and c:
            if abs(t[0] - c[0]) + abs(t[1] - c[1]) <= abs(at[0] - c[0]) + abs(at[1] - c[1]):
                return None
    return near[0]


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
        now_el = _same_control(el, after, before)
        now = control_state(now_el) if now_el else None
        times = f" (tapped {count} times; states between the taps were not read)" if count > 1 else ""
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
        now_el = _same_control(el, after, before)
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


def _ambiguous(el: dict, elements: list[dict]) -> bool:
    return sum(_kind(e) == _kind(el) and _label(e).casefold() == _label(el).casefold() for e in elements) > 1


def late_control_change(pending: dict, elements: list[dict]) -> list[str]:
    if _ambiguous(pending, elements):
        return []
    found = _same_control(pending, elements)
    before, after = _center(pending), _center(found) if found else None
    if not before or not after or max(abs(a - b) for a, b in zip(before, after)) > _NEAR_PX:
        return []
    now = control_state(found)
    if now is None or now == control_state(pending):
        return []
    return control_evidence([(_label(pending), _kind(pending), now)])


def control_changes(
    tapped_indexes: list[int], elements_before: list[dict] | None, elements_after: list[dict] | None,
    *, for_history: bool = False,
) -> list[tuple[str, str, str]]:
    """Only unambiguous transitions can prove a completed step."""
    before = [e for e in elements_before or [] if isinstance(e, dict)]
    after = [e for e in elements_after or [] if isinstance(e, dict)]
    out = []
    for idx in dict.fromkeys(tapped_indexes):
        el = next((e for e in before if e.get("index") == idx), None)
        was = control_state(el) if el else None
        now_el = _same_control(el, after, before) if was is not None else None
        now = control_state(now_el) if now_el else None
        if not el or was is None or not _label(el):
            continue
        if for_history and (now is None or _ambiguous(el, before) or _ambiguous(el, after)):
            out.append((_label(el), _kind(el), "unknown"))
        elif now is not None and now != was:
            out.append((_label(el), _kind(el), now))
    return out


def control_evidence(changes: list[tuple[str, str, str]]) -> list[str]:
    """Completion evidence the system records itself: a control it saw switched (L-232)."""
    return [f"{CONTROL_EVIDENCE}{label}|{kind}|{state}" for label, kind, state in changes]


def evidence_parts(entry: str) -> tuple[str, str, str] | None:
    if not isinstance(entry, str) or not entry.startswith(CONTROL_EVIDENCE):
        return None
    parts = entry[len(CONTROL_EVIDENCE):].rsplit("|", 2)
    if len(parts) != 3 or parts[1] not in _CONTROL_KINDS or parts[2] not in {*_STATE_WORDS, "unknown"}:
        return None
    return parts[0], parts[1], parts[2]


_KIND_WORDS = {"switch", "toggle", "checkbox", "check", "box", "radio", "button", "is", "state", "now", "currently"}
_STATE_WORDS = {
    "on": {"on", "enabled", "bat"}, "off": {"off", "disabled", "tat"},
    "checked": {"checked", "selected", "ticked"}, "unchecked": {"unchecked", "unselected", "unticked"},
}


def _claim(on_screen: str) -> tuple[str, str] | None:
    """('dark theme', 'on') from "Dark theme switch: on": the control's name and ONE state word, nothing else."""
    import re

    from artemis.mcp.action_executor import _fold

    words = re.findall(r"[^\W_]+", _fold(str(on_screen or "")))
    states = {st for st, syn in _STATE_WORDS.items() for w in words if w in syn}
    if len(states) != 1:
        return None
    every_state_word = set().union(*_STATE_WORDS.values())
    name = " ".join(w for w in words if w not in every_state_word and w not in _KIND_WORDS)
    return (name, states.pop()) if name else None


def control_state_verdict(
    on_screen: str, past_evidence: list[str] | None, current: list[dict] | None
) -> tuple[bool, str] | None:
    """Judge a check that names a control and a state (L-232, L-233).

    The control on the final screen decides when it is there. Off screen, only the LAST state the system saw
    it reach counts: "on" reached and then turned off is not "on" (an "on, then off" goal writes
    on_screen='not_on_screen' for its earlier step). Returns (covered, why), or None when this is not such a
    check (the usual screen-text checks run)."""
    from artemis.mcp.action_executor import _fold

    claim = _claim(on_screen)
    if claim is None:
        return None
    name, state = claim
    shown = [e for e in current or [] if isinstance(e, dict) and _kind(e) in _CONTROL_KINDS
             and " ".join(_fold(_label(e)).split()) == name]
    if shown:
        if len(shown) != 1 or control_state(shown[0]) is None:
            return False, f"Cannot identify one readable control for '{name}' on this screen"
        now = control_state(shown[0])
        if now == state:
            return True, ""
        return False, (f"'{_label(shown[0])}' {_kind(shown[0])} shows {now} on the screen now, "
                       f"not {state}. If it was {state} at an earlier step only, write on_screen='not_on_screen' "
                       "for that step")
    latest = {}
    for ev in past_evidence or ():
        parts = evidence_parts(ev)
        if parts and " ".join(_fold(parts[0]).split()) == name:
            latest[parts[1]] = parts[2]
    if not latest:
        return None
    if len(latest) != 1 or "unknown" in latest.values():
        return False, f"No unambiguous final state for '{name}'"
    last = next(iter(latest.values()))
    if last == state:
        return True, ""
    return False, (f"the last state the system saw for '{name}' is {last}, not {state}. If it was {state} at an "
                   "earlier step only, write on_screen='not_on_screen' for that step")


def control_state_covered(on_screen: str, past_evidence: list[str] | None, current: list[dict] | None = None) -> bool:
    verdict = control_state_verdict(on_screen, past_evidence, current)
    return bool(verdict and verdict[0])
