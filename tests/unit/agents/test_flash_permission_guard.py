"""Run acd1d347: the agent tapped "No thanks" on a system location dialog by itself."""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace
import zlib

from PIL import Image, ImageDraw
import pytest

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
    r = _Runner("com.google.android.gms")
    st = SimpleNamespace(indexed_elements=[{"index": 16, "text": "No thanks"}])
    note = await r._system_permission_tap("click", {"target": 16}, st)
    assert note and "ask_user_choice" in note
    # insisting does not get through: only the user's answer does
    assert await r._system_permission_tap("click", {"target": 16}, st)
    r._dialog_consent.answer({"type": "option", "label": "No thanks"}, [])
    assert await r._system_permission_tap("click", {"target": 16}, st) is None
    # a typed instruction counts as the user's answer too
    r2 = _Runner("com.android.permissioncontroller")
    st2 = SimpleNamespace(indexed_elements=[])
    assert await r2._system_permission_tap("click", {"target": 1}, st2)
    r2.user_rules.notes.append(("T+1:00", "allow location"))
    assert await r2._system_permission_tap("click", {"target": 1}, st2) is None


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
    assert r._form_probe_map is None  # nothing there may be ticked by the form applier (L-278)
    assert [set(o) for o in norm_args["options"]] == [{"id", "label", "index"}] * 2  # and nothing is "already selected"



_DIALOG = [
    {"index": 1, "data_kind": "text", "text": "Allow Maps to access this device's location?", "bounds": [100, 400, 900, 500]},
    {"index": 14, "data_kind": "outline", "text": "Allow", "bounds": [400, 700, 600, 800]},
    {"index": 15, "data_kind": "outline", "text": "Deny", "bounds": [400, 850, 600, 950]},
]


def _picture(els):
    out = io.BytesIO()
    im = Image.new("RGB", (1000, 1000), "white")
    for e in els:
        l, t, r, b = e["bounds"]
        bits = zlib.crc32(e["text"].encode())
        for n in range(32):
            if bits >> n & 1:
                ImageDraw.Draw(im).rectangle([l + n * (r - l) // 32, t + 5, l + (n + 1) * (r - l) // 32 - 2, b - 5], fill="black")
    im.save(out, "PNG")
    return out.getvalue()


def _answered(answer, options=("Allow", "Deny")):
    """The dialog was refused once, then the user answered a card."""
    r = _Runner("com.google.android.gms")
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000), data_engine=None)

    def tap(args, els=_DIALOG, name="click"):
        state = SimpleNamespace(indexed_elements=[dict(e) for e in els], latest_screenshot=_picture(els))
        return asyncio.run(r._system_permission_tap(name, args, state))

    assert tap({"target": 14})
    if r._dialog_consent.asked_by([{"label": o} for o in options]):
        r._dialog_consent.answer(answer, [])
    return r, tap


def test_an_answer_about_something_else_does_not_unlock_the_dialog():
    _, tap = _answered({"type": "option", "label": "Shop A"}, options=("Shop A", "Shop B"))
    assert tap({"target": 14}) and tap({"target": 15})
    _, tap = _answered({"type": "option", "label": "Deny"})
    assert tap({"target": 14}) and tap({"target": 15}) is None


@pytest.mark.parametrize("answer", [{"type": "manual"}, {"type": "auto"}, {"type": "options", "labels": []}])
def test_an_answer_that_names_no_button_allows_none(answer):
    _, tap = _answered(answer)
    assert tap({"target": 14}) and tap({"target": 15}) and tap({"target": [500, 750]})


def test_a_tap_by_coordinates_is_held_to_the_picked_button():
    """Review of L-248: "Deny" picked, a tap at [500, 750] (on "Allow") was sent."""
    _, tap = _answered({"type": "option", "label": "Deny"})
    assert "[15]" in tap({"target": [500, 750]}) and "[15]" in tap({"target": 14})
    assert tap({"target": [500, 100]}) and tap({"targets": [15, 14]}, name="click_sequence")
    assert tap({"target": [500, 900]}) is None and tap({"target": 15}) is None


def test_words_typed_on_another_card_do_not_unlock_the_dialog():
    r, tap = _answered({"type": "custom", "text": "show me more shops"}, options=("Shop A", "Shop B"))
    assert tap({"target": 14})
    r.user_rules.notes.append(("T+2:00", "allow the location"))  # said about the dialog, in the chat
    assert tap({"target": 14}) is None


def test_the_answer_of_one_dialog_does_not_answer_the_next():
    _, tap = _answered({"type": "option", "label": "Allow"})
    assert tap({"target": 14}) is None
    other = [{**_DIALOG[0], "text": "Allow Maps to send you notifications about offers?"}, *_DIALOG[1:]]
    assert tap({"target": 14}, els=other)
