"""System permission dialogs are the user's decision, not the agent's (run acd1d347).

Android shows runtime-permission prompts ("Allow location?") and Play-services settings prompts
("Turn on location accuracy?") from OS packages, over any app. The agent tapped "No thanks" on its
own, and the user had to step in to turn location back on. A tap while such a dialog has focus is
refused until the user has answered for that dialog, on a card or with an instruction typed while it
is open; the answer is kept in one ``DialogConsent`` and ends with the dialog (L-278).

The dialog is recognised by the package of the focused window, read once per screen with a
read-only ``dumpsys window`` query: no app names, no button texts.
"""

from __future__ import annotations

import re
from typing import Any

from artemis.agents.flash.dialog_consent import APP_DIALOG, MANUAL, NOTHING, PICKED, DialogConsent, plain
from artemis.agents.flash.form_applier import record_internal_step
from artemis.agents.flash.svg_choice import _box
from artemis.agents.flash.system_ask import dialog_buttons, is_text_box, permission_ask_args, system_card
from artemis.agents.flash.tap_targets import element_at, tap_targets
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
_CARDS_IN_A_ROW = 3  # dialogs one after another, or one still open after "I do it myself", before the model's turn


def focused_package(dumpsys_line: str) -> str:
    """Package of the focused window from a ``dumpsys window`` focus line ("" when not found)."""
    m = _FOCUS_RE.search(str(dumpsys_line or ""))
    if m:
        return m.group(1)
    m = re.search(r"\s([a-zA-Z][\w]*(?:\.[\w]+)+)\b", str(dumpsys_line or ""))
    return m.group(1) if m else ""


def looks_like_dialog(elements: Any, height: int) -> bool:
    """Two to five buttons that end the drawing, no text box and no app bar above: worth asking the phone whose
    window it is. Other pages are not asked about, that costs a call each time."""
    els = [e for e in elements or [] if isinstance(e, dict) and _box(e)]
    buttons = dialog_buttons(els)
    if not 2 <= len(buttons) <= 5 or any(is_text_box(e) for e in els):
        return False
    end = max(_box(b)[3] for b in buttons)
    return min(_box(e)[1] for e in els) >= 0.1 * height and not any(_box(e)[1] >= end for e in els)


class PermissionGuardMixin:
    """Refuses taps on a system permission dialog until the user has been asked."""

    async def _focused_package_for_screen(self, state: Any) -> str:
        key = getattr(state, "indexed_elements", None)
        cache = getattr(self, "_focus_pkg_cache", None)
        if isinstance(cache, tuple) and cache[0] is key:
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

    async def _open_dialog(self, state: Any) -> DialogConsent | None:
        """The system dialog on the screen with the user's answer to it, kept for as long as that dialog is open."""
        els, shot = getattr(state, "indexed_elements", None), getattr(state, "latest_screenshot", None)
        package = await self._focused_package_for_screen(state)
        known = getattr(self, "_dialog_consent", None)
        if package not in SYSTEM_PERMISSION_PACKAGES:
            if known is None or known.package != APP_DIALOG or not known.is_on(APP_DIALOG, els, shot):
                self._dialog_consent = None
        elif known is None or not known.is_on(package, els, shot):
            self._dialog_consent = DialogConsent(package, els, shot, self._user_notes())
        return self._dialog_consent

    async def _settle_permission_dialogs(self, state: Any, notices: list[str]) -> bool:
        """Asks about the permission dialog on the screen before the model is called, and taps what the user picked
        (L-278). ``True`` when a card was shown: the screen may be another one now."""
        asked = False
        for _ in range(_CARDS_IN_A_ROW):
            els = getattr(state, "indexed_elements", None)
            sight = looks_like_dialog(els, self._screen_size(els)[1])
            if not sight and getattr(self, "_dialog_consent", None) is None:
                break  # only a screen like a dialog is worth asking the phone whose window it is
            dialog = await self._open_dialog(state)
            if dialog is None or not sight or not getattr(self, "user_choice_enabled", False):
                break
            if dialog.allowed(els, self._user_notes()) != []:
                break  # answered
            ask = permission_ask_args([dialog_buttons(els)[0]["index"]], els)
            if ask is None:
                break  # not read clearly: the model writes the card
            asked = True
            labels = [o["label"] for o in ask["options"]]
            still = "Hộp thoại vẫn đang mở. " if dialog.kind == MANUAL else ""
            answer = await system_card(self, still + ask["question"], labels, ask["reason"], state, kind="form_options")
            dialog.answer(answer, self._user_notes())
            if dialog.kind == NOTHING:
                break
            notices.append(await self._carry_out(dialog, answer, state, "permission"))
        return asked

    async def _carry_out(self, dialog: DialogConsent, answer: dict[str, Any], state: Any, tc_id: str) -> str:
        if dialog.kind == PICKED:
            label = str((answer.get("labels") or [answer.get("label")])[0])
            return await self._press_dialog_button(label, dialog, state, tc_id)
        if dialog.kind == MANUAL:
            return "The user operated the phone for the system dialog: look at the new screen before acting."
        text = str(answer.get("text") or "").strip()
        ledger = getattr(getattr(self, "ctx", None), "transcript_ledger", None)
        await self._classify_and_note_user_instruction(text, ledger.elapsed_label() if ledger else "")
        return f"The user was asked about the system dialog and said: \"{text}\". Do that."

    async def _press_dialog_button(self, label: str, dialog: DialogConsent, state: Any, tc_id: str) -> str:
        """Taps the button the user picked, and once more when a picture taken just before shows the same dialog
        still open. Nothing on any other screen: the answer was for this dialog."""
        chosen = f"The user chose '{label}' on the system dialog"
        taps = 0
        while await self._open_dialog(state) is dialog:
            if taps and not (taps < 2 and dialog.shown_by(await self._capture_live_shot_bytes(state))):
                return f"{chosen}; the system tapped it and the dialog is still open."
            els = state.indexed_elements
            found = [b for b in dialog_buttons(els) if plain(b.get("text")) == plain(label)]
            if len(found) != 1:
                return f"{chosen}, which is not the text of one button there: nothing was tapped."
            before, shot = self._screen_now(), getattr(state, "latest_screenshot", None)
            if not await self._system_click(found[0]["index"], label, shot, f"{tc_id}_dialog_{taps + 1}", state):
                return f"{chosen}, but the tap could not be sent."
            taps += 1
            read = await self._refresh_live_state(state)
            self._note_system_tap("permission_dialog", found[0], els, before)
            w, h = self._screen_size(els)
            box = _box(found[0])
            record_internal_step(
                self.ctx, action="click", args={"target": found[0]["index"], "target_description": label},
                coordinates=[round((box[0] + box[2]) * 500 / w), round((box[1] + box[3]) * 500 / h)],
                pre_shot=shot, post_shot=getattr(state, "latest_screenshot", None),
                result_text=f"Tapped '{label}', the user's answer to the system dialog", phase="system_dialog",
            )
            if not read:
                state.indexed_elements = []
                return f"{chosen} and the system tapped it, but the new screen could not be read."
        if not taps:
            return f"{chosen}, but that dialog is no longer on the screen: nothing was tapped. Look at the new screen."
        return f"{chosen} and the system tapped it: go on from the new screen."

    def _user_notes(self) -> list[Any]:
        return list(getattr(getattr(self, "user_rules", None), "notes", None) or [])

    def _taps_only(self, name: str, args: dict, elements: list[dict], buttons: list[dict]) -> bool:
        dev = getattr(getattr(self, "ctx", None), "device", None)
        w, h = int(getattr(dev, "device_width", 0) or 0), int(getattr(dev, "device_height", 0) or 0)
        indexes = {b.get("index") for b in buttons}
        targets = tap_targets(name, args, elements, w, h)
        if not targets:
            return plain(args.get("target_text")) in {plain(b.get("text")) for b in buttons}
        # an icon or text drawn on the button is smaller than the button: the point decides, not the element
        return all(t.index in indexes or (t.point and element_at(t.point, buttons, w, h)) for t in targets)

    async def _system_permission_tap(self, name: str, args: dict, state: Any) -> str | None:
        if name not in _TAP_ACTIONS:
            return None
        dialog = await self._open_dialog(state)
        if dialog is None:
            return None
        els = [e for e in getattr(state, "indexed_elements", None) or [] if isinstance(e, dict)]
        buttons = dialog.allowed(els, self._user_notes())
        if buttons is None or (buttons and self._taps_only(name, args, els, buttons)):
            return None
        self._last_guard_event = {"guard": "system_permission_tap", "package": dialog.package}
        if buttons:
            self._last_guard_event["picked"] = buttons[0].get("index")
            return (
                f"Tap not sent: the user picked [{buttons[0].get('index')}] '{buttons[0].get('text')}' on this "
                "system dialog, and this tap aims elsewhere. Tap that index."
            )
        what = ("a dialog of the app that asks the user to agree to something" if dialog.package == APP_DIALOG
                else "an Android system permission / settings dialog")
        return (
            f"Tap not sent: this is {what}. Allowing or refusing "
            "it is the user's decision, not yours, even when the goal does not need it. Call "
            "ask_user_choice (kind='form_options', multi_select=false) with the dialog's buttons as the "
            "options and the dialog's question, then tap what the user picks."
        )
