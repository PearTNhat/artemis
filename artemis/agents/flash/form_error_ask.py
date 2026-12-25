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

from typing import Any, NamedTuple

from artemis.agents.flash.form_answer_scope import page_texts, same_form, same_page
from artemis.agents.flash.form_box_text import (
    _is_text_box,
    TypedBox,
    _lines_in_box,
    box_holding,
    boxes_holding,
    find_text_box,
    matches_note,
    same_text,
    value_in_box,
)
from artemis.agents.flash.form_extras import reads_note
from artemis.agents.flash.form_errors import FormError, _empty_box, _fold, _text, box_key, tap_form_errors
from artemis.utils.screen_diff import flatten_hierarchy
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

FIELD_ID = "f1"
SKIP_ID = "1"
SKIP_LABEL = "Giữ nguyên, không điền"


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


def tapped_element(args: dict | None, before: list[dict] | None) -> dict | None:
    raw = (args or {}).get("target")
    if isinstance(raw, bool) or not isinstance(raw, (int, str)) or not str(raw).strip().isdigit():
        return None
    idx = int(str(raw).strip())
    return next((e for e in flatten_hierarchy(before) if e.get("index") == idx), None)


def given_for(label: str, values: dict[str, str] | None) -> str:
    """What the user wrote for this box on the form card, matched by name."""
    key = box_key(label)
    return next((str(v) for k, v in (values or {}).items() if box_key(k) == key and str(v or "").strip()), "")


def fill_note(label: str, text: str) -> str:
    return (f" The system typed the user's text '{text}' into '{label}' and checked it is there. The form was not "
            "sent again and nothing is loading: do not wait. Check the form, then tap the confirm button again.")


class Typed(NamedTuple):
    """``ok``: the text is in the box. Else why nothing was typed: ``held`` is other text now in the box, ``moved``
    says another page is open, ``sent`` that the typing was sent but not read back. ``unlike``: the text is in, with
    other digits on the screen."""

    ok: bool
    held: str = ""
    moved: bool = False
    sent: bool = False
    unlike: str = ""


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
        rejected = used = ""
        in_box: list[str] = []
        if not _empty_box(err.owner, flatten_hierarchy(after)):
            # text in the box: only the user's own text, refused by the app, goes back to the user
            bounds = err.owner.get("bounds")
            if not given or not isinstance(bounds, (list, tuple)) or not value_in_box(
                    given, flatten_hierarchy(after), bounds):
                return ""
            rejected, given = given, ""
            in_box = _lines_in_box(after, bounds, label)
        elif given and not same_form(after, getattr(self, "_card_form_context", None), label):
            given = ""
        elif given and self._card_text_was_seen(label, note if is_note else None):
            used, given = given, ""  # it was in the box and is not now: another item of the template, or cleared
        asked = getattr(self, "_form_error_asked", None)
        if not isinstance(asked, set):
            asked = self._form_error_asked = set()
        key = (_fold(label), _fold(message), _fold(rejected or given or used), bool(used))
        if key in asked:
            return ""
        if not given and not getattr(self, "user_choice_enabled", False):
            return ""
        asked.add(key)
        self._form_error_handover = True
        if given:
            typed = await self._type_into_error_box(label, given, state, tc_id, is_note)
            if typed.ok:
                self._mark_card_text_seen(label, note if is_note else None)
            return self._typing_result_note(label, given, typed)
        if rejected:
            out, _ = await self._ask_for_box(
                label, note if is_note else None, state, tc_id,
                reason=f"Ứng dụng báo: {message}",
                lead=f" The app refused '{rejected}' in '{label}': '{message}'.",
                question=f"Ứng dụng không nhận '{rejected}' cho '{label}'. Bạn muốn sửa thành gì?",
                in_box=in_box,
            )
            return out
        out, _ = await self._ask_for_box(
            label, note if is_note else None, state, tc_id,
            reason=f"Ứng dụng báo: {message}", lead=f" The app rejected the form: '{message}' under '{label}'.",
            question=(f"Ô '{label}' đang trống, trước đó đã điền '{used}'. Bạn muốn ghi gì cho lần này?" if used
                      else None),
        )
        return out

    async def _ask_for_box(
        self, label: str, note: dict | None, state: Any, tc_id: str, *, reason: str, lead: str,
        question: str | None = None, in_box: list[str] | None = None, may_skip: bool = False,
    ) -> tuple[str, str]:
        """One card for one text box; the answer is typed in by the system. ``(tool note, text the user gave)``;
        ``lead`` opens every tool note; ``in_box`` is the refused text as read before
        asking: only that reading may be replaced. ``may_skip``: offer to leave the box empty; not when the app itself
        demands the text."""
        from artemis.agents.flash.commitment_gate import _wait_for_user_choice_fn

        page = page_texts(getattr(state, "indexed_elements", None))
        engine = getattr(getattr(self, "ctx", None), "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None
        answer, _ = await _wait_for_user_choice_fn()(
            trace_dir=self._user_choice_trace_dir(),
            session_id=str(session_id) if session_id else None,
            kind="form_options",
            question=question or f"Ứng dụng cần bạn điền '{label}'. Bạn muốn ghi gì?",
            options=[{"id": SKIP_ID, "label": SKIP_LABEL}] if may_skip else [],
            reason=reason,
            screenshot_path=getattr(state, "latest_screenshot", None),
            data_engine=engine,
            poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
            extras={"fields": [{"id": FIELD_ID, "label": label, "required": True}]},
            allow_auto=False,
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
        if kind == "option":
            self._note_left_empty(label)
            return (f"{lead} The user was asked and chose to leave '{label}' as it is: type nothing into it. If the "
                    "app does not accept that, ask the user what to do."), ""
        value = next((str(f.get("text") or "").strip() for f in answer.get("fields") or []
                      if isinstance(f, dict) and f.get("id") == FIELD_ID), "")
        if not value:
            return (f"{lead} The user was asked and gave no text for it: type nothing into it. If the form offers "
                    "another option that needs no text, that is the user's to choose: ask them."), ""
        self._replace_card_text(label, note)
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
        typed = await self._type_into_error_box(label, value, state, tc_id, note is not None, in_box=in_box, page=page)
        if typed.ok:
            self._mark_card_text_seen(label, note)
        return f"{lead} The user was asked and gave '{value}'.{self._typing_result_note(label, value, typed)}", value

    def _note_left_empty(self, label: str) -> None:
        from artemis.agents.flash.typed_source_guard import left_empty_match

        left = list(getattr(self, "_fields_left_empty", None) or [])
        if left_empty_match({"text": label}, [], left) is None:
            self._set_left_empty([*left, label])

    def _typing_result_note(self, label: str, text: str, typed: Typed) -> str:
        if typed.moved:
            return (f" Nothing was typed: another page is open now. '{text}' is only for '{label}' of the form that was "
                    "open before; do not type it into a box of that name here.")
        if typed.held:
            return (f" Nothing was typed: '{label}' now holds '{typed.held}', which is not what it held before the user "
                    "was asked. Keep it, do not type over it. Check the form and go on; if the app refuses that text, "
                    "ask the user which one to use.")
        if typed.sent and not typed.ok:
            return (f" The system typed '{text}' into '{label}', but it was not read back from the screen. Look at the "
                    "current screen: if a box shows this text, do not type it again; if the box is empty, type it; if it "
                    "holds other text, do not type over it. The form was not sent again and nothing is loading: do not "
                    "wait. The indexes above are of the screen before.")
        return fill_note(label, text) + typed.unlike if typed.ok else self._not_typed_note(label, text)

    def _drop_left_empty(self, label: str) -> None:
        """The user now gave text for a box they had left empty: forget that, and the pinned instruction too."""
        from artemis.agents.flash.typed_source_guard import left_empty_match

        left = list(getattr(self, "_fields_left_empty", None) or [])
        gone = left_empty_match({"text": label}, [], left)
        if gone is not None:
            self._set_left_empty([x for x in left if x != gone])

    def _set_left_empty(self, keep: list[str]) -> None:
        from artemis.agents.flash.form_extras import left_empty_note
        from artemis.agents.flash.user_rules import NOTE_KIND_INSTRUCTION, unpack_note

        left = list(getattr(self, "_fields_left_empty", None) or [])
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
        self, label: str, text: str, state: Any, tc_id: str, is_note: bool, *,
        in_box: list[str] | None = None, page: set[str] | None = None,
    ) -> Typed:
        """Types into the box named ``label`` on a screen read just now, only when it is found once and is empty
        or still reads exactly as before the user was asked (``in_box``), which typing clears. Any other text in it
        is kept. ``page``: the texts of the page the user was asked on. Nothing on a failed look: the last screen
        was read before the user answered and may be gone."""
        try:
            fresh = await self._refresh_live_state(state)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.debug(f"form error ask: refresh before typing failed: {exc}")
            return Typed(False)
        if not fresh:
            return Typed(False)
        els = flatten_hierarchy(getattr(state, "indexed_elements", None))
        if els and page is not None and not same_page(page, els, getattr(self, "_card_form_context", None), label):
            return Typed(False, moved=True)
        box = find_text_box(els, label)
        if box is None:
            return Typed(False)
        if not _empty_box(box, els):
            lines = _lines_in_box(els, box.get("bounds"), label)
            if not lines:
                return Typed(False)
            if same_text(text, lines):
                return Typed(True)
            if not same_text(in_box or [], lines):
                return Typed(False, held=" ".join(lines))
        self._box_text_sent = False
        self._note_box = self._plain_box = None
        if is_note:
            ok = await self._type_note(text, state, f"{tc_id}_form_error", target=box)
        else:
            ok = await self._type_plain_box(text, box, state, f"{tc_id}_form_error")
        return Typed(ok, sent=self._box_text_sent, unlike=reads_note(self._note_box if is_note else self._plain_box))

    async def _type_plain_box(self, text: str, box: dict, state: Any, tc_id: str) -> bool:
        from artemis.mcp.actuators.adb import _keyboard_shown

        bounds = box.get("bounds")
        if not isinstance(box.get("index"), int) or not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
            return False
        twin = bool(boxes_holding(text, getattr(state, "indexed_elements", None)))
        self._plain_box = TypedBox(box, getattr(state, "indexed_elements", None), _text(box))
        res = await self.executor.execute(
            "input_text", {"target": box["index"], "text": text, "target_description": _text(box)}, tc_id, state)
        self._raise_if_device_offline(exec_result=res)
        if getattr(res, "status", "") != "success":
            return False
        self._box_text_sent = True
        if await _keyboard_shown(self.controller) is True:  # Back closes only the keyboard while it is shown
            await self.executor.execute("press_key", {"key": "back"}, f"{tc_id}_kb", state)
        if not await self._refresh_live_state(state):
            return False
        els = flatten_hierarchy(getattr(state, "indexed_elements", None))
        again = find_text_box(els, _text(box))
        return value_in_box(text, els, (again or box)["bounds"]) or self._plain_box.holds(text, els) or (
            not twin and box_holding(text, els) is not None)
