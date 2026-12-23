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

"""Concrete Android Device Driver implementation using ADB and UIAutomator2."""

import asyncio
import time
import base64
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

from adbutils import AdbClient, AdbDevice, AdbError
from artemis.clients.screen_client_factory import DeviceOfflineError, device_state
from artemis.config.paths import get_temp_dir
from artemis.drivers.base import BaseDeviceDriver, KeyCode, ScreenData, SwipeDirection
from artemis.toolchain import find_ffmpeg, find_scrcpy
from artemis.utils.step_clock import timed_phase
from artemis.utils.video import build_scrcpy_record_command
from artemis.utils.ui_filter import filter_ui_hierarchy
from third_party.mobile_use.clients.ui_automator_client import (
    UIAutomatorClient,
)
from third_party.mobile_use.utils.logger import get_logger


logger = get_logger(__name__)

# KeyCode mapping from string name to Android keycode integer
ANDROID_KEYCODE_MAP: dict[str, int] = {
    "home": 3,
    "back": 4,
    "enter": 66,
    "delete": 67,
    "power": 26,
    "app_switch": 187,
    "volume_up": 24,
    "volume_down": 25,
}


def _escape_for_adb_text(s: str) -> str:
    """Escapes special characters for adb shell input text."""
    return (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("'", "\\'")
        .replace("`", "\\`")
        .replace("$", "\\$")
        .replace("&", "\\&")
        .replace("|", "\\|")
        .replace(";", "\\;")
        .replace("<", "\\<")
        .replace(">", "\\>")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("*", "\\*")
        .replace("?", "\\?")
        .replace("~", "\\~")
        .replace(" ", "%s")
    )


#: first step of a held drag, as a share of the screen height (69 px of 2772; the slop there is 26 to 52 px)
_DRAG_LEAD = 0.025


class AndroidAdbDriver(BaseDeviceDriver):
    """Android device driver using ADB and UIAutomator2."""

    def __init__(
        self,
        device_id: str,
        adb_client: AdbClient,
        ui_adb_client: UIAutomatorClient | None = None,
        width: int = 1080,
        height: int = 2400,
    ):
        self._device_id = device_id
        self._adb_client = adb_client
        self._ui_adb_client = ui_adb_client
        # Lazily built clipboard-capable client. ``_ui_adb_client`` is only
        # supplied by the MCP/cloud paths; on a plain local run it is None, and
        # the clipboard tier in input_text() would silently be skipped so every
        # entry fell through to `input text`. This is created on first use.
        self._input_client: Any = None
        self._width = width
        self._height = height
        self._device: AdbDevice | None = None
        self._recording_process: asyncio.subprocess.Process | None = None
        self._recording_output_path: Path | None = None

    @property
    def device_id(self) -> str:
        return self._device_id

    @property
    def screen_size(self) -> tuple[int, int]:
        return (self._width, self._height)

    @property
    def device(self) -> AdbDevice:
        if self._device is None:
            self._device = self._adb_client.device(serial=self._device_id)
        return self._device

    def _raise_if_device_offline(self, exc: BaseException) -> None:
        """Raise DeviceOfflineError when an ADB/UI failure is caused by disconnect."""
        if isinstance(exc, DeviceOfflineError):
            raise exc
        msg = str(exc).lower()
        looks_disconnected = isinstance(exc, AdbError) or any(
            marker in msg
            for marker in (
                "offline",
                "unauthorized",
                "not found",
                "no devices",
                "closed",
                "broken pipe",
                "connection reset",
            )
        )
        if not looks_disconnected:
            return
        state = device_state(self._device_id)
        if state != "device":
            raise DeviceOfflineError(self._device_id, state) from exc

    async def connect(self) -> None:
        """Verify device availability."""
        try:
            state = self.device.get_state()
            logger.info(f"Android device '{self._device_id}' connected (state: {state})")
        except Exception as e:
            logger.warning(f"Connecting to Android device '{self._device_id}': {e}")

    async def disconnect(self) -> None:
        """Clean up ongoing recordings and tunnels."""
        if getattr(self, "_scrcpy_process", None):
            await self.stop_video_recording()
        if self._ui_adb_client and hasattr(self._ui_adb_client, "disconnect"):
            await asyncio.to_thread(self._ui_adb_client.disconnect)

    # A frame this fresh, with no input since, is the screen now: the settle check's last still frame is
    # handed to the observation that follows it instead of capturing the same screen again (~0.15-0.4 s).
    _REUSE_FRAME_S = 0.25

    def _forget_frame(self) -> None:
        self._last_frame = None

    async def get_screen_data(self, skip_settling: bool = False, reuse_recent_frame: bool = False) -> ScreenData:
        """Captures screenshot and XML hierarchy concurrently."""
        last = getattr(self, "_last_frame", None)
        if reuse_recent_frame and skip_settling and last is not None and time.monotonic() - last[0] <= self._REUSE_FRAME_S:
            logger.debug(f"Screen data: reusing the frame captured {(time.monotonic() - last[0]) * 1000:.0f} ms ago")
            return last[1]
        if not skip_settling:
            with timed_phase("wait"):
                await asyncio.sleep(0.3)

        # 1. Capture raw screenshot
        screenshot_bytes: bytes = b""
        screenshot_base64: str = ""
        ui_hierarchy_xml: str | None = None
        ui_elements: list[dict[str, Any]] = []

        # Screenshot only: the accessibility tree is never read at runtime.
        if self._ui_adb_client and hasattr(self._ui_adb_client, "get_screenshot_jpeg"):
            try:
                with timed_phase("capture"):
                    fast_jpg = await asyncio.to_thread(self._ui_adb_client.get_screenshot_jpeg, 92)
                if isinstance(fast_jpg, tuple) and len(fast_jpg) == 3 and isinstance(fast_jpg[0], (bytes, bytearray)) and fast_jpg[0]:
                    screenshot_bytes = bytes(fast_jpg[0])
                    self._width, self._height = int(fast_jpg[1]), int(fast_jpg[2])
                    screenshot_base64 = base64.b64encode(screenshot_bytes).decode("utf-8")
            except DeviceOfflineError:
                raise
            except Exception as e:
                logger.debug(f"Fast JPEG screenshot capture failed, falling back: {e}")

        if not screenshot_base64 and self._ui_adb_client and hasattr(self._ui_adb_client, "get_screenshot"):
            try:
                with timed_phase("capture"):
                    pil_img = await asyncio.to_thread(self._ui_adb_client.get_screenshot)
                if hasattr(pil_img, "save"):
                    buf = BytesIO()
                    pil_img.convert("RGB").save(buf, format="JPEG", quality=92)
                    screenshot_bytes = buf.getvalue()
                    self._width, self._height = pil_img.size
                    screenshot_base64 = base64.b64encode(screenshot_bytes).decode("utf-8")
            except DeviceOfflineError:
                raise
            except Exception as e:
                logger.debug(f"Screenshot-only capture failed, falling back: {e}")

        if not screenshot_base64 or not isinstance(screenshot_base64, str):
            try:
                pil_img = await asyncio.to_thread(self.device.screenshot)
                if hasattr(pil_img, "save"):
                    buf = BytesIO()
                    pil_img.save(buf, format="PNG")
                    screenshot_bytes = buf.getvalue()
                    self._width, self._height = pil_img.size
                    screenshot_base64 = base64.b64encode(screenshot_bytes).decode("utf-8")
            except DeviceOfflineError:
                raise
            except Exception as e:
                logger.warning(f"Device screenshot capture failed on {self._device_id}: {e}")
                await asyncio.to_thread(self._raise_if_device_offline, e)

        captured = bool(screenshot_base64) and isinstance(screenshot_base64, str)
        if not screenshot_base64 or not isinstance(screenshot_base64, str):
            # Fallback for headless testing environments
            screenshot_base64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
            screenshot_bytes = base64.b64decode(screenshot_base64)

        if isinstance(ui_elements, dict):
            clean_ui_elements = [ui_elements]
        elif isinstance(ui_elements, list):
            clean_ui_elements = ui_elements
        else:
            clean_ui_elements = []

        from artemis.utils.screen_diff import flatten_hierarchy

        clean_ui_elements = flatten_hierarchy(clean_ui_elements)

        w = self._width if isinstance(self._width, int) else 1080
        h = self._height if isinstance(self._height, int) else 2400
        clean_ui_elements = filter_ui_hierarchy(
            clean_ui_elements,
            screen_width=w,
            screen_height=h,
        )
        clean_b64 = (
            screenshot_base64
            if isinstance(screenshot_base64, str) and screenshot_base64
            else "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        )
        clean_bytes = (
            screenshot_bytes
            if isinstance(screenshot_bytes, bytes) and screenshot_bytes
            else base64.b64decode(clean_b64)
        )

        data = ScreenData(
            screenshot_bytes=clean_bytes,
            screenshot_base64=clean_b64,
            ui_hierarchy_xml=ui_hierarchy_xml,
            ui_elements=clean_ui_elements,
            width=w,
            height=h,
            platform="android",
        )
        self._last_frame = (time.monotonic(), data) if captured else None  # never keep the placeholder
        return data

    async def get_ui_elements(self) -> list[dict[str, Any]]:
        """UI elements from the hierarchy alone: no screenshot, no settle delay.

        For checks that only read element state (is a field focused?); about
        0.2 s instead of a full screen capture.
        """
        return []  # no accessibility tree at runtime

    async def tap(
        self,
        x: int,
        y: int,
        duration_ms: int = 100,
        times: int = 1,
        delay_ms: int = 100,
    ) -> bool:
        self._forget_frame()  # input changes the screen: no frame reuse after it
        try:
            if duration_ms >= 500:
                cmd = f"input swipe {x} {y} {x} {y} {duration_ms}"
            else:
                if times <= 1:
                    cmd = f"input tap {x} {y}"
                else:
                    taps = [f"input tap {x} {y}"] * times
                    cmd = f" && sleep {delay_ms / 1000.0:.3f} && ".join(taps)

            logger.info(f"[ADB] {cmd}")
            await asyncio.to_thread(self.device.shell, cmd)
            return True
        except DeviceOfflineError:
            raise
        except Exception as e:
            logger.error(f"Tap failed at ({x}, {y}): {e}")
            await asyncio.to_thread(self._raise_if_device_offline, e)
            return False

    async def long_press(self, x: int, y: int, duration_ms: int = 1000) -> bool:
        self._forget_frame()  # input changes the screen: no frame reuse after it
        return await self.tap(x=x, y=y, duration_ms=duration_ms)

    async def swipe(
        self,
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        duration_ms: int = 800,
        hold_ms: int = 0,
    ) -> bool:
        self._forget_frame()  # input changes the screen: no frame reuse after it
        if hold_ms > 0 and await self._drag_without_fling(start_x, start_y, end_x, end_y, duration_ms, hold_ms):
            return True
        try:
            cmd = f"input swipe {start_x} {start_y} {end_x} {end_y} {duration_ms}"
            logger.info(f"[ADB] {cmd}")
            await asyncio.to_thread(self.device.shell, cmd)
            return True
        except DeviceOfflineError:
            raise
        except Exception as e:
            logger.error(f"Swipe failed from ({start_x},{start_y}) to ({end_x},{end_y}): {e}")
            await asyncio.to_thread(self._raise_if_device_offline, e)
            return False

    async def _drag_without_fling(
        self, x1: int, y1: int, x2: int, y2: int, duration_ms: int, hold_ms: int
    ) -> bool:
        """A drag that stops where the finger stops (L-167): DOWN, a few MOVEs, a pause
        at the end point, then UP. ``input swipe`` lifts the finger while it still moves,
        so lists fling ~1.7x further than the drag and rows between two screens are
        skipped. The pause makes the lift velocity zero. Needs ``input motionevent``
        (Android 11+); returns False so the caller falls back to ``input swipe``."""
        if getattr(self, "_motionevent_ok", None) is False:
            return False
        # The MOVE that passes the touch slop only starts the scroll in many lists: its distance is lost. It is
        # kept just above the slop (16 dp at most), the second MOVE carries the page (L-264). Two MOVEs, because
        # each `input` call starts a process on the device.
        length = max(abs(x2 - x1), abs(y2 - y1), 1)
        lead = min(0.5, _DRAG_LEAD * (getattr(self, "_height", 0) or 2400) / length)
        cmds = [
            f"input motionevent DOWN {x1} {y1}",
            f"input motionevent MOVE {round(x1 + (x2 - x1) * lead)} {round(y1 + (y2 - y1) * lead)}",
            f"input motionevent MOVE {x2} {y2}",
        ]
        cmds += [
            f"sleep {max(hold_ms, 60) / 1000.0:.3f}",
            f"input motionevent MOVE {x2} {y2}",
        ]
        # UP always runs, so a failed MOVE never leaves the finger down.
        cmd = " && ".join(cmds) + f" ; input motionevent UP {x2} {y2}"
        try:
            logger.info(f"[ADB] drag (no fling) {x1},{y1} -> {x2},{y2} hold {hold_ms}ms")
            out = await asyncio.to_thread(self.device.shell, cmd)
        except DeviceOfflineError:
            raise
        except Exception as e:
            logger.warning(f"No-fling drag failed, falling back to input swipe: {e}")
            await asyncio.to_thread(self._raise_if_device_offline, e)
            self._motionevent_ok = False
            return False
        text = str(out or "").lower()
        if "unknown" in text or "error" in text or "usage" in text:
            # Older Android: the command is not there, so nothing was injected.
            self._motionevent_ok = False
            return False
        self._motionevent_ok = True
        return True

    async def swipe_direction(
        self,
        direction: SwipeDirection | Literal["up", "down", "left", "right"],
        duration_ms: int = 800,
    ) -> bool:
        self._forget_frame()  # input changes the screen: no frame reuse after it
        dir_str = str(direction).lower()
        mid_x = int(
            self._width * 0.6
        )  # Lock to 60% width to avoid edge gestures and alphabet fast-scroll sidebar
        mid_y = self._height // 2

        if dir_str == "up":
            # Drag bottom to top -> scrolls down (0.7 -> 0.3 leaves ~50-60% overlap, 800ms prevents fling)
            return await self.swipe(
                mid_x, int(self._height * 0.7), mid_x, int(self._height * 0.3), duration_ms
            )
        elif dir_str == "down":
            # Drag top to bottom -> scrolls up
            return await self.swipe(
                mid_x, int(self._height * 0.3), mid_x, int(self._height * 0.7), duration_ms
            )
        elif dir_str == "left":
            # Drag right to left -> scrolls right
            return await self.swipe(
                int(self._width * 0.75), mid_y, int(self._width * 0.25), mid_y, duration_ms
            )
        elif dir_str == "right":
            # Drag left to right -> scrolls left
            return await self.swipe(
                int(self._width * 0.25), mid_y, int(self._width * 0.75), mid_y, duration_ms
            )
        return False

    async def _get_input_client(self) -> Any:
        """Return a client that can set the clipboard / set text, or None.

        Prefers the injected UI client, then any client already resolved by the
        helper/uiautomator factory. The factory client routes through the
        Artemis Accessibility Helper, which can write the system clipboard on
        every API level (reads are the restricted operation since Android 10).
        """
        if self._ui_adb_client is not None:
            return self._ui_adb_client
        if self._input_client is not None:
            return self._input_client
        try:
            from artemis.clients.screen_client_factory import create_screen_client

            self._input_client = await asyncio.to_thread(
                create_screen_client, self._device_id
            )
        except Exception as e:
            logger.debug(f"Could not build a clipboard-capable client: {e}")
            self._input_client = None
        return self._input_client

    async def _clear_focused_field(self, client: Any) -> None:
        """Empty the focused field: one helper RPC, key events as the fallback."""
        if client is not None and hasattr(client, "clear_text"):
            try:
                res = client.clear_text()
                if asyncio.iscoroutine(res):
                    res = await res
                if res:
                    return
            except Exception as e:
                logger.debug(f"Helper clear_text failed: {e}")
        # Move to End -> Ctrl+A -> Delete -> fallback backspaces.
        # `--meta 1 122` (Shift+MOVE_HOME) only moves the caret to the start
        # without selecting, so the backspaces after it deleted nothing
        # (verified on API 34). `;` keeps the backspace fallback running where
        # `keycombination` is unavailable (Android < 12).
        # Ctrl+A only while a text field holds the keyboard: with no field focused (the tap hit a label) it
        # selects the whole page (Chrome form, run d2075d46) and the Delete after it can hit another field.
        select_all = "input keycombination 113 29; input keyevent 67; " if await self._keyboard_shown() else ""
        clear_cmd = (
            "input keyevent 123; "
            + select_all
            + "input keyevent 67 67 67 67 67 67 67 67 67 67 67 67 67 67 67 67 67 67 67 67"
        )
        await asyncio.to_thread(self.device.shell, clear_cmd)

    async def _keyboard_shown(self) -> bool:
        """The soft keyboard is up (a text field holds focus), from dumpsys; True when it cannot be read
        (keep the old full clear)."""
        try:
            out = await self.execute_shell("dumpsys input_method | grep -m1 mInputShown", timeout_seconds=3.0)
        except Exception:  # pylint: disable=broad-exception-caught
            return True
        out = str(out or "")
        return "mInputShown=" not in out or "mInputShown=true" in out

    async def _clipboard_paste(self, text: str) -> bool | None:
        """Set the clipboard and paste with KEYCODE_PASTE.

        True: the paste is confirmed in the focused field. False: the paste was
        sent but the field does not show it (it may have landed in a field that
        hides its text from accessibility). None: nothing was sent.
        """
        client = await self._get_input_client()
        if client is None:
            return None

        # The first RPC after a cold start can lose the race with the helper's
        # backend attach / forward setup and return False even though the
        # helper is healthy. Retry once after a beat before giving up, otherwise
        # a transient miss silently drops us onto the input-text path.
        set_ok = False
        for attempt in range(2):
            try:
                ok = False
                if hasattr(client, "set_clipboard"):
                    res = client.set_clipboard(text)
                    if asyncio.iscoroutine(res):
                        res = await res
                    ok = bool(res)
                elif hasattr(client, "_device") and getattr(client, "_device", None):
                    res = client._device.set_clipboard(text)
                    if asyncio.iscoroutine(res):
                        res = await res
                    ok = True
                set_ok = ok
            except Exception as e:
                logger.debug(f"set_clipboard attempt {attempt + 1} failed: {e}")
                set_ok = False
            if set_ok:
                break

        if not set_ok:
            return None

        before = await self._svg_frame()
        try:
            await asyncio.to_thread(self.device.shell, "input keyevent 279")
        except Exception as e:
            logger.debug(f"KEYCODE_PASTE failed: {e}")
            return None
        return await self._svg_landed(before)

    async def _svg_frame(self) -> Any:
        """Screen signature above the keyboard (screenshot + dumpsys only); None when not capturable."""
        client = self._ui_adb_client
        if client is None or not hasattr(client, "get_screenshot"):
            return None
        try:
            from artemis.vision.svg_swipe import parse_keyboard_top
            from artemis.vision.typing_check import signature

            pil_img = await asyncio.to_thread(client.get_screenshot)
            if pil_img is None:
                return None
            ime = await self.execute_shell("dumpsys input_method | grep -m1 mInputShown", timeout_seconds=3.0)
            kb_top = None
            if "mInputShown=true" in str(ime or ""):
                win = await self.execute_shell(
                    "dumpsys window InputMethod | grep -m1 'touchable region'", timeout_seconds=3.0
                )
                kb_top = parse_keyboard_top(str(ime), str(win), pil_img.size[1])
            return signature(pil_img, kb_top)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.debug(f"SVG typing check: capture failed: {e}")
            return None

    async def _svg_landed(self, before: Any) -> bool:
        """SVG mode: False only when the screen above the keyboard is positively unchanged after typing."""
        from artemis.vision.typing_check import changed

        if before is None:
            return True  # nothing to compare with: cannot tell, keep the old lenient answer
        for wait in (0.15, 0.35):
            await asyncio.sleep(wait)
            verdict = changed(before, await self._svg_frame())
            if verdict is None or verdict:
                return True
        return False

    async def input_text(self, text: str, clear_existing: bool = True) -> bool:
        self._forget_frame()  # input changes the screen: no frame reuse after it
        try:
            # Normalize literal escaped newlines from LLM / tool call serialization
            norm_text = text.replace(r"\r\n", "\n").replace(r"\n", "\n").replace(r"\r", "\n")

            client = await self._get_input_client()

            # 0. Clear through the helper when available - one RPC is more
            #    reliable than 21 synthesized backspaces on custom keyboards.
            #    Only when clearing was requested: in append mode the existing
            #    text must survive.
            if clear_existing:
                await self._clear_focused_field(client)
            else:
                # Append mode: move cursor to the very end of existing text
                await asyncio.to_thread(
                    self.device.shell,
                    "input keyevent 123",  # KEYCODE_MOVE_END
                )

            # A tier that sent the text without the field confirming it may
            # still have typed it: some fields (React Native search boxes) keep
            # their text out of the accessibility tree. The next tier must not
            # type on top of it (L-079): in clear mode the field is cleared
            # again first; in append mode there is no safe way to undo the
            # first copy, so the unconfirmed result is returned as is.
            async def _before_next_tier() -> bool:
                if not clear_existing:
                    return False
                await self._clear_focused_field(client)
                return True

            # 1. Tier 1: clipboard injection + KEYCODE_PASTE. This is the
            #    IME-free path and is what apps with a custom keypad (e.g. a
            #    phone-number field that ignores synthesized input events)
            #    actually accept.
            pasted = await self._clipboard_paste(norm_text)
            if pasted:
                return True
            if pasted is False and not await _before_next_tier():
                return False
            logger.debug(
                "Clipboard paste did not take; trying the helper's direct text entry."
            )

            # 1b. Tier 1b: set the text on the focused node through the helper
            #     (no IME involved). A keyboard that intercepts KEYCODE_PASTE
            #     (it shows the clipboard as a suggestion chip instead) or a
            #     field still taking focus loses the paste; native `input text`
            #     below cannot type non-ASCII text at all.
            if client is not None and hasattr(client, "send_text"):
                try:
                    before = await self._svg_frame()
                    res = client.send_text(norm_text)
                    if asyncio.iscoroutine(res):
                        res = await res
                    if res is not False:
                        if await self._svg_landed(before):
                            return True
                        if not await _before_next_tier():
                            return False
                except Exception as e:
                    logger.debug(f"Helper send_text failed: {e}")

            # 2. Tier 2: Check if ADBKeyboard is currently active
            try:
                default_ime = await asyncio.to_thread(
                    self.device.shell, "settings get secure default_input_method"
                )
                if "adbkeyboard" in str(default_ime).lower():
                    b64_text = base64.b64encode(norm_text.encode("utf-8")).decode("utf-8")
                    broadcast_cmd = f"am broadcast -a ADB_INPUT_B64 --es msg '{b64_text}'"
                    await asyncio.to_thread(self.device.shell, broadcast_cmd)
                    return True
            except Exception as e:
                # ADBKeyboard probe/broadcast failed; fall through to native input.
                logger.debug(f"ADBKeyboard IME path failed, falling back to ADB input: {e}")

            # 3. Tier 3: Universal Native ADB input text fallback
            before = await self._svg_frame()
            lines = norm_text.split("\n")
            for i, line in enumerate(lines):
                if i > 0:
                    # Send Enter key between lines
                    await asyncio.to_thread(self.device.shell, "input keyevent 66")
                if line:
                    escaped = _escape_for_adb_text(line)
                    await asyncio.to_thread(self.device.shell, f"input text {escaped}")
            return await self._svg_landed(before)
        except DeviceOfflineError:
            raise
        except Exception as e:
            logger.error(f"Input text failed for '{text}': {e}")
            await asyncio.to_thread(self._raise_if_device_offline, e)
            return False

    async def press_key(self, key: KeyCode | str | int) -> bool:
        self._forget_frame()  # input changes the screen: no frame reuse after it
        try:
            keycode_val = key
            if isinstance(key, (KeyCode, str)):
                key_name = str(key).lower().replace("keycode.", "")
                keycode_val = ANDROID_KEYCODE_MAP.get(key_name, key)

            await asyncio.to_thread(self.device.shell, f"input keyevent {keycode_val}")
            return True
        except DeviceOfflineError:
            raise
        except Exception as e:
            logger.error(f"Press key failed for '{key}': {e}")
            await asyncio.to_thread(self._raise_if_device_offline, e)
            return False

    async def launch_app(self, package_name: str) -> bool:
        self._forget_frame()  # input changes the screen: no frame reuse after it
        try:
            # --pct-syskeys 0: on devices without physical keys (emulators, head units) monkey otherwise warns
            # "SYS_KEYS has no physical keys" and can spend its single event on a key instead of the launch,
            # leaving the previous app in the foreground.
            cmd = f"monkey --pct-syskeys 0 -p {package_name} -c android.intent.category.LAUNCHER 1"
            await asyncio.to_thread(self.device.shell, cmd)
            return True
        except Exception as e:
            logger.error(f"Launch app failed for '{package_name}': {e}")
            return False

    async def stop_app(self, package_name: str) -> bool:
        self._forget_frame()  # input changes the screen: no frame reuse after it
        try:
            await asyncio.to_thread(self.device.shell, f"am force-stop {package_name}")
            return True
        except Exception as e:
            logger.error(f"Stop app failed for '{package_name}': {e}")
            return False

    async def get_current_package(self) -> str | None:
        try:
            # 1. Try modern current_app from adbutils
            if hasattr(self.device, "current_app"):
                try:
                    app_info = await asyncio.to_thread(self.device.current_app)
                    if app_info and getattr(app_info, "package", None):
                        return app_info.package
                except Exception as e:
                    # current_app is unsupported on some devices; use dumpsys below.
                    logger.debug(f"current_app query failed, falling back to dumpsys: {e}")

            # 2. Structured dumpsys extraction
            out = await asyncio.to_thread(
                self.device.shell, "dumpsys window displays | grep -E 'mCurrentFocus|mFocusedApp'"
            )
            for line in str(out).splitlines():
                if "/" in line:
                    for token in line.split():
                        if "/" in token and "." in token:
                            clean = token.split("/")[0].strip("{} ,")
                            if clean and not clean.startswith("Window") and "." in clean:
                                return clean
        except Exception as e:
            logger.debug(f"Error querying current package: {e}")
        return None

    async def execute_shell(self, command: str, timeout_seconds: float = 15.0) -> str:
        self._forget_frame()  # input changes the screen: no frame reuse after it
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self.device.shell, command),
                timeout=timeout_seconds,
            )
        except Exception as e:
            return f"Error: {e}"

    async def start_video_recording(self, output_dir: Path | None = None) -> None:
        """Starts screen recording via scrcpy in background."""
        out_dir = output_dir or get_temp_dir("recordings")
        out_dir.mkdir(parents=True, exist_ok=True)
        self._recording_mkv_path = out_dir / "recording.mkv"
        self._recording_output_path = out_dir / "recording.mp4"
        logger.info(f"Starting scrcpy video recording to {self._recording_mkv_path}...")
        try:
            scrcpy_bin = find_scrcpy()
            cmd = build_scrcpy_record_command(
                scrcpy_bin,
                self.device_id,
                self._recording_mkv_path,
                lock_capture_orientation=False,
            )
            self._scrcpy_process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.sleep(0.5)
        except Exception as e:
            logger.warning(f"Failed to start scrcpy subprocess: {e}")

    async def stop_video_recording(self) -> str | None:
        """Stops background video capture and returns local recording file path."""
        if hasattr(self, "_scrcpy_process") and self._scrcpy_process:
            try:
                self._scrcpy_process.terminate()
                await asyncio.wait_for(self._scrcpy_process.wait(), timeout=5.0)
            except (TimeoutError, ProcessLookupError, OSError) as e:
                # Already exited, or did not stop within the timeout; a lingering
                # scrcpy may keep the MKV file locked on Windows.
                logger.debug(f"scrcpy process did not terminate cleanly: {e}")
            self._scrcpy_process = None

        mkv = getattr(self, "_recording_mkv_path", None)
        mp4 = getattr(self, "_recording_output_path", None)

        if mkv and mkv.exists() and mp4:
            try:
                proc = await asyncio.create_subprocess_exec(
                    find_ffmpeg(),
                    "-y",
                    "-i",
                    str(mkv),
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(mp4),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await proc.wait()
                if mp4.exists() and mp4.stat().st_size > 0:
                    try:
                        mkv.unlink()
                    except OSError:
                        # Best-effort cleanup of the intermediate MKV file.
                        pass
                    return str(mp4)
            except Exception as e:
                logger.warning(f"Failed to convert MKV to MP4 in AdbDriver: {e}")

        if mp4 and mp4.exists():
            return str(mp4)
        if mkv and mkv.exists():
            return str(mkv)
        return None
