# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Unit tests for Unified Base Device Driver and implementations."""

import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from artemis.drivers.base import KeyCode, ScreenData, SwipeDirection
from artemis.drivers.mock.mock_driver import MockDeviceDriver
from artemis.drivers.android.adb_driver import AndroidAdbDriver
from third_party.mobile_use.controllers.types import ElementQuery


_ONE_PIXEL_PNG = base64.b64encode(
    base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )
).decode("ascii")


@pytest.mark.asyncio
async def test_mock_driver_actions():
    """Verify MockDeviceDriver records and performs all core actions."""
    driver = MockDeviceDriver(device_id="test-mock", width=1080, height=2400)
    assert driver.device_id == "test-mock"
    assert driver.screen_size == (1080, 2400)

    # 1. Screen data
    screen_data = await driver.get_screen_data()
    assert isinstance(screen_data, ScreenData)
    assert screen_data.width == 1080
    assert screen_data.height == 2400
    assert screen_data.screenshot_base64 is not None

    # 2. Tap
    assert await driver.tap(500, 1000) is True
    assert driver.action_history[-1]["action"] == "tap"
    assert driver.action_history[-1]["x"] == 500

    # 3. Swipe
    assert await driver.swipe(100, 200, 300, 400) is True
    assert driver.action_history[-1]["action"] == "swipe"

    # 4. Swipe direction
    assert await driver.swipe_direction(SwipeDirection.UP) is True
    assert driver.action_history[-1]["direction"] == "up"

    # 5. Input text
    assert await driver.input_text("Hello Artemis") is True
    assert driver.action_history[-1]["text"] == "Hello Artemis"

    # 6. Press key
    assert await driver.press_key(KeyCode.HOME) is True
    assert driver.action_history[-1]["key"] == "home"

    # 7. App lifecycle
    assert await driver.launch_app("com.android.settings") is True
    assert await driver.get_current_package() == "com.android.settings"
    assert await driver.stop_app("com.android.settings") is True


@pytest.mark.asyncio
async def test_android_driver_with_mock_adb():
    """Verify AndroidAdbDriver formats shell commands properly."""
    mock_adb_client = MagicMock()
    mock_adb_device = MagicMock()
    mock_adb_client.device.return_value = mock_adb_device

    driver = AndroidAdbDriver(
        device_id="emulator-5554",
        adb_client=mock_adb_client,
        width=1080,
        height=2400,
    )

    # Test tap
    await driver.tap(540, 1200)
    mock_adb_device.shell.assert_called_with("input tap 540 1200")

    # Test multi-tap
    await driver.tap(540, 1200, times=3, delay_ms=100)
    expected_multi = "input tap 540 1200 && sleep 0.100 && input tap 540 1200 && sleep 0.100 && input tap 540 1200"
    mock_adb_device.shell.assert_called_with(expected_multi)

    # Test press key
    await driver.press_key(KeyCode.BACK)
    mock_adb_device.shell.assert_called_with("input keyevent 4")

    # Launch through the LAUNCHER category without system-key events (keyless devices)
    assert await driver.launch_app("com.example.themesim") is True
    mock_adb_device.shell.assert_called_with(
        "monkey --pct-syskeys 0 -p com.example.themesim -c android.intent.category.LAUNCHER 1"
    )


@pytest.mark.asyncio
async def test_android_driver_preserves_elements_from_combined_screen_data():
    """The combined uiautomator2 response is the authoritative live snapshot."""
    mock_adb_client = MagicMock()
    mock_ui_client = MagicMock()
    expected_elements = [
        {
            "text": "",
            "class": "android.widget.FrameLayout",
            "bounds": "[0,0][1080,2400]",
            "clickable": "false",
            "focusable": "false",
        },
        {
            "text": "Start",
            "class": "android.widget.Button",
            "bounds": "[10,20][100,80]",
        },
    ]
    mock_ui_client.get_screen_data.return_value = SimpleNamespace(
        base64=_ONE_PIXEL_PNG,
        hierarchy_xml="<hierarchy />",
        elements=expected_elements,
        width=1080,
        height=2400,
    )

    driver = AndroidAdbDriver(
        device_id="emulator-5554",
        adb_client=mock_adb_client,
        ui_adb_client=mock_ui_client,
    )

    screen_data = await driver.get_screen_data(skip_settling=True)

    assert screen_data.ui_elements == [expected_elements[1]]
    assert screen_data.ui_hierarchy_xml == "<hierarchy />"
    mock_ui_client.get_hierarchy.assert_not_called()


@pytest.mark.asyncio
async def test_android_driver_parses_xml_hierarchy_fallback():
    """XML-only clients remain supported without discarding their hierarchy."""
    mock_adb_client = MagicMock()
    mock_ui_client = MagicMock()
    mock_ui_client.get_screen_data.return_value = SimpleNamespace(
        base64=_ONE_PIXEL_PNG,
        width=1080,
        height=2400,
    )
    mock_ui_client.get_hierarchy.return_value = (
        '<hierarchy><node text="Settings" class="android.widget.TextView" '
        'bounds="[0,0][100,100]" /></hierarchy>'
    )

    driver = AndroidAdbDriver(
        device_id="emulator-5554",
        adb_client=mock_adb_client,
        ui_adb_client=mock_ui_client,
    )

    screen_data = await driver.get_screen_data(skip_settling=True)

    assert screen_data.ui_hierarchy_xml is not None
    assert any(element.get("text") == "Settings" for element in screen_data.ui_elements)


@pytest.mark.asyncio
async def test_find_element_prefers_fresh_bounds_over_stale_center():
    """Layout transitions must not leave dynamic element taps at old coordinates."""
    driver = MockDeviceDriver(device_id="test-mock", width=1080, height=2400)
    driver.get_screen_data = AsyncMock(
        return_value=ScreenData(
            screenshot_bytes=base64.b64decode(_ONE_PIXEL_PNG),
            screenshot_base64=_ONE_PIXEL_PNG,
            ui_elements=[
                {
                    "resource_id": "app:id/digit_4",
                    "bounds": "[10,1700][270,1940]",
                    "parsed_bounds": {
                        "left": 10,
                        "top": 1700,
                        "right": 270,
                        "bottom": 1940,
                    },
                    "center": [140, 1600],
                }
            ],
            width=1080,
            height=2400,
        )
    )

    _, center, error = await driver.find_element(ElementQuery(resource_id="app:id/digit_4"))

    assert error is None
    assert center == [140, 1820]


@pytest.mark.asyncio
async def test_input_text_append_mode_does_not_clear_via_helper():
    """clear_existing=False must keep the field's text: the helper's clear_text
    is only for the clearing path."""
    from artemis.drivers.android.adb_driver import AndroidAdbDriver

    client = MagicMock()
    client.clear_text.return_value = True
    client.set_clipboard.return_value = True
    client.get_hierarchy.return_value = (
        '<node class="android.widget.EditText" focused="true" text="hello world" />'
    )
    driver = AndroidAdbDriver(
        device_id="emulator-5554", adb_client=MagicMock(), ui_adb_client=client
    )
    device = MagicMock()
    driver._device = device

    assert await driver.input_text(" world", clear_existing=False) is True
    client.clear_text.assert_not_called()
    shell_cmds = [c.args[0] for c in device.shell.call_args_list]
    assert "input keyevent 123" in shell_cmds  # cursor moved to end, text kept

    client.clear_text.reset_mock()
    assert await driver.input_text("hello world", clear_existing=True) is True
    client.clear_text.assert_called_once()


@pytest.mark.asyncio
async def test_android_driver_raises_device_offline_on_disconnect(monkeypatch):
    from artemis.clients.screen_client_factory import DeviceOfflineError
    from artemis.drivers.android import adb_driver as adb_driver_mod

    mock_adb_client = MagicMock()
    mock_device = MagicMock()
    mock_device.screenshot.side_effect = RuntimeError("device 'emulator-5554' not found")
    mock_device.shell.side_effect = RuntimeError("device offline")
    mock_adb_client.device.return_value = mock_device

    mock_ui_client = MagicMock()
    mock_ui_client.get_screen_data.side_effect = DeviceOfflineError("emulator-5554", "offline")

    driver = AndroidAdbDriver(
        device_id="emulator-5554",
        adb_client=mock_adb_client,
        ui_adb_client=mock_ui_client,
    )

    # Propagates DeviceOfflineError from ui_adb_client instead of falling back to 1x1 PNG
    with pytest.raises(DeviceOfflineError, match="offline"):
        await driver.get_screen_data(skip_settling=True)

    # Also detects disconnect on direct ADB screenshot/tap when state != "device"
    driver._ui_adb_client = None
    monkeypatch.setattr(adb_driver_mod, "device_state", lambda _serial: "offline")
    with pytest.raises(DeviceOfflineError, match="offline"):
        await driver.get_screen_data(skip_settling=True)
    with pytest.raises(DeviceOfflineError, match="offline"):
        await driver.tap(100, 100)


_HIDDEN_TEXT_FIELD = (
    '<node class="android.widget.EditText" focused="true" text="" hint="search" />'
)


@pytest.mark.asyncio
async def test_unconfirmed_paste_is_cleared_before_the_next_typing_tier():
    """L-079: a field that hides its text from accessibility reads empty after
    every tier. Each later tier must start from an empty field, otherwise the
    text lands twice ("abcabc")."""
    client = MagicMock()
    client.clear_text.return_value = True
    client.set_clipboard.return_value = True
    client.send_text.return_value = True
    client.get_hierarchy.return_value = _HIDDEN_TEXT_FIELD
    driver = AndroidAdbDriver(
        device_id="emulator-5554", adb_client=MagicMock(), ui_adb_client=client
    )
    device = MagicMock()
    device.shell.return_value = ""
    driver._device = device

    order: list[str] = []
    client.clear_text.side_effect = lambda: order.append("clear") or True
    client.send_text.side_effect = lambda _t: order.append("send_text") or True
    device.shell.side_effect = lambda cmd: order.append(cmd) or ""

    assert await driver.input_text("abc", clear_existing=True) is False

    paste = order.index("input keyevent 279")
    send = order.index("send_text")
    native = order.index("input text abc")
    assert "clear" in order[paste:send]
    assert "clear" in order[send:native]


@pytest.mark.asyncio
async def test_unconfirmed_paste_in_append_mode_does_not_type_again():
    """L-079: in append mode the first copy cannot be undone, so no second tier runs."""
    client = MagicMock()
    client.set_clipboard.return_value = True
    client.get_hierarchy.return_value = _HIDDEN_TEXT_FIELD
    driver = AndroidAdbDriver(
        device_id="emulator-5554", adb_client=MagicMock(), ui_adb_client=client
    )
    device = MagicMock()
    device.shell.return_value = ""
    driver._device = device

    assert await driver.input_text("abc", clear_existing=False) is False
    client.send_text.assert_not_called()
    client.clear_text.assert_not_called()
    shell_cmds = [c.args[0] for c in device.shell.call_args_list]
    assert not any(cmd.startswith("input text") for cmd in shell_cmds)
