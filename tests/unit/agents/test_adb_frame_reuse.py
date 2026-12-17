"""The settle check's last still frame is handed to the observation after it (speed-up, 2026-12-16)."""

import time

import pytest

from artemis.drivers.android.adb_driver import AndroidAdbDriver


class _Shot:
    def __init__(self):
        self.n = 0

    def get_screenshot_jpeg(self, quality):
        self.n += 1
        return (b"\xff\xd8jpg%d" % self.n, 720, 1280)


def _driver():
    d = object.__new__(AndroidAdbDriver)
    d._device_id = "emu"
    d._ui_adb_client = _Shot()
    d._width = d._height = None
    return d


@pytest.mark.asyncio
async def test_recent_frame_is_reused_only_when_asked():
    d = _driver()
    first = await d.get_screen_data(skip_settling=True)
    again = await d.get_screen_data(skip_settling=True, reuse_recent_frame=True)
    assert again is first and d._ui_adb_client.n == 1
    fresh = await d.get_screen_data(skip_settling=True)  # not asked: always a new capture
    assert fresh is not first and d._ui_adb_client.n == 2


@pytest.mark.asyncio
async def test_no_reuse_after_input_or_when_stale():
    d = _driver()
    await d.get_screen_data(skip_settling=True)
    d._forget_frame()  # every input method starts with this
    await d.get_screen_data(skip_settling=True, reuse_recent_frame=True)
    assert d._ui_adb_client.n == 2
    d._last_frame = (time.monotonic() - 1.0, d._last_frame[1])  # older than the reuse window
    await d.get_screen_data(skip_settling=True, reuse_recent_frame=True)
    assert d._ui_adb_client.n == 3


@pytest.mark.asyncio
async def test_input_methods_forget_the_frame():
    d = _driver()

    class _Dev:
        def shell(self, cmd):
            return ""

    d._device = _Dev()
    await d.get_screen_data(skip_settling=True)
    assert d._last_frame is not None
    await d.swipe(360, 900, 360, 400, duration_ms=300)
    assert d._last_frame is None


@pytest.mark.asyncio
async def test_settle_frames_skip_the_driver_delay_only_after_a_held_drag():
    """Settle polling: no 0.3 s pre-capture delay after a no-fling drag (page already still); kept elsewhere."""
    from types import SimpleNamespace

    from artemis.mcp.action_executor import McpActionExecutor

    calls: list[bool] = []

    class _Session:
        async def screenshot_b64(self, timeout=None, skip_settling=False):
            calls.append(skip_settling)
            import base64
            from io import BytesIO

            from PIL import Image

            buf = BytesIO()
            Image.new("RGB", (64, 64), "white").save(buf, format="PNG")
            return base64.b64encode(buf.getvalue()).decode()

    ex = object.__new__(McpActionExecutor)
    ex.agent_name = "flash"
    ex._last_image_hash = None
    ex.ctx = SimpleNamespace(_form_probe_swipe_override={"max_span_norm": 520, "hold_ms": 150})
    res = await ex._wait_screen_settled(_Session(), "swipe", {"direction": "down"}, 400)
    assert res["stable"] and calls and all(calls)
    calls.clear()
    ex.ctx = SimpleNamespace(_form_probe_swipe_override=None)
    await ex._wait_screen_settled(_Session(), "swipe", {"direction": "down"}, 400)  # a fling: delay kept
    await ex._wait_screen_settled(_Session(), "click", {"target": 3}, 400)
    assert calls and not any(calls)
