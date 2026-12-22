"""System permission dialogs are the user's decision, not the agent's (run acd1d347).

Android shows runtime-permission prompts ("Allow location?") and Play-services settings prompts
("Turn on location accuracy?") from OS packages, over any app. The agent tapped "No thanks" on its
own, and the user had to step in to turn location back on. A tap while such a dialog has focus is
refused until the user has answered a choice card (or typed an instruction) since the dialog
appeared; the refusal tells the model to ask with the dialog's buttons as options.

The dialog is recognised by the package of the focused window, read once per screen with a
read-only ``dumpsys window`` query: no app names, no button texts.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any
from uuid import UUID

from artemis.agents.flash.tap_targets import element_at, tap_targets
from artemis.agents.flash.user_choice import user_answer_count
from artemis.agents.flash.user_rules import unpack_note
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

#: OS components that ask the user to grant a permission or change a system setting.
SYSTEM_PERMISSION_PACKAGES = frozenset(
    {
        "com.android.permissioncontroller",
        "com.google.android.permissioncontroller",
        "com.android.packageinstaller",
        "com.google.android.packageinstaller",
        "com.google.android.gms",
    }
)

_FOCUS_CMD = "dumpsys window | grep -m1 -E 'mCurrentFocus|mFocusedWindow'"
_FOCUS_RE = re.compile(r"\{[^}]*\s([a-zA-Z][\w.]*)/[^\s}]*\}")
_TAP_ACTIONS = frozenset({"click", "long_press", "click_sequence"})


def focused_package(dumpsys_line: str) -> str:
    """Package of the focused window from a ``dumpsys window`` focus line ("" when not found)."""
    m = _FOCUS_RE.search(str(dumpsys_line or ""))
    if m:
        return m.group(1)
    m = re.search(r"\s([a-zA-Z][\w]*(?:\.[\w]+)+)\b", str(dumpsys_line or ""))
    return m.group(1) if m else ""


def _plain(text: Any) -> str:
    return " ".join(str(text or "").lower().split())


def dialog_question(elements: list[dict]) -> str:
    """The longest text of the dialog: two dialogs of one package differ in it, their buttons are the same."""
    return max((_plain(e.get("text")) for e in elements), key=len, default="")


def same_question(a: str, b: str) -> bool:
    """One dialog read twice (OCR differs in a few letters)."""
    return not a or not b or SequenceMatcher(None, a, b).ratio() >= 0.85


def user_interactions(session_id: str | None, rules: Any) -> int:
    """Answered cards plus instructions typed during the run: grows whenever the user has spoken."""
    notes = getattr(rules, "notes", None) or []
    return user_answer_count(session_id) + len(notes)


class PermissionGuardMixin:
    """Refuses taps on a system permission dialog until the user has been asked."""

    async def _focused_package_for_screen(self, state: Any) -> str:
        key = id(getattr(state, "indexed_elements", None))
        cache = getattr(self, "_focus_pkg_cache", None)
        if isinstance(cache, tuple) and cache[0] == key:
            return cache[1]
        pkg = ""
        try:
            run = getattr(getattr(self, "_wf", None), "_run_adb_shell", None)
            if callable(run):
                pkg = focused_package(await run(_FOCUS_CMD))
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.debug(f"Focused-window query failed: {exc}")
        self._focus_pkg_cache = (key, pkg)
        return pkg

    def _answer_session_key(self) -> str | None:
        """The session key ``wait_for_user_choice`` counts answers under: ``str`` of the data engine's
        ``current_session_id``, which is a ``UUID`` at runtime. ``_diagnostic_log_target`` drops non-str ids, so
        reading the session through it counted the answers under '' and the dialog stayed locked after the user
        answered (L-216, run eb0133a2)."""
        engine = getattr(getattr(self, "ctx", None), "data_engine", None)
        sid = getattr(engine, "current_session_id", None) if engine is not None else None
        if sid is not None and not isinstance(sid, (str, UUID)):
            sid = None  # a test double, not a session id
        if sid:
            return str(sid)
        target = getattr(self, "_diagnostic_log_target", None)
        return target()[1] if callable(target) else None

    def _note_card_answer(self, options: Any, answer: dict[str, Any]) -> None:
        """What the last card offered and what was picked: a card about something else opens no dialog (L-248)."""
        picked = answer.get("labels") or ([answer["label"]] if answer.get("label") else [])
        self._last_card_answer = {
            "options": {_plain(o.get("label")) for o in options or [] if isinstance(o, dict)} - {""},
            "picked": {_plain(p) for p in picked} - {""} if answer.get("type") in ("option", "options") else None,
            "text": _plain(answer.get("text")),
            "notes": len(self._user_notes()),
        }

    def _user_notes(self) -> list[Any]:
        return list(getattr(getattr(self, "user_rules", None), "notes", None) or [])

    def _picked_dialog_buttons(self, elements: list[dict]) -> list[dict] | None:
        """The buttons the user picked for this dialog, or ``None`` when any button is open: the user answered in
        free words (the model reads them). ``[]``: the last card was about something else (L-250)."""
        last = getattr(self, "_last_card_answer", None)
        if not isinstance(last, dict):
            return None
        # the words of a card answer are pinned as a note after it: they are that answer, not a new one
        since = [n for n in self._user_notes()[last["notes"]:] if _plain(unpack_note(n)[1]) != last["text"]]
        if since:
            return None
        if not last["options"] & {_plain(e.get("text")) for e in elements}:
            return []
        if last["picked"] is None:
            return None
        return [e for e in elements if _plain(e.get("text")) in last["picked"]]

    def _taps_only(self, name: str, args: dict, elements: list[dict], buttons: list[dict]) -> bool:
        dev = getattr(getattr(self, "ctx", None), "device", None)
        w, h = int(getattr(dev, "device_width", 0) or 0), int(getattr(dev, "device_height", 0) or 0)
        indexes = {b.get("index") for b in buttons}
        targets = tap_targets(name, args, elements, w, h)
        if not targets:
            return _plain(args.get("target_text")) in {_plain(b.get("text")) for b in buttons}
        # an icon or text drawn on the button is smaller than the button: the point decides, not the element
        return all(t.index in indexes or (t.point and element_at(t.point, buttons, w, h)) for t in targets)

    async def _system_permission_tap(self, name: str, args: dict, state: Any) -> str | None:
        if name not in _TAP_ACTIONS:
            return None
        pkg = await self._focused_package_for_screen(state)
        if pkg not in SYSTEM_PERMISSION_PACKAGES:
            self._permission_dialog_seen = None
            return None
        spoken = user_interactions(self._answer_session_key(), getattr(self, "user_rules", None))
        els = [e for e in getattr(state, "indexed_elements", None) or [] if isinstance(e, dict)]
        question = dialog_question(els)
        seen = getattr(self, "_permission_dialog_seen", None)
        if not (isinstance(seen, tuple) and seen[0] == pkg and same_question(seen[2], question)):
            seen = self._permission_dialog_seen = (pkg, spoken, question)
        self._last_guard_event = {"guard": "system_permission_tap", "package": pkg}
        if spoken > seen[1]:  # the user answered (card or typed instruction) since the dialog appeared
            buttons = self._picked_dialog_buttons(els)
            if buttons is None or (buttons and self._taps_only(name, args, els, buttons)):
                self._last_guard_event = None
                return None
            if buttons:
                self._last_guard_event["picked"] = buttons[0].get("index")
                return (
                    f"Tap not sent: the user picked [{buttons[0].get('index')}] '{buttons[0].get('text')}' on this "
                    "system dialog, and this tap aims elsewhere. Tap that index."
                )
        return (
            "Tap not sent: this is an Android system permission / settings dialog. Allowing or refusing "
            "it is the user's decision, not yours, even when the goal does not need it. Call "
            "ask_user_choice (kind='form_options', multi_select=false) with the dialog's buttons as the "
            "options and the dialog's question, then tap what the user picks."
        )
