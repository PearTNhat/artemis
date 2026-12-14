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
from typing import Any

from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.config import get_temp_dir
from artemis.context import ArtemisContext
from artemis.controllers.unified_controller import UnifiedMobileController
from artemis.mcp.action_types import ActionCode, DEVICE_OFFLINE_PREFIX, ObserveResult
from artemis.utils.ocr_xml_fusion import fuse_ocr_with_xml
from artemis.utils.visualization import format_minimal_list_with_elements
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

__all__ = ["observe"]



def has_large_scrollable(nodes, width, height, min_fraction: float = 0.25) -> bool:
    """True when the hierarchy holds a scrollable container covering at least
    ``min_fraction`` of the screen (a page whose content can move)."""
    import re

    screen = float((width or 1080) * (height or 2400))
    stack = list(nodes) if isinstance(nodes, list) else [nodes]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        if str(node.get("scrollable", "")).lower() == "true" or node.get("scrollable") is True:
            bounds = node.get("bounds")
            box = None
            if isinstance(bounds, str):
                m = re.match(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", bounds)
                box = tuple(map(int, m.groups())) if m else None
            elif isinstance(bounds, (list, tuple)) and len(bounds) == 4:
                box = tuple(int(v) for v in bounds)
            if box and (box[2] - box[0]) * (box[3] - box[1]) >= min_fraction * screen:
                return True
        children = node.get("children") or node.get("nodes") or []
        if isinstance(children, (list, dict)):
            stack.extend(children if isinstance(children, list) else [children])
    return False

async def _local_ocr(ctx: ArtemisContext, screenshot_bytes: bytes, xml_hierarchy) -> list:
    """Local ONNX OCR for this frame when the Flash OCR config asks for it, else []."""
    from artemis.utils.local_ocr import local_ocr_settings, recognize_screenshot, should_run_ocr

    try:
        cfg = local_ocr_settings(ctx)
        if not should_run_ocr(cfg, xml_hierarchy):
            return []
        from artemis.utils.local_ocr import read_unread

        reads = await asyncio.to_thread(recognize_screenshot, screenshot_bytes, xml_hierarchy, cfg)
        # Full-screen fusion paths (Pro, verbose list) need every line's text.
        return await asyncio.to_thread(read_unread, screenshot_bytes, reads, cfg)
    except Exception as e:
        logger.warning(f"Local OCR skipped for this observation: {e}")
        return []


async def _gap_ocr(
    ctx: ArtemisContext, screenshot_bytes: bytes, xml_hierarchy, region: tuple[int, int] | None = None
) -> list:
    """Local OCR for gap filling (under an overlay, or one band), unless the Flash OCR mode is 'off'."""
    from artemis.utils.local_ocr import local_ocr_settings, recognize_screenshot

    try:
        cfg = local_ocr_settings(ctx)
        if getattr(cfg, "mode", "off") == "off":
            return []
        return await asyncio.to_thread(recognize_screenshot, screenshot_bytes, xml_hierarchy, cfg, region)
    except Exception as e:
        logger.warning(f"Gap OCR skipped for this observation: {e}")
        return []


def _xml_lags_pixels(elements: list[dict[str, Any]] | None, height: int | None) -> int:
    """How many OCR-added lines repeat an accessibility node's text at another height.

    OCR rows are only added where no listed element covers the text, so the
    same text read from the pixels a clear distance away from the node that
    carries it means the tree still describes an earlier frame (a list that
    just scrolled, a collapsing toolbar). Returns the number of such texts.
    """
    if not elements or not height:
        return 0
    xml_centers: dict[str, list[float]] = {}
    for el in elements:
        if not isinstance(el, dict) or el.get("is_ocr") or el.get("ocr_virtual") or el.get("ocr_label"):
            continue
        text = str(el.get("text") or "").strip().casefold()
        center = el.get("center")
        if text and isinstance(center, (list, tuple)) and len(center) == 2:
            xml_centers.setdefault(text, []).append(float(center[1]))
    gap = 0.03 * float(height)
    # One text a long way off (a list scrolled by a full page) is as clear as two
    # nearby ones (run cada99e4: only "Font size" repeated, 28% of the height away,
    # and the stale node hid the OCR row "Bold text").
    far_gap = 0.10 * float(height)
    lagging: set[str] = set()
    far = 0
    for el in elements:
        if not isinstance(el, dict) or not (el.get("is_ocr") and el.get("ocr_virtual")):
            continue
        text = str(el.get("text") or "").strip().casefold()
        center = el.get("center")
        if not text or text not in xml_centers or not isinstance(center, (list, tuple)) or len(center) != 2:
            continue
        dist = min(abs(float(center[1]) - y) for y in xml_centers[text])
        if dist > gap and text not in lagging:
            lagging.add(text)
            if dist >= far_gap:
                far += 1
    return len(lagging) + far


async def _capture(controller: Any) -> Any:
    """Screen data without the driver's built-in settle delay when supported."""
    try:
        accepts = "skip_settling" in inspect.signature(controller.get_screen_data).parameters
    except (TypeError, ValueError):
        accepts = False
    if accepts:
        return await controller.get_screen_data(skip_settling=True)
    return await controller.get_screen_data()


async def _flash_ocr_list(
    ctx: ArtemisContext,
    screenshot_bytes: bytes,
    xml_hierarchy: list,
    width: int,
    height: int,
    timings: dict[str, float],
    persist: bool,
) -> tuple[str, list[dict[str, Any]], list]:
    """Flash compact list: the accessibility tree first, local OCR only for what it lacks.

    1. Full-screen OCR when the Flash OCR mode asks for it ('always', or 'auto'
       on a poor tree). Transient looks (``persist=False``) skip it.
    2. A layer on top (sheet, dialog): OCR confirms which nodes below it are
       really covered; those are left out of the list.
    3. Without a full read, the bottom band below the last listed element is
       read when it holds pixels (a pinned button the tree does not declare).
    4. :func:`merge_ocr_into_list` merges what was read: XML text always wins,
       OCR labels unlabeled controls and adds text that no element covers.
    """
    from artemis.utils.local_ocr import local_ocr_settings, should_run_ocr
    from artemis.utils.visualization import (
        _keyboard_window_info,
        find_overlay_hidden,
        find_unlisted_bottom_band,
        merge_ocr_into_list,
        verified_overlay_hidden,
    )

    reads: list = []
    started = time.monotonic()
    try:
        full = persist and should_run_ocr(local_ocr_settings(ctx), xml_hierarchy)
    except Exception:  # pylint: disable=broad-exception-caught
        full = False
    if full:
        reads = await _gap_ocr(ctx, screenshot_bytes, xml_hierarchy)
        timings["ocr_full_lines"] = len(reads)

    hidden: set[int] = set()
    candidates, _layers = find_overlay_hidden(xml_hierarchy, width, height)
    if candidates:
        if not reads:
            reads = await _gap_ocr(ctx, screenshot_bytes, xml_hierarchy)
        if any(r.get("unread") for r in reads):
            # VietOCR mode: read only the lines on the nodes the layer may hide.
            from artemis.utils.local_ocr import read_unread
            from artemis.utils.visualization import parse_bounds

            spots = [b for i in candidates if (b := parse_bounds(xml_hierarchy[i].get("bounds")))]
            await asyncio.to_thread(read_unread, screenshot_bytes, reads, local_ocr_settings(ctx), spots)
        hidden = verified_overlay_hidden(xml_hierarchy, reads, width, height)
        timings["ocr_overlay_hidden"] = len(hidden)
    if reads:
        timings["ocr"] = round(time.monotonic() - started, 3)

    list_started = time.monotonic()
    text, elements, _ = format_minimal_list_with_elements(
        xml_hierarchy, width, height, compact=True, hidden=hidden or None
    )
    list_s = time.monotonic() - list_started

    if not reads and persist:
        band = find_unlisted_bottom_band(elements, width, height, screenshot_bytes)
        if band:
            band_started = time.monotonic()
            reads = await _gap_ocr(ctx, screenshot_bytes, xml_hierarchy, region=band)
            timings["ocr"] = round(time.monotonic() - band_started, 3)
            timings["ocr_band_top"] = int(band[0])
            timings["ocr_band_bottom"] = int(band[1])

    if reads:
        merge_started = time.monotonic()
        _, kb_box = _keyboard_window_info(xml_hierarchy, width, height)
        ignore_boxes = [kb_box] if kb_box else None
        if any(r.get("unread") for r in reads):
            # VietOCR mode: only lines the XML does not cover get read (CPU-bound: off the loop).
            from artemis.utils.viet_ocr import make_reader

            reader = make_reader(screenshot_bytes, local_ocr_settings(ctx))
            text, stats = await asyncio.to_thread(
                merge_ocr_into_list, text, elements, reads, width, height, reader, ignore_boxes
            )
            timings["ocr_read_s"] = round(time.monotonic() - merge_started, 3)
            timings["ocr_read_lines"] = stats["read"]
        else:
            text, stats = merge_ocr_into_list(
                text, elements, reads, width, height, ignore_boxes=ignore_boxes
            )
        timings["ocr_added"] = stats["added"]
        timings["ocr_labeled"] = stats["labeled"]
        timings["ocr_dropped_dup"] = stats["duplicate"]
        logger.info(
            f"OCR merge ({'full' if full else 'overlay' if candidates else 'band'}, "
            f"{timings.get('ocr', 0):.2f}s): {len(reads)} lines read, {stats['duplicate']} already in XML, "
            f"{stats['read']} read by VietOCR ({timings.get('ocr_read_s', 0):.2f}s), "
            f"labeled {stats['labeled_texts']}, added {stats['added_texts']}"
        )
    timings["list_s_without_ocr"] = round(list_s, 3)
    return text, elements, reads


def _publish_raw_observation(ctx: Any, elements: Any, width: Any, height: Any) -> None:
    """Keeps the raw (unformatted) hierarchy of the latest capture on ``ctx``.

    The app-workflow autopilot matches screens on the raw tree (containers,
    resource ids, flags) that the formatted element list drops. ``seq`` grows
    on every capture so a reader can tell a fresh observation from a stale one.
    """
    if ctx is None:
        return
    try:
        prev = getattr(ctx, "last_raw_observation", None) or {}
        ctx.last_raw_observation = {
            "elements": elements,
            "width": width,
            "height": height,
            "seq": int(prev.get("seq", 0)) + 1,
            "ts": time.monotonic(),
        }
    except (AttributeError, TypeError, ValueError):
        pass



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


async def _wait_out_transient_message(
    controller: Any, screenshot_bytes: bytes, svg_obs: dict, kb_top: int | None, timings: dict[str, float]
) -> tuple[bytes, dict, str]:
    """SVG mode: a toast/snackbar drawn over the page is waited out and the screen captured again (ce21fd03).

    Returns (screenshot, svg observation, note for the model); unchanged with an empty note when there is no
    such message, it does not close (a real control) or no quick screenshot source exists."""
    from artemis.vision import transient_message as tm
    from artemis.vision.svg_observation import build_svg_observation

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
        fresh_obs = await asyncio.to_thread(build_svg_observation, fresh, kb_top)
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
            await asyncio.sleep(settle_ms / 1000.0)
        else:
            logger.info("Retrieving screen data directly (skip settling)...")
        timings["settle"] = round(time.monotonic() - phase_start, 3)
        phase_start = time.monotonic()
        # settle_ms above is the only settle: the driver's own delay is skipped.
        device_data = await _capture(controller)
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

        from artemis.vision.svg_observation import build_svg_observation, svg_mode

        compact = getattr(ctx, "flash_compact_list", False) is True
        if svg_mode():
            # Screenshot only: image -> SVG wireframe; the model gets the SVG, not the image or a tree.
            phase_start = time.monotonic()
            from artemis.vision.svg_swipe import keyboard_top

            # keyboard edge first (dumpsys, not the UI tree): its keys are folded out of the SVG
            kb_top = await keyboard_top(controller, int(height or 0) or 100000)
            svg_obs = await asyncio.to_thread(build_svg_observation, screenshot_bytes, kb_top)
            screenshot_bytes, svg_obs, message = await _wait_out_transient_message(
                controller, screenshot_bytes, svg_obs, kb_top, timings
            )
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
            compact = False  # relation hints are for the XML list
        elif compact and not ocr_results and isinstance(xml_hierarchy, list):
            _publish_raw_observation(ctx, xml_hierarchy, width, height)
            scrollable = has_large_scrollable(xml_hierarchy, width, height)
            # Flash: XML-first fusion. The list is built from the accessibility
            # tree, then local OCR fills what the tree lacks (see _flash_ocr_list).
            minimal_list_str, elements, ocr_results = await _flash_ocr_list(
                ctx, screenshot_bytes, xml_hierarchy, width, height, timings, persist
            )
            lagging = _xml_lags_pixels(elements, height) if persist else 0
            if lagging >= 2:
                # The tree trails the pixels (run 9e2d28c3: after a scroll with a
                # collapsing toolbar every node kept its old position and the row
                # to tap was missing). Capture once more after a short pause.
                logger.info(f"Accessibility tree lags the screenshot ({lagging} texts moved); re-capturing once.")
                timings["xml_lag_texts"] = lagging
                try:
                    await asyncio.sleep(0.4)
                    retry_data = await _capture(controller)
                    retry_bytes = base64.b64decode(retry_data.base64)
                    retry_xml = retry_data.elements
                    if isinstance(retry_xml, list) and retry_xml:
                        device_data, screenshot_bytes, xml_hierarchy = retry_data, retry_bytes, retry_xml
                        width = device_data.width or width
                        height = device_data.height or height
                        _publish_raw_observation(ctx, xml_hierarchy, width, height)
                        scrollable = has_large_scrollable(xml_hierarchy, width, height)
                        timings.pop("list_s_without_ocr", None)
                        minimal_list_str, elements, ocr_results = await _flash_ocr_list(
                            ctx, screenshot_bytes, xml_hierarchy, width, height, timings, persist
                        )
                        timings["xml_lag_after_retry"] = _xml_lags_pixels(elements, height)
                except DeviceOfflineError:
                    raise
                except Exception as e:  # pylint: disable=broad-exception-caught
                    logger.warning(f"Re-capture after a lagging tree failed; keeping the first capture: {e}")
            # "list" keeps meaning list building only; OCR time is under "ocr".
            phase_start = time.monotonic() - timings.pop("list_s_without_ocr", 0.0)
        else:
            _publish_raw_observation(ctx, xml_hierarchy, width, height)
            scrollable = has_large_scrollable(xml_hierarchy, width, height)
            xml_first = False
            if not ocr_results:
                phase_start = time.monotonic()
                ocr_results = await _local_ocr(ctx, screenshot_bytes, xml_hierarchy)
                timings["ocr"] = round(time.monotonic() - phase_start, 3)
                xml_first = bool(ocr_results)
            phase_start = time.monotonic()
            # Fuse into copies: the raw hierarchy is what gets persisted and diffed.
            source = (
                [dict(n) if isinstance(n, dict) else n for n in (xml_hierarchy or [])]
                if ocr_results
                else xml_hierarchy
            )
            fused_xml = fuse_ocr_with_xml(source, ocr_results, xml_first=xml_first)
            minimal_list_str, elements, _ = format_minimal_list_with_elements(
                fused_xml, width, height, compact=compact
            )
        if compact and getattr(ctx, "flash_relation_hints", False) is True and elements:
            from artemis.utils.visualization import add_relation_hints

            minimal_list_str = add_relation_hints(minimal_list_str, elements, width, height)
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
