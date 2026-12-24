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

"""Screen observation: capture, fuse, index, and persist -- without LangGraph State.

This is the act-then-observe half that used to be welded into every executor action
(``capture_screenshot_and_parse_ui``). Split out so that actuation and observation are
separate calls: the Flash adapter observes after each action, while the
Validator -- which runs its own UI-change polling -- simply never calls it.
"""

import asyncio
import base64
import inspect
import time
from contextlib import contextmanager
from typing import Any

from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.config import get_temp_dir
from artemis.context import ArtemisContext
from artemis.controllers.unified_controller import UnifiedMobileController
from artemis.utils.step_clock import timed_phase
from artemis.mcp.action_types import ActionCode, DEVICE_OFFLINE_PREFIX, ObserveResult
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

__all__ = ["observe"]





async def _capture(controller: Any, reuse_recent_frame: bool = False) -> Any:
    """Screen data without the driver's built-in settle delay when supported."""
    try:
        params = inspect.signature(controller.get_screen_data).parameters
    except (TypeError, ValueError):
        params = {}
    if "skip_settling" in params:
        if reuse_recent_frame and "reuse_recent_frame" in params:
            return await controller.get_screen_data(skip_settling=True, reuse_recent_frame=True)
        return await controller.get_screen_data(skip_settling=True)
    return await controller.get_screen_data()



def _mark_overlay_banner(ctx: Any, screenshot_bytes: bytes, elements: list[dict]) -> tuple[str, list[dict]]:
    """SVG mode: a banner over the top of the app (heads-up notification) is named for the model and its
    elements flagged ``overlay`` (copies: the SVG observation is a shared cache entry). The previous
    screenshot is kept on ``ctx`` for the next comparison; the box goes to ``ctx.last_svg_banner`` so a swipe
    on it hides it."""
    from artemis.vision import overlay_banner as ob

    note, out, box = "", elements, None
    try:
        import cv2
        import numpy as np

        cur = cv2.imdecode(np.frombuffer(screenshot_bytes, np.uint8), cv2.IMREAD_COLOR)
        prev_bytes = getattr(ctx, "last_svg_screenshot", None)
        prev = cv2.imdecode(np.frombuffer(prev_bytes, np.uint8), cv2.IMREAD_COLOR) if prev_bytes else None
        found = ob.find_banner(prev, cur)
        if found is not None:
            box, how = found
            out = [dict(e, overlay=True) if ob.inside(e, box) else e for e in elements]
            note = ob.note(box, how, out)
            logger.info(f"Banner over the app ({how}) at {box}.")
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.debug(f"Overlay banner check failed: {e}")
    try:
        ctx.last_svg_screenshot = screenshot_bytes
        ctx.last_svg_banner = box
    except (AttributeError, TypeError, ValueError):
        pass
    return note, out


@contextmanager
def overlay_banners_hidden(ctx: Any):
    """While the system itself reads the page (form probe, auto-tick), a banner over the app is flicked away
    before the screen is used (L-178). Elsewhere a banner is left alone: it is flagged ``overlay`` and the
    model is told to ignore it; a tap that lands on it hides it first (``flash/banner_guard.py``)."""
    prev = getattr(ctx, "overlay_banner_policy", None)
    try:
        ctx.overlay_banner_policy = "hide"
    except (AttributeError, TypeError):
        yield
        return
    try:
        yield
    finally:
        ctx.overlay_banner_policy = prev


async def _svg_observation(ctx: Any, screenshot_bytes: bytes, kb_top: int | None) -> dict:
    from artemis.vision.popup_backdrop import BackdropMemory
    from artemis.vision.svg_observation import build_svg_observation

    memory = getattr(ctx, "popup_backdrop_memory", None)
    if not isinstance(memory, BackdropMemory):
        memory = BackdropMemory()
        try:
            ctx.popup_backdrop_memory = memory
        except (AttributeError, TypeError, ValueError):
            pass
    try:
        backdrop = await asyncio.to_thread(memory.look, screenshot_bytes)
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.debug(f"Popup backdrop check failed: {e}")
        backdrop = None
    if backdrop is None:
        return await asyncio.to_thread(build_svg_observation, screenshot_bytes, kb_top)
    return await asyncio.to_thread(build_svg_observation, screenshot_bytes, kb_top, backdrop)


async def _hide_overlay_banner(
    ctx: Any, controller: Any, screenshot_bytes: bytes, svg_obs: dict, kb_top: int | None, timings: dict[str, float]
) -> tuple[bytes, dict, str]:
    """SVG mode, only under :func:`overlay_banners_hidden`: a banner over the top of the app (a heads-up
    notification: outside the app) is flicked up into the shade, and the screen captured again; when the flick
    does not move it, it is waited out (a few seconds). A banner that stays is remembered by its box so later
    observations neither flick nor wait for it again; ``_mark_overlay_banner`` then flags it.

    Returns (screenshot, svg observation, note); unchanged with an empty note when there is nothing to do."""
    if getattr(ctx, "overlay_banner_policy", None) != "hide":
        return screenshot_bytes, svg_obs, ""
    from artemis.vision import overlay_banner as ob
    from artemis.vision.transient_message import _region, gone

    driver = getattr(controller, "_driver", None)
    client = getattr(driver, "_ui_adb_client", None)
    if client is None or not hasattr(client, "get_screenshot") or not hasattr(driver, "swipe"):
        return screenshot_bytes, svg_obs, ""
    start = time.monotonic()
    how = ""
    try:
        import cv2
        import numpy as np

        cur = cv2.imdecode(np.frombuffer(screenshot_bytes, np.uint8), cv2.IMREAD_COLOR)
        prev_bytes = getattr(ctx, "last_svg_screenshot", None)
        prev = cv2.imdecode(np.frombuffer(prev_bytes, np.uint8), cv2.IMREAD_COLOR) if prev_bytes else None
        found = ob.find_banner(prev, cur)
        if found is None:
            ctx.persistent_svg_banner = None
            return screenshot_bytes, svg_obs, ""
        box = found[0]
        if ob.same_box(box, getattr(ctx, "persistent_svg_banner", None)):
            return screenshot_bytes, svg_obs, ""  # tried before: it stays
        rgb = cur[:, :, ::-1]
        await driver.swipe(*ob.hide_gesture(box), duration_ms=200)
        await asyncio.sleep(ob.HIDE_SETTLE_S)
        after = await asyncio.to_thread(client.get_screenshot)
        if gone(_region(rgb, box), _region(after, box)):
            how = "hidden"
        elif await ob.wait_banner_gone(lambda: asyncio.to_thread(client.get_screenshot), rgb, box):
            how = "waited"
        else:
            ctx.persistent_svg_banner = box
            return screenshot_bytes, svg_obs, ""
        data = await _capture(controller)
        fresh = base64.b64decode(data.base64)
        fresh_obs = await _svg_observation(ctx, fresh, kb_top)
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.debug(f"Overlay banner hide failed: {e}")
        return screenshot_bytes, svg_obs, ""
    finally:
        timings["banner_hide"] = round(time.monotonic() - start, 3)
    logger.info(f"Banner over the app {how} after {timings['banner_hide']:.1f}s; re-captured the screen.")
    return fresh, fresh_obs, ob.cleared_note(how)


async def _wait_out_transient_message(
    ctx: Any, controller: Any, screenshot_bytes: bytes, svg_obs: dict, kb_top: int | None, timings: dict[str, float]
) -> tuple[bytes, dict, str]:
    """SVG mode: a toast/snackbar drawn over the page is waited out and the screen captured again (ce21fd03).

    Returns (screenshot, svg observation, note for the model); unchanged with an empty note when there is no
    such message, it does not close (a real control) or no quick screenshot source exists."""
    from artemis.vision import transient_message as tm

    client = getattr(getattr(controller, "_driver", None), "_ui_adb_client", None)
    if client is None or not hasattr(client, "get_screenshot"):
        return screenshot_bytes, svg_obs, ""
    start = time.monotonic()
    try:
        import cv2
        import numpy as np

        img = cv2.imdecode(np.frombuffer(screenshot_bytes, np.uint8), cv2.IMREAD_COLOR)
        pill = tm.find_message_pill(svg_obs.get("elements"), int(svg_obs.get("w") or 0), int(svg_obs.get("h") or 0), img)
        if pill is None:
            return screenshot_bytes, svg_obs, ""
        box = tuple(int(v) for v in pill["bounds"])
        closed = await tm.wait_message_gone(
            lambda: asyncio.to_thread(client.get_screenshot), img[:, :, ::-1], box, str(pill.get("text") or "")
        )
        if not closed:
            return screenshot_bytes, svg_obs, ""
        data = await _capture(controller)
        fresh = base64.b64decode(data.base64)
        fresh_obs = await _svg_observation(ctx, fresh, kb_top)
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.debug(f"Transient message wait failed: {e}")
        return screenshot_bytes, svg_obs, ""
    finally:
        timings["transient_wait"] = round(time.monotonic() - start, 3)
    logger.info(f"Transient message closed after {timings['transient_wait']:.1f}s; re-captured the screen.")
    return fresh, fresh_obs, tm.note(str(pill.get("text") or ""))


async def observe(
    ctx: ArtemisContext,
    controller: UnifiedMobileController,
    settle_ms: int = 400,
    ocr_results: list | None = None,
    persist: bool = True,
    reuse_recent_frame: bool = False,
) -> tuple[ObserveResult, bytes | None]:
    """Captures and indexes the current screen.

    Returns the structured observation plus the raw screenshot bytes (an in-process
    convenience; the serialized ``ObserveResult`` carries only the persisted path).

    Mirrors the historical ``capture_screenshot_and_parse_ui`` behavior exactly:
    a settling delay, screen capture, XML fusion and element indexing, persistence via
    the data engine with a temp-file fallback -- and the same failure semantics: a
    failed capture yields ``ok=False``; a failed hierarchy parse still returns the
    screenshot with ``hierarchy_ok=False``.
    """
    timings: dict[str, float] = {}
    phase_start = time.monotonic()
    try:
        if settle_ms > 0:
            logger.info(f"Delaying {settle_ms / 1000:.1f}s before capturing screen state...")
            with timed_phase("wait"):
                await asyncio.sleep(settle_ms / 1000.0)
        else:
            logger.info("Retrieving screen data directly (skip settling)...")
        timings["settle"] = round(time.monotonic() - phase_start, 3)
        phase_start = time.monotonic()
        # settle_ms above is the only settle: the driver's own delay is skipped.
        device_data = await _capture(controller, reuse_recent_frame=reuse_recent_frame and settle_ms <= 0)
        timings["capture"] = round(time.monotonic() - phase_start, 3)
        screenshot_bytes = base64.b64decode(device_data.base64)
    except DeviceOfflineError as e:
        logger.error(f"Device disconnected during screen observation: {e}")
        return (
            ObserveResult(
                ok=False,
                code=ActionCode.DEVICE_ERROR,
                message=f"{DEVICE_OFFLINE_PREFIX} {e}",
                hierarchy_ok=False,
            ),
            None,
        )
    except Exception as e:
        logger.error(f"Failed to capture screen state: {e}")
        return (
            ObserveResult(
                ok=False,
                code=ActionCode.DEVICE_ERROR,
                message=f"Failed to capture screen state: {e}",
                hierarchy_ok=False,
            ),
            None,
        )

    xml_hierarchy = None
    ocr_results = ocr_results or []
    elements: list[dict] = []
    hierarchy_ok = True
    scrollable: bool | None = None
    width = height = None
    try:
        xml_hierarchy = device_data.elements
        width = device_data.width or 1080
        height = device_data.height or 2400
        if ctx.device:
            ctx.device.device_width = width
            ctx.device.device_height = height

        # Screenshot only: image -> SVG wireframe; the model gets the SVG, not the image or a tree.
        phase_start = time.monotonic()
        from artemis.vision.svg_swipe import keyboard_top

        # keyboard edge first (dumpsys, not the UI tree): its keys are folded out of the SVG
        kb_top = await keyboard_top(controller, int(height or 0) or 100000)
        svg_obs = await _svg_observation(ctx, screenshot_bytes, kb_top)
        screenshot_bytes, svg_obs, message = await _wait_out_transient_message(
            ctx, controller, screenshot_bytes, svg_obs, kb_top, timings
        )
        screenshot_bytes, svg_obs, banner_waited = await _hide_overlay_banner(
            ctx, controller, screenshot_bytes, svg_obs, kb_top, timings
        )
        if banner_waited:
            message = f"{message}\n{banner_waited}" if message else banner_waited
        xml_hierarchy = None
        width, height = svg_obs["w"], svg_obs["h"]
        if ctx.device:
            ctx.device.device_width = width
            ctx.device.device_height = height
        minimal_list_str = svg_obs["text"]
        if message:
            minimal_list_str = f"{minimal_list_str}\n{message}"
        elements = svg_obs["elements"]
        banner_note, elements = _mark_overlay_banner(ctx, screenshot_bytes, elements)
        if banner_note:
            minimal_list_str = f"{minimal_list_str}\n{banner_note}"
        # no accessibility flag in SVG mode: True when content is seen cut at the band bottom (L-135)
        from artemis.vision.svg_scrollable import svg_scrollable

        scrollable = svg_scrollable(elements, int(width or 0), int(height or 0))
        timings["svg"] = svg_obs["timings"].get("svg_total", 0.0)
        try:
            ctx.last_svg_observation = svg_obs
            ctx.last_svg_keyboard_top = kb_top  # svg_obs is a shared cache entry: keep it unmutated
        except (AttributeError, TypeError, ValueError):
            pass
        timings["list"] = round(time.monotonic() - phase_start, 3)
    except Exception as e:
        logger.error(f"Failed to fetch or fuse UI hierarchy: {e}")
        minimal_list_str = "Not available due to hierarchy error."
        hierarchy_ok = False

    screenshot_path = None
    phase_start = time.monotonic()
    # persist=False: a transient internal look (e.g. resolving target_text) that
    # nobody will show or replay; skip the data engine and the temp-file fallback.
    if persist and ctx.data_engine:
        try:
            image_name = ctx.data_engine.get_or_create_image(
                screenshot_bytes,
                ui_tree=xml_hierarchy,
                ocr_result=ocr_results,
            )
            screenshot_path = str(ctx.data_engine.get_image_path(image_name))
        except Exception as e:
            logger.error(f"Failed to save image in DataEngine: {e}")

    if persist and not screenshot_path:
        try:
            temp_dir = get_temp_dir("screenshots")
            temp_file = temp_dir / f"screenshot_{int(time.time())}.jpg"
            temp_file.write_bytes(screenshot_bytes)
            screenshot_path = str(temp_file)
        except Exception as e:
            logger.error(f"Failed to save fallback screenshot: {e}")

    from pathlib import Path

    svg_obs = getattr(ctx, "last_svg_observation", None) if hierarchy_ok else None
    if persist and screenshot_path and svg_obs and xml_hierarchy is None:
        # Keep the SVG next to the screenshot: what the model read (.svg) and the full drawing (.full.svg).
        try:
            base = Path(screenshot_path).with_suffix("")
            base.with_suffix(".svg").write_text(svg_obs["svg"], encoding="utf-8")
            base.with_suffix(".full.svg").write_text(svg_obs["svg_full"], encoding="utf-8")
        except OSError as e:
            logger.debug(f"Could not save the SVG next to the screenshot: {e}")

    timings["persist"] = round(time.monotonic() - phase_start, 3)
    if persist and hierarchy_ok and screenshot_path:
        try:
            ctx.last_look = (screenshot_path, screenshot_bytes, minimal_list_str)
        except (AttributeError, TypeError, ValueError):
            pass
    return (
        ObserveResult(
            ok=True,
            message="Screen observed.",
            screenshot_path=screenshot_path,
            image_name=Path(screenshot_path).stem if screenshot_path else None,
            width=width,
            height=height,
            elements_text=minimal_list_str,
            elements=elements,
            hierarchy_ok=hierarchy_ok,
            scrollable=scrollable,
            timings=timings,
        ),
        screenshot_bytes,
    )
