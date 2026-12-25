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

"""MCP-backed action executor for the FlashRunner.

Device actions use the in-process MCP session. Argument normalization,
element-index resolution, coordinate descriptions, smart swipes, post-action
observations, state updates, tracing, and helper tools are handled here on the
agent side.

Flash binds the same agent dialect as the Pro Operator: a ``click``,
``long_press`` or ``input_text`` target is either an element index into the
indexed ``--- Visible UI Elements ---`` list (resolved here to the element's
center, its observed text/bounds/id recorded) or a normalized ``[x, y]`` pair
carrying the model's own ``target_description``. The wire only ever sees
coordinates.

Device action status comes from ``ActionResult.ok``; helper tools report failures
through ``ToolFailure`` or an explicit status.
"""

import ast
import asyncio
import difflib
import hashlib
import inspect
import json
import re
import time
from pathlib import Path
from typing import Any

from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.core.tool_failure import ToolFailure, is_tool_failure
from artemis.context import ArtemisContext
from artemis.controllers.unified_controller import UnifiedMobileController
from artemis.data_engine.trace import TraceSpan
from artemis.mcp.action_manifest import OPTIONAL_ACTIONS, REQUIRED_ACTIONS
from artemis.mcp.action_specs import exception_prefix
from artemis.mcp.action_session import ActionSession, get_action_session
from artemis.mcp.action_types import ActionCode, ActionResult, is_device_offline_result
from artemis.mcp.actuators.adb import AdbActuator
from artemis.utils.ai_io_logger import log_diagnostic_event
from artemis.utils.image_hash import dhash_hex, hamming_distance_hex
from artemis.agents.validator.tool_declarations import (
    ToolExecutionResult,
    normalize_coordinate_target,
)
from artemis.tools.history import HISTORY_TOOL_NAMES, history_tool_by_name
from artemis.tools.tool_wrapper import split_multimodal_result
from artemis.utils.tap_snap import snap_to_named_element
from artemis.utils.coordinates import (
    compute_smart_swipe_coordinates,
    finger_direction_for_scroll,
    parse_swipe_parameters,
    resolve_scrollable_container_bounds,
)
from artemis.utils.notes import (
    format_list_notes_failure,
    format_list_notes_success,
    format_read_note_failure,
    list_notes_info,
    read_note_content,
)
from third_party.mobile_use.utils.logger import get_logger
from artemis.utils.step_clock import timed

logger = get_logger(__name__)

__all__ = ["McpActionExecutor"]


#: Non-device tools executed agent-side (never behind the action server).
AGENT_TOOL_NAMES: frozenset[str] = (
    frozenset({"read_note", "list_notes", "ask_explorer", "video_analyzer"}) | HISTORY_TOOL_NAMES
)

from artemis.mcp.loading_wait import wait_out_loading
from artemis.mcp.checked_sequence import tap_checked_sequence
from artemis.mcp.stale_field_guard import ensure_page_unmoved, ensure_target_in_place, observe_after_move
from artemis.mcp.commitment_gate import (
    CommitmentBlockError,
    CommitmentGateMixin,
    TargetMovedError,
    commitment_block_enabled,
)

#: Actions whose ``target`` is a single point: an element index or an [x, y] pair.
_POINT_TARGET_ACTIONS: frozenset[str] = frozenset({"click", "long_press", "input_text"})


def _fold(text: str) -> str:
    """Case- and diacritic-folded text for app-agnostic matching."""
    import unicodedata

    plain = unicodedata.normalize("NFKD", (text or "").replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in plain if not unicodedata.combining(c)).lower()


def _timings(obs: Any) -> dict[str, float]:
    """Phase timings of an observation, empty when absent (debug turn log only)."""
    value = getattr(obs, "timings", None)
    return value if isinstance(value, dict) else {}


def still_zones_after_scroll(
    pre: list[dict[str, Any]] | None,
    post: list[dict[str, Any]] | None,
    height: int,
    known: list[tuple[str, tuple[int, int, int, int]]] | None = None,
) -> list[tuple[str, tuple[int, int, int, int]]]:
    """``(text, box)`` of elements that kept their place while the page really scrolled (>= 3 texts moved the
    same way), below the top bar (15% of the height): a floating button or a pinned bottom bar. Kept from earlier
    scrolls, at most 8."""
    from artemis.agents.flash.scroll_anchor import _anchor_texts, _bounds, _key, scroll_shift

    zones = list(known or [])
    if not pre or not post or height <= 0:
        return zones
    shift, agree = scroll_shift(pre, post, height)
    if shift is None or agree < 3:
        return zones
    tol = max(6, int(0.006 * height))
    before = {_key(e.get("text")): b for e in pre if isinstance(e, dict) and (b := _bounds(e))}
    once = _anchor_texts(post)
    for e in post:
        b = _bounds(e) if isinstance(e, dict) else None
        k = _key(e.get("text")) if isinstance(e, dict) else ""
        if not b or k not in once or k not in before or b[1] < 0.15 * height:
            continue
        if all(abs(u - v) <= tol for u, v in zip(b, before[k])) and (k, b) not in zones:
            zones.append((k, b))
    return zones[-8:]


def live_still_zones(
    zones: list[tuple[str, tuple[int, int, int, int]]] | None, elements: list[dict[str, Any]] | None, height: int
) -> list[tuple[int, int, int, int]]:
    """The remembered still zones whose element is on this screen, at the same place (a new page drops them)."""
    from artemis.agents.flash.scroll_anchor import _bounds, _key

    tol = max(6, int(0.006 * max(1, height)))
    here = [(_key(e.get("text")), b) for e in elements or () if isinstance(e, dict) and (b := _bounds(e))]
    return [b for k, b in zones or () if any(k == hk and all(abs(u - v) <= tol for u, v in zip(b, hb))
                                             for hk, hb in here)]


def _content_held_still(
    pre: list[dict[str, Any]] | None, post: list[dict[str, Any]] | None, height: int, least: int = 5
) -> bool:
    """A vertical scroll moved nothing: at least ``least`` texts found once on both screens, none of them moved, and
    they are most of the texts there: a pinned bar alone stands still on a page that scrolled (L-264)."""
    from artemis.agents.flash.scroll_anchor import _anchor_texts, shared_anchors

    if not pre or not post or height <= 0:
        return False
    shared = shared_anchors(pre, post)
    tol = max(6.0, 0.006 * height)
    if len(shared) < least or any(abs(ya - yb) > tol for ya, yb in shared.values()):
        return False
    return 2 * len(shared) > max(len(_anchor_texts(pre)), len(_anchor_texts(post)))


class _ArgError(ValueError):
    """Argument-translation failure whose message is already fully formatted."""


class _RepeatedTapError(_ArgError):
    """Repeated/ineffective tap rejection from the executor's local tap guards."""


_CommitmentBlockError = CommitmentBlockError


def _disabled_element_at(
    elements: list[dict[str, Any]] | None,
    point: Any,
    width: int | None,
    height: int | None,
) -> dict[str, Any] | None:
    """The innermost element under a 0-1000 tap point when it is disabled.

    Reads only the standard accessibility ``enabled`` attribute (AGENTS.md 2.7);
    ``None`` when the point, the screen size or the bounds are unknown, or when
    the innermost element under the point is enabled.
    """
    if not elements or not width or not height:
        return None
    if not isinstance(point, (list, tuple)) or len(point) != 2:
        return None
    try:
        px = float(point[0]) * float(width) / 1000.0
        py = float(point[1]) * float(height) / 1000.0
    except (TypeError, ValueError):
        return None
    best: dict[str, Any] | None = None
    best_area: float | None = None
    for el in elements:
        if not isinstance(el, dict):
            continue
        b = el.get("bounds")
        if not isinstance(b, (list, tuple)) or len(b) != 4:
            continue
        try:
            l, t, r, btm = (float(v) for v in b)
        except (TypeError, ValueError):
            continue
        if not (l <= px <= r and t <= py <= btm):
            continue
        area = max(0.0, r - l) * max(0.0, btm - t)
        if best_area is None or area < best_area:
            best, best_area = el, area
    if best is None:
        return None
    enabled = best.get("enabled")
    if enabled is False or str(enabled).strip().lower() == "false":
        return best
    return None


def _edge_peek_element_at(
    elements: list[dict[str, Any]] | None,
    point: Any,
    width: int | None,
    height: int | None,
) -> dict[str, Any] | None:
    """An OCR-only text under the tap point that touches the bottom screen edge.

    The accessibility tree lists what lies inside the scroll container; a row
    read only from pixels at the very bottom is content peeking out under the
    system navigation bar, where a tap lands on the bar (run adcbce03: "Bold
    text" at y 966-999 was tapped 3 times with no effect).
    """
    if not elements or not width or not height:
        return None
    if not isinstance(point, (list, tuple)) or len(point) != 2:
        return None
    try:
        px = float(point[0]) * float(width) / 1000.0
        py = float(point[1]) * float(height) / 1000.0
    except (TypeError, ValueError):
        return None
    for el in elements:
        if not isinstance(el, dict) or not (el.get("ocr_virtual") or el.get("is_ocr")):
            continue
        b = el.get("bounds")
        if not isinstance(b, (list, tuple)) or len(b) != 4:
            continue
        try:
            l, t, r, btm = (float(v) for v in b)
        except (TypeError, ValueError):
            continue
        if l <= px <= r and t <= py <= btm and btm >= 0.97 * float(height):
            return el
    return None


def _element_label(el: dict[str, Any]) -> str:
    return str(
        el.get("text") or el.get("content-desc") or el.get("nearby_label") or el.get("hint") or ""
    ).strip()


def _is_false(value: Any) -> bool:
    return value is False or str(value).strip().lower() == "false"


def _row_label(elements: list[dict[str, Any]], control: dict[str, Any]) -> str:
    """Text of the same row as an unlabeled control (a switch's label sits beside it)."""
    cb = control.get("bounds")
    if not isinstance(cb, (list, tuple)) or len(cb) != 4:
        return ""
    try:
        top, bottom = float(cb[1]), float(cb[3])
        height = max(1.0, bottom - top)
        cy = (top + bottom) / 2
        best: tuple[float, str] | None = None
        for el in elements:
            if el is control or not isinstance(el, dict):
                continue
            text = str(el.get("text") or "").strip()
            eb = el.get("bounds")
            if not text or not isinstance(eb, (list, tuple)) or len(eb) != 4:
                continue
            ecy = (float(eb[1]) + float(eb[3])) / 2
            dist = abs(ecy - cy)
            if dist <= height * 1.5 and (best is None or dist < best[0]):
                best = (dist, text)
        return best[1] if best else ""
    except (TypeError, ValueError):
        return ""


def _unlock_condition_hints(
    elements: list[dict[str, Any]] | None,
    disabled_el: dict[str, Any],
    *,
    limit: int = 3,
) -> list[str]:
    """Enabled controls on the same screen that may gate a disabled element.

    Structure only (AGENTS.md 2.7): enabled toggles/checkboxes above the locked
    element (a master switch usually sits right above what it controls), then
    empty editable fields (a form's confirm button waits for them). Each hint is
    ``[index] description`` using the index the model sees in the list.
    """
    if not elements:
        return []
    b = disabled_el.get("bounds")
    try:
        d_top = float(b[1]) if isinstance(b, (list, tuple)) and len(b) == 4 else None
    except (TypeError, ValueError):
        d_top = None
    toggles: list[tuple[float, str]] = []
    rows_above: list[tuple[float, str]] = []
    fields: list[tuple[float, str]] = []
    for pos, el in enumerate(elements):
        if not isinstance(el, dict) or el is disabled_el or _is_false(el.get("enabled")):
            continue
        idx = el.get("index") or pos + 1
        eb = el.get("bounds")
        try:
            e_top = float(eb[1]) if isinstance(eb, (list, tuple)) and len(eb) == 4 else None
        except (TypeError, ValueError):
            e_top = None
        label = _element_label(el) or _row_label(elements, el)
        named = f" '{label}'" if label else ""
        # Only ``checkable`` marks a toggle: uiautomator writes checked="false" on
        # every node, plain text rows included (run 56f78a48).
        checkable = str(el.get("checkable") or "").strip().lower() == "true"
        above = d_top is not None and e_top is not None and e_top < d_top
        if checkable:
            if above:
                state = str(el.get("checked") or "?").strip().lower()
                toggles.append((d_top - e_top, f"[{idx}] toggle{named} above it (checked:{state})"))
        elif str(el.get("editable") or "").strip().lower() == "true":
            text = str(el.get("text") or "").strip()
            hint = str(el.get("hint") or "").strip()
            if not text or (hint and text.casefold() == hint.casefold()):
                fields.append((e_top or 0.0, f"[{idx}] empty field{named}"))
        elif above and label and not el.get("is_ocr") and not el.get("ocr_virtual"):
            # A row whose switch is folded into its label (the list keeps the text).
            rows_above.append((d_top - e_top, f"[{idx}]{named} just above it"))
    toggles.sort()
    rows_above.sort()
    fields.sort()
    picked = [h for _, h in toggles[:2]] or [h for _, h in rows_above[:1]]
    return picked + [h for _, h in fields[: max(0, limit - len(picked))]]


def _locked_element_note(elements: list[dict[str, Any]] | None, disabled_el: dict[str, Any]) -> str:
    """Neutral explanation of a disabled target plus where its condition may be."""
    label = _element_label(disabled_el)
    who = f"'{label}'" if label else "the target element"
    note = (
        f"{who} is disabled (enabled:false): it unlocks only after a condition on this"
        " screen is met, e.g. a required field filled, an option chosen, or another"
        " toggle/setting changed first"
    )
    hints = _unlock_condition_hints(elements, disabled_el)
    if hints:
        note += ". Possible condition: " + "; ".join(hints)
    return note


class _DisabledTargetError(_ArgError):
    """First tap on an element the accessibility tree marks enabled:false."""


def _keep_vertical_swipe_above_keyboard(
    y1: int, y2: int, ui_tree: Any, width: int, height: int
) -> tuple[int, int]:
    """Moves a vertical scroll off an open soft keyboard.

    A swipe that crosses the keyboard is read as glide typing (run 7e7a8f39:
    every scroll appended "Hi" to the focused Name field). The swipe keeps its
    direction and length ratio inside the band above the keyboard.
    """
    if y1 == y2 or not isinstance(ui_tree, list) or not ui_tree:
        return y1, y2
    try:
        from artemis.utils.visualization import _keyboard_window_info

        _, kb_box = _keyboard_window_info(ui_tree, width, height)
    except Exception:
        return y1, y2
    if not kb_box:
        return y1, y2
    kb_top = int(kb_box[1])
    if max(y1, y2) < kb_top:
        return y1, y2
    band_top = int(height * 0.12)
    band_bottom = kb_top - int(height * 0.02)
    if band_bottom - band_top < int(height * 0.08):
        return y1, y2
    low = band_top + int((band_bottom - band_top) * 0.15)
    high = band_bottom - int((band_bottom - band_top) * 0.10)
    return (high, low) if y1 > y2 else (low, high)


def _snap_corner_to_center(
    point: list[int], elements: list[dict[str, Any]] | None, width: int, height: int
) -> list[int] | None:
    """The center of the listed element whose bounds' top-left corner ``point`` copies.

    The compact list prints bounds as ``left,top,right,bottom``; models sometimes
    tap ``[left, top]`` (the element's very corner, often outside its hit area).
    Only an exact copy (within 2 units on the 0-1000 grid) is moved.
    """
    if not elements or width <= 0 or height <= 0:
        return None
    best: tuple[float, list[int]] | None = None
    for el in elements:
        if not isinstance(el, dict) or el.get("is_keyboard"):
            continue
        b = el.get("bounds")
        if not (isinstance(b, (list, tuple)) and len(b) == 4):
            continue
        left = round(b[0] * 1000 / width)
        top = round(b[1] * 1000 / height)
        if abs(point[0] - left) <= 2 and abs(point[1] - top) <= 2:
            # A container can share its top-left corner with a control inside
            # it: the smallest element is the one the model was reading.
            area = float(max(1, (b[2] - b[0]) * (b[3] - b[1])))
            center = [round((b[0] + b[2]) / 2 * 1000 / width), round((b[1] + b[3]) / 2 * 1000 / height)]
            if best is None or area < best[0]:
                best = (area, center)
    if best is None or best[1] == point:
        return None
    return best[1]


class McpActionExecutor(CommitmentGateMixin):
    """Routes agent tool calls through the unified action MCP session."""

    def __init__(
        self,
        ctx: ArtemisContext,
        controller: UnifiedMobileController | None = None,
        actuator: AdbActuator | None = None,
        agent_name: str = "validator",
    ):
        self.ctx = ctx
        self.actuator = actuator or getattr(ctx, "actuator", None) or AdbActuator(ctx, controller)
        self.controller = self.actuator.controller
        # Identifies the calling agent / profile to the Explorer tier resolver
        # (``explorer.flash_mode`` vs ``explorer.pro_mode``); the agent itself
        # never sees or chooses the tier.
        self.agent_name = agent_name
        self._session: ActionSession | None = None
        self._last_point_action: dict[str, Any] | None = None
        self._ineffective_taps: list[dict[str, Any]] = []
        # Values typed by input_text in this run: never overwritten by a typing
        # aimed at a point that is not a field (L-029).
        self._typed_values: list[str] = []
        # Unfixed input_text value mismatches (L-051): field_key -> {actual, expected, label}.
        self._unfixed_typed_mismatches: dict[str, dict[str, str]] = {}
        # Normalized actual text seen on prior mismatch per field (L-055).
        self._typed_mismatch_history: dict[str, str] = {}
        # One-shot guard armed after workflow reaches end screen (L-039).
        self._workflow_end_guard: dict[str, Any] | None = None
        self._last_elements_signature: str | None = None
        self._last_image_hash: str | None = None
        # Observed scroll boundary after a blocked directional swipe: (edge, elements_sig) (L-060).
        self._scroll_edge_hint: tuple[str, str] | None = None
        # True only on a freshly opened page before any swipe has run (tight L-073).
        self._fresh_screen_unscrolled: bool = True
        # dHash distance at or below which two screenshots count as the same
        # screen (calibrated in memory.transcript.similarity_max_distance:
        # same screen <=4, different screens >=7), so a clock tick or a
        # blinking cursor does not register as a screen change.
        self._same_screen_max_distance = 5
        try:
            from artemis.config import load_agent_config

            self._same_screen_max_distance = int(
                load_agent_config().memory.transcript.similarity_max_distance
            )
        except Exception as exc:
            logger.debug(f"Similarity distance config unavailable; using 5: {exc}")

    # Within ~2% of the screen (0-1000 scale), two taps aim at the same control.
    _SAME_POINT_SQ_DIST = 400

    @classmethod
    def _same_point(cls, a: Any, b: Any) -> bool:
        if not a or not b:
            return False
        dx = a[0] - b[0]
        dy = a[1] - b[1]
        return dx * dx + dy * dy <= cls._SAME_POINT_SQ_DIST

    def _note_interaction(
        self,
        raw_name: str,
        target_coordinates: Any,
        *,
        target_sequence: list[list[int]] | None = None,
    ) -> None:
        """Forgets ineffective taps that another interaction may have fixed.

        A tap that did nothing (a submit with a required option unset) becomes
        legitimate again once anything else on the screen was touched: an
        option picked, a field typed into, a toggle flipped, a scroll. Waits do
        not touch the screen, so they keep the memory. A custom-drawn option
        may change too little for the screen signature to notice, so the guard
        must not rely on seeing that change: any other interaction clears it.
        """
        if raw_name.startswith("wait"):
            return
        pts = list(target_sequence) if target_sequence else ([target_coordinates] if target_coordinates else [])
        if not pts:
            self._ineffective_taps = []
            return
        self._ineffective_taps = [
            e for e in self._ineffective_taps
            if any(self._same_point(e.get("target_coordinates"), pt) for pt in pts)
        ]

    def _check_disabled_target(
        self,
        raw_name: str,
        target_coordinates: Any,
        state: Any,
        index_elements: list[dict[str, Any]] | None,
    ) -> None:
        """Raises _DisabledTargetError on the first tap at a disabled element."""
        if raw_name not in ("click", "long_press"):
            return
        elements = self._index_elements(state, index_elements)
        width, height = self._screen_size()
        disabled_el = _disabled_element_at(elements, target_coordinates, width, height)
        if disabled_el is None:
            return
        sig = self._elements_signature(elements)
        warned = getattr(self, "_disabled_warned", None)
        if warned is None:
            warned = self._disabled_warned = []
        for entry in warned:
            if entry["sig"] == sig and self._same_point(entry["point"], target_coordinates):
                return  # second try on the same screen: let the device decide
        warned.append({"sig": sig, "point": list(target_coordinates)})
        del warned[:-10]
        raise _DisabledTargetError(
            f"Tap not sent: {_locked_element_note(elements, disabled_el)}."
            " Meet that condition first; the element becomes tappable when the list shows"
            " it without enabled:false. If you are sure it should respond, repeat the same tap."
        )

    def _check_edge_peek_target(
        self,
        raw_name: str,
        target_coordinates: Any,
        state: Any,
        index_elements: list[dict[str, Any]] | None,
    ) -> None:
        """Refuses the first tap on a pixel-only row cut by the bottom screen edge
        of a scrollable screen: scrolling brings it up into the tappable area."""
        if raw_name not in ("click", "long_press"):
            return
        if getattr(state, "screen_scrollable", None) is False:
            return
        elements = self._index_elements(state, index_elements)
        width, height = self._screen_size()
        el = _edge_peek_element_at(elements, target_coordinates, width, height)
        if el is None:
            return
        sig = self._elements_signature(elements)
        warned = getattr(self, "_edge_peek_warned", None)
        if warned is None:
            warned = self._edge_peek_warned = []
        for entry in warned:
            if entry["sig"] == sig and self._same_point(entry["point"], target_coordinates):
                return
        warned.append({"sig": sig, "point": list(target_coordinates)})
        del warned[:-10]
        label = _element_label(el)
        who = f"'{label}'" if label else "the target"
        raise _DisabledTargetError(
            f"Tap not sent: {who} is cut off at the bottom edge of the screen (read from"
            " pixels only, under the system navigation bar), where a tap does not reach it."
            " Scroll down (direction='down') to bring it higher, then tap its new index."
        )

    def _check_scroll_on_fixed_screen(
        self,
        args: dict[str, Any],
        state: Any,
        index_elements: list[dict[str, Any]] | None,
    ) -> None:
        """Refuses the first directional scroll on a screen with nothing scrollable.

        ``direction`` scrolls page content (L-076); on a fixed screen such as a
        launcher home page a scroll 'up' moves the finger down and opens the
        notification shade (run 48564f66: 8 wasted turns). The model is told how
        to do what it most likely wanted; the same call repeated goes through.
        """
        if args.get("start") or args.get("end") or args.get("target"):
            return
        direction = args.get("direction") or args.get("gesture")
        if not isinstance(direction, str) or not direction.strip():
            return
        vertical = direction.strip().lower() in ("up", "down")
        # A launcher's page strip is a (horizontal) scroll container, so since
        # L-085 keeps untitled containers the home screen reads as scrollable:
        # vertical scrolls there are still checked (run e04c6934 opened the
        # notification shade 4 times). Sideways ones only when nothing scrolls.
        if not vertical and getattr(state, "screen_scrollable", None) is not False:
            return
        # Only the launcher: an app screen reported "fixed" may still scroll (a
        # Compose form, run b7d37ee7, was held back from reaching its Phone field).
        if not self._foreground_is_home_launcher():
            return
        sig = self._elements_signature(self._index_elements(state, index_elements))
        key = (sig, direction.strip().lower())
        warned = getattr(self, "_fixed_scroll_warned", None)
        if warned is None:
            warned = self._fixed_scroll_warned = []
        if key in warned:
            return
        warned.append(key)
        del warned[:-10]
        raise _ArgError(
            f"Scroll not sent: this is the home screen, which does not scroll that way, so"
            f" scrolling {direction.strip().lower()} cannot reveal anything (it would open the"
            " notification shade instead). To open an app use"
            " manage_app(action='launch'); for a gesture named by the finger movement (e.g."
            " open the app drawer) use swipe with start/end coordinates. Repeat the same"
            " call to send it anyway."
        )

    def _foreground_is_home_launcher(self) -> bool:
        """True when the foreground app is the device's default HOME activity.

        Resolved from the standard HOME intent (cached), never a package list;
        False whenever either side cannot be read.
        """
        try:
            from third_party.mobile_use.controllers.platform_specific_commands_controller import (
                get_adb_device,
                get_current_foreground_package,
            )

            home = getattr(self, "_home_package", None)
            if home is None:
                home = ""
                device = get_adb_device(self.ctx)
                if device is not None:
                    out = str(
                        device.shell(
                            "cmd package resolve-activity --brief"
                            " -a android.intent.action.MAIN -c android.intent.category.HOME"
                        )
                    )
                    for line in reversed(out.strip().splitlines()):
                        if "/" in line:
                            home = line.split("/", 1)[0].strip()
                            break
                self._home_package = home
            if not home:
                return False
            return get_current_foreground_package(self.ctx) == home
        except Exception:
            return False

    def _is_known_ineffective_tap(
        self,
        target_coordinates: Any,
        raw_name: str | None = None,
        *,
        target_sequence: list[list[int]] | None = None,
    ) -> bool:
        """True when this point (or every point of a sequence) already had no effect.

        "Current screen" needs the element signature AND (when both exist) the
        image hash to match: the 64-bit image hash alone cannot see a small
        change such as a selected option or a red outline turning green.
        """
        screen_sig = self._last_elements_signature
        if not screen_sig:
            return False
        screen_h = self._last_image_hash
        allowed_sources = (
            {"input_text"}
            if raw_name == "input_text"
            else {"click", "long_press", "click_sequence"}
        )

        def _point_ineffective(pt: Any) -> bool:
            if not pt:
                return False
            for entry in self._ineffective_taps:
                if entry.get("sig") != screen_sig:
                    continue
                eraw = entry.get("raw_name")
                if raw_name and eraw and eraw not in allowed_sources:
                    continue
                if screen_h and entry.get("hash"):
                    dist = hamming_distance_hex(screen_h, entry["hash"])
                    if dist is None or dist > self._same_screen_max_distance:
                        continue
                if self._same_point(entry.get("target_coordinates"), pt):
                    return True
            return False

        if raw_name == "click_sequence":
            return bool(target_sequence) and all(_point_ineffective(pt) for pt in target_sequence)
        return _point_ineffective(target_coordinates)

    def record_observation(self, elements: list[dict[str, Any]] | None, image_bytes: bytes | None) -> None:
        """Re-bases the screen-change baseline on an observation taken outside
        the executor (runner fallback capture, burst abort, scroll probe), so
        the next "screen unchanged" check compares against the screen the
        model actually saw last. Also clears the repeated-tap guard: the
        screen it was judged against is no longer the baseline."""
        self._last_elements_signature = self._elements_signature(elements)
        image_hash = dhash_hex(image_bytes) if image_bytes else None
        if image_hash:
            self._last_image_hash = image_hash
        self._last_point_action = None
        self._acted_unobserved = False

    @staticmethod
    def _elements_signature(elements: list[dict[str, Any]] | None) -> str:
        if not elements:
            return ""
        # Text read by OCR (virtual OCR rows, OCR-labelled icons) varies between two
        # captures of the same pixels ("Use location" -> "Usellocation"), so it is
        # left out: an OCR-only screen then compares by its image hash alone
        # instead of looking changed after every no-effect tap (run 400d4495).
        parts = [
            (
                f"ocr:{el.get('checked')}:{el.get('selected')}"
                if el.get("is_ocr") or el.get("ocr_virtual")
                else f"{'' if el.get('ocr_label') else el.get('text')}:{el.get('center')}:"
                f"{el.get('checked')}:{el.get('selected')}:{el.get('error')}:"
                # A control becoming enabled/disabled is a real effect (run aab8ace4:
                # turning a master toggle off unlocked another row, pixels barely moved).
                f"{str(el.get('enabled', '')).strip().lower()}"
            )
            for el in elements
        ]
        return hashlib.md5("|".join(parts).encode("utf-8")).hexdigest()

    @staticmethod
    def _only_digits_ticked(
        pre: list[dict[str, Any]] | None, post: list[dict[str, Any]] | None
    ) -> bool:
        """True when every element kept its place and only digits in texts changed (L-101).

        A countdown or clock drawn inside the app ("14:32" -> "14:21") changes the
        tree on every capture; after a swipe that moved nothing it must not read
        as "the page scrolled". Used for swipes only: a tap that changes a number
        (quantity +1) is a real effect.
        """
        def _xml(els):
            return [e for e in els or () if isinstance(e, dict) and not (e.get("is_ocr") or e.get("ocr_virtual"))]

        pre_x, post_x = _xml(pre), _xml(post)
        if not pre_x or len(pre_x) != len(post_x):
            return False
        changed = False
        for a, b in zip(pre_x, post_x):
            ba, bb = list(a.get("bounds") or ()), list(b.get("bounds") or ())
            if len(ba) != 4 or len(bb) != 4:
                if ba != bb:
                    return False
            ta, tb = str(a.get("text") or ""), str(b.get("text") or "")
            if ta == tb:
                if ba != bb:
                    return False
                continue
            if re.sub(r"\d", "#", ta) != re.sub(r"\d", "#", tb):
                return False
            # Same row; the width may follow the digits' glyphs.
            if len(ba) == 4 and (abs(ba[1] - bb[1]) > 3 or abs(ba[3] - bb[3]) > 3
                                 or abs((ba[0] + ba[2]) - (bb[0] + bb[2])) > 80):
                return False
            changed = True
        return changed

    _FORM_NAV_OR_CONFIRM_KEYS = frozenset({"ENTER", "66", "TAB", "61", "DPAD_DOWN", "20"})

    @staticmethod
    def _normalized_press_key(args: dict[str, Any] | None) -> str:
        raw = str((args or {}).get("key") or (args or {}).get("keycode") or "").strip().upper()
        return raw.removeprefix("KEYCODE_")

    @classmethod
    def _unchanged_feedback_suffix(
        cls,
        raw_name: str,
        args: dict[str, Any] | None,
        obs: Any,
        target_semantics: dict[str, Any] | None = None,
    ) -> str:
        """Returns the unchanged-screen suffix, with a two-way form/search hint when
        a navigation/confirm key has no visible effect while the keyboard is open."""
        if raw_name in ("click", "long_press") and (target_semantics or {}).get("target_is_keyboard"):
            # A soft-keyboard key tapped by index did nothing (run d84de85b: the
            # IME's check-mark key tapped 4 times while the app's own button for
            # the next step was listed above the keyboard).
            return (
                " (no visible change; this keyboard key did nothing here — use the app's own"
                " listed control for the next step, or close the keyboard with press_key BACK;"
                " do not tap this key again)"
            )
        if (
            raw_name == "press_key"
            and cls._normalized_press_key(args) in cls._FORM_NAV_OR_CONFIRM_KEYS
            and getattr(obs, "hierarchy_ok", False)
            and any(isinstance(el, dict) and el.get("is_keyboard") for el in (getattr(obs, "elements", None) or ()))
        ):
            return (
                " (no visible change; key had no effect here — if waiting for search"
                " results, wait briefly; if moving to another field on a form, close the"
                " keyboard (press_key BACK or its close key) and scroll instead of"
                " repeating this key)"
            )
        return " (no visible change)"

    def _determine_settle_ms(
        self, raw_name: str, args: dict[str, Any], target_semantics: dict[str, Any]
    ) -> int:
        if raw_name == "manage_app":
            return 1500
        if raw_name == "press_key":
            if self._normalized_press_key(args) in ("ENTER", "66", "SEARCH", "84"):
                return 1000
        if raw_name in ("click", "long_press") and "edittext" in str(
            (target_semantics or {}).get("target_class") or ""
        ).lower():
            # Focusing a text field slides the keyboard in; observing mid-animation
            # gave pixels with keys but a tree without them, and OCR listed the
            # keys as app elements (run 9d3867b1: "WE", "OP", "RIT").
            return 900
        return 400

    @property
    def action_tool_names(self) -> frozenset[str]:
        """Device actions plus backend extension names -- the dynamic dispatch set."""
        return (REQUIRED_ACTIONS | OPTIONAL_ACTIONS) | {e.name for e in self.actuator.extensions()}

    async def _session_or_start(self) -> ActionSession:
        if self._session is None or not self._session.started:
            self._session = await get_action_session(self.ctx, actuator=self.actuator)
        return self._session

    # --- Public entry ----------------------------------------------------------------

    async def execute(
        self,
        name: str,
        args: dict[str, Any],
        tool_call_id: str,
        state: Any,
        *,
        index_elements: list[dict[str, Any]] | None = None,
        skip_observe: bool = False,
    ) -> ToolExecutionResult:
        """Executes the named tool and wraps the outcome for the calling agent.

        ``index_elements`` is the element list an index target (``click(3)``)
        resolves against; ``None`` means ``state.indexed_elements`` at call
        time. A multi-action turn passes the list from the observation the
        model decided on, so its later indices are not resolved against the
        list refreshed by its earlier actions (``state.indexed_elements`` is
        still refreshed after every action: it is what the next observation
        shows).
        """
        raw_name = name.split(":")[-1] if ":" in name else name

        if raw_name in AGENT_TOOL_NAMES:
            return await self._execute_agent_tool(raw_name, name, args, tool_call_id, state)

        if raw_name in self.action_tool_names:
            was_fresh = bool(getattr(self, "_fresh_screen_unscrolled", False))
            result = await self._execute_device_action(
                raw_name,
                name,
                args,
                tool_call_id,
                state,
                index_elements=index_elements,
                skip_observe=skip_observe,
            )
            if self._is_fresh_top_noop_swipe(raw_name, args, result, skip_observe, was_fresh):
                result = await self._reverse_top_edge_swipe(
                    name, args, tool_call_id, state, result
                )
            return result

        return ToolExecutionResult(
            tool_call_id=tool_call_id,
            tool_name=name,
            status="error",
            text_summary=f"Error: Tool '{name}' not supported.",
        )

    def _is_fresh_top_noop_swipe(
        self,
        raw_name: str,
        args: dict[str, Any],
        result: ToolExecutionResult,
        skip_observe: bool,
        was_fresh: bool,
    ) -> bool:
        """Tight L-073: only when a freshly opened page (no prior swipe on it)
        received swipe(direction='up') without custom coordinates and did not
        move even after the mid-container retry."""
        if not was_fresh or raw_name != "swipe" or skip_observe:
            return False
        if str(args.get("direction") or args.get("gesture") or "").strip().lower() != "up":
            return False
        if args.get("start") or args.get("end"):
            return False
        summary = result.text_summary or ""
        return bool(
            result.status == "success"
            and (result.metadata or {}).get("screen_unchanged") is True
            and "did not move when swiped" in summary
        )

    async def _reverse_top_edge_swipe(
        self,
        name: str,
        args: dict[str, Any],
        tool_call_id: str,
        state: Any,
        first: ToolExecutionResult,
    ) -> ToolExecutionResult:
        reversed_args = dict(args)
        reversed_args.pop("gesture", None)
        reversed_args["direction"] = "down"
        second = await self._execute_device_action(
            "swipe", name, reversed_args, tool_call_id, state
        )
        if second.status != "success":
            return first
        tried = (first.metadata or {}).get("tried_swipe_starts") or []
        if len(tried) >= 2:
            where = f"[{tried[0][0]},{tried[0][1]}] or [{tried[1][0]},{tried[1][1]}]"
        elif len(tried) == 1:
            where = f"[{tried[0][0]},{tried[0][1]}]"
        else:
            where = "the default area"
        note = (
            f"This page was just opened and did not move up from {where}, "
            "so it is at its top: scrolled down instead. "
        )
        return second.model_copy(update={"text_summary": note + (second.text_summary or "")})

    # --- Device actions --------------------------------------------------------------

    async def _execute_device_action(
        self,
        raw_name: str,
        name: str,
        args: dict[str, Any],
        tool_call_id: str,
        state: Any,
        *,
        index_elements: list[dict[str, Any]] | None = None,
        skip_observe: bool = False,
    ) -> ToolExecutionResult:
        span = TraceSpan(name=raw_name, trace_type="action", ctx=self.ctx)
        span.payload = {"args": args}

        message = ""
        res: ActionResult | None = None
        img_bytes: bytes | None = None
        shot_path: str | None = None
        xml_list: str | None = None
        target_semantics: dict[str, Any] = {}
        target_coordinates: list[int] | None = None
        target_sequence: list[list[int]] | None = None
        action_s: float | None = None
        observe_s: float | None = None
        observe_detail: list[dict[str, Any]] = []
        device_offline = False
        ineffective_tap = False
        screen_unchanged = False
        tried_swipe_starts: list[list[int]] = []
        commitment_blocked = False
        recovered_screen_changed = False
        recovered_pre_observation: dict[str, Any] | None = None
        typed_value_mismatch: dict[str, str] | None = None
        with span:
            try:
                session = await self._session_or_start()
                if raw_name in _POINT_TARGET_ACTIONS and args.get("target_text"):
                    target_clean = str(args.get("target_text")).strip()
                    if not target_clean:
                        raise _ArgError(f"Error during {raw_name}: target_text cannot be empty.")

                    # target_text always resolves against the live screen, never
                    # against the turn's snapshot: an earlier action in the burst
                    # may have changed the screen, and the same text at its old
                    # position would be tapped on the new screen. Poll up to 3s
                    # for the text; if it never shows up, resolve against the last
                    # live observation so the Anchor Guard reports "not found".
                    last_live_elements: list[dict[str, Any]] | None = None
                    if session is not None and hasattr(session, "observe"):
                        from artemis.utils.screen_diff import find_matching_text_elements

                        deadline = time.monotonic() + 3.0
                        while True:
                            try:
                                obs = await session.observe(settle_ms=0, persist=False)
                                if (
                                    obs
                                    and obs.ok
                                    and obs.hierarchy_ok
                                    and isinstance(obs.elements, list)
                                ):
                                    last_live_elements = obs.elements
                                    width, height = self._screen_size()
                                    if obs.elements and find_matching_text_elements(
                                        obs.elements, target_clean, width=width, height=height
                                    ):
                                        break
                            except Exception as e:
                                logger.debug(f"Error observing fresh screen for target_text: {e}")
                            if time.monotonic() >= deadline:
                                break
                            await asyncio.sleep(0.3)

                    if last_live_elements is None:
                        raise _ArgError(
                            f"Anchor Guard: could not observe the live screen to resolve "
                            f"target_text '{target_clean}'. Aborting chain to request a fresh AI observation."
                        )
                    index_elements = last_live_elements
                    if state is not None:
                        state.indexed_elements = last_live_elements
                        state.indexed_points = [
                            el["center"] for el in last_live_elements if el.get("center")
                        ]

                if raw_name == "swipe":
                    self._check_scroll_on_fixed_screen(args, state, index_elements)
                wire_name, wire_args, finalize, target_semantics = self._translate(
                    raw_name, args, state, index_elements=index_elements
                )
                target_coordinates = wire_args.get("target") if raw_name in _POINT_TARGET_ACTIONS else None
                if raw_name == "click_sequence" and isinstance(wire_args.get("sequence"), list):
                    target_sequence = [
                        [int(p[0]), int(p[1])]
                        for p in wire_args["sequence"]
                        if isinstance(p, (list, tuple)) and len(p) >= 2
                    ] or None
                self._check_workflow_end_guard(
                    raw_name, wire_args, target_semantics, target_coordinates
                )
                if raw_name in _POINT_TARGET_ACTIONS:
                    # The normalized point the action was sent to: the recorded
                    # coordinates of an index target (the model named an index,
                    # not a point).
                    if (
                        raw_name == "input_text"
                        and target_coordinates
                        and self.agent_name == "flash"
                    ):
                        non_field_err = self._non_input_target_error(
                            args, target_coordinates, state, index_elements
                        )
                        if non_field_err is not None and "hidden under the keyboard" in non_field_err:
                            # tapping the label would leave the focus in the previous field: never type there
                            raise _ArgError(non_field_err)
                        if non_field_err is not None:
                            # L-093: a search "bar" drawn as text/button opens the real
                            # field when tapped. Tap it once, then type into the field
                            # that took focus, instead of refusing and costing a turn.
                            opened = await self._open_input_from_entry(
                                args, session, state, target_coordinates, index_elements
                            )
                            if opened is None:
                                raise _ArgError(non_field_err)
                            recovered_screen_changed = True
                            op_obs = opened.get("obs")
                            if op_obs is not None and getattr(op_obs, "ok", False):
                                shot_path = getattr(op_obs, "screenshot_path", None) or shot_path
                                xml_list = getattr(op_obs, "elements_text", None) or xml_list
                                if opened.get("obs_bytes") is not None:
                                    img_bytes = opened["obs_bytes"]
                            if not opened.get("recovered"):
                                raise _ArgError(
                                    f"input_text: {opened['entry']} is not an input field. It was "
                                    "tapped once to open one, but no input field took focus, so "
                                    "nothing was typed. Look at the new screen and pick its input field."
                                )
                            target_coordinates = opened["point"]
                            if target_coordinates is None:
                                wire_args.pop("target", None)  # keyboard open: type into focus
                            else:
                                wire_args["target"] = target_coordinates
                            target_semantics = {
                                **opened["semantics"],
                                "opened_by_tap": opened["entry"],
                            }
                            recovered_pre_observation = opened.get("pre_observation")
                        other = (
                            self._input_would_go_elsewhere(target_coordinates)
                            if target_coordinates
                            else None
                        )
                        if other is not None:
                            recovery = await self._recover_keyboard_hidden_field(
                                args, session, state, index_elements=index_elements
                            )
                            if recovery is not None:
                                recovered_screen_changed = bool(recovery.get("screen_changed"))
                                rec_obs = recovery.get("obs")
                                if rec_obs is not None and getattr(rec_obs, "ok", False):
                                    shot_path = getattr(rec_obs, "screenshot_path", None) or shot_path
                                    xml_list = getattr(rec_obs, "elements_text", None) or xml_list
                                    if recovery.get("obs_bytes") is not None:
                                        img_bytes = recovery["obs_bytes"]
                                if recovery.get("recovered"):
                                    target_coordinates = recovery["point"]
                                    wire_args["target"] = target_coordinates
                                    target_semantics = recovery["semantics"]
                                    recovered_pre_observation = recovery.get("pre_observation")
                                else:
                                    desc_hint = recovery.get("hint_or_label") or recovery.get("unique_rid") or "the target field"
                                    raise _ArgError(
                                        f"input_text refused: hid the keyboard with BACK, but field"
                                        f" {desc_hint!r} is still not uniquely visible on the current"
                                        f" screen (typing would go into focused field {other!r})."
                                        f" Scroll to reveal the field and use its new index."
                                    )
                            else:
                                raise _ArgError(
                                    f"input_text refused: {target_coordinates} is not on an input field of"
                                    f" the current screen (it may be hidden by the keyboard or come from an"
                                    f" older element list), so the text would go into the focused field"
                                    f" {other!r} and could overwrite it. Use the index of the field from the"
                                    f" current list, or hide the keyboard / scroll to show the field first."
                                )
                        clash = (
                            self._input_overwrites_typed_field(
                                target_coordinates, str(args.get("text") or "")
                            )
                            if target_coordinates
                            else None
                        )
                        if clash is not None and args.get("clear_exist") is False and self._append_is_in_goal(
                            clash[1], str(args.get("text") or "")
                        ):
                            # Intentional append: held value + new text is what the task asks for (L-056).
                            clash = None
                        if clash is not None:
                            field_name, prev_val = clash
                            raise _ArgError(
                                f"input_text refused: field {field_name!r} already holds {prev_val!r}"
                                " typed earlier in this run, and the new text is not editing that value."
                                " To fill a different field, pass that field's index from the element list"
                                " (hide the keyboard or scroll first if it is not shown). To change this"
                                " field's value, type the whole new value with clear_exist=true."
                            )
                    if raw_name == "input_text" and not target_coordinates and self.agent_name == "flash":
                        other = self._input_would_go_elsewhere(None)
                        if other is not None:
                            raise _ArgError(
                                f"input_text refused: no field was given, so the text would go into the"
                                f" focused field {other!r}, which already holds a value typed earlier in"
                                f" this run, and would overwrite it. Pass the index of the field to fill"
                                f" (hide the keyboard / scroll first if it is not listed)."
                            )
                    if target_coordinates:
                        # 1. Immediate consecutive repeated tap check
                        if self._last_point_action:
                            last_coords = self._last_point_action.get("target_coordinates")
                            last_unchanged = self._last_point_action.get("screen_unchanged", False)
                            # Typing into a field just tapped is not a repeat of the tap
                            # (run 9d3867b1 rejected input_text after a click on the field).
                            prev_raw = self._last_point_action.get("raw_name")
                            same_kind = (
                                prev_raw == raw_name
                                or (raw_name in ("click", "long_press") and prev_raw in ("click", "long_press", "click_sequence"))
                            )
                            prev_pts = [last_coords] if last_coords else list(self._last_point_action.get("sequence") or [])
                            if prev_pts and last_unchanged and same_kind:
                                if any(self._same_point(target_coordinates, pv) for pv in prev_pts):
                                    raise _RepeatedTapError(
                                        f"Repeated tap rejected: Point {target_coordinates} was already tapped in the "
                                        f"previous step and did not change the screen. If you are confirming a form, "
                                        f"please check if there is an unselected option, required field, or validation notice on screen."
                                    )

                        # 2. Pure-repetition check: the same point was already tapped on
                        # this exact screen with no effect, and nothing was interacted
                        # with since (waits do not count). See _note_interaction.
                        if self._is_known_ineffective_tap(target_coordinates, raw_name):
                            raise _RepeatedTapError(
                                f"Repeated tap rejected: Point {target_coordinates} was already tapped on this "
                                f"screen and did not change anything, and nothing else was changed since. "
                                f"Inspect the screen for an unselected required option, a disabled control, "
                                f"a validation notice or content below the fold before trying again."
                            )

                        # 3. Locked-target guard: the element under the point is
                        # enabled:false in the list the model saw. The first tap is not
                        # sent (it cannot work and costs a settle + observe); the model
                        # gets where the unlocking condition may be. The same tap on the
                        # same list goes through, in case the app marks it wrongly.
                        self._check_disabled_target(
                            raw_name, target_coordinates, state, index_elements
                        )
                        self._check_edge_peek_target(
                            raw_name, target_coordinates, state, index_elements
                        )
                if raw_name == "click_sequence" and target_sequence:
                    if self._last_point_action and self._last_point_action.get("screen_unchanged", False):
                        prev_raw = self._last_point_action.get("raw_name")
                        prev_seq = self._last_point_action.get("sequence") or (
                            [self._last_point_action["target_coordinates"]]
                            if self._last_point_action.get("target_coordinates")
                            else []
                        )
                        if (
                            prev_raw in ("click", "long_press", "click_sequence")
                            and prev_seq
                            and all(any(self._same_point(pt, pv) for pv in prev_seq) for pt in target_sequence)
                        ):
                            raise _RepeatedTapError(
                                f"Repeated tap rejected: Sequence {target_sequence} already tapped points "
                                "that had no effect on the previous step."
                            )
                    if self._is_known_ineffective_tap(None, "click_sequence", target_sequence=target_sequence):
                        raise _RepeatedTapError(
                            f"Repeated tap rejected: Every point in sequence {target_sequence} was already "
                            "tapped on this screen without effect, and nothing else changed since."
                        )
                judged_targets = None
                if self._commitment_gate_armed():
                    block_points: list[Any] = []
                    if raw_name in _POINT_TARGET_ACTIONS and wire_args.get("target"):
                        block_points = [wire_args.get("target")]
                    elif raw_name == "click_sequence":
                        block_points = list(wire_args.get("sequence") or [])
                    judged_targets = await self._guard_commitment_action(
                        session, raw_name, args, block_points, state, index_elements
                    )
                extension = raw_name not in (REQUIRED_ACTIONS | OPTIONAL_ACTIONS)
                pre_input_field = (
                    self._locate_live_target_field(target_coordinates, target_semantics)
                    if raw_name == "input_text"
                    else None
                )
                pre_swipe_elements = (
                    list(self._index_elements(state, index_elements) or [])
                    if raw_name == "swipe"
                    else []
                )
                pre_action_labels = (
                    {
                        str(el.get("text") or "").strip()
                        for el in (self._index_elements(state, index_elements) or [])
                        if isinstance(el, dict) and str(el.get("text") or "").strip()
                    }
                    if raw_name in ("click", "input_text") and not getattr(self, "_fresh_screen_unscrolled", True)
                    else None
                )
                pre_swipe_direction = (
                    str(args.get("direction") or "").strip().lower()
                    if raw_name == "swipe"
                    else ""
                )
                pre_input_text = ""
                if pre_input_field is not None:
                    raw_pre_text = str(pre_input_field.get("text") or "").strip()
                    raw_pre_hint = str(pre_input_field.get("hint") or "").strip()
                    if raw_pre_text and not (raw_pre_hint and raw_pre_text.casefold() == raw_pre_hint.casefold()):
                        pre_input_text = raw_pre_text

                # Last thing before the device call: a page can finish loading, or an ad can open, while the
                # model or the safety judge is thinking (L-181).
                await ensure_target_in_place(
                    self, session, raw_name, target_coordinates, args.get("target"), state, index_elements,
                    judged_targets,
                    ordinary=raw_name in _POINT_TARGET_ACTIONS
                    and not args.get("target_text")
                    and not recovered_screen_changed
                    and not getattr(self, "applier_tap", False),
                )
                if not recovered_screen_changed:
                    await ensure_page_unmoved(self, session, raw_name, args)  # a swipe planned on a stale page (L-215)
                action_started = time.monotonic()
                if extension:
                    raw_result = await session.call_raw(wire_name, wire_args)
                    message = next(
                        (b.text for b in raw_result.content if getattr(b, "type", "") == "text"),
                        f"Extension tool '{raw_name}' completed.",
                    )
                    res = ActionResult.success(raw_name, message)
                else:
                    if raw_name == "click_sequence" and self._commitment_gate_armed() and len(wire_args["sequence"]) > 1:
                        res = await tap_checked_sequence(self, session, wire_name, wire_args, state, index_elements)
                    else:
                        res = await session.call(wire_name, wire_args)
                    if res.ok and target_semantics.get("snapped_from"):
                        res_note = (
                            f" Snapped from your estimate {target_semantics['snapped_from']}"
                            f" to the center of '{target_semantics.get('snapped_to_text')}'."
                        )
                        res = res.model_copy(update={"message": res.message + res_note})
                    if res.ok and target_semantics.get("label_retarget"):
                        res = res.model_copy(update={"message": "You aimed at a label line; typed into its"
                                                     f" input field {target_semantics['label_retarget']}. "
                                                     + res.message})
                    if res.ok and target_semantics.get("opened_by_tap"):
                        res = res.model_copy(
                            update={
                                "message": f"Tapped {target_semantics['opened_by_tap']} first: it opened "
                                "an input field, which took the text. " + res.message
                            }
                        )
                    message = finalize(res) if finalize else res.message
                action_s = time.monotonic() - action_started
                # a burst step without its own observation: the next step's baseline frame is out of date
                self._acted_unobserved = bool(skip_observe)
                if res.ok:
                    self._note_interaction(raw_name, target_coordinates, target_sequence=target_sequence)
                    if raw_name == "input_text":
                        self._note_typed_point(target_coordinates, str(args.get("text") or ""))
                        typed_value = str(args.get("text") or "").strip().casefold()
                        if typed_value:
                            if not hasattr(self, "_typed_values"):
                                self._typed_values = []
                            self._typed_values.append(typed_value)
                            del self._typed_values[:-20]
                if is_device_offline_result(res):
                    device_offline = True

                if (res.ok or self._observe_despite_failure(raw_name, res)) and not skip_observe:
                    observe_started = time.monotonic()
                    settle_ms = self._determine_settle_ms(raw_name, args, target_semantics)
                    settled = await self._wait_screen_settled(session, raw_name, args, settle_ms)
                    # a stable settle ended on two equal frames: its last one is the screen now
                    obs = await session.observe(
                        settle_ms=0 if settled else settle_ms,
                        **({"reuse_recent_frame": True} if settled and settled.get("stable") else {}),
                    )
                    observe_detail.append({"why": "post", **_timings(obs), **(settled or {})})
                    if is_device_offline_result(obs):
                        device_offline = True
                        if res.ok:
                            res = ActionResult.failure(
                                raw_name,
                                obs.message,
                                code=ActionCode.DEVICE_ERROR,
                                detail=obs.message,
                            )
                            message = obs.message
                    if obs.ok:
                        # A page still loading (skeleton bars) is observed again before the model sees it (L-215)
                        obs, loading_note = await wait_out_loading(
                            session,
                            obs,
                            legacy_check=raw_name in ("manage_app", "press_key") or settle_ms >= 1000,
                            observe_detail=observe_detail,
                            timings=_timings,
                        )
                        if loading_note and res.ok:
                            message = f"{message}{loading_note}"

                        shot_path = obs.screenshot_path
                        xml_list = obs.elements_text
                        if shot_path:
                            try:
                                img_bytes = Path(shot_path).read_bytes()
                            except Exception as read_err:
                                logger.warning(f"Failed to read observed screenshot: {read_err}")

                        # Screen unchanged calculation combining XML elements and image dHash (app-agnostic)
                        def _calc_unchanged(obs_res: Any, shot_data: bytes | None) -> tuple[bool, str, str | None]:
                            sig = self._elements_signature(obs_res.elements)
                            xml_same = bool(
                                self._last_elements_signature is not None and sig == self._last_elements_signature
                            )
                            img_same = True
                            img_h = dhash_hex(shot_data) if shot_data else None
                            dist = None
                            if self._last_image_hash and img_h:
                                dist = hamming_distance_hex(img_h, self._last_image_hash)
                                if dist is not None and dist > self._same_screen_max_distance:
                                    img_same = False
                            if (
                                not (xml_same and img_same)
                                and raw_name == "swipe"
                                and self._only_digits_ticked(pre_swipe_elements, obs_res.elements)
                                and (dist is None or dist <= 2 * self._same_screen_max_distance)
                            ):
                                # L-101: a countdown / clock inside the app ticked while
                                # nothing moved; the swipe itself had no effect.
                                return True, sig, img_h
                            if (
                                not (xml_same and img_same)
                                and raw_name == "swipe"
                                and pre_swipe_direction in ("up", "down")
                                and _content_held_still(
                                    pre_swipe_elements, obs_res.elements, obs_res.height or 0,
                                    # a video page that snapped back shows few texts and its picture keeps moving
                                    least=3 if getattr(self, "_held_drag", False) else 5,
                                )
                            ):
                                # L-201: an icon or a carousel changed, but no text of the page moved: the
                                # scroll did not happen (Grab run 17c78cf3 read two such swipes as "scrolled")
                                return True, sig, img_h
                            return (xml_same and img_same), sig, img_h

                        screen_unchanged, curr_sig, curr_hash = _calc_unchanged(obs, img_bytes)
                        if not screen_unchanged:
                            if raw_name == "swipe" and pre_swipe_direction in ("up", "down"):
                                self._scrolled_dirs = {*(getattr(self, "_scrolled_dirs", None) or ()),
                                                       pre_swipe_direction}
                            elif raw_name != "swipe":
                                self._scrolled_dirs = set()  # another page: what scrolled before says nothing
                                self._flick_pages = False
                        if raw_name == "swipe" and pre_swipe_direction in ("up", "down") and not screen_unchanged:
                            # what stood still while the page scrolled is drawn over it: later swipes start
                            # elsewhere (L-201, the Grab "GrabMore" pill)
                            self._still_zones = still_zones_after_scroll(
                                pre_swipe_elements, obs.elements, obs.height or 0, getattr(self, "_still_zones", None)
                            )

                        # Retry observation if screen is unchanged immediately after a tap (permits page transition / bottom sheet to finish animation)
                        already_waited = bool(
                            settled and settled.get("expects_change") and not settled.get("changed")
                        )
                        if raw_name in _POINT_TARGET_ACTIONS and screen_unchanged and not already_waited:
                            logger.info(
                                "Screen unchanged immediately after tap; waiting 800ms for potential page transition..."
                            )
                            retry_obs = await session.observe(settle_ms=800)
                            observe_detail.append({"why": "unchanged_retry", **_timings(retry_obs)})
                            if retry_obs.ok:
                                retry_shot = retry_obs.screenshot_path
                                retry_bytes = None
                                if retry_shot:
                                    try:
                                        retry_bytes = Path(retry_shot).read_bytes()
                                    except Exception:
                                        pass
                                retry_unchanged, retry_sig, retry_h = _calc_unchanged(retry_obs, retry_bytes)
                                if not retry_unchanged:
                                    logger.info("Screen transition detected after 800ms settle delay.")
                                    obs = retry_obs
                                    shot_path = retry_shot
                                    img_bytes = retry_bytes
                                    xml_list = obs.elements_text
                                    screen_unchanged = False
                                    curr_sig = retry_sig
                                    curr_hash = retry_h

                        tried_swipe_starts: list[list[int]] = []
                        if (
                            raw_name == "swipe"
                            and res.ok
                            and screen_unchanged
                            and obs.hierarchy_ok
                            # image-only mode reports no container (None): a second column is still worth one try
                            # (Grab run 17c78cf3 stopped after one swipe next to a floating button)
                            and obs.scrollable is not False
                            and pre_swipe_direction in ("up", "down")
                            and not args.get("start")
                            and not args.get("end")
                            and isinstance(wire_args.get("start"), (list, tuple))
                            and len(wire_args["start"]) == 2
                        ):
                            first_start = [int(wire_args["start"][0]), int(wire_args["start"][1])]
                            tried_swipe_starts.append(first_start)
                            _, retry_wire, _, _ = self._translate_swipe(
                                args,
                                state,
                                index_elements=index_elements,
                                retry_mid=True,
                                avoid_x=first_start[0],
                            )
                            retry_start = retry_wire.get("start")
                            if (
                                isinstance(retry_start, (list, tuple))
                                and len(retry_start) == 2
                                and [int(retry_start[0]), int(retry_start[1])] != first_start
                            ):
                                tried_swipe_starts.append([int(retry_start[0]), int(retry_start[1])])
                                logger.info(
                                    f"Swipe from {first_start} did not move scrollable screen; "
                                    f"retrying from mid-container {tried_swipe_starts[-1]}"
                                )
                                retry_res = await session.call("swipe", retry_wire)
                                if getattr(retry_res, "ok", False):
                                    retry_settled = await self._wait_screen_settled(
                                        session, raw_name, args, settle_ms
                                    )
                                    retry_obs = await session.observe(
                                        settle_ms=0 if retry_settled else settle_ms
                                    )
                                    observe_detail.append(
                                        {"why": "swipe_mid_retry", **_timings(retry_obs)}
                                    )
                                    if is_device_offline_result(retry_obs):
                                        device_offline = True
                                    elif retry_obs.ok:
                                        retry_shot = retry_obs.screenshot_path
                                        retry_bytes = None
                                        if retry_shot:
                                            try:
                                                retry_bytes = Path(retry_shot).read_bytes()
                                            except Exception:
                                                pass
                                        retry_unchanged, retry_sig, retry_h = _calc_unchanged(
                                            retry_obs, retry_bytes
                                        )
                                        obs = retry_obs
                                        shot_path = retry_shot
                                        img_bytes = retry_bytes
                                        xml_list = retry_obs.elements_text
                                        screen_unchanged = retry_unchanged
                                        curr_sig = retry_sig
                                        curr_hash = retry_h

                        if screen_unchanged:
                            element_errors = []
                            if obs.hierarchy_ok and obs.elements:
                                for el in obs.elements:
                                    err = el.get("error")
                                    if err:
                                        element_errors.append(str(err))
                            disabled_el = (
                                _disabled_element_at(
                                    obs.elements, target_coordinates, obs.width, obs.height
                                )
                                if raw_name in _POINT_TARGET_ACTIONS and obs.hierarchy_ok
                                else None
                            )
                            if element_errors:
                                message += f" (no visible change; element error: '{element_errors[0]}')"
                            elif disabled_el is not None:
                                message += (
                                    " (no visible change; "
                                    + _locked_element_note(obs.elements, disabled_el)
                                    + ")"
                                )
                            else:
                                message += self._unchanged_feedback_suffix(
                                    raw_name, args, obs, target_semantics
                                )

                        self._last_elements_signature = curr_sig
                        if curr_hash:
                            self._last_image_hash = curr_hash
                        if raw_name == "swipe":
                            self._fresh_screen_unscrolled = False
                        elif not screen_unchanged and raw_name == "manage_app":
                            self._fresh_screen_unscrolled = True
                        elif not screen_unchanged and raw_name == "press_key":
                            # BACK returns to a page Android restores at its old
                            # scroll position: never proof of the top (L-073).
                            self._fresh_screen_unscrolled = (
                                self._normalized_press_key(args) != "BACK"
                            )
                        elif not screen_unchanged and raw_name in ("click", "input_text"):
                            if pre_action_labels:
                                post_labels = {
                                    str(el.get("text") or "").strip()
                                    for el in (obs.elements or [])
                                    if isinstance(el, dict) and str(el.get("text") or "").strip()
                                }
                                if (len(pre_action_labels & post_labels) / len(pre_action_labels)) < 0.5:
                                    self._fresh_screen_unscrolled = True
                            else:
                                self._fresh_screen_unscrolled = True

                        if obs.hierarchy_ok:
                            state.indexed_points = [el["center"] for el in obs.elements]
                            state.indexed_elements = obs.elements
                            state.screen_scrollable = obs.scrollable
                            if raw_name == "swipe" and res.ok:
                                message = self._apply_swipe_outcome_feedback(
                                    base_message=finalize(res) if finalize else res.message,
                                    pre_elements=pre_swipe_elements,
                                    post_elements=obs.elements,
                                    direction=pre_swipe_direction,
                                    screen_unchanged=screen_unchanged,
                                    scrollable=obs.scrollable,
                                    curr_sig=curr_sig,
                                    tried_starts=tried_swipe_starts,
                                )
                                if pre_swipe_direction in ("up", "down") and not screen_unchanged:
                                    message += self._lost_rows_note(
                                        pre_swipe_elements, obs.elements, pre_swipe_direction, obs.height or 0,
                                        retried=len(tried_swipe_starts) >= 2,
                                    )
                            elif not screen_unchanged:
                                # The hint is tied to its screen signature; a new
                                # screen drops it. A no-change swipe on a screen with
                                # no container stays as evidence (L-085).
                                self._scroll_edge_hint = None
                            if raw_name == "input_text" and res.ok:
                                if self._svg_input_did_not_land(
                                    str(args.get("text") or ""),
                                    pre_elements=index_elements,
                                    post_elements=obs.elements,
                                    post_svg_text=obs.elements_text,
                                ):
                                    typed_req = str(args.get("text") or "").strip()
                                    if hasattr(self, "_typed_values") and typed_req.casefold() in self._typed_values:
                                        self._typed_values.remove(typed_req.casefold())
                                    try:
                                        from artemis.vision import caret

                                        hist = getattr(caret.sticky, "typed_history", None)
                                        if isinstance(hist, list) and typed_req in hist:
                                            hist.remove(typed_req)
                                    except Exception:  # pylint: disable=broad-exception-caught
                                        pass
                                    fail_msg = (
                                        f"input_text failed: '{typed_req}' did not appear on screen, no keyboard "
                                        "opened, and the page did not change — the tapped element is not an input "
                                        "field (or a sheet/overlay is covering the page). Close any covering sheet "
                                        "first or target a data-kind='input' field."
                                    )
                                    res = ActionResult.failure(
                                        raw_name, fail_msg, code=ActionCode.INVALID_ARGS
                                    )
                                    message = fail_msg
                            if raw_name == "input_text" and res.ok:
                                mismatch = self._typed_field_mismatch(
                                    target_coordinates,
                                    target_semantics,
                                    str(args.get("text") or ""),
                                    pre_text=pre_input_text,
                                    clear_exist=args.get("clear_exist"),
                                )
                                if mismatch is not None:
                                    verdict, actual_val, expected_val, field_key, field_label, is_pw = mismatch
                                    if verdict == "fail":
                                        typed_value_mismatch = {
                                            "actual": actual_val,
                                            "expected": expected_val,
                                        }
                                        if not hasattr(self, "_unfixed_typed_mismatches"):
                                            self._unfixed_typed_mismatches = {}
                                        self._unfixed_typed_mismatches[field_key] = {
                                            "actual": actual_val,
                                            "expected": expected_val,
                                            "label": field_label,
                                        }
                                        if not hasattr(self, "_typed_mismatch_history"):
                                            self._typed_mismatch_history = {}
                                        from artemis.workflow.targets import normalize_field_value

                                        self._typed_mismatch_history[field_key] = normalize_field_value(actual_val)
                                        clear_hint = (
                                            "Clear it (clear_exist=true) and type again, or explain why"
                                            f" {actual_val!r} is intended."
                                        )
                                        fail_msg = (
                                            f"input_text failed: password field holds {len(actual_val)} masked"
                                            f" characters, requested {expected_val}. {clear_hint}"
                                            if is_pw
                                            else f"input_text failed: field holds '{actual_val}', requested"
                                            f" '{expected_val}'. {clear_hint}"
                                        )
                                        res = ActionResult.failure(
                                            raw_name, fail_msg, code=ActionCode.INVALID_ARGS
                                        )
                                        message = fail_msg
                                    else:
                                        self._clear_fixed_typed_mismatch(
                                            target_coordinates,
                                            target_semantics,
                                            str(args.get("text") or ""),
                                        )
                                        note = (
                                            f" Note: field holds '{actual_val}'"
                                            f" (app formatted; requested '{expected_val}')."
                                        )
                                        message += note
                                        res = res.model_copy(update={"message": res.message + note})
                                else:
                                    self._clear_fixed_typed_mismatch(
                                        target_coordinates,
                                        target_semantics,
                                        str(args.get("text") or ""),
                                    )
                                    post_field = self._locate_live_target_field(
                                        target_coordinates, target_semantics
                                    )
                                    if post_field is not None and not post_field.get("password"):
                                        post_val = str(post_field.get("text") or "").strip().casefold()
                                        if post_val and hasattr(self, "_typed_values") and post_val not in self._typed_values:
                                            self._typed_values.append(post_val)
                                            del self._typed_values[:-20]

                        # Reset or update _last_point_action and ineffective taps memory
                        if raw_name in _POINT_TARGET_ACTIONS and target_coordinates:
                            if screen_unchanged:
                                self._last_point_action = {
                                    "raw_name": raw_name,
                                    "target_coordinates": target_coordinates,
                                    "screen_unchanged": True,
                                }
                                self._ineffective_taps.append({
                                    "raw_name": raw_name,
                                    "target_coordinates": target_coordinates,
                                    "sig": curr_sig,
                                    "hash": curr_hash,
                                })
                                del self._ineffective_taps[:-20]
                            else:
                                self._last_point_action = None
                        elif raw_name == "click_sequence" and target_sequence:
                            if screen_unchanged:
                                self._last_point_action = {
                                    "raw_name": "click_sequence",
                                    "sequence": target_sequence,
                                    "screen_unchanged": True,
                                }
                                for pt in target_sequence:
                                    self._ineffective_taps.append({
                                        "raw_name": "click_sequence",
                                        "target_coordinates": pt,
                                        "sig": curr_sig,
                                        "hash": curr_hash,
                                    })
                                del self._ineffective_taps[:-20]
                            else:
                                self._last_point_action = None
                        else:
                            # Any non-point action (swipe, wait, press_key, etc.) resets point action guard
                            self._last_point_action = None
                    observe_s = time.monotonic() - observe_started
                elif res.ok and skip_observe:
                    # Intermediate burst action: short delay between consecutive physical inputs
                    await asyncio.sleep(0.1)
                    if target_coordinates:
                        self._last_point_action = {
                            "raw_name": raw_name,
                            "target_coordinates": target_coordinates,
                            "screen_unchanged": False,
                        }
                    else:
                        self._last_point_action = None
            except _RepeatedTapError as e:
                ineffective_tap = True
                res = ActionResult.failure(raw_name, str(e), code=ActionCode.INVALID_ARGS)
                message = str(e)
                target_semantics = dict(target_semantics or {}) if isinstance(target_semantics, dict) else {}
                target_semantics["_executor_guard"] = {
                    "guard": "repeated_tap",
                    "raw_name": raw_name,
                    "point": target_coordinates,
                    "sequence": target_sequence,
                }
            except TargetMovedError as e:
                res = ActionResult.failure(raw_name, str(e), code=ActionCode.INVALID_ARGS)
                message = str(e)
                target_semantics = dict(target_semantics or {}) if isinstance(target_semantics, dict) else {}
                target_semantics["_executor_guard"] = {
                    "guard": "target_moved",
                    "raw_name": raw_name,
                    "point": target_coordinates,
                    "sequence": target_sequence,
                }
                # the form applier works from its own map of the page and looks again by itself
                if not getattr(self, "applier_tap", False):
                    recovered_screen_changed = True
                    try:
                        fresh, fresh_bytes = await observe_after_move(self, session, state)
                        device_offline = device_offline or is_device_offline_result(fresh)
                        if getattr(fresh, "ok", False):
                            shot_path = getattr(fresh, "screenshot_path", None) or shot_path
                            xml_list = getattr(fresh, "elements_text", None) or xml_list
                            img_bytes = fresh_bytes or img_bytes
                    except DeviceOfflineError:
                        device_offline = True
                    except Exception as err:  # pylint: disable=broad-exception-caught
                        logger.warning(f"Could not observe the screen after a moved target: {err}")
            except _CommitmentBlockError as e:
                commitment_blocked = e.hard
                res = ActionResult.failure(raw_name, str(e), code=ActionCode.INVALID_ARGS)
                message = str(e)
                target_semantics = dict(target_semantics or {}) if isinstance(target_semantics, dict) else {}
                target_semantics["_executor_guard"] = {
                    "guard": "commitment_block",
                    "raw_name": raw_name,
                    "point": target_coordinates,
                    "sequence": target_sequence,
                }
            except _ArgError as e:
                res = ActionResult.failure(raw_name, str(e), code=ActionCode.INVALID_ARGS)
                message = str(e)
                if type(e).__name__ == "_DisabledTargetError":
                    target_semantics = dict(target_semantics or {}) if isinstance(target_semantics, dict) else {}
                    target_semantics["_executor_guard"] = {
                        "guard": "disabled_or_edge_target",
                        "raw_name": raw_name,
                        "point": target_coordinates,
                    }
            except Exception as e:
                if isinstance(e, DeviceOfflineError):
                    device_offline = True
                message = f"{exception_prefix(raw_name)}: {e}"
                res = ActionResult.failure(raw_name, message, detail=repr(e))

            if shot_path:
                state.latest_screenshot = shot_path

            status = "success" if res.ok else "error"
            post_image_name = None
            if shot_path:
                post_image_name = Path(shot_path).stem
            elif img_bytes:
                post_image_name = hashlib.sha256(img_bytes).hexdigest()
            span.result = {
                "outcome": message,
                "post_image_name": post_image_name,
                "has_xml": bool(xml_list),
                "status": status,
            }
            if status == "error":
                span.status = "failed"
                span.error = message
            if isinstance(target_semantics, dict):
                eng = getattr(self.ctx, "data_engine", None)
                sdir = getattr(eng, "base_dir", None) if eng is not None else None
                sid = getattr(eng, "current_session_id", None) if eng is not None else None
                sdir_ok = sdir if isinstance(sdir, (str, Path)) else None
                sid_ok = sid if isinstance(sid, str) and sid else None
                if target_semantics.get("_executor_guard"):
                    eg = target_semantics["_executor_guard"]
                    log_diagnostic_event(
                        f"Executor guard blocked {raw_name} ({eg.get('guard')})",
                        [f"{k}={v!r}" for k, v in eg.items() if v is not None],
                        session_dir=sdir_ok,
                        session_id=sid_ok,
                    )
                if target_semantics.get("swipe_debug"):
                    sd = target_semantics["swipe_debug"]
                    log_diagnostic_event(
                        f"Swipe coordinates ({sd.get('direction')})",
                        [f"{k}={v!r}" for k, v in sd.items() if v is not None],
                        session_dir=sdir_ok,
                        session_id=sid_ok,
                    )

        return ToolExecutionResult(
            tool_call_id=tool_call_id,
            tool_name=name,
            status=status,
            text_summary=message,
            screenshot_bytes=img_bytes,
            screenshot_path=shot_path,
            ui_elements_text=xml_list,
            metadata={
                "code": res.code.value,
                "normalized_coordinates": res.normalized_coordinates,
                "target_semantics": target_semantics,
                "target_coordinates": target_coordinates,
                "timed_out": getattr(res, "timed_out", False),
                "no_effect": getattr(res, "no_effect", False),
                "ineffective_tap": ineffective_tap,
                "screen_unchanged": screen_unchanged,
                **({"tried_swipe_starts": tried_swipe_starts} if tried_swipe_starts else {}),
                "device_offline": device_offline or is_device_offline_result(res),
                # Wall time of the device action itself and of the post-action
                # observation (settle + screenshot + UI hierarchy), in seconds.
                "action_s": round(action_s, 3) if action_s is not None else None,
                "observe_s": round(observe_s, 3) if observe_s is not None else None,
                # Per-capture phase timings (debug turn log only).
                "observe_detail": observe_detail or None,
                **(
                    {"guard": target_semantics["_executor_guard"]}
                    if isinstance(target_semantics, dict) and target_semantics.get("_executor_guard")
                    else {}
                ),
                **(
                    {"swipe_debug": target_semantics["swipe_debug"]}
                    if isinstance(target_semantics, dict) and target_semantics.get("swipe_debug")
                    else {}
                ),
                **({"recovered_screen_changed": True} if recovered_screen_changed else {}),
                **({"recovered_pre_observation": recovered_pre_observation} if recovered_pre_observation else {}),
                **({"typed_value_mismatch": typed_value_mismatch} if typed_value_mismatch else {}),
                **({"commitment_blocked": True} if commitment_blocked else {}),
                **({"target_sequence": target_sequence} if target_sequence else {}),
            },
        )

    def arm_workflow_end_guard(self, targets: list[dict[str, Any]], summary: str) -> None:
        """Arms a one-shot block for entry/restart steps after a workflow reaches
        its recorded end screen (L-039)."""
        if targets:
            self._workflow_end_guard = {"targets": list(targets), "summary": str(summary or "").strip()}

    def _check_workflow_end_guard(
        self,
        raw_name: str,
        wire_args: dict[str, Any],
        target_semantics: dict[str, Any],
        target_coordinates: Any,
    ) -> None:
        guard = getattr(self, "_workflow_end_guard", None)
        if not guard:
            return
        targets = guard.get("targets") or []
        matched = False
        if raw_name in ("click", "tap", "long_press"):
            from artemis.workflow.targets import fold

            rid = str((target_semantics or {}).get("target_resource_id") or "").strip()
            txt = str((target_semantics or {}).get("target_text") or "").strip()
            tclass = str((target_semantics or {}).get("target_class") or "").strip()
            for gt in targets:
                if gt.get("tool") not in ("click", "tap", "long_press"):
                    continue
                g_rid = str(gt.get("resource_id") or "").strip()
                g_txt = str(gt.get("text") or "").strip()
                g_box = gt.get("bounds")
                if g_rid and rid == g_rid:
                    if not g_txt or not txt or fold(txt) == fold(g_txt):
                        matched = True
                        break
                if g_txt and txt and fold(txt) == fold(g_txt):
                    matched = True
                    break
                if (
                    isinstance(target_coordinates, (list, tuple))
                    and len(target_coordinates) == 2
                    and isinstance(g_box, (list, tuple))
                    and len(g_box) == 4
                ):
                    px, py = int(target_coordinates[0]), int(target_coordinates[1])
                    if g_box[0] - 15 <= px <= g_box[2] + 15 and g_box[1] - 15 <= py <= g_box[3] + 15:
                        matched = True
                        break
                if gt.get("class_name") and tclass == gt["class_name"] and isinstance(gt.get("grid"), (list, tuple)):
                    tbounds = (target_semantics or {}).get("target_bounds")
                    if isinstance(tbounds, (list, tuple)) and len(tbounds) == 4:
                        cx = (int(tbounds[0]) + int(tbounds[2])) // 2
                        cy = (int(tbounds[1]) + int(tbounds[3])) // 2
                        if (min(9, max(0, cx // 100)), min(9, max(0, cy // 100))) == tuple(gt["grid"]):
                            matched = True
                            break
        elif raw_name == "press_key":
            k = str(wire_args.get("key") or "").strip().upper()
            matched = any(gt.get("tool") == "press_key" and str(gt.get("key") or "").upper() == k for gt in targets)
        if matched:
            self._workflow_end_guard = None  # one-shot: a genuine retry passes next time
            summary = guard.get("summary") or "Workflow already reached its recorded end screen."
            raise _ArgError(
                f"Action refused once: {summary} Check the current screen first — if you truly need"
                " to repeat the workflow or add another item, retry this action."
            )

    def _matching_typed_value(self, held: str) -> str | None:
        """Returns the session-typed value (len >= 2) held by a field, else None."""
        if not held:
            return None
        typed = [v for v in getattr(self, "_typed_values", []) if len(v) >= 2]
        for v in typed:
            if held == v or bool(re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", held)):
                return v
        return None

    def _is_session_typed_text(self, text: str) -> bool:
        """True when ``text`` matches a value typed earlier by this run (L-055)."""
        raw = str(text or "").strip()
        if not raw:
            return False
        from artemis.workflow.targets import normalize_field_value

        target_norm = normalize_field_value(raw)
        typed = [str(v or "") for v in getattr(self, "_typed_values", []) if str(v or "").strip()]
        if any(normalize_field_value(v) == target_norm for v in typed):
            return True
        return self._matching_typed_value(raw.casefold()) is not None

    def _normalized_fields(self) -> list[dict[str, Any]]:
        raw = getattr(self.ctx, "last_raw_observation", None)
        if not isinstance(raw, dict) or not raw.get("elements"):
            return []
        try:
            from artemis.workflow.fingerprint import normalize
            from artemis.workflow.targets import is_editable, visible_app_nodes

            norm = normalize(raw["elements"], width=raw.get("width"), height=raw.get("height"))
        except Exception:
            return []
        return [n for n in visible_app_nodes(norm) if is_editable(n)]

    def _locate_live_target_field(
        self,
        target_point: list[int] | tuple[int, int] | None,
        target_semantics: dict[str, Any],
    ) -> dict[str, Any] | None:
        fields = self._normalized_fields()
        if not fields:
            return None
        from artemis.workflow.targets import fold, node_label

        if target_point is not None:
            x, y = int(target_point[0]), int(target_point[1])
            margin = 10
            hits = [
                f
                for f in fields
                if f["bounds"][0] - margin <= x <= f["bounds"][2] + margin
                and f["bounds"][1] - margin <= y <= f["bounds"][3] + margin
            ]
            if hits:
                return min(
                    hits,
                    key=lambda f: (f["bounds"][2] - f["bounds"][0]) * (f["bounds"][3] - f["bounds"][1]),
                )
        if isinstance(target_semantics, dict):
            rid = str(target_semantics.get("target_resource_id") or "").strip()
            if rid:
                rid_hits = [f for f in fields if str(f.get("resource-id") or "").strip() == rid]
                if len(rid_hits) == 1:
                    return rid_hits[0]
            hint_or_txt = fold(str(target_semantics.get("target_text") or ""))
            if hint_or_txt:
                label_hits = [
                    f
                    for f in fields
                    if fold(str(f.get("hint") or "")) == hint_or_txt or fold(node_label(f)) == hint_or_txt
                ]
                if len(label_hits) == 1:
                    return label_hits[0]
        focused = [f for f in fields if f.get("focused")]
        return focused[0] if len(focused) == 1 else None

    @staticmethod
    def _field_mismatch_key(
        target_field: dict[str, Any] | None,
        target_point: list[int] | tuple[int, int] | None,
        target_semantics: dict[str, Any],
    ) -> tuple[str, str]:
        from artemis.workflow.targets import node_label

        if target_field is not None:
            rid = str(target_field.get("resource-id") or "").strip()
            hint = str(target_field.get("hint") or "").strip()
            label = hint or node_label(target_field) or rid or "input field"
            key = f"rid:{rid}|hint:{hint}" if (rid or hint) else f"bounds:{tuple(target_field.get('bounds') or ())}"
            return key, label
        rid_s = str((target_semantics or {}).get("target_resource_id") or "").strip()
        txt_s = str((target_semantics or {}).get("target_text") or "").strip()
        key = f"rid:{rid_s}|hint:{txt_s}" if (rid_s or txt_s) else f"pt:{tuple(target_point or ())}"
        return key, (txt_s or rid_s or "input field")

    def _clear_fixed_typed_mismatch(
        self,
        target_point: list[int] | tuple[int, int] | None,
        target_semantics: dict[str, Any],
        expected_text: str,
    ) -> None:
        mismatches = getattr(self, "_unfixed_typed_mismatches", None)
        if not mismatches:
            return
        field = self._locate_live_target_field(target_point, target_semantics)
        field_key, _ = self._field_mismatch_key(field, target_point, target_semantics)
        mismatches.pop(field_key, None)
        exp = str(expected_text or "").strip()
        if exp:
            for k in [k for k, v in mismatches.items() if v.get("expected") == exp]:
                mismatches.pop(k, None)

    def scroll_edge_state(self) -> str | None:
        """Returns ``'top'`` or ``'bottom'`` when a directional swipe on the
        current screen hit no visible change (L-060), else ``None``."""
        hint = getattr(self, "_scroll_edge_hint", None)
        if not isinstance(hint, tuple) or len(hint) != 2:
            return None
        edge, sig = hint
        if sig and self._last_elements_signature and sig != self._last_elements_signature:
            return None
        return edge if edge in ("top", "bottom") else None

    @staticmethod
    def _swipe_element_labels(elements: list[dict[str, Any]] | None) -> tuple[list[tuple[str, str]], set[str]]:
        """Extracts deduplicated ``(key, display)`` pairs for UI diffing across a swipe."""
        pairs: list[tuple[str, str]] = []
        seen: set[str] = set()
        for el in elements or ():
            if not isinstance(el, dict) or el.get("is_keyboard"):
                continue
            txt = str(el.get("text") or el.get("hint") or el.get("nearby_label") or "").strip()
            if txt:
                key = f"txt:{txt.casefold()}"
                disp = '"' + txt[:40].replace('"', "'") + '"'
            elif el.get("is_icon"):
                cls = str(el.get("class") or "")
                kind = (
                    "input field"
                    if ("EditText" in cls or str(el.get("editable") or "").lower() == "true")
                    else ("icon" if "Image" in cls else "button")
                )
                rid = str(el.get("resource_id") or "").strip()
                key = f"icon:{kind}:{rid or tuple(el.get('bounds') or ())}"
                disp = f"({kind})"
            else:
                continue
            if key in seen:
                continue
            seen.add(key)
            pairs.append((key, disp))
        return pairs, seen

    def _apply_swipe_outcome_feedback(
        self,
        *,
        base_message: str,
        pre_elements: list[dict[str, Any]],
        post_elements: list[dict[str, Any]],
        direction: str,
        screen_unchanged: bool,
        scrollable: bool | None,
        curr_sig: str,
        tried_starts: list[list[int]] | None = None,
    ) -> str:
        """Formats clear finger-vs-page swipe movement, New/Hidden elements, and
        neutral feedback when a directional swipe had no visible effect."""
        # read by guards that tell the model to scroll: a page that does not move cannot follow that advice
        self.last_swipe_stalled = bool(screen_unchanged and direction)
        if screen_unchanged:
            if not direction:
                return f"{base_message} (no visible change)"
            if scrollable is False:
                # The tree reported no container and the swipe confirmed it: this
                # is the evidence the observation header waits for (L-085).
                edge = {"down": "bottom", "up": "top"}.get(direction)
                self._scroll_edge_hint = (edge, curr_sig) if edge else None
                return (
                    f"No visible change after scrolling {direction}: this screen does not scroll"
                    " that way (no scroll container reported, and the swipe changed nothing)."
                )
            self._scroll_edge_hint = None
            if (
                tried_starts and len(tried_starts) >= 2 and direction in ("up", "down")
                and direction in (getattr(self, "_scrolled_dirs", None) or ())
            ):
                # this page scrolled this way before, and two swipes far apart now move nothing: its end
                edge = {"down": "bottom", "up": "top"}[direction]
                self._scroll_edge_hint = (edge, curr_sig)
                return (
                    f"End of the page reached: it scrolled {direction} before, and now swipes from two places"
                    f" ([{tried_starts[0][0]},{tried_starts[0][1]}] and [{tried_starts[1][0]},{tried_starts[1][1]}])"
                    f" moved nothing. Do not scroll {direction} again here."
                )
            if tried_starts and len(tried_starts) >= 2:
                p1, p2 = tried_starts[0], tried_starts[1]
                return (
                    f"The screen did not move when swiped from [{p1[0]},{p1[1]}] and"
                    f" [{p2[0]},{p2[1]}]. Either the end of the page is reached, or something"
                    " drawn over the list caught the gesture. Check the screenshot: if more"
                    " content shows, swipe with start/end inside a clear part of the list."
                )
            return (
                f"The screen did not move when swiped ({direction}). Either the end of the page"
                " is reached, or something drawn over the list caught the gesture. Check the"
                " screenshot: if more content shows, swipe with start/end inside a clear part of"
                " the list."
            )

        self._scroll_edge_hint = None
        dir_lead = {
            "down": "Scrolled down: the page moved toward its BOTTOM.",
            "up": "Scrolled up: the page moved toward its TOP.",
            "left": "Scrolled left: the view moved toward its LEFT side.",
            "right": "Scrolled right: the view moved toward its RIGHT side.",
        }.get(direction, base_message)

        pre_pairs, pre_keys = self._swipe_element_labels(pre_elements)
        post_pairs, post_keys = self._swipe_element_labels(post_elements)
        new_items = [disp for k, disp in post_pairs if k not in pre_keys][:6]
        hidden_items = [disp for k, disp in pre_pairs if k not in post_keys][:6]

        parts = [dir_lead]
        if new_items:
            parts.append("New: " + ", ".join(new_items) + ".")
        if hidden_items:
            parts.append("Hidden: " + ", ".join(hidden_items) + ".")
        return " ".join(parts)

    def consume_unfixed_typed_mismatches(self) -> list[dict[str, str]]:
        """Returns any unfixed typed-value mismatches once and clears them (L-051)."""
        mismatches = getattr(self, "_unfixed_typed_mismatches", None)
        if not mismatches:
            return []
        items = list(mismatches.values())
        mismatches.clear()
        return items

    def _label_field_under_keyboard(self, el: dict[str, Any], elements: list[dict[str, Any]]) -> str | None:
        """input_text aimed at a form label line whose field is hidden under the open keyboard (only the label
        shows, right above the keyboard / its accessory bar): typing there reaches no field (run 76afea56: the
        password stayed empty and the model never noticed). Refused with what to do instead."""
        ctx = getattr(self, "ctx", None)
        kb_top = getattr(ctx, "last_svg_keyboard_top", None)
        b = el.get("bounds")
        if not isinstance(kb_top, int) or not b or el.get("editable") or el.get("data_kind") not in (None, "text"):
            return None
        label = str(el.get("text") or "").strip()
        if not label:
            return None
        from artemis.vision.input_fields import field_under_label

        h = int(getattr(getattr(ctx, "device", None), "device_height", 0) or 0) or max(
            (int(e["bounds"][3]) for e in elements if e.get("bounds")), default=1280)
        w = int(getattr(getattr(ctx, "device", None), "device_width", 0) or 0) or 720
        if b[3] < kb_top - 0.25 * h or b[1] >= kb_top or field_under_label(el, elements, w) is not None:
            return None
        return (f"input_text refused: [{el.get('index')}] is the label '{label}', and its input field is hidden "
                "under the keyboard (nothing would be typed). Press BACK to close the keyboard or swipe the page "
                "up, then type into the field itself.")

    def _non_input_target_error(
        self,
        args: dict[str, Any],
        target_point: list[int] | tuple[int, int],
        state: Any,
        index_elements: list[dict[str, Any]] | None,
    ) -> str | None:
        """Refuses ``input_text(target=i)`` when element ``i`` is clearly a non-input
        control (e.g. a button/icon) and no editable input field covers that point (L-050)."""
        if args.get("target_text"):
            return None
        raw_target = args.get("target") or args.get("coordinates")
        norm_target = normalize_coordinate_target(raw_target)
        if isinstance(norm_target, bool) or not isinstance(norm_target, (int, float)):
            return None
        elements = self._index_elements(state, index_elements)
        idx = int(norm_target)
        if not 1 <= idx <= len(elements):
            return None
        el = elements[idx - 1]
        if el.get("is_ocr") or el.get("is_hint") or el.get("hint"):
            return None
        hidden = self._label_field_under_keyboard(el, elements)
        if hidden:
            return hidden
        if el.get("data_kind") not in ("switch", "checkbox", "radio", "slider"):
            # SVG observation (no accessibility tree): no element (SVG box, explorer hit) carries a real
            # Android class, so "not an EditText" says nothing; tap it and type (runs 3e923557, 8429154b:
            # form fields were refused and the L-093 retry looked for focus in an XML tree).
            return None
        cls = str(el.get("class") or "")
        editable_flag = str(el.get("editable") or "").strip().lower() == "true" or bool(el.get("editable") is True)
        if "EditText" in cls or "AutoCompleteTextView" in cls or editable_flag:
            return None
        x, y = int(target_point[0]), int(target_point[1])
        margin = 10
        for f in self._normalized_fields():
            l, t, r, b = f["bounds"]
            if l - margin <= x <= r + margin and t - margin <= y <= b + margin:
                return None
        short_cls = cls.rsplit(".", 1)[-1] if cls else ""
        if el.get("is_icon"):
            if "Image" in short_cls:
                role = "icon"
            elif any(k in short_cls for k in ("Switch", "CheckBox", "RadioButton", "ToggleButton")):
                role = "toggle"
            else:
                role = "button"
        else:
            role = short_cls or "element"
        lbl = str(el.get("text") or "").strip()
        desc = f"{lbl!r} ({role})" if lbl else f"({role})"
        return (
            f"input_text refused: element [{idx}] {desc} is not an input field, "
            "and no input field contains that point (typing at it would tap a control). "
            "Pass the index of an input field, or if the cursor is already blinking inside the "
            "target field, call input_text(text=...) without target."
        )

    @staticmethod
    def _svg_input_did_not_land(
        typed_text: str,
        *,
        pre_elements: list[dict[str, Any]] | None,
        post_elements: list[dict[str, Any]] | None,
        post_svg_text: str | None = None,
    ) -> bool:
        """True in SVG mode when ``input_text`` clearly hit a non-input control (run dd5fe8de Turn 9:
        tapped an orange promo banner with a ticking countdown clock 14:58 -> 14:34):
        no keyboard opened, no field became focused, the typed text (or password dots) is absent from
        the post-action screen, and the non-numeric worded screen labels stayed >= 80% identical."""
        req = (typed_text or "").strip()
        if not req or not isinstance(post_elements, list) or not post_elements:
            return False
        if not any(isinstance(e, dict) and e.get("data_kind") for e in post_elements):
            return False
        if 'data-kind="keyboard"' in (post_svg_text or ""):
            return False
        for el in post_elements:
            if not isinstance(el, dict):
                continue
            kind = str(el.get("data_kind") or "").lower()
            state = str(el.get("data_state") or "").lower()
            if kind == "keyboard" or "focused" in state:
                return False
            val = str(el.get("value") or "")
            if "•" in val and len(val) >= 2:
                return False
        from artemis.mcp.action_executor import _fold

        req_fold = _fold(req).strip()
        req_compact = re.sub(r"\s+", "", req_fold)
        for el in post_elements:
            if not isinstance(el, dict):
                continue
            txt = str(el.get("value") or el.get("text") or "").strip()
            if not txt:
                continue
            tf = _fold(txt).strip()
            tc = re.sub(r"\s+", "", tf)
            if (len(req_fold) >= 2 and req_fold in tf) or (len(req_compact) >= 4 and req_compact in tc):
                return False
        if not isinstance(pre_elements, list) or not pre_elements:
            return False

        def _word_sig(els: list[dict[str, Any]]) -> set[str]:
            out: set[str] = set()
            for e in els:
                if not isinstance(e, dict):
                    continue
                s = re.sub(r"\d+", "", _fold(str(e.get("text") or ""))).strip()
                if sum(ch.isalpha() for ch in s) >= 3:
                    out.add(" ".join(s.split()))
            return out

        pre_w = _word_sig(pre_elements)
        post_w = _word_sig(post_elements)
        if not pre_w or not post_w:
            return False
        return len(pre_w & post_w) / max(1, len(pre_w | post_w)) >= 0.80

    def _typed_field_mismatch(
        self,
        target_point: list[int] | tuple[int, int] | None,
        target_semantics: dict[str, Any],
        expected_text: str,
        *,
        pre_text: str = "",
        clear_exist: Any = None,
    ) -> tuple[str, str, str, str, str, bool] | None:
        """After ``input_text``, classifies any value difference in the live target
        field (L-045, L-049, L-051, L-055):

        Returns ``(verdict, actual, expected, field_key, field_label, is_pw)`` or
        ``None`` when matched/unverifiable/intentional append:
        - Intentional append (``clear_exist=False`` on session-typed text): ``None``.
        - ``verdict == "fail"`` only for untyped prefill concatenation
          (``actual == pre_text + expected``, e.g. ``+1``), accent drops, or
          password mask length mismatch — and never when ``clear_exist=True``
          already repeated the exact same mismatch (app auto-formatting -> ``"warn"``).
        """
        raw_expected = str(expected_text or "")
        expected = raw_expected.strip()
        if not expected:
            return None
        target_field = self._locate_live_target_field(target_point, target_semantics)
        if target_field is None:
            return None
        from artemis.workflow.targets import check_field_value, fold, normalize_field_value

        matched, verifiable, actual = check_field_value(target_field, expected)
        if not verifiable or matched:
            return None
        # Rule 2 (L-055): intentional append onto text typed earlier in this run.
        if clear_exist is False and pre_text and self._is_session_typed_text(pre_text):
            if (
                check_field_value(target_field, f"{pre_text}{raw_expected}")[0]
                or check_field_value(target_field, f"{pre_text} {expected}")[0]
            ):
                return None

        field_key, field_label = self._field_mismatch_key(target_field, target_point, target_semantics)
        is_pw = bool(target_field.get("password"))
        actual_norm = normalize_field_value(actual)
        exp_norm = normalize_field_value(expected)
        prev_actual_norm = getattr(self, "_typed_mismatch_history", {}).get(field_key)

        is_untyped_prefill_concat = bool(
            not is_pw
            and pre_text
            and not self._is_session_typed_text(pre_text)
            and actual_norm in (
                normalize_field_value(f"{pre_text}{raw_expected}"),
                normalize_field_value(f"{expected}{pre_text}"),
            )
        )
        is_accent_drop = bool(
            not is_pw and fold(actual) == fold(expected) and actual_norm != exp_norm
        )

        if clear_exist is True and prev_actual_norm is not None and prev_actual_norm == actual_norm:
            verdict = "warn"
        elif is_untyped_prefill_concat or is_accent_drop or is_pw:
            verdict = "fail"
        else:
            verdict = "warn"

        if is_pw:
            return verdict, actual, f"{len(expected)} masked characters", field_key, field_label, True
        return verdict, actual, expected, field_key, field_label, False

    def _input_would_go_elsewhere(self, target_point: list[int] | tuple[int, int] | None) -> str | None:
        """Before ``input_text`` aimed at ``target_point`` (0-1000), on the screen
        the model is looking at: the label of the field the text would really go
        into, when the point is not on any input field while another field holds
        focus AND holds a value typed earlier in this run (target hidden by the
        keyboard, an index from an older list): typing goes to the focused field
        and would overwrite it (L-029). Empty fields and content this run did not
        type (a URL to replace) are allowed. None otherwise.
        """
        fields = self._normalized_fields()
        if not fields:
            return None
        from artemis.workflow.targets import node_label

        focused = [n for n in fields if n.get("focused")]
        if len(focused) != 1:
            return None
        if target_point is not None:
            x, y = int(target_point[0]), int(target_point[1])
            margin = 10
            for f in fields:
                l, t, r, b = f["bounds"]
                if l - margin <= x <= r + margin and t - margin <= y <= b + margin:
                    return None  # the point is on an input field: the tap focuses it
        # target_point None: input_text with no target types into the focused field
        f = focused[0]
        held = str(f.get("text") or "").strip().casefold()
        if self._matching_typed_value(held) is None:
            # Empty, or content this run did not type (a URL, an old query): the
            # model means to replace it; only our own earlier input is protected.
            return None
        return str(f.get("hint") or node_label(f) or f.get("resource-id") or "the focused field")

    @staticmethod
    def _intended_field_descriptor(
        index: int, elements_list: list[dict[str, Any]]
    ) -> tuple[str, str] | None:
        """Identifies an index-targeted field from its pre-keyboard list (L-043).

        ``resource_id`` is only trusted when it appears once in ``elements_list``;
        form inputs commonly share a generic resource-id, in which case we rely
        on the field's hint or text label instead.
        """
        if not 1 <= index <= len(elements_list):
            return None
        el = elements_list[index - 1]
        rid = str(el.get("resource_id") or el.get("resource-id") or "").strip()
        unique_rid = ""
        if rid:
            rid_count = sum(
                1
                for item in elements_list
                if str(item.get("resource_id") or item.get("resource-id") or "").strip() == rid
            )
            if rid_count == 1:
                unique_rid = rid
        hint_or_label = str(el.get("hint") or el.get("text") or "").strip()
        if not unique_rid and not hint_or_label:
            return None
        return unique_rid, hint_or_label

    async def _open_input_from_entry(
        self,
        args: dict[str, Any],
        session: Any,
        state: Any,
        target_point: list[int] | tuple[int, int],
        index_elements: list[dict[str, Any]] | None,
    ) -> dict[str, Any] | None:
        """Taps a non-input entry point once and finds the input field it opens (L-093).

        Apps draw the search "bar" of a home or category page as text or a button
        that opens the real field (9420ce72 / db7586c2: "What shall we deliver?"
        is a TextView). Typing at it used to be refused, then the model tapped it
        on the next turn. Structural only: never for a toggle / checkbox / radio,
        never while the screen lists an input field, and the tap goes through the
        commitment block like any tap. Returns None
        when not applicable (the caller refuses as before), else a payload with
        ``recovered`` True and the focused field's point, or False when no field
        took focus (the screen still changed).
        """
        if session is None or not hasattr(session, "call") or not hasattr(session, "observe"):
            return None
        raw_target = args.get("target") or args.get("coordinates")
        norm_target = normalize_coordinate_target(raw_target)
        if isinstance(norm_target, bool) or not isinstance(norm_target, (int, float)):
            return None
        elements = self._index_elements(state, index_elements)
        idx = int(norm_target)
        if not 1 <= idx <= len(elements):
            return None
        el = elements[idx - 1]
        cls = str(el.get("class") or "")
        if any(k in cls for k in ("Switch", "CheckBox", "RadioButton", "ToggleButton", "SeekBar")):
            return None
        if str(el.get("checkable") or "").strip().lower() == "true" or el.get("is_keyboard"):
            return None
        # Only on a screen without any input field: when fields are listed, the
        # model must pick one, and tapping a button in its place could open
        # something else (L-050, 325ba852: an avatar button on a contact form).
        for other in elements:
            o_cls = str(other.get("class") or "")
            if (
                "EditText" in o_cls
                or "AutoCompleteTextView" in o_cls
                or str(other.get("editable") or "").strip().lower() == "true"
                or other.get("editable") is True
            ):
                return None
        if self._normalized_fields():
            return None
        label = str(el.get("text") or "").strip()
        entry = f"[{idx}] {label!r}" if label else f"[{idx}]"

        judged = None
        if self._commitment_gate_armed():
            judged = await self._guard_commitment_action(
                session, "click", {"target": idx}, [list(target_point)], state, index_elements
            )
        await ensure_target_in_place(
            self, session, "input_text", target_point, idx, state, index_elements, judged
        )
        logger.info(f"L-093: {entry} is not an input field; tapping it once to open one")
        tap_res = await session.call("click", {"target": list(target_point)})
        if not getattr(tap_res, "ok", False):
            return None
        obs = await session.observe(settle_ms=800)
        if is_device_offline_result(obs):
            raise DeviceOfflineError(obs.message)

        obs_bytes: bytes | None = None
        if getattr(obs, "ok", False):
            shot_path = getattr(obs, "screenshot_path", None)
            if shot_path:
                try:
                    obs_bytes = Path(shot_path).read_bytes()
                except Exception as read_err:  # pylint: disable=broad-exception-caught
                    logger.debug(f"L-093 post-tap screenshot read skipped: {read_err}")
            if getattr(obs, "hierarchy_ok", False):
                if state is not None:
                    state.indexed_points = [e["center"] for e in obs.elements]
                    state.indexed_elements = obs.elements
                    state.screen_scrollable = obs.scrollable
                self.record_observation(obs.elements, obs_bytes)
        failed = {"recovered": False, "obs": obs, "obs_bytes": obs_bytes, "entry": entry}

        raw_after = getattr(self.ctx, "last_raw_observation", None)
        if not isinstance(raw_after, dict) or not raw_after.get("elements"):
            return failed
        from artemis.workflow.fingerprint import normalize
        from artemis.workflow.targets import (
            center,
            covered_by_other_window,
            is_editable,
            is_occluded,
            visible_app_nodes,
        )

        try:
            norm_after = normalize(
                raw_after["elements"], width=raw_after.get("width"), height=raw_after.get("height")
            )
        except Exception:  # pylint: disable=broad-exception-caught
            return failed
        visible = visible_app_nodes(norm_after)
        fields = [
            n for n in visible
            if is_editable(n) and not is_occluded(n, visible) and not covered_by_other_window(n, norm_after)
        ]
        focused = [n for n in fields if n.get("focused")]
        node = focused[0] if len(focused) == 1 else (fields[0] if len(fields) == 1 else None)
        if node is None:
            # Some apps draw the field without an accessibility node (db7586c2: the
            # Grab search page lists no EditText) but the soft keyboard opened: the
            # cursor is in that field, so type without a target.
            obs_elements = getattr(obs, "elements", None) or []
            if any(isinstance(e, dict) and e.get("is_keyboard") for e in obs_elements):
                return {
                    "recovered": True,
                    "point": None,
                    "semantics": {},
                    "obs": obs,
                    "obs_bytes": obs_bytes,
                    "entry": entry,
                }
            return failed
        b = [int(v) for v in node["bounds"]]
        cx, cy = center((b[0], b[1], b[2], b[3]))
        return {
            "recovered": True,
            "point": [cx, cy],
            "semantics": {
                "target_text": str(node.get("text") or node.get("hint") or ""),
                "target_bounds": b,
                "target_resource_id": node.get("resource-id"),
                "target_class": node.get("class"),
            },
            "pre_observation": {
                "elements": list(raw_after.get("elements") or []),
                "width": raw_after.get("width"),
                "height": raw_after.get("height"),
                "seq": raw_after.get("seq"),
            },
            "obs": obs,
            "obs_bytes": obs_bytes,
            "entry": entry,
        }

    def _note_typed_point(self, target: Any, text: str = "") -> None:
        """Tell the SVG observer where input_text typed, so the next frames mark that field as the one the
        keyboard types into even when the blinking caret is off (L-143)."""
        try:
            from artemis.vision import caret

            point = None
            if isinstance(target, (list, tuple)) and len(target) == 2:
                width, height = self._screen_size()
                point = (round(float(target[0]) * width / 1000), round(float(target[1]) * height / 1000))
            caret.sticky.note_typed(point, text or None)
        except Exception:  # pylint: disable=broad-exception-caught
            pass

    async def _recover_keyboard_hidden_field(
        self,
        args: dict[str, Any],
        session: Any,
        state: Any,
        *,
        index_elements: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        """Dismisses the soft keyboard once via BACK when an indexed input field
        disappeared off-screen, then re-locates the field on the live screen (L-043).

        Never swipes. Only acts when the target was an element index and a soft
        keyboard is currently open; otherwise returns ``None`` so L-029 refuses
        immediately.
        """
        if args.get("target_text"):
            return None
        raw_target = args.get("target") or args.get("coordinates")
        norm_target = normalize_coordinate_target(raw_target)
        if isinstance(norm_target, bool) or not isinstance(norm_target, (int, float)):
            return None
        elements_list = self._index_elements(state, index_elements)
        ident = self._intended_field_descriptor(int(norm_target), elements_list)
        if ident is None:
            return None
        unique_rid, hint_or_label = ident

        raw_before = getattr(self.ctx, "last_raw_observation", None)
        if not isinstance(raw_before, dict) or not raw_before.get("elements"):
            return None

        from artemis.workflow.fingerprint import normalize
        from artemis.workflow.targets import (
            center,
            covered_by_other_window,
            fold,
            is_editable,
            is_occluded,
            keyboard_box,
            keyboard_covers,
            node_label,
            visible_app_nodes,
        )

        def _find_unique_field(norm_screen: list[dict[str, Any]]) -> dict[str, Any] | None:
            visible = visible_app_nodes(norm_screen)
            candidates = [
                n
                for n in visible
                if is_editable(n)
                and not is_occluded(n, visible)
                and not covered_by_other_window(n, norm_screen)
                and not keyboard_covers(n, norm_screen)
            ]
            matches: list[dict[str, Any]] = []
            if unique_rid:
                matches = [
                    n
                    for n in candidates
                    if str(n.get("resource-id") or "").strip() == unique_rid
                ]
            if not matches and hint_or_label:
                want = fold(hint_or_label)
                matches = [
                    n
                    for n in candidates
                    if fold(str(n.get("hint") or "")) == want or fold(node_label(n)) == want
                ]
            return matches[0] if len(matches) == 1 else None

        def _recovered_payload(
            node: dict[str, Any],
            *,
            screen_changed: bool,
            pre_obs: dict[str, Any] | None = None,
            obs: Any = None,
            obs_bytes: bytes | None = None,
        ) -> dict[str, Any]:
            b = [int(v) for v in node["bounds"]]
            cx, cy = center((b[0], b[1], b[2], b[3]))
            semantics = {
                "target_text": str(node.get("text") or node.get("hint") or ""),
                "target_bounds": b,
                "target_resource_id": node.get("resource-id"),
                "target_class": node.get("class"),
            }
            return {
                "recovered": True,
                "point": [cx, cy],
                "semantics": semantics,
                "pre_observation": pre_obs,
                "obs": obs,
                "obs_bytes": obs_bytes,
                "screen_changed": screen_changed,
            }

        try:
            norm_before = normalize(
                raw_before["elements"],
                width=raw_before.get("width"),
                height=raw_before.get("height"),
            )
        except Exception:
            return None

        # Step (2): Try finding the unique unoccluded field on the current screen first
        # (e.g., when auto-scroll shifted it without hiding it under the keyboard).
        direct = _find_unique_field(norm_before)
        if direct is not None:
            return _recovered_payload(direct, screen_changed=False)

        if keyboard_box(norm_before) is None:
            return None
        if session is None or not hasattr(session, "call") or not hasattr(session, "observe"):
            return None

        logger.info(
            "L-043: pressing BACK once to hide keyboard and re-locate input field "
            f"(unique_rid={unique_rid!r}, label={hint_or_label!r})"
        )
        back_res = await session.call("press_key", {"key": "BACK"})
        if not getattr(back_res, "ok", False):
            return None
        obs = await session.observe(settle_ms=300)
        if is_device_offline_result(obs):
            raise DeviceOfflineError(obs.message)

        obs_bytes: bytes | None = None
        if getattr(obs, "ok", False):
            shot_path = getattr(obs, "screenshot_path", None)
            if shot_path:
                try:
                    obs_bytes = Path(shot_path).read_bytes()
                except Exception as read_err:
                    logger.debug(f"L-043 post-BACK screenshot read skipped: {read_err}")
            if getattr(obs, "hierarchy_ok", False):
                if state is not None:
                    state.indexed_points = [el["center"] for el in obs.elements]
                    state.indexed_elements = obs.elements
                    state.screen_scrollable = obs.scrollable
                self.record_observation(obs.elements, obs_bytes)

        raw_after = getattr(self.ctx, "last_raw_observation", None)
        if not isinstance(raw_after, dict) or not raw_after.get("elements"):
            if getattr(obs, "hierarchy_ok", False) and getattr(obs, "elements", None):
                raw_after = {
                    "elements": obs.elements,
                    "width": getattr(obs, "width", None),
                    "height": getattr(obs, "height", None),
                }
            else:
                return {
                    "recovered": False,
                    "obs": obs,
                    "obs_bytes": obs_bytes,
                    "screen_changed": True,
                    "unique_rid": unique_rid,
                    "hint_or_label": hint_or_label,
                }

        try:
            norm_after = normalize(
                raw_after["elements"],
                width=raw_after.get("width"),
                height=raw_after.get("height"),
            )
        except Exception:
            return {
                "recovered": False,
                "obs": obs,
                "obs_bytes": obs_bytes,
                "screen_changed": True,
                "unique_rid": unique_rid,
                "hint_or_label": hint_or_label,
            }

        node = _find_unique_field(norm_after)
        if node is None:
            return {
                "recovered": False,
                "obs": obs,
                "obs_bytes": obs_bytes,
                "screen_changed": True,
                "unique_rid": unique_rid,
                "hint_or_label": hint_or_label,
            }

        pre_observation = {
            "elements": list(raw_after.get("elements") or []),
            "width": raw_after.get("width"),
            "height": raw_after.get("height"),
            "seq": raw_after.get("seq"),
        }
        return _recovered_payload(
            node,
            screen_changed=True,
            pre_obs=pre_observation,
            obs=obs,
            obs_bytes=obs_bytes,
        )

    def _append_is_in_goal(self, held: str, new_text: str) -> bool:
        """True when appending ``new_text`` to ``held`` gives text the task goal
        itself contains (spaces/case ignored): only then is a clear_exist=False
        typing onto a value typed earlier in this run an intentional append and
        not two separate values merged into one field ("Son" + "Dao") (L-056)."""
        goal = str(getattr(self, "task_goal", "") or "")
        if not goal:
            return False
        from artemis.workflow.targets import normalize_field_value

        combined = normalize_field_value(f"{held}{new_text}")
        return bool(combined) and combined in normalize_field_value(goal)

    def _input_overwrites_typed_field(
        self, target_point: list[int] | tuple[int, int], new_text: str
    ) -> tuple[str, str] | None:
        """Before ``input_text`` aimed at a real input field: refuses when that
        field already holds a value ``V`` typed earlier in this run and ``new_text``
        is unrelated to ``V`` (neither contains/is contained by ``V``, nor edits it
        with similarity >= 0.5) (L-037)."""
        nt = str(new_text or "").strip().casefold()
        if not nt:
            return None
        fields = self._normalized_fields()
        if not fields:
            return None
        from artemis.workflow.targets import fold, node_label

        x, y = int(target_point[0]), int(target_point[1])
        margin = 10
        hits = [
            f
            for f in fields
            if f["bounds"][0] - margin <= x <= f["bounds"][2] + margin
            and f["bounds"][1] - margin <= y <= f["bounds"][3] + margin
        ]
        if not hits:
            return None
        target_field = min(
            hits,
            key=lambda f: (f["bounds"][2] - f["bounds"][0]) * (f["bounds"][3] - f["bounds"][1]),
        )
        held_raw = str(target_field.get("text") or "").strip()
        hint_raw = str(target_field.get("hint") or "").strip()
        if not held_raw or (hint_raw and fold(held_raw) == fold(hint_raw)):
            return None
        matched = self._matching_typed_value(held_raw.casefold())
        if matched is None:
            return None
        v_fold = fold(matched)
        nt_fold = fold(nt)
        if not nt_fold or v_fold in nt_fold or nt_fold in v_fold:
            return None
        if difflib.SequenceMatcher(None, v_fold, nt_fold).ratio() >= 0.5:
            return None
        held_fold = fold(held_raw)
        if held_fold in nt_fold or nt_fold in held_fold:
            return None
        if difflib.SequenceMatcher(None, held_fold, nt_fold).ratio() >= 0.5:
            return None
        label = str(target_field.get("hint") or node_label(target_field) or target_field.get("resource-id") or "this field")
        return label, (held_raw if fold(held_raw) == v_fold else matched)

    # --- Wait for the UI to settle (Flash) ---------------------------------------------
    # Measured on an emulator (dHash, 64 bits): consecutive frames of a still
    # screen differ by 0-2 bits (blinking cursor, clock), frames of a transition
    # by 12-35; a tap's effect starts ~0.3-0.5 s after it is injected.
    _SETTLE_STILL_BITS = 2
    _SETTLE_CHANGE_WINDOW_S = 1.0
    _SETTLE_CAP_S = 3.0
    # Actions that usually move to another screen: first wait for the change to
    # start, else a still frame of the OLD screen would pass as "settled".
    _SETTLE_EXPECTS_CHANGE = frozenset({"click", "long_press", "click_sequence", "press_key", "manage_app"})

    @timed("wait")
    async def _wait_screen_settled(
        self, session: Any, raw_name: str, args: dict[str, Any], settle_ms: int
    ) -> dict[str, Any] | None:
        """Waits until the screen stopped moving instead of a fixed delay.

        Phase 1 (actions that usually change the screen): poll quick
        screenshots until the frame differs from the pre-action baseline, up to
        ``_SETTLE_CHANGE_WINDOW_S``. Phase 2: until two consecutive frames are
        within ``_SETTLE_STILL_BITS``, up to ``_SETTLE_CAP_S`` in total. Returns
        the measurements, or None when quick screenshots are unavailable (the
        caller then falls back to the fixed settle delay). Flash only.
        """
        if self.agent_name != "flash" or not hasattr(session, "screenshot_b64"):
            return None
        import base64 as _b64

        # A no-fling drag held still before lifting: the page is already still, so its frames are polled
        # without the driver's 0.3 s pre-capture delay (two frames ~0.6 s faster). Every other action keeps
        # the delay: frames 0.3 s apart are what tells a slow transition from a still screen.
        held = raw_name == "swipe" and getattr(self, "_held_drag", False)

        async def _frame_hash() -> str | None:
            b64 = await (session.screenshot_b64(timeout=2.0, skip_settling=True) if held
                         else session.screenshot_b64(timeout=2.0))
            if not isinstance(b64, str):
                raise TypeError("screenshot_b64 returned no string")
            return dhash_hex(_b64.b64decode(b64))

        started = time.monotonic()
        try:
            if raw_name == "manage_app":
                # A splash screen can sit still before the app's first screen.
                await asyncio.sleep(settle_ms / 1000.0)
            key = str(args.get("key") or "").upper()
            expects_change = raw_name in self._SETTLE_EXPECTS_CHANGE and not (
                raw_name == "press_key" and key not in ("ENTER", "66", "SEARCH", "84", "BACK", "4", "HOME", "3")
            )
            baseline = self._last_image_hash
            changed = False
            prev = await _frame_hash()
            frames = 1
            if expects_change and baseline and prev:
                change_deadline = time.monotonic() + self._SETTLE_CHANGE_WINDOW_S
                while (hamming_distance_hex(prev, baseline) or 0) <= self._SETTLE_STILL_BITS:
                    if time.monotonic() >= change_deadline:
                        break
                    prev = await _frame_hash()
                    frames += 1
                changed = (hamming_distance_hex(prev, baseline) or 0) > self._SETTLE_STILL_BITS
            stable = False
            cap = started + self._SETTLE_CAP_S + (settle_ms / 1000.0 if raw_name == "manage_app" else 0.0)
            while time.monotonic() < cap:
                cur = await _frame_hash()
                frames += 1
                if baseline and not changed:
                    changed = (hamming_distance_hex(cur, baseline) or 0) > self._SETTLE_STILL_BITS
                dist = hamming_distance_hex(prev, cur)
                prev = cur
                if dist is not None and dist <= self._SETTLE_STILL_BITS:
                    stable = True
                    break
        except Exception as exc:
            logger.debug(f"Settle wait unavailable, using fixed delay: {exc}")
            return None
        waited = round(time.monotonic() - started, 3)
        logger.info(
            f"UI settle after {raw_name}: {'stable' if stable else 'still moving (cap)'}"
            f" in {waited}s, {frames} frames, changed={changed}"
        )
        return {"settle_s": waited, "frames": frames, "stable": stable, "changed": changed,
                "expects_change": expects_change}

    @staticmethod
    def _observe_despite_failure(raw_name: str, res: ActionResult) -> bool:
        """Capture the screen after launch failures and wait_for_text timeouts.

        Argument and package lookup errors do not require an observation.
        """
        if raw_name == "manage_app":
            return res.code not in (ActionCode.PACKAGE_NOT_FOUND, ActionCode.INVALID_ARGS)
        if raw_name in ("wait_for_text", "wait_for_screen_change", "wait_until_gone"):
            return res.code is ActionCode.TIMEOUT or res.code is ActionCode.DEVICE_ERROR
        return False

    # --- Argument translation --------------------------------------------------------

    def _translate(
        self,
        raw_name: str,
        args: dict[str, Any],
        state: Any,
        *,
        index_elements: list[dict[str, Any]] | None = None,
    ) -> tuple[str, dict[str, Any], Any, dict[str, Any]]:
        """Maps agent-facing args to wire args; returns (name, args, finalize, recorded).

        ``finalize(res)`` adds client-side context to swipe result messages.
        ``recorded`` holds the target semantics in the Pro Operator's record
        format: the observed element fields of an index target, or the validated
        ``target_description`` of a coordinate target. Focused input and
        directional swipes have no target, so they record nothing.
        ``index_elements`` overrides the list index targets resolve against
        (see :meth:`execute`).
        """
        if raw_name == "click":
            target, recorded = self._resolve_target(
                args.get("target") or args.get("coordinates") or args.get("target_text"),
                "click",
                args,
                state,
                index_elements=index_elements,
            )
            return (
                "click",
                {
                    "target": target,
                    "times": args.get("times", 1),
                    "delay_ms": args.get("delay_ms", 100),
                },
                None,
                recorded,
            )

        if raw_name == "long_press":
            target, recorded = self._resolve_target(
                args.get("target") or args.get("coordinates") or args.get("target_text"),
                "long press",
                args,
                state,
                index_elements=index_elements,
            )
            return (
                "long_press",
                {
                    "target": target,
                    "duration_ms": args.get("duration_ms", args.get("duration", 1000)),
                },
                None,
                recorded,
            )

        if raw_name == "input_text":
            raw_target = args.get("target") or args.get("coordinates") or args.get("target_text")
            target = None
            recorded = {}
            moved_from = self._label_to_field(raw_target, state, index_elements)
            if moved_from is not None:
                raw_target, label_text = moved_from
                recorded["label_retarget"] = f"[{raw_target}] (the field of the label '{label_text}')"
            if raw_target:
                target, recorded = self._resolve_target(
                    raw_target, "input text", args, state, index_elements=index_elements
                )
            return (
                "input_text",
                {
                    "text": args.get("text", ""),
                    "target": target,
                    "clear_exist": args.get("clear_exist", True),
                },
                None,
                recorded,
            )

        if raw_name == "click_sequence":
            sequence = self._resolve_sequence_targets(args, state, index_elements=index_elements)
            recorded = self._require_descriptions(args, len(sequence))
            return (
                "click_sequence",
                {
                    "sequence": sequence,
                    "delay_ms": args.get("delay_ms", 50),
                },
                None,
                recorded,
            )

        if raw_name == "swipe":
            return self._translate_swipe(args, state, index_elements=index_elements)

        if raw_name == "press_key":
            return "press_key", {"key": args.get("key", "BACK")}, None, {}

        if raw_name == "manage_app":
            return (
                "manage_app",
                {
                    "action": args.get("action", "launch"),
                    "app_name": args.get("app_name", ""),
                },
                None,
                {},
            )

        if raw_name == "wait_for_delay":
            return "wait_for_delay", {"time_in_ms": args.get("time_in_ms", 1000)}, None, {}

        if raw_name == "wait_for_screen_change":
            timeout_s = args.get("timeout_s")
            timeout_ms = int(timeout_s * 1000) if timeout_s is not None else args.get("timeout_ms", 25000)
            return (
                "wait_for_screen_change",
                {
                    "timeout_ms": timeout_ms,
                    "region": args.get("region"),
                    "after": args.get("after", "my_action"),
                },
                None,
                {},
            )

        if raw_name == "wait_for_text":
            timeout_s = args.get("timeout_s")
            timeout_ms = int(timeout_s * 1000) if timeout_s is not None else args.get("timeout_ms", 8000)
            return (
                "wait_for_text",
                {
                    "text": args.get("text", ""),
                    "wait_state": args.get("wait_state") or "appear",
                    "timeout_ms": timeout_ms,
                },
                None,
                {},
            )

        if raw_name == "wait_until_gone":
            timeout_s = args.get("timeout_s")
            timeout_ms = int(timeout_s * 1000) if timeout_s is not None else args.get("timeout_ms", 15000)
            return (
                "wait_for_text",
                {
                    "text": args.get("text", ""),
                    "wait_state": "disappear",
                    "timeout_ms": timeout_ms,
                },
                None,
                {},
            )

        # Backend extension: pass the arguments straight through.
        return raw_name, dict(args), None, {}

    def _screen_size(self) -> tuple[int, int]:
        """The device resolution the indexed element list was built against."""
        device = getattr(self.ctx, "device", None)
        width = getattr(device, "device_width", None) if device else None
        height = getattr(device, "device_height", None) if device else None
        return (
            width if isinstance(width, int) and width > 0 else 1080,
            height if isinstance(height, int) and height > 0 else 2400,
        )

    def _resolve_target_text(
        self,
        target_text: str,
        label: str,
        state: Any,
        *,
        index_elements: list[dict[str, Any]] | None = None,
    ) -> tuple[list[int], dict[str, Any]]:
        target_clean = target_text.strip()
        if not target_clean:
            raise _ArgError(f"Error during {label}: target_text cannot be empty.")

        # 1. Resolve target_text against the live screen (commitment safety is enforced
        #    on the resolved element by CommitmentGateMixin, with no hardcoded word list).
        from artemis.utils.screen_diff import find_matching_text_elements

        elements = self._index_elements(state, index_elements) if state is not None else index_elements
        width, height = self._screen_size()

        matches = find_matching_text_elements(elements, target_clean, width=width, height=height)

        if not matches:
            raise _ArgError(
                f"Anchor Guard: target_text '{target_clean}' for {label} was not found on screen. "
                f"Aborting chain to request fresh AI observation."
            )

        # 2. Ambiguity Guard: Multiple candidates with top match score at different screen locations
        top_score = matches[0].get("_match_score", 1)
        top_matches = [m for m in matches if m.get("_match_score") == top_score]
        if len(top_matches) > 1:
            centers = []
            for m in top_matches:
                c = m.get("center")
                if not c:
                    b = m.get("_parsed_bounds") or m.get("bounds")
                    if isinstance(b, (list, tuple)) and len(b) == 4:
                        c = [(b[0] + b[2]) // 2, (b[1] + b[3]) // 2]
                if c:
                    centers.append(c)
            if len(centers) > 1:
                c0 = centers[0]
                distinct = any(abs(c[0] - c0[0]) > 40 or abs(c[1] - c0[1]) > 40 for c in centers[1:])
                if distinct:
                    raise _ArgError(
                        f"Anchor Guard: target_text '{target_clean}' for {label} is ambiguous "
                        f"({len(top_matches)} matches found at different positions). "
                        f"Aborting chain to request AI decision."
                    )

        best_match = matches[0]

        # 3. Occlusion Guard
        if best_match.get("occluded") or best_match.get("is_occluded"):
            raise _ArgError(
                f"Anchor Guard: target_text '{target_clean}' for {label} is occluded or obscured. "
                f"Aborting chain."
            )

        # 4. Resolve normalized [x, y] coordinates
        center = best_match.get("center")
        if center and len(center) == 2:
            nx = int(max(0, min(1000, round(center[0] * 1000 / max(1, width)))))
            ny = int(max(0, min(1000, round(center[1] * 1000 / max(1, height)))))
            point = [nx, ny]
        else:
            bounds = best_match.get("_parsed_bounds") or best_match.get("bounds")
            if bounds and len(bounds) == 4:
                l, t, r, b = bounds
                cx = (l + r) // 2
                cy = (t + b) // 2
                nx = int(max(0, min(1000, round(cx * 1000 / max(1, width)))))
                ny = int(max(0, min(1000, round(cy * 1000 / max(1, height)))))
                point = [nx, ny]
            else:
                raise _ArgError(f"Anchor Guard: target_text '{target_clean}' has no valid coordinates.")

        recorded = {
            "target_text": target_clean,
            "target_bounds": best_match.get("bounds"),
            "target_class": best_match.get("class"),
            "target_resource_id": best_match.get("resource_id") or best_match.get("resource-id"),
            "snapped_to_text": best_match.get("text") or target_clean,
        }
        return point, recorded

    def _resolve_target(
        self,
        raw: Any,
        label: str,
        args: dict[str, Any],
        state: Any,
        *,
        index_elements: list[dict[str, Any]] | None = None,
    ) -> tuple[list[int], dict[str, Any]]:
        """Resolves a point target to ``([x, y] normalized, recorded semantics)``.

        An element index carries observed semantics (text, bounds, id, class
        straight from the indexed list); a coordinate pair carries only the
        model's own ``target_description``. The two never mix (Pro parity).
        Supports dynamic element targeting via ``target_text`` with Anchor Guard.
        """
        target_text_val = args.get("target_text")
        if target_text_val:
            return self._resolve_target_text(str(target_text_val).strip(), label, state, index_elements=index_elements)

        target = normalize_coordinate_target(raw)
        if isinstance(target, bool):
            target = None
        if isinstance(target, (int, float)):
            return self._resolve_index(int(target), label, state, index_elements=index_elements)
        if isinstance(target, (list, tuple)) and len(target) == 2:
            recorded = self._require_description(args, label)
            point = [int(target[0]), int(target[1])]
            width, height = self._screen_size()
            listed = self._index_elements(state, index_elements) if state is not None else index_elements
            # A model-estimated point is moved to the center of the listed
            # element its description names, when it lands on or near it;
            # failing that, a copied bounds corner moves to its element's center.
            snap = snap_to_named_element(
                point,
                recorded.get("target_description"),
                listed,
                width,
                height,
            )
            if snap is not None and snap.point != point:
                logger.info(
                    f"Snapped {label} {point} -> {snap.point} (center of '{snap.element_text}')"
                )
                recorded = {
                    **recorded,
                    "snapped_from": point,
                    "snapped_to_text": snap.element_text,
                    "target_bounds": snap.element_bounds,
                }
                point = snap.point
            else:
                corner = _snap_corner_to_center(point, listed, width, height)
                if corner is not None:
                    logger.info(f"Snapped {label} {point} -> {corner} (copied a bounds corner)")
                    recorded = {**recorded, "snapped_from": point}
                    point = corner
            return point, recorded
        raise _ArgError(
            f"Error during {label}: Invalid target format: {raw!r}. Use an element"
            " index from the Visible UI Elements list (e.g. 3) or normalized [x, y]"
            " coordinates with a target_description."
        )

    def _resolve_index(
        self,
        index: int,
        label: str,
        state: Any,
        *,
        index_elements: list[dict[str, Any]] | None = None,
    ) -> tuple[list[int], dict[str, Any]]:
        """Maps an element index onto the element's center (normalized 0-1000).

        The recorded fields are what the Operator records for an index target,
        with bounds normalized like every other Flash coordinate. The index is
        resolved against ``index_elements`` when given, else against the
        state's current list.
        """
        elements = self._index_elements(state, index_elements)
        if not 1 <= index <= len(elements):
            hint = (
                " The list is empty on this screen."
                if not elements
                else f" Active index range is 1 to {len(elements)}."
            )
            raise _ArgError(
                f"Error during {label}: Invalid target index {index}.{hint} Use an index"
                " shown in the Visible UI Elements list, or normalized [x, y]"
                " coordinates with a target_description (ask_explorer can locate an"
                " element that is visible but not listed)."
            )
        element = elements[index - 1]
        width, height = self._screen_size()

        def _norm_x(v: Any) -> int:
            return int(max(0, min(1000, round(float(v) * 1000 / max(1, width)))))

        def _norm_y(v: Any) -> int:
            return int(max(0, min(1000, round(float(v) * 1000 / max(1, height)))))

        center = element.get("center")
        if not (isinstance(center, (list, tuple)) and len(center) == 2):
            raise _ArgError(f"Error during {label}: element [{index}] has no usable center.")
        bounds = element.get("bounds")
        norm_bounds = None
        if isinstance(bounds, (list, tuple)) and len(bounds) == 4:
            norm_bounds = [
                _norm_x(bounds[0]),
                _norm_y(bounds[1]),
                _norm_x(bounds[2]),
                _norm_y(bounds[3]),
            ]
        recorded = {
            "target_text": element.get("text"),
            "target_bounds": norm_bounds,
            "target_resource_id": element.get("resource_id"),
            "target_class": element.get("class"),
        }
        if element.get("is_keyboard"):
            recorded["target_is_keyboard"] = True
        return [_norm_x(center[0]), _norm_y(center[1])], recorded

    @staticmethod
    def _require_description(args: dict[str, Any], label: str) -> dict[str, Any]:
        """Validate and trim the coordinate target description for the action record."""
        description = args.get("target_description")
        if not (isinstance(description, str) and description.strip()):
            raise _ArgError(
                f"Error during {label}: 'target_description' is required (what the"
                " target is, in a few words)."
            )
        return {"target_description": description.strip()}

    @staticmethod
    def _require_descriptions(args: dict[str, Any], count: int) -> dict[str, Any]:
        """``click_sequence``: one description per sequence entry, in order.

        Returns the cleaned statements as the recorded ``target_descriptions`` field.
        """
        descriptions = args.get("target_descriptions")
        if isinstance(descriptions, str):
            descriptions = [descriptions]
        if (
            not isinstance(descriptions, (list, tuple))
            or len(descriptions) != count
            or not all(isinstance(d, str) and d.strip() for d in descriptions)
        ):
            raise _ArgError(
                "Error during click sequence: 'target_descriptions' is required, one"
                f" non-empty entry per sequence entry ({count} expected)."
            )
        return {"target_descriptions": [d.strip() for d in descriptions]}

    def _resolve_sequence_targets(
        self,
        args: dict[str, Any],
        state: Any,
        *,
        index_elements: list[dict[str, Any]] | None = None,
    ) -> list[list[int]]:
        """Points of a click_sequence: listed indices (``targets``) resolve to element
        centers; coordinate pairs (``sequence``) are moved to an element's center when
        they copy its bounds' top-left corner or when their description names it
        (run 463a9045: keypad corners [658, 615] tapped instead of centers)."""
        raw_targets = args.get("targets")
        if isinstance(raw_targets, str):
            try:
                raw_targets = json.loads(raw_targets)
            except ValueError:
                raw_targets = None
        if isinstance(raw_targets, (list, tuple)) and raw_targets:
            points: list[list[int]] = []
            for position, raw in enumerate(raw_targets, start=1):
                if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
                    raise _ArgError(
                        f"Error during click sequence: targets entry {position} ({raw!r}) is not an"
                        " element index."
                    )
                try:
                    index = int(raw)
                except ValueError:
                    raise _ArgError(
                        f"Error during click sequence: targets entry {position} ({raw!r}) is not an"
                        " element index."
                    ) from None
                point, _ = self._resolve_index(index, "click sequence", state, index_elements=index_elements)
                points.append([int(point[0]), int(point[1])])
            return points
        sequence = self._resolve_sequence(args.get("sequence") or [])
        elements = self._index_elements(state, index_elements) if state is not None else index_elements
        if not elements:
            return sequence
        width, height = self._screen_size()
        descriptions = args.get("target_descriptions") or []
        out: list[list[int]] = []
        for i, point in enumerate(sequence):
            desc = descriptions[i] if isinstance(descriptions, list) and i < len(descriptions) else None
            snap = snap_to_named_element(point, desc, elements, width, height)
            moved = snap.point if snap is not None else None
            if moved is None or moved == point:
                moved = _snap_corner_to_center(point, elements, width, height)
            if moved is not None and moved != point:
                logger.info(f"Snapped click sequence point {point} -> {moved}")
            out.append(moved or point)
        return out

    @staticmethod
    def _resolve_sequence(sequence: Any) -> list[list[int]]:
        """Normalize click_sequence entries to coordinate pairs; reject element indices."""
        if isinstance(sequence, str):
            sequence_str = sequence.strip()
            try:
                sequence = json.loads(sequence_str)
            except ValueError:
                try:
                    sequence = ast.literal_eval(sequence_str)
                except (ValueError, SyntaxError, TypeError, RecursionError):
                    pass

        if not isinstance(sequence, (list, tuple)):
            raise _ArgError(f"Error during click sequence: Invalid sequence format: {sequence}")

        resolved: list[list[int]] = []
        for position, raw_target in enumerate(sequence, start=1):
            target = normalize_coordinate_target(raw_target)
            if isinstance(target, (int, float)) and not isinstance(target, bool):
                raise _ArgError(
                    f"Error during click sequence: entry {position} ({raw_target!r}) is an"
                    " element index; put element indices in 'targets' (e.g. targets=[9, 17])"
                    " and keep 'sequence' for [x, y] coordinate pairs (use ask_explorer to"
                    " locate an unlisted target)."
                )
            if isinstance(target, (list, tuple)) and len(target) == 2:
                nx, ny = int(target[0]), int(target[1])
            else:
                raise _ArgError(f"Error during click sequence: Invalid target format: {raw_target}")
            if not (0 <= nx <= 1000 and 0 <= ny <= 1000):
                raise _ArgError(
                    f"Error during click sequence: entry {position} {[nx, ny]} is off the screen. Points are 0-1000"
                    " of the width and height, not pixels. Pass the indices of listed elements in 'targets'."
                )
            resolved.append([nx, ny])
        return resolved

    def _label_at(self, elements: Any, point: Any) -> str:
        """Text of the smallest labelled element containing ``point`` (0-1000)."""
        from artemis.utils.screen_diff import flatten_hierarchy, robust_parse_bounds

        if not elements or not point:
            return ""
        width, height = self._screen_size()
        px = point[0] * width / 1000.0
        py = point[1] * height / 1000.0
        best: tuple[float, str] | None = None
        for el in flatten_hierarchy(elements):
            label = str(
                el.get("text") or el.get("content-desc") or el.get("content_description") or ""
            ).strip()
            if not label:
                continue
            bounds = robust_parse_bounds(el.get("bounds"))
            if not bounds:
                continue
            l, t, r, b = bounds
            if l <= px <= r and t <= py <= b:
                area = float(max(1, (r - l) * (b - t)))
                if best is None or area < best[0]:
                    best = (area, label)
        return best[1] if best else ""

    def _label_to_field(
        self, raw_target: Any, state: Any, index_elements: list[dict[str, Any]] | None
    ) -> tuple[int, str] | None:
        """input_text aimed at a form label (plain text) with its input field right below: (field index, label)."""
        try:
            idx = int(raw_target)
        except (TypeError, ValueError):
            return None
        elements = self._index_elements(state, index_elements)
        label = next((e for e in elements if e.get("index") == idx), None)
        if label is None:
            return None
        from artemis.vision.input_fields import field_under_label

        width = int(getattr(getattr(self.ctx, "device", None), "device_width", 0) or 0)
        if width <= 0:
            width = max((int(e["bounds"][2]) for e in elements if e.get("bounds")), default=720)
        field = field_under_label(label, elements, width)
        if field is None or field.get("index") is None:
            return None
        return int(field["index"]), str(label.get("text") or label.get("label") or "").strip()

    @staticmethod
    def _index_elements(
        state: Any, index_elements: list[dict[str, Any]] | None
    ) -> list[dict[str, Any]]:
        """The element list index targets resolve against (``None`` -> state)."""
        if index_elements is not None:
            return index_elements
        return getattr(state, "indexed_elements", None) or []

    def _swipe_manner(
        self, args: dict[str, Any], elements: list[dict[str, Any]] | None, width: int, height: int, retry: bool
    ) -> dict[str, Any]:
        """How a page scroll is drawn: a held drag that keeps rows of this screen in sight, unless the caller set its
        own. Plain where no rows are on screen, and on the second try: a full-screen pager turns only on a flick."""
        from artemis.vision.svg_swipe import HELD_DRAG, has_rows

        raw = getattr(self.ctx, "_form_probe_swipe_override", None)
        own = raw if isinstance(raw, dict) else {}
        kb = getattr(self.ctx, "last_svg_keyboard_top", None)
        if args.get("direction") not in ("up", "down") or retry and not own.get("hold_ms") or not own and (
            getattr(self, "_flick_pages", False) or not has_rows(elements, width, height, kb if isinstance(kb, int) else None)
        ):
            return own
        manner = {**HELD_DRAG, **own}
        if not own:
            manner["max_span_norm"] = int(manner["max_span_norm"] * getattr(self, "_swipe_shorten", 1.0))
        return manner

    def _lost_rows_note(
        self, pre: list[dict[str, Any]], post: list[dict[str, Any]], direction: str, height: int, retried: bool
    ) -> str:
        """After a page scroll: no row of the screen before is left, so the ones between may be unseen. The next
        swipes are shorter until rows are kept again."""
        from artemis.agents.flash.scroll_anchor import scroll_shift

        if isinstance(getattr(self.ctx, "_form_probe_swipe_override", None), dict):
            return ""  # the caller measures its own strokes
        _, kept = scroll_shift(pre, post, height)
        if not self._held_drag:
            # a page the held drag did not move and a flick turned whole: flick it at once from now on
            self._flick_pages = not kept and (retried or getattr(self, "_flick_pages", False))
            return ""
        if kept:
            self._swipe_shorten = min(1.0, getattr(self, "_swipe_shorten", 1.0) / 0.85)
            return ""
        self._swipe_shorten = max(0.4, getattr(self, "_swipe_shorten", 1.0) * 0.6)
        back = {"down": "up", "up": "down"}[direction]
        return (f" No row of the screen before was recognised here, so rows between may have been skipped. If you are reading or"
                f" looking for something, swipe direction='{back}' once to see them.")

    def _svg_safe_swipe(
        self,
        args: dict[str, Any],
        scroll_direction: Any,
        state: Any,
        index_elements: list[dict[str, Any]] | None,
        width: int,
        height: int,
        avoid_x: int | None,
        probe_ov: dict[str, Any],
        retry_mid: bool = False,
    ) -> tuple[int, int, int, int] | None:
        """SVG mode: a directional scroll kept off the keyboard, pinned bars and small controls."""
        from artemis.vision.svg_swipe import safe_swipe

        elements = self._index_elements(state, index_elements) if state is not None else index_elements
        container = None
        if args.get("target") is not None:
            box = resolve_scrollable_container_bounds(
                target=args.get("target"), indexed_elements=elements, screen_width=width, screen_height=height
            )
            if box != [0, 0, width, height]:
                container = tuple(int(v) for v in box)
        return safe_swipe(
            finger_direction_for_scroll(scroll_direction),
            elements,
            width,
            height,
            kb_top=kb if isinstance(kb := getattr(self.ctx, "last_svg_keyboard_top", None), int) else None,
            container=container,
            avoid_x=avoid_x,
            max_span_norm=args.get("max_span_norm") or probe_ov.get("max_span_norm"),
            travel=probe_ov.get("travel"),
            retry=retry_mid,
            still_zones=live_still_zones(getattr(self, "_still_zones", None), elements, height),
        )

    def _banner_swipe(
        self, args: dict[str, Any], state: Any, index_elements: list[dict[str, Any]] | None, width: int, height: int
    ) -> tuple[str, dict[str, Any], Any, dict[str, Any]] | None:
        """``swipe(target=<data-i inside a banner over the app>)``: flick the banner up to hide it (a heads-up
        notification goes back to the shade). Without this the swipe would run inside the tapped piece of
        the banner (a "Stop" button) and press it."""
        box = getattr(self.ctx, "last_svg_banner", None)
        if not box or args.get("start") or args.get("to_percent") is not None:
            return None
        try:
            idx = int(args.get("target"))
        except (TypeError, ValueError):
            return None
        elements = self._index_elements(state, index_elements) or []
        el = elements[idx - 1] if 0 < idx <= len(elements) else None
        if not isinstance(el, dict) or not el.get("overlay"):
            return None
        from artemis.vision.overlay_banner import hide_gesture

        x1, y1, x2, y2 = hide_gesture(box)

        def _norm(v: float, size: int) -> int:
            return int(max(0, min(1000, round(v * 1000 / max(1, size)))))

        start, end = [_norm(x1, width), _norm(y1, height)], [_norm(x2, width), _norm(y2, height)]

        def finalize(res: ActionResult) -> str:
            return "Hid the banner (flicked it up)." if res.ok else f"Error hiding the banner: {res.detail}"

        resolved = {"coordinates": start + end, "normalized_coordinates": start + end,
                    "normalized_start_coordinates": start, "normalized_end_coordinates": end,
                    "target_description": "banner over the app -> hidden"}
        return "swipe", {"start": start, "end": end, "duration_ms": 200}, finalize, resolved

    def _slider_swipe(
        self, args: dict[str, Any], state: Any, index_elements: list[dict[str, Any]] | None, width: int, height: int
    ) -> tuple[str, dict[str, Any], Any, dict[str, Any]] | None:
        """``swipe(target=<slider index>, to_percent=P)``: drag computed from the slider's track box."""
        pct = args.get("to_percent")
        if pct is None or isinstance(pct, bool):
            return None
        try:
            pct = float(pct)
            idx = int(args.get("target"))
        except (TypeError, ValueError):
            raise _ArgError("Error during swipe: to_percent needs target = the slider's element index.") from None
        elements = self._index_elements(state, index_elements) or []
        el = elements[idx - 1] if 0 < idx <= len(elements) else None
        if not isinstance(el, dict) or not el.get("bounds"):
            raise _ArgError(f"Error during swipe: element {idx} is not on the current screen.")
        b = el["bounds"]
        if (b[2] - b[0]) < 2 * (b[3] - b[1]):
            raise _ArgError(f"Error during swipe: element {idx} is not a horizontal slider.")
        from artemis.vision.svg_swipe import slider_drag

        x1, y1, x2, y2 = slider_drag(b, el.get("data_state"), pct)

        def _norm(v: float, size: int) -> int:
            return int(max(0, min(1000, round(v * 1000 / max(1, size)))))

        start, end = [_norm(x1, width), _norm(y1, height)], [_norm(x2, width), _norm(y2, height)]
        label = str(el.get("text") or f"slider {idx}")

        def finalize(res: ActionResult) -> str:
            if not res.ok:
                return f"Error setting slider: {res.detail}"
            return f"Dragged '{label}' to {pct:g}%."

        resolved = {"coordinates": start + end, "normalized_coordinates": start + end,
                    "normalized_start_coordinates": start, "normalized_end_coordinates": end,
                    "target_description": f"{label} -> {pct:g}%"}
        return "swipe", {"start": start, "end": end, "duration_ms": 600}, finalize, resolved

    def _sheet_handle_swipe(
        self, args: dict[str, Any], state: Any, index_elements: list[dict[str, Any]] | None
    ) -> tuple[str, dict[str, Any], Any, dict[str, Any]] | None:
        """``swipe(target=<drag-handle index>)``: drag a bottom sheet's grab bar down to the
        bottom edge to close the sheet, whatever direction was given (L-168)."""
        try:
            idx = int(args.get("target"))
        except (TypeError, ValueError):
            return None
        elements = self._index_elements(state, index_elements) or []
        el = elements[idx - 1] if 0 < idx <= len(elements) else None
        if not isinstance(el, dict) or el.get("data_kind") != "drag-handle" or not el.get("bounds"):
            return None
        width, height = self._screen_size()
        b = el["bounds"]

        def _norm(v: float, size: int) -> int:
            return int(max(0, min(1000, round(v * 1000 / max(1, size)))))

        x = _norm((b[0] + b[2]) / 2, width)
        start, end = [x, _norm((b[1] + b[3]) / 2, height)], [x, 960]

        def finalize(res: ActionResult) -> str:
            if not res.ok:
                return f"Error dragging the sheet's grab bar: {res.detail}"
            return "Dragged the sheet's grab bar down to the bottom edge (to close the sheet)."

        resolved = {"coordinates": start + end, "normalized_coordinates": start + end,
                    "normalized_start_coordinates": start, "normalized_end_coordinates": end,
                    "target_description": "sheet grab bar -> bottom edge"}
        return "swipe", {"start": start, "end": end, "duration_ms": 350}, finalize, resolved

    def _translate_swipe(
        self,
        args: dict[str, Any],
        state: Any,
        *,
        index_elements: list[dict[str, Any]] | None = None,
        retry_mid: bool = False,
        avoid_x: int | None = None,
    ) -> tuple[str, dict[str, Any], Any, dict[str, Any]]:
        self._held_drag = False
        width, height = self._screen_size()
        banner = self._banner_swipe(args, state, index_elements, width, height)
        if banner is not None:
            return banner
        slider = self._slider_swipe(args, state, index_elements, width, height)
        if slider is not None:
            return slider
        handle = self._sheet_handle_swipe(args, state, index_elements)
        if handle is not None:
            return handle
        probe_ov = self._swipe_manner(args, self._index_elements(state, index_elements), width, height, retry_mid)
        default_duration = args.get("duration", probe_ov.get("duration", 400))
        kind, target, final_duration = parse_swipe_parameters(
            dict(args), default_duration=default_duration
        )

        if kind == "direction":
            dir_name = target
            raw_obs = getattr(self.ctx, "last_raw_observation", None)
            ui_tree = (getattr(state, "latest_ui_hierarchy", None) if state else None) or (
                raw_obs.get("elements") if isinstance(raw_obs, dict) else None
            )
            if isinstance(raw_obs, dict) and raw_obs.get("width") and raw_obs.get("height"):
                width = int(raw_obs["width"])
                height = int(raw_obs["height"])
            swipe_debug: dict[str, Any] = {"direction": dir_name}
            svg_xy = self._svg_safe_swipe(args, target, state, index_elements, width, height, avoid_x, probe_ov, retry_mid)
            x1, y1, x2, y2, smart_dur = compute_smart_swipe_coordinates(
                direction=finger_direction_for_scroll(target),
                target=args.get("target"),
                indexed_elements=self._index_elements(state, index_elements) if state else None,
                ui_hierarchy=ui_tree,
                width=width,
                height=height,
                duration=final_duration,
                retry_mid=retry_mid,
                avoid_x=avoid_x,
                max_span_norm=args.get("max_span_norm") or probe_ov.get("max_span_norm"),
                debug_out=swipe_debug,
            )
            if svg_xy is not None:
                # SVG mode: no UI tree, so the tree-based safe swipe and keyboard check above saw
                # nothing; use the SVG/dumpsys obstacles (keyboard, pinned bars, small controls).
                x1, y1, x2, y2 = svg_xy
                swipe_debug.setdefault("adjustments", []).append("svg_safe_swipe")
            pre_y1, pre_y2 = y1, y2
            y1, y2 = _keep_vertical_swipe_above_keyboard(y1, y2, ui_tree, width, height)
            if (y1, y2) != (pre_y1, pre_y2):
                swipe_debug.setdefault("adjustments", []).append("above_keyboard")

            def _norm(v: float, size: int) -> int:
                return int(max(0, min(1000, round(v * 1000 / max(1, size)))))

            def finalize(res: ActionResult) -> str:
                if not res.ok:
                    return f"Error swiping {dir_name}: {res.detail}"
                return f"Scrolled {dir_name}."

            start = [_norm(x1, width), _norm(y1, height)]
            end = [_norm(x2, width), _norm(y2, height)]
            swipe_debug["start"] = start
            swipe_debug["end"] = end
            swipe_debug["duration_ms"] = smart_dur
            # The swipe actually sent (moved off floating buttons / the keyboard):
            # recorded on the step so the trace and the UI overlay show where it
            # really ran, not the generic direction default (L-030).
            resolved = {
                "coordinates": start + end,
                "normalized_coordinates": start + end,
                "normalized_start_coordinates": start,
                "normalized_end_coordinates": end,
                "swipe_debug": swipe_debug,
            }
            wire = {"start": start, "end": end, "duration_ms": smart_dur}
            hold_ms = probe_ov.get("hold_ms")
            if isinstance(hold_ms, int) and hold_ms > 0:
                wire["hold_ms"] = hold_ms  # stop where the finger stops (L-167)
                swipe_debug["hold_ms"] = hold_ms
                self._held_drag = True
            return ("swipe", wire, finalize, resolved)

        if kind == "coords":
            x1, y1, x2, y2 = target
            recorded = self._require_description(args, "swipe")

            def finalize(res: ActionResult) -> str:
                if not res.ok:
                    return f"Error dragging: {res.detail}"
                return f"Swiped from [{x1}, {y1}] to [{x2}, {y2}] (normalized)."

            return (
                "swipe",
                {
                    "start": [int(x1), int(y1)],
                    "end": [int(x2), int(y2)],
                    "duration_ms": final_duration,
                },
                finalize,
                recorded,
            )

        raise _ArgError(f"Error during swipe: Invalid direction: {args}")

    # --- Non-device tools (stay agent-side) ------------------------------------------

    async def _execute_agent_tool(
        self,
        raw_name: str,
        name: str,
        args: dict[str, Any],
        tool_call_id: str,
        state: Any,
    ) -> ToolExecutionResult:
        span = TraceSpan(name=raw_name, trace_type="tool", ctx=self.ctx)
        span.payload = {"args": args}
        ok: bool | None = None
        blocks: list[dict[str, Any]] | None = None
        with span:
            if raw_name == "read_note":
                text = await self._read_note(
                    args.get("key", ""), args.get("start_line"), args.get("end_line")
                )
            elif raw_name == "list_notes":
                text = await self._list_notes()
            elif raw_name == "video_analyzer":
                text, ok = await self._video_analyzer(
                    args.get("time_description") or args.get("TimeDescription") or "",
                    args.get("purpose") or args.get("Purpose") or "",
                )
            elif raw_name in HISTORY_TOOL_NAMES:
                text, blocks = await self._history_tool(raw_name, args)
            else:
                text, ok = await self._ask_explorer(
                    # ``task_description`` is the pre-contract argument name
                    # kept for old MCP clients.
                    args.get("query") or args.get("task_description") or "",
                    args.get("context_feedback"),
                    state,
                )
            span.result = {"outcome": text}
            if ok is False:
                span.status = "failed"
                span.error = text

        # The Explorer and the video analyzer report their status explicitly;
        # note and history texts carry it structurally (a ``ToolFailure``), so a
        # history lookup's "no match" answer is an answer, not an error.
        if ok is None:
            ok = not is_tool_failure(text)
        return ToolExecutionResult(
            tool_call_id=tool_call_id,
            tool_name=name,
            status="success" if ok else "error",
            text_summary=text,
            # Content blocks (a step screenshot) ride along for callers that
            # forward multimodal tool results; the text summary stays complete.
            raw_result=blocks,
        )

    async def _read_note(self, key: str, start_line: int | None, end_line: int | None) -> str:
        try:
            base_dir = self.ctx.data_engine.base_dir if self.ctx.data_engine else None
            if not base_dir:
                return format_read_note_failure(key, "DataEngine not initialized.")
            return read_note_content(base_dir, key, start_line, end_line)
        except Exception as e:
            return format_read_note_failure(key, str(e))

    async def _list_notes(self) -> str:
        try:
            base_dir = self.ctx.data_engine.base_dir if self.ctx.data_engine else None
            if not base_dir:
                return format_list_notes_failure("DataEngine not initialized.")
            return format_list_notes_success(list_notes_info(base_dir))
        except Exception as e:
            return format_list_notes_failure(str(e))

    async def _history_tool(
        self, raw_name: str, args: dict[str, Any]
    ) -> tuple[str, list[dict] | None]:
        """Runs one of the shared history tools (the same instances the Pro
        agents bind), dispatched generically by name.

        Returns the text answer and, for a screenshot, the multimodal content
        blocks the tool produced.
        """
        tool = history_tool_by_name(raw_name)
        if tool is None:
            return ToolFailure(f"Error: Tool '{raw_name}' not supported."), None
        accepted = {k: v for k, v in args.items() if k in tool.args_schema.model_fields}
        try:
            result = await tool.execute(ctx=self.ctx, **accepted)
        except Exception as e:
            logger.error(f"Error running {raw_name}: {e}")
            return ToolFailure(f"{raw_name} failed: {e}"), None
        text, images = split_multimodal_result(result)
        if images:
            return text or "Screenshot attached.", result
        return text, None

    async def _video_analyzer(self, time_description: str, purpose: str) -> tuple[str, bool]:
        """Runs the video-analyzing subagent over the session recording.

        Same subagent the Pro operator's ``video_analyzer`` LangChain tool
        delegates to; imported lazily because the video stack is heavy.
        """
        from artemis.agents.video_analyzer.video_analyzer import VideoAnalyzer

        try:
            outcome, status = await VideoAnalyzer(self.ctx).run(time_description, purpose)
        except Exception as e:
            logger.error(f"Error running video analyzer: {e}")
            return f"Error running video analyzer: {e}", False
        if status in ("failed", "error"):
            return f"Video analysis failed: {outcome}", False
        return outcome, True

    def _explorer_llm(self) -> Any:
        """Text model for the SVG explorer: the configured ``explorer`` role, else the safety judge's model."""
        try:
            from artemis.services.llm import get_llm

            return get_llm(self.ctx, name="explorer")
        except Exception as err:  # pylint: disable=broad-exception-caught
            logger.warning(f"SVG explorer: no explorer model ({err}); reusing the safety judge model")
            return getattr(self, "safety_judge_llm", None)

    async def _ask_explorer(
        self, query: str, context_feedback: str | None, state: Any
    ) -> tuple[str, bool]:
        """Runs the Explorer pipeline for this executor's agent; returns ``(text, ok)``.

        ``ok`` is False only when the Explorer run itself failed: a clean
        "not found" is a successful answer the agent has to reason about.
        """
        # Imported lazily: the explorer stack is heavy and recursive (it spawns an LLM
        # sub-agent), which is also why it must never live behind the action server.
        from artemis.agents.explorer.svg_locate import locate_in_svg

        svg_obs = getattr(self.ctx, "last_svg_observation", None)
        if not isinstance(svg_obs, dict):
            return "ask_explorer: no screen observed yet; observe the screen first.", False
        # The model reads the same SVG text the agent sees and answers with its data-i numbers; no screenshot
        # goes to a model (L-151: the old flash Explorer sent one to an object detector).
        return await locate_in_svg(self._explorer_llm(), query, context_feedback or "", svg_obs)
