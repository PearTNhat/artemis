"""Run acd1d347: the agent tapped "No thanks" on a system location dialog by itself."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from artemis.agents.flash import user_choice
from artemis.agents.flash.permission_guard import PermissionGuardMixin, focused_package


def test_focused_package_parses_dumpsys_focus_lines():
    line = "  mCurrentFocus=Window{3c1d2e u0 com.google.android.gms/com.google.android.location.settings.LocationSettingsCheckerActivity}"
    assert focused_package(line) == "com.google.android.gms"
    line = "  mCurrentFocus=Window{9f u0 com.android.permissioncontroller/com.android.permissioncontroller.permission.ui.GrantPermissionsActivity}"
    assert focused_package(line) == "com.android.permissioncontroller"
    assert focused_package("  mCurrentFocus=Window{1 u0 com.grabtaxi.passenger/x.MainActivity}") == "com.grabtaxi.passenger"
    assert focused_package("") == ""


class _Runner(PermissionGuardMixin):
    def __init__(self, focus: str):
        self.focus = focus
        self.user_rules = SimpleNamespace(notes=[])

        async def _shell(cmd):
            return f"  mCurrentFocus=Window{{1 u0 {self.focus}/a.B}}"

        self._wf = SimpleNamespace(_run_adb_shell=_shell)

    def _diagnostic_log_target(self):
        return None, "sess-perm"


@pytest.mark.asyncio
async def test_permission_dialog_tap_waits_for_the_user():
    user_choice._ANSWERS_BY_SESSION.pop("sess-perm", None)
    r = _Runner("com.google.android.gms")
    st = SimpleNamespace(indexed_elements=[{"index": 16, "text": "No thanks"}])
    note = await r._system_permission_tap("click", {"target": 16}, st)
    assert note and "ask_user_choice" in note
    # insisting does not get through: only the user's answer does
    st2 = SimpleNamespace(indexed_elements=[{"index": 16, "text": "No thanks"}])
    assert await r._system_permission_tap("click", {"target": 16}, st2)
    user_choice._ANSWERS_BY_SESSION["sess-perm"] = 1  # the user answered the card
    st3 = SimpleNamespace(indexed_elements=[{"index": 16, "text": "No thanks"}])
    assert await r._system_permission_tap("click", {"target": 16}, st3) is None
    # a typed instruction counts as the user's answer too
    user_choice._ANSWERS_BY_SESSION.pop("sess-perm", None)
    r2 = _Runner("com.android.permissioncontroller")
    st4 = SimpleNamespace(indexed_elements=[])
    assert await r2._system_permission_tap("click", {"target": 1}, st4)
    r2.user_rules.notes.append(("T+1:00", "allow location"))
    st5 = SimpleNamespace(indexed_elements=[])
    assert await r2._system_permission_tap("click", {"target": 1}, st5) is None


@pytest.mark.asyncio
async def test_app_windows_and_non_tap_actions_are_not_judged():
    r = _Runner("com.grabtaxi.passenger")
    st = SimpleNamespace(indexed_elements=[])
    assert await r._system_permission_tap("click", {"target": 3}, st) is None
    r2 = _Runner("com.google.android.gms")
    assert await r2._system_permission_tap("press_key", {"key": "BACK"}, st) is None
