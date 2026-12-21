"""L-222: a new request starts on the app's home screen, not on the page an earlier run left open (run 22d349df)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from artemis.agents.flash.fresh_start import FreshStartMixin, fresh_start_args


def test_only_the_first_launch_of_a_run_becomes_a_restart():
    launch = {"action": "launch", "app_name": "Grab"}
    assert fresh_start_args("manage_app", launch, False) == {"action": "restart", "app_name": "Grab"}
    assert fresh_start_args("manage_app", launch, True) is launch
    assert fresh_start_args("manage_app", {"action": "stop", "app_name": "Grab"}, False)["action"] == "stop"
    assert fresh_start_args("click", {"target": 3}, False) == {"target": 3}

    r = FreshStartMixin()
    r.fresh_start_app = True
    assert r._fresh_start_args("click", {"target": 1}) == {"target": 1}  # a tap does not use up the window
    assert r._fresh_start_args("manage_app", dict(launch))["action"] == "restart"
    assert r._fresh_start_args("manage_app", dict(launch))["action"] == "launch"  # back to the app later
    off = FreshStartMixin()
    off.fresh_start_app = False
    assert off._fresh_start_args("manage_app", dict(launch))["action"] == "launch"


@pytest.mark.asyncio
async def test_restart_force_stops_the_app_before_launching_it():
    from artemis.mcp.actuators.adb import AdbActuator

    calls = []
    controller = SimpleNamespace(terminate_app=AsyncMock(side_effect=lambda p: calls.append(("stop", p)) or True))
    act = AdbActuator(SimpleNamespace(), controller=controller)

    def launch(ctx, pkg):
        calls.append(("launch", pkg))
        return True, ""

    with (
        patch("artemis.tools.mobile.launch_app.find_package", return_value="com.example.app"),
        patch("third_party.mobile_use.utils.app_launch_utils.launch_app_with_retries", launch),
    ):
        res = await act.manage_app("restart", "Example")
        assert calls == [("stop", "com.example.app"), ("launch", "com.example.app")]
        assert res.ok and "Restarted app" in res.message
        calls.clear()
        await act.manage_app("launch", "Example")
        assert calls == [("launch", "com.example.app")]
