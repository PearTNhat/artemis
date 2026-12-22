"""A form rejected after a tap: the user is asked for the one box the app marked, not the model (L-235).

Run f8fa4fee: the user answered a form card, picking "Khác" and leaving its note box empty. Only after the
confirm tap did the app make that box required ("Vui lòng cho tài xế biết …" under it). The tap result told the
model, which tried to type text the user never gave 7 times (each refused) before asking.

The app's own validation message is the evidence: no guess of which option makes which box required. Asked
only when every ``error`` line the tap made appear sits under one and the same text box, and it is empty. When
the app also marks an option group, the model asks for the whole form on one card instead. The note box of the
card the user answered is typed by ``_type_note``; any other box through the executor, then read back.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.form_errors import FormError, _empty_box, _fold, _kind, _text, tap_form_errors
from artemis.utils.screen_diff import flatten_hierarchy
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

FIELD_ID = "f1"


def _is_text_box(el: dict) -> bool:
    return bool(el.get("editable")) or _kind(el) == "input"


def askable_error_field(
    errors: list[FormError], after: list[dict] | None, *, filled_ok: bool = False
) -> FormError | None:
    """The new ``error`` lines all under one empty, enabled text box (or one holding text, with ``filled_ok``);
    None for none, several owners, or any other new error (an option group, a line with no owner): those are
    the model's to put on one card."""
    els = flatten_hierarchy(after)
    new = [e for e in errors if e.is_new and e.marked_error]
    owners = {id(e.owner) for e in new}
    if len(owners) != 1:
        return None
    err = new[0]
    owner = err.owner
    if not isinstance(owner, dict) or not _is_text_box(owner) or owner.get("unavailable"):
        return None
    return err if filled_ok or _empty_box(owner, els) else None


def card_context(card: dict[str, Any] | None) -> list[str]:
    """Folded names a form card showed besides its note box: option labels, group titles, text field labels.
    What the user typed on that card belongs to the form that shows them."""
    if not isinstance(card, dict):
        return []
    names = []
    for opt in card.get("options") or []:
        if isinstance(opt, dict):
            names += [opt.get("label"), opt.get("group")]
    names += [f.get("label") for f in (card.get("extras") or {}).get("fields") or [] if isinstance(f, dict)]
    return sorted({k for n in names if len(k := _fold(str(n or ""))) >= 3})


def same_form(after: list[dict] | None, context: list[str], label: str) -> bool:
    """The screen shows a name of the card the user answered, other than the box's own: the box is on that form.
    A box of the same name on another form never gets that form's answer (form A's note typed into form B)."""
    own = _fold(label)
    shown = {_fold(_text(e)) for e in flatten_hierarchy(after) if _text(e)}
    for name in context:
        if name == own or (len(name) >= 8 and (name in own or own in name)):
            continue
        if name in shown or (len(name) >= 8 and any(name in s for s in shown)):
            return True
    return False


def matches_note(label: str, note: dict[str, Any] | None) -> bool:
    """The box's name is the card note's title or hint (the SVG reader names a box by the line above it)."""
    key = _fold(label)
    if not key or not isinstance(note, dict):
        return False
    for raw in (note.get("title"), note.get("hint")):
        other = _fold(str(raw or ""))
        if other and (other == key or (min(len(other), len(key)) >= 8 and (other in key or key in other))):
            return True
    return False


def find_text_box(elements: list[dict] | None, label: str) -> dict | None:
    """The one text box on the screen named ``label`` (indices change when the keyboard opens)."""
    key = _fold(label)
    boxes = [e for e in flatten_hierarchy(elements) if _is_text_box(e) and _fold(_text(e)) == key]
    return boxes[0] if len(boxes) == 1 else None


def tapped_element(args: dict | None, before: list[dict] | None) -> dict | None:
    raw = (args or {}).get("target")
    if isinstance(raw, bool) or not isinstance(raw, (int, str)) or not str(raw).strip().isdigit():
        return None
    idx = int(str(raw).strip())
    return next((e for e in flatten_hierarchy(before) if e.get("index") == idx), None)


def value_in_box(text: str, elements: list[dict] | None, bounds: Any) -> bool:
    """A text line inside the box reads ``text`` (each line alone: a "3/255" counter in the box is not part of it)."""
    from artemis.agents.flash.form_extras import note_seen

    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        return False
    x0, y0, x1, y1 = (int(v) for v in bounds)
    for el in flatten_hierarchy(elements):
        b = el.get("bounds")
        if _kind(el) != "text" or not _text(el) or not isinstance(b, (list, tuple)) or len(b) != 4:
            continue
        if "empty" in str(el.get("data_state") or "").split():
            continue
        if x0 <= (b[0] + b[2]) / 2 <= x1 and y0 <= (b[1] + b[3]) / 2 <= y1 and note_seen(text, [_text(el)]):
            return True
    return False


def given_for(label: str, values: dict[str, str] | None) -> str:
    """What the user wrote for this box on the form card, matched by name."""
    key = _fold(label)
    return next((str(v) for k, v in (values or {}).items() if _fold(k) == key and str(v or "").strip()), "")


def fill_note(label: str, text: str) -> str:
    return (f" The system typed the user's text '{text}' into '{label}' and checked it is there. Check the form, "
            "then tap the confirm button again.")


class FormErrorAskMixin:
    """Asks the user for the text box the app rejected the form over, and types the answer in."""

    async def _ask_after_form_error(
        self,
        name: str,
        args: dict,
        before: list[dict] | None,
        after: list[dict] | None,
        pre_screen: tuple[str, str],
        post_screen: tuple[str, str],
        *,
        success: bool,
        fresh: bool,
        state: Any,
        tc_id: str,
    ) -> str:
        if name not in ("click", "long_press") or not success or not fresh or before is None or after is None:
            return ""
        same_screen = post_screen == pre_screen or not any(post_screen)
        errors = tap_form_errors(before, after, same_screen=same_screen, unchanged=False,
                                 tapped=tapped_element(args, before))
        err = askable_error_field(errors, after, filled_ok=True)
        if err is None:
            return ""
        label, message = _text(err.owner), _text(err.line)
        note = getattr(self, "_card_note_offer", None)
        is_note = matches_note(label, note)
        given = str(note.get("given") or "") if is_note else given_for(label, getattr(self, "_card_field_values", None))
        if given and not same_form(after, getattr(self, "_card_form_context", None) or [], label):
            given = ""
        rejected = ""
        if not _empty_box(err.owner, flatten_hierarchy(after)):
            # text in the box: only the user's own text, refused by the app, goes back to the user
            bounds = err.owner.get("bounds")
            if not given or not isinstance(bounds, (list, tuple)) or not value_in_box(
                    given, flatten_hierarchy(after), bounds):
                return ""
            rejected, given = given, ""
        asked = getattr(self, "_form_error_asked", None)
        if not isinstance(asked, set):
            asked = self._form_error_asked = set()
        key = (_fold(label), _fold(message), _fold(given))
        if key in asked:
            return ""
        if not given and not getattr(self, "user_choice_enabled", False):
            return ""
        asked.add(key)
        self._form_error_handover = True
        if given:
            typed = await self._type_into_error_box(label, given, state, tc_id, is_note)
            return fill_note(label, given) if typed else self._not_typed_note(label, given)
        if rejected:
            out, _ = await self._ask_for_box(
                label, note if is_note else None, state, tc_id,
                reason=f"Ứng dụng báo: {message}",
                lead=f" The app refused '{rejected}' in '{label}': '{message}'.",
                question=f"Ứng dụng không nhận '{rejected}' cho '{label}'. Bạn muốn sửa thành gì?",
                replace=True,
            )
            return out
        out, _ = await self._ask_for_box(
            label, note if is_note else None, state, tc_id,
            reason=f"Ứng dụng báo: {message}", lead=f" The app rejected the form: '{message}' under '{label}'.",
        )
        return out

    async def _ask_for_box(
        self, label: str, note: dict | None, state: Any, tc_id: str, *, reason: str, lead: str,
        question: str | None = None, replace: bool = False,
    ) -> tuple[str, str]:
        """One card for one text box; the answer is typed in by the system. ``(tool note, text the user gave)``;
        ``lead`` opens every tool note."""
        from artemis.agents.flash.commitment_gate import _wait_for_user_choice_fn

        engine = getattr(getattr(self, "ctx", None), "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None
        answer, _ = await _wait_for_user_choice_fn()(
            trace_dir=self._user_choice_trace_dir(),
            session_id=str(session_id) if session_id else None,
            kind="form_options",
            question=question or f"Ứng dụng cần bạn điền '{label}'. Bạn muốn ghi gì?",
            options=[],
            reason=reason,
            screenshot_path=getattr(state, "latest_screenshot", None),
            data_engine=engine,
            poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
            extras={"fields": [{"id": FIELD_ID, "label": label, "required": True}]},
        )
        asked = getattr(self, "_asked_box_labels", None)
        if not isinstance(asked, set):
            asked = self._asked_box_labels = set()
        asked.add(_fold(label))
        kind = answer.get("type")
        if kind == "custom":
            text = str(answer.get("text") or "").strip()
            if text:
                ledger = getattr(getattr(self, "ctx", None), "transcript_ledger", None)
                await self._classify_and_note_user_instruction(text, ledger.elapsed_label() if ledger else "")
                return (f'{lead} The user was asked for it and answered "{text}". Do what the user said; type '
                        "nothing the user did not give."), ""
        if kind == "manual":
            return (f"{lead} The user will fill it on the phone themselves: wait for the screen to change, then "
                    "check the form."), ""
        value = next((str(f.get("text") or "").strip() for f in answer.get("fields") or []
                      if isinstance(f, dict) and f.get("id") == FIELD_ID), "")
        if not value:
            return (f"{lead} The user was asked and gave no text for it: type nothing into it. If the form offers "
                    "another option that needs no text, that is the user's to choose: ask them."), ""
        if note is not None:
            note["given"] = value
        else:
            values = getattr(self, "_card_field_values", None)
            if not isinstance(values, dict):
                values = self._card_field_values = {}
            values[label] = value
        if hasattr(self, "_remember_user_text"):
            self._remember_user_text(value)
        self._drop_left_empty(label)
        typed = await self._type_into_error_box(label, value, state, tc_id, note is not None, replace=replace)
        note_text = fill_note(label, value) if typed else self._not_typed_note(label, value)
        return f"{lead} The user was asked and gave '{value}'.{note_text}", value

    def _drop_left_empty(self, label: str) -> None:
        """The user now gave text for a box they had left empty: forget that, and the pinned instruction too."""
        from artemis.agents.flash.form_extras import left_empty_note
        from artemis.agents.flash.typed_source_guard import left_empty_match
        from artemis.agents.flash.user_rules import NOTE_KIND_INSTRUCTION, unpack_note

        left = list(getattr(self, "_fields_left_empty", None) or [])
        gone = left_empty_match({"text": label}, [], left)
        if gone is None:
            return
        keep = [x for x in left if x != gone]
        self._fields_left_empty = keep
        rules = getattr(self, "user_rules", None)
        notes = getattr(rules, "notes", None)
        if isinstance(notes, list):
            notes[:] = [n for n in notes if unpack_note(n)[1] != left_empty_note(left)]
        if keep and hasattr(self, "_note_user_instruction"):
            self._note_user_instruction(left_empty_note(keep), "card", kind=NOTE_KIND_INSTRUCTION)

    def _not_typed_note(self, label: str, text: str) -> str:
        return (f" The system could not type '{text}' into '{label}' (the box was not found once, empty, on the "
                f"current screen). Type exactly '{text}' into that box yourself, then check the form.")

    async def _type_into_error_box(
        self, label: str, text: str, state: Any, tc_id: str, is_note: bool, *, replace: bool = False
    ) -> bool:
        """Types into the box named ``label`` on a screen read just now, only when it is found once and still
        empty (``replace``: holding the refused text, which typing clears). Nothing on a failed look: the last
        screen was read before the user answered and may be gone."""
        try:
            fresh = await self._refresh_live_state(state)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.debug(f"form error ask: refresh before typing failed: {exc}")
            return False
        if not fresh:
            return False
        els = flatten_hierarchy(getattr(state, "indexed_elements", None))
        box = find_text_box(els, label)
        if box is None or not (replace or _empty_box(box, els)):
            return False
        if is_note:
            return await self._type_note(text, state, f"{tc_id}_form_error", target=box)
        return await self._type_plain_box(text, box, state, f"{tc_id}_form_error")

    async def _type_plain_box(self, text: str, box: dict, state: Any, tc_id: str) -> bool:
        from artemis.mcp.actuators.adb import _keyboard_shown

        bounds = box.get("bounds")
        if not isinstance(box.get("index"), int) or not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
            return False
        res = await self.executor.execute(
            "input_text", {"target": box["index"], "text": text, "target_description": _text(box)}, tc_id, state)
        self._raise_if_device_offline(exec_result=res)
        if getattr(res, "status", "") != "success":
            return False
        if await _keyboard_shown(self.controller) is True:  # Back closes only the keyboard while it is shown
            await self.executor.execute("press_key", {"key": "back"}, f"{tc_id}_kb", state)
        if not await self._refresh_live_state(state):
            return False
        els = flatten_hierarchy(getattr(state, "indexed_elements", None))
        again = find_text_box(els, _text(box))
        return value_in_box(text, els, (again or box)["bounds"])
