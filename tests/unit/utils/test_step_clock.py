"""Each moment of a step belongs to one phase, whatever overlaps (L-274)."""

import asyncio

import pytest

from artemis.utils.step_clock import StepClock, start_clock, timed, timed_phase


class _Time:
    t = 0.0

    def __call__(self):
        return self.t


def test_screenshots_inside_a_wait_are_not_counted_twice():
    now = _Time()
    clock = StepClock(now)
    now.t = 1.0  # nothing measured yet
    with clock.phase("wait"):
        now.t = 2.0
        with clock.phase("capture"):
            now.t = 2.5
        now.t = 3.0
    took = clock.take()
    assert took["total_s"] == 3.0
    assert took["seconds"] == {"capture": 0.5, "wait": 1.5, "other": 1.0}
    assert took["counts"] == {"capture": 1, "wait": 1}
    now.t = 3.5
    assert clock.take()["seconds"] == {"other": 0.5}  # the next step starts from zero


def test_a_phase_open_across_two_steps_is_split_between_them():
    now = _Time()
    clock = StepClock(now)
    with clock.phase("user"):
        now.t = 4.0
        assert clock.take()["seconds"] == {"user": 4.0}
        now.t = 6.0
    assert clock.take()["seconds"] == {"user": 2.0}


@pytest.mark.asyncio
async def test_work_in_other_tasks_and_threads_reports_to_the_run():
    clock = start_clock()

    @timed("read")
    def read():
        return "svg"

    @timed("ai")
    async def ask():
        with timed_phase("capture"):
            raise ValueError("lost")

    assert await asyncio.to_thread(read) == "svg"
    with pytest.raises(ValueError):
        await asyncio.create_task(ask())
    assert clock.take()["counts"] == {"read": 1, "capture": 1, "ai": 1}


@pytest.mark.asyncio
async def test_without_a_run_nothing_is_measured_and_calls_still_work():
    import contextvars

    def outside():
        with timed_phase("read"):
            return 1

    assert contextvars.Context().run(outside) == 1


@pytest.mark.asyncio
async def test_a_look_at_the_screen_through_the_device_session_is_split_into_its_parts(monkeypatch):
    """The session serves its calls in another task: the parts must still reach the clock of the run."""
    from pathlib import Path
    from types import SimpleNamespace

    from artemis.controllers.unified_controller import UnifiedMobileController
    from artemis.drivers.android.adb_driver import AndroidAdbDriver
    from artemis.mcp.action_executor import McpActionExecutor
    from artemis.mcp.action_session import get_action_session
    from artemis.mcp.actuators.adb import AdbActuator
    from artemis.vision import svg_swipe

    async def no_keyboard(*_args):
        return None

    monkeypatch.setattr(svg_swipe, "keyboard_top", no_keyboard)
    shot = sorted(Path("tests/fixtures/svg_regression").glob("*.jpg"))[0].read_bytes()
    driver = object.__new__(AndroidAdbDriver)
    driver.__dict__.update(_device_id="emu", _width=None, _height=None)
    driver._ui_adb_client = SimpleNamespace(get_screenshot_jpeg=lambda _quality: (shot, 1280, 2772))
    clock = start_clock()
    ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772, device_id="emu"),
                          data_engine=None, action_session=None)
    controller = object.__new__(UnifiedMobileController)
    controller.__dict__.update(ctx=ctx, _driver=driver)
    session = await get_action_session(ctx, AdbActuator(ctx, controller=controller))
    try:
        executor = object.__new__(McpActionExecutor)
        executor.agent_name, executor._last_image_hash = "flash", None
        settled = await executor._wait_screen_settled(session, "swipe", {}, 400)
        assert settled["stable"] and (await session.observe(settle_ms=0, persist=False)).ok
    finally:
        await session.aclose()
    took = clock.take()
    assert took["counts"]["capture"] == 3 and took["counts"]["read"] == 1
    assert took["seconds"]["wait"] > 0.5 and took["seconds"]["read"] > 0.1
    assert sum(took["seconds"].values()) == pytest.approx(took["total_s"], abs=0.02)
