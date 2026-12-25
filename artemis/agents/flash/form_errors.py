"""Form validation errors on the screen after a tap, told to the model in the tap's result (L-220).

Run 4a244be7 (Grab address form): the app answered "Xác nhận địa chỉ" with a red line under an empty required
box. The tap result said only "New: …, Vui lòng cho tài xế biết …" and later "(no visible change)"; the model
read neither as a rejected form, tapped the button again and reported done.

Two signals, both read from the element list only (no words, no app):

- ``data-state="error"`` lines (the SVG reader's red validation text, L-209), with the field or option group
  just above them;
- cause and effect: a tap that leaves the page where it was and makes a sentence appear right under a field or
  an option group. That line is a validation message whatever its colour.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from artemis.utils.screen_diff import flatten_hierarchy

_FIELD_KINDS = ("input", "outline", "radio", "checkbox", "switch")


def _tokens(el: dict) -> set[str]:
    return set(str(el.get("data_state") or el.get("state") or "").split())


def _kind(el: dict) -> str:
    return str(el.get("data_kind") or el.get("kind") or "")


def _is_field(el: dict) -> bool:
    """A text box (``editable`` in the Flash list, ``data-kind="input"`` in the SVG) or a choice control / group."""
    return bool(el.get("editable")) or _kind(el) in _FIELD_KINDS


def _box(el: dict) -> tuple[int, int, int, int] | None:
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        return tuple(int(v) for v in b)  # type: ignore[return-value]
    return None


def _text(el: dict) -> str:
    return " ".join(str(el.get("text") or el.get("label") or "").split())


def _fold(text: str) -> str:
    from artemis.mcp.action_executor import _fold as fold

    return fold(" ".join(str(text or "").split()))


def _width(elements: list[dict]) -> int:
    return max((b[2] for e in elements if isinstance(e, dict) and (b := _box(e))), default=1080) or 1080


def _sentence(text: str) -> bool:
    words = [w for w in re.findall(r"[^\s]+", text) if any(c.isalpha() for c in w) and not any(c.isdigit() for c in w)]
    return len(words) >= 4


def _owner_above(line: dict, elements: list[dict], unit: float) -> dict | None:
    """The field / option group right above ``line`` (within ~35 dp), errored ones first."""
    lb = _box(line)
    if lb is None:
        return None
    best: tuple[tuple[int, int], dict] | None = None
    for e in elements:
        if not isinstance(e, dict) or e is line or not _is_field(e):
            continue
        b = _box(e)
        if b is None:
            continue
        gap = lb[1] - b[3]
        if not (-4 * unit <= gap <= 35 * unit) or min(b[2], lb[2]) <= max(b[0], lb[0]) - 60 * unit:
            continue
        key = (0 if "error" in _tokens(e) else 1, gap)
        if best is None or key < best[0]:
            best = (key, e)
    return best[1] if best else None


def _describe(line: dict, owner: dict | None) -> str:
    out = f"'{_text(line)}'"
    if owner is not None:
        name = _text(owner) or _kind(owner)
        empty = " (empty)" if "empty" in _tokens(owner) else ""
        out += f" under [{owner.get('index')}] '{name}'{empty}"
    return out


def error_lines(elements: list[dict] | None) -> list[tuple[dict, dict | None]]:
    """Text lines marked ``error`` on the screen, each with the field / group it belongs to (or None)."""
    els = [e for e in elements or [] if isinstance(e, dict)]
    unit = max(1.0, _width(els) / 360.0)
    return [
        (e, _owner_above(e, els, unit))
        for e in els
        if _kind(e) == "text" and "error" in _tokens(e) and _text(e)
    ]


@dataclass(frozen=True)
class FormError:
    """A validation message the form showed after a tap, with the field / group it sits under."""

    line: dict
    owner: dict | None
    is_new: bool
    marked_error: bool  # an ``error`` line of the SVG reader; False: a new sentence under a field after a button tap


def _error_key(line: dict, owner: dict | None) -> tuple[str, str]:
    # field + message: two boxes with the same message are two errors, not one seen before
    return (_fold(_text(owner)) if owner is not None else "", _fold(_text(line)))


def tap_form_errors(
    before: list[dict] | None,
    after: list[dict] | None,
    *,
    same_screen: bool,
    unchanged: bool,
    tapped: dict | None = None,
) -> list[FormError]:
    """The validation messages a tap's result should mention (see ``tap_form_error_note``)."""
    if not same_screen or after is None:
        return []
    before_flat = flatten_hierarchy(before) if before is not None else None
    after_flat = flatten_hierarchy(after)
    before_keys = {_error_key(e, o) for e, o in error_lines(before_flat)}
    errs = error_lines(after_flat)
    new = [FormError(e, o, True, True) for e, o in errs if _error_key(e, o) not in before_keys]
    if new:
        return new
    if errs and unchanged:
        return [FormError(e, o, False, True) for e, o in errs]
    if before_flat is None or not isinstance(tapped, dict) or _kind(tapped) != "block":
        return []
    els = [e for e in after_flat if isinstance(e, dict)]
    unit = max(1.0, _width(els) / 360.0)
    old = {_fold(_text(e)) for e in before_flat if isinstance(e, dict)}
    out = []
    for e in els:
        t = _text(e)
        if _kind(e) != "text" or not t or _fold(t) in old or not _sentence(t):
            continue
        owner = _owner_above(e, els, unit)
        if owner is not None:
            out.append(FormError(e, owner, True, False))
    return out


def tap_form_error_note(
    before: list[dict] | None,
    after: list[dict] | None,
    *,
    same_screen: bool,
    unchanged: bool,
    tapped: dict | None = None,
) -> str | None:
    """What to add to a tap's result when the form on this screen shows a validation message.

    - an ``error`` line that was not there before the tap, or any ``error`` line when the tap changed nothing;
    - with no ``error`` line: a new sentence (>= 4 words) that the tap made appear right under a field or an
      option group of the same page, after a tap on a button (``tapped`` drawn as a block): a tap on a field or
      an option opens / changes that control, and what appears under it is not a verdict.
    """
    errors = tap_form_errors(before, after, same_screen=same_screen, unchanged=unchanged, tapped=tapped)
    if not errors:
        return None
    lines = "; ".join(_describe(e.line, e.owner) for e in errors[:3])
    if errors[0].marked_error:
        return (
            f" Form error on screen: {lines}. The form was not accepted. Fix the marked field or group (a value "
            "the user has not given you is theirs to give: ask them with ask_user_choice, listing the box in "
            "text_fields) before tapping the confirm button again."
        )
    return (
        f" New message right under a form field after this tap: {lines}. The page did not move on, so this is "
        "most likely the form rejecting what is filled in: read it and fix that field before tapping again."
    )


def box_key(label: Any) -> str:
    """The name of a box or group to compare by: the required mark is drawn beside the name, and read only sometimes
    (L-334)."""
    return _fold(str(label or "").rstrip(" *"))


def _not_needed(field: dict, elements: list[dict]) -> bool:
    """The first control under the box is a switch that is on: it stands in for the box ("does not apply")."""
    fb = _box(field)
    below = [(b[1], e) for e in elements if e is not field and (b := _box(e)) and fb and b[1] >= fb[3] - 4
             and (_is_field(e) or _kind(e) in ("switch", "checkbox", "radio", "block", "outline"))]
    if not below:
        return False
    top, first = min(below, key=lambda x: x[0])
    return _kind(first) in ("switch", "checkbox") and top - fb[3] <= fb[3] - fb[1] and bool(
        first.get("checked") or {"checked", "on", "selected"} & _tokens(first))


def _required_label(field: dict, elements: list[dict], unit: float) -> bool:
    """The field's own name, or the label line just above it, ends with the required mark '*'."""
    if _text(field).endswith("*"):
        return True
    fb = _box(field)
    if fb is None:
        return False
    for e in elements:
        b = _box(e)
        if _kind(e) != "text" or b is None or not _text(e).endswith("*"):
            continue
        if b[3] <= fb[1] + 4 and fb[1] - b[3] <= 30 * unit and abs(b[0] - fb[0]) <= 24 * unit:
            return True
    return False


def _empty_box(field: dict, elements: list[dict]) -> bool:
    """A text box showing no value: marked ``empty`` (a hint inside), or with no plain text line inside it."""
    if not field.get("editable") and _kind(field) != "input":
        return False
    tok = _tokens(field)
    if "empty" in tok:
        return True
    if field.get("value") or "focused" in tok:
        return False
    fb = _box(field)
    return fb is not None and not any(
        _kind(t) == "text" and _text(t) and "low-contrast" not in _tokens(t)
        and (tb := _box(t)) and fb[0] <= (tb[0] + tb[2]) / 2 <= fb[2] and fb[1] <= (tb[1] + tb[3]) / 2 <= fb[3]
        for t in elements
    )


def open_required_items(elements: list[dict] | None, height: int | None = None) -> list[str]:
    """What the form on this screen still lacks, from what the screen shows (L-220):

    - a field or group marked ``error`` (the app said so);
    - an empty text box with the required mark, unless a switch under it says it is not needed;
    - a run of radio buttons with none chosen (a radio group cannot be left empty once touched, so an
      untouched one is a question the form still asks).
    Each item is a short description with the element index, for the model and the logs."""
    els = [e for e in elements or [] if isinstance(e, dict) and _box(e)]
    if not els:
        return []
    h = height or max(b[3] for e in els if (b := _box(e)))
    unit = max(1.0, _width(els) / 360.0)
    out: list[str] = []
    for e in els:
        k, tok = _kind(e), _tokens(e)
        if k in ("radio", "checkbox", "switch"):
            continue  # judged as groups below
        if _is_field(e) and "error" in tok:
            name = _text(e) or k
            state = ", ".join(x for x in (
                "empty" if _empty_box(e, els) else "", "marked as an error" if "error" in tok else "") if x)
            out.append(f"[{e.get('index')}] '{name}' ({state})")
        elif _empty_box(e, els) and _required_label(e, els, unit) and not _not_needed(e, els):
            out.append(f"[{e.get('index')}] '{_text(e) or k}' (empty, required)")
    radios = sorted((e for e in els if _kind(e) == "radio"), key=lambda e: _box(e)[1])
    runs: list[list[dict]] = []
    for r in radios:
        if runs and _box(r)[1] - _box(runs[-1][-1])[3] <= 0.12 * h:
            runs[-1].append(r)
        else:
            runs.append([r])
    for run in runs:
        if any(e.get("checked") or {"checked", "on", "selected"} & _tokens(e) for e in run):
            continue
        names = ", ".join(f"[{e.get('index')}] '{_text(e)}'" for e in run[:4])
        out.append(f"options {names} (none chosen)")
    return out
