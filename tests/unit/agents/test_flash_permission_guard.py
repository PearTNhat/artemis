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


@pytest.mark.asyncio
async def test_form_probe_does_not_scroll_system_permission_dialog():
    from artemis.agents.flash.form_probe import FormProbeMixin

    class _ProbeRunner(FormProbeMixin, PermissionGuardMixin):
        def __init__(self, focus: str):
            self.focus = focus
            self.ctx = SimpleNamespace(
                device=SimpleNamespace(device_width=1280, device_height=2772),
                data_engine=None,
            )
            self.swipes: list[tuple[str, dict]] = []

            async def _exec(action, args, tc_id, state):
                self.swipes.append((action, dict(args)))
                raise AssertionError("swipe must not be called on a system permission dialog")

            self.executor = SimpleNamespace(execute=_exec)
            self._own_scroll_down = 2

            async def _shell(cmd):
                return f"  mCurrentFocus=Window{{1 u0 {self.focus}/com.google.android.gms.LocActivity}}"

            self._wf = SimpleNamespace(_run_adb_shell=_shell)

        def _diagnostic_log_target(self):
            return None, None

        def _raise_if_device_offline(self, **_kw):
            return None

    r = _ProbeRunner("com.google.android.gms")
    st = SimpleNamespace(
        screen_scrollable=None,
        latest_screenshot=None,
        indexed_elements=[
            {
                "index": 15,
                "text": "Không, cảm ơn",
                "bounds": [285, 2270, 768, 2403],
                "data_kind": "outline",
                "data_state": "unselected",
            },
            {
                "index": 16,
                "text": "Bật",
                "bounds": [796, 2276, 1079, 2400],
                "data_kind": "block",
                "data_state": "selected",
            },
        ],
    )
    norm_args = {
        "kind": "form_options",
        "question": "Bật độ chính xác vị trí?",
        "options": [
            {"id": "1", "label": "Không, cảm ơn", "index": 15},
            {"id": "2", "label": "Bật", "index": 16},
        ],
    }
    await r._collect_form_groups_across_scrolls(st, norm_args, "tc_perm", keep_at_bottom=True)
    assert r.swipes == []
    assert r._last_form_probe_summary["scrolled"] == 0
    assert r._last_form_probe_summary["stop_reason"] == "system_permission_dialog"
    assert r._form_probe_note is None
    assert "extras" not in norm_args
    assert r._form_probe_map is not None
    assert len(r._form_probe_map["screens"]) == 1



@pytest.mark.asyncio
async def test_answer_unlocks_the_dialog_when_the_session_id_is_a_uuid():
    """L-216 (run eb0133a2): the data engine holds a UUID session id. wait_for_user_choice counts the answer under
    str(uuid); the guard read the session through _diagnostic_log_target, which drops non-str ids, so it looked
    under '' and refused 'Bật' after the user picked it, until the model pressed BACK (refusing the permission)."""
    from uuid import uuid4

    sid = uuid4()
    r = _Runner("com.google.android.gms")
    r._diagnostic_log_target = lambda: (None, None)  # what the runner returns for a UUID id
    r.ctx = SimpleNamespace(data_engine=SimpleNamespace(current_session_id=sid))
    user_choice._ANSWERS_BY_SESSION.pop(str(sid), None)
    assert await r._system_permission_tap("click", {"target": 15}, SimpleNamespace(indexed_elements=[]))
    user_choice._ANSWERS_BY_SESSION[str(sid)] = 1  # as wait_for_user_choice(session_id=str(sid)) records it
    assert await r._system_permission_tap("click", {"target": 15}, SimpleNamespace(indexed_elements=[])) is None
    user_choice._ANSWERS_BY_SESSION.pop(str(sid), None)


@pytest.mark.asyncio
async def test_an_answer_about_something_else_does_not_unlock_the_dialog():
    user_choice._ANSWERS_BY_SESSION.pop("sess-perm", None)
    r = _Runner("com.google.android.gms")
    els = [{"index": 14, "text": "No thanks"}, {"index": 15, "text": "Turn on"}]
    assert await r._system_permission_tap("click", {"target": 14}, SimpleNamespace(indexed_elements=list(els)))
    user_choice._ANSWERS_BY_SESSION["sess-perm"] = 1
    r._note_card_answer([{"label": "Shop A"}, {"label": "Shop B"}], {"type": "option", "label": "Shop A"})
    assert await r._system_permission_tap("click", {"target": 14}, SimpleNamespace(indexed_elements=list(els)))
    r._note_card_answer([{"label": "No thanks"}, {"label": "Turn on"}], {"type": "option", "label": "Turn on"})
    assert await r._system_permission_tap("click", {"target": 14}, SimpleNamespace(indexed_elements=list(els)))
    assert await r._system_permission_tap("click", {"target": 15}, SimpleNamespace(indexed_elements=list(els))) is None
    user_choice._ANSWERS_BY_SESSION.pop("sess-perm", None)


_DIALOG = [
    {"index": 1, "text": "Allow Maps to access this device's location?", "bounds": [100, 400, 900, 500]},
    {"index": 14, "text": "Allow", "bounds": [400, 700, 600, 800]},
    {"index": 15, "text": "Deny", "bounds": [400, 850, 600, 950]},
]


def _answered(answer, options=("Allow", "Deny")):
    """The dialog was refused once, then the user answered a card."""
    import asyncio

    user_choice._ANSWERS_BY_SESSION.pop("sess-perm", None)
    r = _Runner("com.google.android.gms")
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000), data_engine=None)

    def tap(args, els=_DIALOG, name="click"):
        return asyncio.run(r._system_permission_tap(name, args, SimpleNamespace(indexed_elements=[dict(e) for e in els])))

    assert tap({"target": 14})
    user_choice._ANSWERS_BY_SESSION["sess-perm"] = 1
    r._note_card_answer([{"label": o} for o in options], answer)
    return r, tap


def test_a_tap_by_coordinates_is_held_to_the_picked_button():
    """Review of L-248: "Deny" picked, a tap at [500, 750] (on "Allow") was sent."""
    _, tap = _answered({"type": "option", "label": "Deny"})
    assert "[15]" in tap({"target": [500, 750]}) and "[15]" in tap({"target": 14})
    assert tap({"target": [500, 100]}) and tap({"targets": [15, 14]}, name="click_sequence")
    assert tap({"target": [500, 900]}) is None and tap({"target": 15}) is None


def test_words_typed_on_another_card_do_not_unlock_the_dialog():
    r, tap = _answered({"type": "custom", "text": "show me more shops"}, options=("Shop A", "Shop B"))
    assert tap({"target": 14})
    r.user_rules.notes.append(("T+1:00", "show me more shops"))  # the handler pins the same words afterwards
    assert tap({"target": 14})
    r.user_rules.notes.append(("T+2:00", "allow the location"))  # said about the dialog, in the chat
    assert tap({"target": 14}) is None


def test_the_answer_of_one_dialog_does_not_answer_the_next():
    _, tap = _answered({"type": "option", "label": "Allow"})
    assert tap({"target": 14}) is None
    other = [{**_DIALOG[0], "text": "Allow Maps to send you notifications about offers?"}, *_DIALOG[1:]]
    assert tap({"target": 14}, els=other)
