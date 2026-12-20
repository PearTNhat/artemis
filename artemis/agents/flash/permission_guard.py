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
from typing import Any
from uuid import UUID

from artemis.agents.flash.user_choice import user_answer_count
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

    async def _system_permission_tap(self, name: str, args: dict, state: Any) -> str | None:
        if name not in _TAP_ACTIONS:
            return None
        pkg = await self._focused_package_for_screen(state)
        if pkg not in SYSTEM_PERMISSION_PACKAGES:
            self._permission_dialog_seen = None
            return None
        spoken = user_interactions(self._answer_session_key(), getattr(self, "user_rules", None))
        seen = getattr(self, "_permission_dialog_seen", None)
        if not (isinstance(seen, tuple) and seen[0] == pkg):
            seen = self._permission_dialog_seen = (pkg, spoken)
        if spoken > seen[1]:
            return None  # the user answered (card or typed instruction) since the dialog appeared
        self._last_guard_event = {"guard": "system_permission_tap", "package": pkg}
        return (
            "Tap not sent: this is an Android system permission / settings dialog. Allowing or refusing "
            "it is the user's decision, not yours, even when the goal does not need it. Call "
            "ask_user_choice (kind='form_options', multi_select=false) with the dialog's buttons as the "
            "options and the dialog's question, then tap what the user picks."
        )
