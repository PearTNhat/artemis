"""A form rejected after a tap: the user is asked for the one box the app marked, not the model (L-235).

Run f8fa4fee: the user answered a form card, picking "Khác" and leaving its note box empty. Only after the
confirm tap did the app make that box required ("Vui lòng cho tài xế biết …" under it). The tap result told the
model, which tried to type text the user never gave 7 times (each refused) before asking.

The app's own validation message is the evidence: no guess of which option makes which box required. Asked
only when the tap made a new ``error`` line appear under one text box that is empty, and that box is the note
of the form card the user answered (P0.1a; plain text boxes come later).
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


def askable_error_field(errors: list[FormError], after: list[dict] | None) -> FormError | None:
    """The single new ``error`` line under an empty, enabled text box; None when there is none or several."""
    els = flatten_hierarchy(after)
    found: dict[Any, FormError] = {}
    for err in errors:
        owner = err.owner
        if not (err.is_new and err.marked_error and isinstance(owner, dict) and _is_text_box(owner)):
            continue
        if owner.get("unavailable") or not _empty_box(owner, els):
            continue
        found.setdefault(owner.get("index"), err)
    return next(iter(found.values())) if len(found) == 1 else None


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


def fill_note(label: str, text: str) -> str:
    return (f" The system typed the user's text '{text}' into '{label}' and checked it is there. Check the form, "
            "then tap the confirm button again.")


class FormErrorAskMixin:
    """Asks the user for the note box the app rejected the form over, and types the answer in."""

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
        err = askable_error_field(errors, after)
        note = getattr(self, "_card_note_offer", None)
        if err is None or not matches_note(_text(err.owner), note):
            return ""
        label, message = _text(err.owner), _text(err.line)
        given = str(note.get("given") or "")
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
            typed = await self._type_into_error_box(label, given, state, tc_id)
            return fill_note(label, given) if typed else self._not_typed_note(label, given)
        return await self._ask_error_box(label, message, note, state, tc_id)

    async def _ask_error_box(self, label: str, message: str, note: dict, state: Any, tc_id: str) -> str:
        from artemis.agents.flash.commitment_gate import _wait_for_user_choice_fn

        engine = getattr(getattr(self, "ctx", None), "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None
        answer, _ = await _wait_for_user_choice_fn()(
            trace_dir=self._user_choice_trace_dir(),
            session_id=str(session_id) if session_id else None,
            kind="form_options",
            question=f"Ứng dụng cần bạn điền '{label}'. Bạn muốn ghi gì?",
            options=[],
            reason=f"Ứng dụng báo: {message}",
            screenshot_path=getattr(state, "latest_screenshot", None),
            data_engine=engine,
            poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
            extras={"fields": [{"id": FIELD_ID, "label": label, "required": True}]},
        )
        kind = answer.get("type")
        if kind == "custom":
            text = str(answer.get("text") or "").strip()
            if text:
                ledger = getattr(getattr(self, "ctx", None), "transcript_ledger", None)
                await self._classify_and_note_user_instruction(text, ledger.elapsed_label() if ledger else "")
                return (f" The app rejected the form: '{message}' under '{label}'. The user was asked for it and "
                        f'answered "{text}". Do what the user said; type nothing the user did not give.')
        if kind == "manual":
            return (f" The app rejected the form: '{message}' under '{label}'. The user will fill it on the phone "
                    "themselves: wait for the screen to change, then check the form.")
        value = next((str(f.get("text") or "").strip() for f in answer.get("fields") or []
                      if isinstance(f, dict) and f.get("id") == FIELD_ID), "")
        if not value:
            return (f" The app rejected the form: '{message}' under '{label}'. The user was asked and gave no text "
                    "for it: type nothing into it. If the form offers another option that needs no text, that is "
                    "the user's to choose: ask them.")
        note["given"] = value
        if hasattr(self, "_remember_user_text"):
            self._remember_user_text(value)
        left = getattr(self, "_fields_left_empty", None)
        if isinstance(left, list):
            self._fields_left_empty = [x for x in left if _fold(x) != _fold(label)]
        typed = await self._type_into_error_box(label, value, state, tc_id)
        lead = f" The app rejected the form: '{message}' under '{label}'. The user was asked and gave '{value}'."
        return lead + (fill_note(label, value) if typed else self._not_typed_note(label, value))

    def _not_typed_note(self, label: str, text: str) -> str:
        return (f" The system could not type '{text}' into '{label}' (the box was not found once, empty, on the "
                f"current screen). Type exactly '{text}' into that box yourself, then check the form.")

    async def _type_into_error_box(self, label: str, text: str, state: Any, tc_id: str) -> bool:
        """Types into the box named ``label`` on the live screen, only when it is found once and still empty."""
        try:
            await self._refresh_live_state(state)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.debug(f"form error ask: refresh before typing failed: {exc}")
            return False
        els = flatten_hierarchy(getattr(state, "indexed_elements", None))
        box = find_text_box(els, label)
        if box is None or not _empty_box(box, els):
            return False
        return await self._type_note(text, state, f"{tc_id}_form_error", target=box)
