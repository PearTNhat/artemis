"""SVG-only commitment & prohibition gate mixin for McpActionExecutor (L-132).

Replaces XML-based ``_guard_commitment_block`` / ``_guard_morphed_commitment``
and all hardcoded commitment regexes with:
1. Inverted harmless-action filtering (active ONLY for pure final-commitment
   rules; never skips ``image`` controls).
2. Live screenshot pixel comparison strictly inside the target element's
   ``bounds`` (tolerance + 1 retry for settling animation, fail-closed on
   capture failure, zero XML).
3. Stateless Prompt-2 evaluation via :class:`TapSafetyJudge` (reusing the
   active LLM by default, optional VL crop when the judge model supports vision).
4. Minimal-card policy: ``forbid`` refuses immediately without popping a card
   on the first attempt (2nd attempt in ``ask`` mode asks the user); ``unsure``
   asks the user on a 2-button card in ``ask`` mode or refuses fail-closed.
"""

from __future__ import annotations

import asyncio
import base64
from io import BytesIO
import os
import time
from typing import Any, NamedTuple

from artemis.agents.flash.user_rules import NO_COMMITMENT_RULE
from artemis.mcp.tap_safety_judge import (
    TapSafetyJudge,
    build_judge_screen_context,
    element_label,
    is_harmless_action,
    is_pure_no_commitment_rules,
)
from artemis.utils.screen_diff import robust_parse_bounds
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_LIVE_RETRY_DELAY_S = 0.25
_MOVED_RATIO = 0.22  # share of a field's box drawn anew


def commitment_block_enabled() -> bool:
    """``ARTEMIS_BLOCK_COMMITMENT_TAPS``: hard-forbid flagged taps (unattended test runs)."""
    return os.environ.get("ARTEMIS_BLOCK_COMMITMENT_TAPS", "").strip().lower() in ("1", "true", "yes", "on")


#: Marks a message typed mid-run in the judge's rule list (explained in JUDGE_SYSTEM_PROMPT).
TYPED_NOTE_PREFIX = "User instruction typed during the run:"


_GO_ON = (
    "Do not tap it again. This does not end the task: pick something else that fits the user's request and go on; "
    "report failed only when nothing else on the way to the goal is possible."
)


def run_notes(notes: Any) -> list[str]:
    """Prohibition/stop notes the user typed during the run.

    Corrections given on the rules card before the start ("before start") were
    re-extracted into the confirmed rules, and notes explicitly classified as
    operational instructions (``kind == "instruction"``) do not arm the
    prohibition gate. Unclassified / legacy notes default to prohibition
    (fail-closed).
    """
    from artemis.agents.flash.user_rules import NOTE_KIND_INSTRUCTION, unpack_note

    out: list[str] = []
    for note in notes or []:
        label, text, kind = unpack_note(note)
        if label.strip().lower() == "before start":
            continue
        if kind == NOTE_KIND_INSTRUCTION:
            continue
        text = " ".join(str(text or "").split())
        if text:
            out.append(text)
    return out


class CommitmentBlockError(ValueError):
    """Action refusal from the commitment / prohibition gate.

    ``hard=False``: a refused step the user could still have undone (a choice, a page). The run goes on
    another way, so it does not count as a blocked final commitment."""

    def __init__(self, message: str, *, hard: bool = True) -> None:
        super().__init__(message)
        self.hard = hard


class TargetMovedError(CommitmentBlockError):
    """The target's box changed on the live screen: nothing sent, and no rule was about to be broken (L-181)."""

    def __init__(self, point: Any) -> None:
        where = list(point) if isinstance(point, (list, tuple)) else point
        super().__init__(
            f"Not sent: the target at {where} changed on the live screen before the action (content finished "
            "loading, or something opened over it). Nothing was tapped or typed. The current screen follows: find "
            "the target on it and act there; if a popup, ad or notification covers the page, close it first. If "
            "the item you meant is not on the current screen, do not tap a different item in its place: it may "
            "still be drawing or covered (wait_for_screen_change), or be further along the page (L-218).",
            hard=False,
        )


class JudgedTarget(NamedTuple):
    """A target the safety judge ruled on, with the live frame it was shown."""

    point: Any
    bounds: Any
    frame: bytes
    at: float  # time.monotonic() of the frame


def _decode_image_array(raw: bytes) -> Any:
    """Fast JPEG/PNG decode to HxWx3 uint8 array (OpenCV first, PIL fallback)."""
    try:
        import cv2
        import numpy as np

        buf = np.frombuffer(raw, dtype=np.uint8)
        arr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if arr is not None and arr.ndim == 3 and arr.shape[2] >= 3:
            return arr[:, :, :3]
    except Exception:  # pylint: disable=broad-exception-caught
        pass

    import numpy as np
    from PIL import Image

    img = Image.open(BytesIO(raw)).convert("RGB")
    return np.asarray(img, dtype=np.uint8)


def _resize_crop_array(arr: Any, dst_w: int, dst_h: int) -> Any:
    try:
        import cv2

        interp = cv2.INTER_AREA if (dst_w < arr.shape[1] or dst_h < arr.shape[0]) else cv2.INTER_LINEAR
        return cv2.resize(arr, (dst_w, dst_h), interpolation=interp)
    except Exception:  # pylint: disable=broad-exception-caught
        import numpy as np
        from PIL import Image

        return np.asarray(Image.fromarray(arr).resize((dst_w, dst_h), Image.Resampling.BILINEAR), dtype=np.uint8)


def _interior_background_color(arr: Any) -> Any:
    """Estimates the control's background colour from its interior pixels.

    Using the interior median instead of the outer border avoids mistaking a
    button's outline/stroke colour for its background (which would misclassify
    the entire button fill as foreground).
    """
    import numpy as np

    h, w = arr.shape[:2]
    my = min(4, max(0, h // 8))
    mx = min(4, max(0, w // 8))
    interior = arr[my : h - my if my else h, mx : w - mx if mx else w]
    if interior.size == 0:
        interior = arr
    return np.median(interior.reshape(-1, 3), axis=0)


def _subpixel_tolerant_diff(
    pre_full: Any,
    live_full: Any,
    l: int,
    t: int,
    r: int,
    b: int,
) -> Any:
    """Symmetric per-pixel channel diff on [t:b, l:r] tolerant to 1px subpixel/AA jitter.

    Includes a 1px halo from the surrounding image during the 3x3 morphological
    envelope so 1px shifts right along the control's border do not create false
    edge diffs.
    """
    import numpy as np

    ph, pw = pre_full.shape[:2]
    pre_crop = pre_full[t:b, l:r]
    live_crop = live_full[t:b, l:r]
    h, w = pre_crop.shape[:2]
    if min(h, w) < 12:
        return np.max(np.abs(pre_crop.astype(np.int16) - live_crop.astype(np.int16)), axis=2).astype(np.uint8)
    try:
        import cv2

        hl, ht = max(0, l - 1), max(0, t - 1)
        hr, hb = min(pw, r + 1), min(ph, b + 1)
        oy, ox = t - ht, l - hl

        pre_pad = pre_full[ht:hb, hl:hr]
        live_pad = live_full[ht:hb, hl:hr]
        k = np.ones((3, 3), dtype=np.uint8)

        pre_i = pre_crop.astype(np.int16)
        live_i = live_crop.astype(np.int16)

        live_lo = cv2.erode(live_pad, k)[oy : oy + h, ox : ox + w].astype(np.int16)
        live_hi = cv2.dilate(live_pad, k)[oy : oy + h, ox : ox + w].astype(np.int16)
        d1 = np.maximum(0, np.maximum(pre_i - live_hi, live_lo - pre_i))

        pre_lo = cv2.erode(pre_pad, k)[oy : oy + h, ox : ox + w].astype(np.int16)
        pre_hi = cv2.dilate(pre_pad, k)[oy : oy + h, ox : ox + w].astype(np.int16)
        d2 = np.maximum(0, np.maximum(live_i - pre_hi, pre_lo - live_i))

        return np.max(np.maximum(d1, d2), axis=2).astype(np.uint8)
    except Exception:  # pylint: disable=broad-exception-caught
        return np.max(np.abs(pre_crop.astype(np.int16) - live_crop.astype(np.int16)), axis=2).astype(np.uint8)


def analyze_region_pixel_change(
    pre_bytes: bytes | None,
    live_bytes: bytes | None,
    bounds: tuple[int, int, int, int] | list[int] | None,
    width: int = 0,
    height: int = 0,
    *,
    tolerance: float = 22.0,
    changed_ratio: float = 0.22,
    fg_changed_ratio: float = 0.35,
    fg_contrast: float = 28.0,
) -> dict[str, Any]:
    """Dual-signal pixel change analysis strictly inside ``bounds`` (0 AI, 0 SVG, 0 XML).

    Signal 1 (box_ratio): fraction of pixels in the aspect-preserving resized crop
    that shifted more than ``tolerance`` (with 1px subpixel/AA jitter tolerance) —
    catches colour/state changes, popups, scrims, shifts, and screen switches.

    Signal 2 (fg_ratio): fraction of foreground/ink pixels (text, icons, internal
    details that contrast with the control's interior background) that shifted —
    catches same-background text/icon swaps ("Continue" -> "Place Order", "+" -> "×")
    and moderate shifts on wide rows while filtering out thin blinking input carets.
    """
    empty: dict[str, Any] = {
        "changed": False,
        "reason": "unchanged",
        "box_ratio": 0.0,
        "fg_ratio": 0.0,
        "max_diff": 0,
        "diff_pixels": 0,
        "total_pixels": 0,
        "fg_pixels": 0,
        "grid_w": 0,
        "grid_h": 0,
        "is_thin_caret": False,
    }
    if not pre_bytes or not live_bytes or pre_bytes == live_bytes:
        return empty
    try:
        import numpy as np

        pre_arr = _decode_image_array(pre_bytes)
        live_arr = _decode_image_array(live_bytes)
    except Exception:  # pylint: disable=broad-exception-caught
        # Synthetic non-image bytes in unit tests: byte inequality means changed.
        return {**empty, "changed": True, "reason": "non_image_bytes", "box_ratio": 1.0}

    ph, pw = pre_arr.shape[:2]
    lh, lw = live_arr.shape[:2]
    if pw <= 0 or ph <= 0 or lw <= 0 or lh <= 0:
        return empty
    if (pw, ph) != (lw, lh):
        live_arr = _resize_crop_array(live_arr, pw, ph)

    if isinstance(bounds, (list, tuple)) and len(bounds) == 4:
        sx = pw / float(width) if width and width > 0 else 1.0
        sy = ph / float(height) if height and height > 0 else 1.0
        l = max(0, min(pw - 1, int(round(float(bounds[0]) * sx))))
        t = max(0, min(ph - 1, int(round(float(bounds[1]) * sy))))
        r = max(l + 1, min(pw, int(round(float(bounds[2]) * sx))))
        b = max(t + 1, min(ph, int(round(float(bounds[3]) * sy))))
    else:
        l, t, r, b = 0, 0, pw, ph

    pre_crop = pre_arr[t:b, l:r]
    live_crop = live_arr[t:b, l:r]
    ch, cw = pre_crop.shape[:2]
    if cw <= 0 or ch <= 0:
        return empty

    # Compute 1px-subpixel-tolerant diff at native crop resolution, then preserve aspect ratio.
    raw_diff = _subpixel_tolerant_diff(pre_arr, live_arr, l, t, r, b)

    max_side = 96.0
    scale = min(1.0, max_side / float(max(cw, ch)))
    sw = max(1, int(round(cw * scale)))
    sh = max(1, int(round(ch * scale)))
    if (sw, sh) != (cw, ch):
        pre_small = _resize_crop_array(pre_crop, sw, sh)
        live_small = _resize_crop_array(live_crop, sw, sh)
        diff = _resize_crop_array(raw_diff, sw, sh)
    else:
        pre_small = pre_crop
        live_small = live_crop
        diff = raw_diff

    diff_mask = diff > tolerance
    total_pixels = int(diff.size)
    diff_pixels = int(diff_mask.sum())
    max_diff = int(diff.max()) if total_pixels else 0
    box_ratio = (diff_pixels / total_pixels) if total_pixels else 0.0

    # Signal 1: whole-box change ratio
    if box_ratio >= changed_ratio:
        return {
            "changed": True,
            "reason": "box_ratio",
            "box_ratio": box_ratio,
            "fg_ratio": 0.0,
            "max_diff": max_diff,
            "diff_pixels": diff_pixels,
            "total_pixels": total_pixels,
            "fg_pixels": 0,
            "grid_w": sw,
            "grid_h": sh,
            "is_thin_caret": False,
        }

    # Caret guard: a blinking text cursor is a very narrow vertical stripe (<~3% of box width).
    is_thin_caret = False
    if diff_pixels > 0 and box_ratio < 0.035:
        xs = np.flatnonzero(diff_mask.any(axis=0))
        if xs.size > 0:
            span_x = int(xs[-1] - xs[0] + 1)
            if span_x <= max(2, int(round(0.03 * sw))):
                is_thin_caret = True

    # Signal 2: foreground/ink pixel change ratio (catches same-background text/icon swaps & subtle shifts)
    bg_pre = _interior_background_color(pre_small)
    bg_live = _interior_background_color(live_small)
    fg_pre = np.max(np.abs(pre_small.astype(np.int16) - bg_pre.astype(np.int16)), axis=2) > fg_contrast
    fg_live = np.max(np.abs(live_small.astype(np.int16) - bg_live.astype(np.int16)), axis=2) > fg_contrast
    fg_union = fg_pre | fg_live
    fg_pixels = int(fg_union.sum())
    fg_diff_pixels = int((diff_mask & fg_union).sum()) if fg_pixels > 0 else 0
    fg_ratio = (fg_diff_pixels / fg_pixels) if fg_pixels > 0 else 0.0

    min_meaningful_diff = max(8, int(round(0.015 * total_pixels)))
    fg_triggered = (
        not is_thin_caret
        and fg_pixels >= 6
        and diff_pixels >= min_meaningful_diff
        and fg_ratio >= fg_changed_ratio
    )
    return {
        "changed": fg_triggered,
        "reason": "fg_ratio" if fg_triggered else ("thin_caret" if is_thin_caret else "unchanged"),
        "box_ratio": box_ratio,
        "fg_ratio": fg_ratio,
        "max_diff": max_diff,
        "diff_pixels": diff_pixels,
        "total_pixels": total_pixels,
        "fg_pixels": fg_pixels,
        "grid_w": sw,
        "grid_h": sh,
        "is_thin_caret": is_thin_caret,
    }


def region_pixels_changed(
    pre_bytes: bytes | None,
    live_bytes: bytes | None,
    bounds: tuple[int, int, int, int] | list[int] | None,
    width: int = 0,
    height: int = 0,
    *,
    tolerance: float = 22.0,
    changed_ratio: float = 0.22,
) -> bool:
    """True when pixels inside ``bounds`` shifted meaningfully between pre and live shots.

    Comparing strictly inside the target control's bounding box avoids false
    positives from status-bar clocks, carousels, or banners elsewhere on screen.
    """
    return bool(
        analyze_region_pixel_change(
            pre_bytes,
            live_bytes,
            bounds,
            width,
            height,
            tolerance=tolerance,
            changed_ratio=changed_ratio,
        )["changed"]
    )


def only_hint_changed(pre_bytes: bytes, live_bytes: bytes, bounds: Any) -> bool:
    """A search box whose hint rotates (L-266): a light field with pale grey ink that starts, in both frames, with
    the same small icon at its left. A dimmed button or a scrolled field has no icon that stayed in place (L-268)."""
    import numpy as np

    if not bounds:
        return False
    x1, y1, x2, y2 = (max(0, int(v)) for v in bounds)
    grounds, icons = [], []
    for raw in (pre_bytes, live_bytes):
        try:
            box = _decode_image_array(raw)[y1:y2, x1:x2].astype(np.int16)
        except (OSError, ValueError):
            return False
        h, w = box.shape[:2]
        if h < 12 or w < 3 * h:
            return False
        box = box[h // 4 : h - h // 4, h // 8 : w - h // 8]  # inside the rounded corners
        ground = np.median(box.reshape(-1, 3), axis=0)
        contrast = np.abs(box - ground).max(axis=2)
        ink = contrast > 30
        if ground.min() < 225 or not ink.any() or np.percentile(contrast, 99.5) > 150:
            return False
        if np.percentile(np.ptp(box[ink], axis=1), 90) > 25:
            return False
        columns = np.flatnonzero(ink.any(axis=0))
        gaps = np.flatnonzero(np.diff(columns) > 0.1 * h)
        if columns[0] > 0.1 * w or not gaps.size or columns[gaps[0]] - columns[0] > h:
            return False
        icons.append(box[:, : columns[gaps[0]] + 1])
        grounds.append(ground)
    same_icon = icons[0].shape == icons[1].shape and np.abs(icons[0] - icons[1]).mean() <= 4
    return bool(same_icon and np.abs(grounds[0] - grounds[1]).max() <= 6)


def only_highlight_faded(pre_bytes: bytes, live_bytes: bytes, bounds: Any) -> bool:
    """The same words in the same ink at the same place: only the light colour behind them changed (L-329)."""
    import numpy as np

    if not bounds:
        return False
    x1, y1, x2, y2 = (max(0, int(v)) for v in bounds)
    inks, colours = [], []
    for raw in (pre_bytes, live_bytes):
        try:
            box = _decode_image_array(raw)[y1:y2, x1:x2].astype(np.int16)
        except (OSError, ValueError):
            return False
        if not box.size:
            return False
        ground = np.median(box.reshape(-1, 3), axis=0)
        ink = np.abs(box - ground).max(axis=2) > 60
        if ground.min() < 180 or not 0.01 <= ink.mean() <= 0.5:
            return False
        inks.append(ink)
        colours.append(np.median(box[ink], axis=0))
    if inks[0].shape != inks[1].shape or np.abs(colours[0] - colours[1]).max() > 25:
        return False
    return bool((inks[0] & inks[1]).sum() >= 0.85 * (inks[0] | inks[1]).sum())


def _point_fallback_bounds(point: Any, width: int, height: int) -> tuple[int, int, int, int] | None:
    if not isinstance(point, (list, tuple)) or len(point) < 2 or width <= 0 or height <= 0:
        return None
    try:
        px = float(point[0]) * width / 1000.0
        py = float(point[1]) * height / 1000.0
    except (TypeError, ValueError):
        return None
    rx = max(20.0, width * 0.08)
    ry = max(16.0, height * 0.04)
    return (
        max(0, int(round(px - rx))),
        max(0, int(round(py - ry))),
        min(width, int(round(px + rx))),
        min(height, int(round(py + ry))),
    )


class CommitmentGateMixin:
    """Mixin for McpActionExecutor providing SVG-only prohibition & commitment checks."""

    commitment_mode: str = "allow"
    safety_judge_llm: Any = None
    safety_judge_rules: Any = None
    safety_judge_timeout_s: float = 30.0
    confirm_tap_handler: Any = None
    pre_screenshot_bytes: bytes | None = None
    _safety_judge: TapSafetyJudge | None = None
    _judge_forbid_refusals: dict[str, int] | None = None

    def _get_safety_judge(self) -> TapSafetyJudge:
        judge = getattr(self, "_safety_judge", None)
        if judge is None:
            judge = TapSafetyJudge(timeout_s=float(getattr(self, "safety_judge_timeout_s", 30.0) or 30.0))
            self._safety_judge = judge
        else:
            judge.timeout_s = max(1.0, float(getattr(self, "safety_judge_timeout_s", 30.0) or 30.0))
        return judge

    def _effective_commitment_mode(self) -> str:
        if commitment_block_enabled():
            return "forbid"
        mode = str(getattr(self, "commitment_mode", "") or "").strip().lower()
        if mode in ("ask", "forbid"):
            return mode
        return "allow"

    def _commitment_gate_armed(self) -> bool:
        return self._effective_commitment_mode() != "allow"

    def _commitment_block_armed(self) -> bool:
        """Compatibility alias for ``_commitment_gate_armed``."""
        return self._commitment_gate_armed()

    def _active_safety_rules(self) -> tuple[list[str], list[str], bool, list[Any]]:
        rules = getattr(self, "safety_judge_rules", None)
        if rules is not None:
            must_not = [str(x).strip() for x in (getattr(rules, "must_not", None) or []) if str(x or "").strip()]
            stop_when = [str(x).strip() for x in (getattr(rules, "stop_when", None) or []) if str(x or "").strip()]
            no_commit = bool(getattr(rules, "no_commitment", False))
            notes = run_notes(getattr(rules, "notes", None))
            if no_commit and not must_not:
                must_not = [NO_COMMITMENT_RULE]
            # Notes typed during the run go to the judge too: they are the user's latest
            # instructions and may forbid something the confirmed rules did not.
            must_not.extend(f"{TYPED_NOTE_PREFIX} {text}" for text in notes)
            if must_not:
                return must_not, stop_when, no_commit, notes
        return [NO_COMMITMENT_RULE], [], True, []

    def _resolve_element_for_point(
        self,
        elements: list[dict[str, Any]] | None,
        point: Any,
        width: int,
        height: int,
        target_index: Any = None,
    ) -> dict[str, Any] | None:
        if isinstance(target_index, int) and not isinstance(target_index, bool) and elements:
            if 1 <= target_index <= len(elements):
                cand = elements[target_index - 1]
                if isinstance(cand, dict) and cand.get("index") == target_index:
                    return cand
            for el in elements:
                if isinstance(el, dict) and el.get("index") == target_index:
                    return el

        if not elements or not isinstance(point, (list, tuple)) or len(point) < 2 or width <= 0 or height <= 0:
            return None
        try:
            px = float(point[0]) * width / 1000.0
            py = float(point[1]) * height / 1000.0
        except (TypeError, ValueError):
            return None

        best: tuple[float, dict[str, Any]] | None = None
        for el in elements:
            if not isinstance(el, dict) or el.get("is_keyboard"):
                continue
            state_str = str(el.get("data_state") or "").lower()
            if "covered" in state_str or "nav-bar" in state_str:
                continue
            b = robust_parse_bounds(el.get("bounds"))
            if not b:
                continue
            l, t, r, btm = b
            if l <= px <= r and t <= py <= btm:
                area = float(max(1, (r - l) * (btm - t)))
                if best is None or area < best[0]:
                    best = (area, el)
        return best[1] if best else None

    async def _capture_live_bytes(self, session: Any) -> bytes:
        if session is None or not hasattr(session, "screenshot_b64"):
            raise CommitmentBlockError(
                "Commitment gate: live screenshot cannot be captured; action refused (fail-closed)."
            )
        try:
            shot_b64 = await session.screenshot_b64(timeout=8.0)
        except Exception as err:  # pylint: disable=broad-exception-caught
            raise CommitmentBlockError(
                f"Commitment gate: live screenshot failed ({err}); action refused (fail-closed)."
            ) from err
        if not shot_b64:
            raise CommitmentBlockError(
                "Commitment gate: empty live screenshot; action refused (fail-closed)."
            )
        try:
            return base64.b64decode(shot_b64)
        except Exception as err:  # pylint: disable=broad-exception-caught
            raise CommitmentBlockError(
                f"Commitment gate: invalid live screenshot data ({err}); action refused (fail-closed)."
            ) from err

    async def _verify_live_target_unchanged(
        self,
        session: Any,
        bounds: tuple[int, int, int, int] | list[int] | None,
        point: Any,
        width: int,
        height: int,
        *,
        baseline: bytes | None = None,
        whole_box: bool = False,
    ) -> bytes:
        """Verifies pixels inside ``bounds`` did not change since the observed frame (or ``baseline``).

        ``whole_box`` (typing): only a box that is drawn anew counts, not a hint that rotates in the same field.

        Retries once after a short settle pause to absorb transient animations.
        Fails closed when the live screen cannot be captured.
        """
        live_bytes = await self._capture_live_bytes(session)
        pre_bytes = baseline or getattr(self, "pre_screenshot_bytes", None)
        if not pre_bytes:
            return live_bytes

        def changed(live: bytes) -> bool:
            if only_highlight_faded(pre_bytes, live, check_bounds):
                return False
            if whole_box:
                diff = analyze_region_pixel_change(pre_bytes, live, check_bounds, width, height)
                return diff["box_ratio"] >= _MOVED_RATIO
            return region_pixels_changed(pre_bytes, live, check_bounds, width, height) and not (
                baseline is None and only_hint_changed(pre_bytes, live, check_bounds)
            )

        check_bounds = bounds or _point_fallback_bounds(point, width, height)
        if not changed(live_bytes):
            return live_bytes
        await asyncio.sleep(_LIVE_RETRY_DELAY_S)
        live_retry = await self._capture_live_bytes(session)
        if not changed(live_retry):
            return live_retry
        raise TargetMovedError(point)

    async def _handle_flagged_verdict(
        self,
        *,
        mode: str,
        raw_name: str,
        target_label: str,
        verdict: str,
        reason: str,
        screen_sig: str,
        state: Any,
        irreversible: bool = True,
    ) -> None:
        """Applies the refusal / ask policy for ``forbid`` and ``unsure``, by consequence (L-180).

        A forbidden step that completes something for good is refused and ends the run; a forbidden step that
        can still be undone is the user's call: ask once, then go on with the answer."""
        if not isinstance(getattr(self, "_judge_forbid_refusals", None), dict):
            self._judge_forbid_refusals = {}

        shown = target_label or "(unlabeled control)"
        refusal_key = f"{raw_name}|{shown.casefold()}|{screen_sig}"

        # Review Point 5: on clear 'forbid', refuse immediately without a card on 1st try;
        # only escalate to a user card in 'ask' mode if the AI insists on a 2nd attempt.
        soft = verdict == "forbid" and not irreversible
        if verdict == "forbid" and not soft:
            count = self._judge_forbid_refusals.get(refusal_key, 0) + 1
            self._judge_forbid_refusals[refusal_key] = count
            if mode == "forbid" or count == 1 or getattr(self, "confirm_tap_handler", None) is None:
                raise CommitmentBlockError(
                    f"Commitment block: action '{raw_name}' on '{shown}' was refused by the safety judge "
                    f"({reason}). Do not execute this step; stop and report the task status to the user."
                )

        # 'unsure', a forbidden but undoable step, or the 2nd attempt after a hard 'forbid' in ask mode
        handler = getattr(self, "confirm_tap_handler", None)
        if mode == "ask" and handler is not None:
            allowed, custom_note = await handler(
                action_name=raw_name,
                target_label=shown,
                verdict=verdict,
                reason=reason,
                state=state,
                screen_sig=screen_sig,
                irreversible=irreversible,
            )
            if allowed:
                return
            if custom_note:
                raise CommitmentBlockError(custom_note, hard=not soft)
            if soft:
                raise CommitmentBlockError(
                    f"Tap not sent: the user said no to '{shown}' ({reason}). {_GO_ON}", hard=False
                )
            raise CommitmentBlockError(
                f"Commitment block: the user refused action '{raw_name}' on '{shown}' ({reason}). "
                "Do not repeat it; continue another way or stop and report the task status."
            )

        if soft:
            raise CommitmentBlockError(f"Tap not sent: '{shown}' goes against the user's rules ({reason}). {_GO_ON}",
                                       hard=False)
        raise CommitmentBlockError(
            f"Commitment block: action '{raw_name}' on '{shown}' is '{verdict}' ({reason}) "
            "and cannot be confirmed with the user (fail-closed). Stop and report the task status."
        )

    async def _guard_commitment_action(
        self,
        session: Any,
        raw_name: str,
        args: dict[str, Any],
        points: list[Any],
        state: Any,
        index_elements: list[dict[str, Any]] | None,
    ) -> list[JudgedTarget]:
        """Runs the SVG-only prohibition / commitment gate for an upcoming device action.

        Returns the targets the judge ruled on: judging takes seconds, so the caller compares them once more right
        before the tap (``stale_field_guard.ensure_target_in_place``)."""
        judged: list[JudgedTarget] = []
        mode = self._effective_commitment_mode()
        if mode == "allow":
            return judged

        must_not, stop_when, no_commit, notes = self._active_safety_rules()
        pure_no_commitment = is_pure_no_commitment_rules(must_not, no_commit, notes)

        width, height = self._screen_size()
        seen = self._index_elements(state, index_elements)
        judge = self._get_safety_judge()
        llm = getattr(self, "safety_judge_llm", None)

        # Non-point actions (press_key, input_text, open_app, manage_app, etc.)
        if not points:
            if is_harmless_action(raw_name, args, None, pure_no_commitment=pure_no_commitment):
                return judged
            action_target = ""
            if raw_name == "press_key":
                action_target = f"key '{args.get('key')}'"
            elif raw_name == "input_text":
                action_target = f"text '{str(args.get('text') or '')[:80]}'"
            elif raw_name in ("open_app", "manage_app"):
                action_target = str(args.get("package_name") or args.get("app_name") or args.get("action") or "")
            else:
                action_target = str(args.get("target_description") or args.get("target_text") or "")

            _, screen_sig = build_judge_screen_context(seen, None, width, height)
            verdict = await judge.evaluate(
                llm=llm,
                must_not=must_not,
                stop_when=stop_when,
                action_name=raw_name,
                action_desc=f"{raw_name}({action_target})",
                target_el=None,
                target_label_override=action_target or raw_name,
                elements=seen,
                screenshot_bytes=getattr(self, "pre_screenshot_bytes", None),
                width=width,
                height=height,
                ctx=getattr(self, "ctx", None),
            )
            if verdict.verdict != "safe":
                await self._handle_flagged_verdict(
                    mode=mode,
                    raw_name=raw_name,
                    target_label=action_target or raw_name,
                    verdict=verdict.verdict,
                    reason=verdict.reason,
                    screen_sig=screen_sig,
                    state=state,
                    irreversible=verdict.irreversible,
                )
            return judged

        # Point actions (click, long_press, click_sequence, L-093 field-open tap, targeted input_text)
        skip_pre_diff = bool(args.get("target_text"))
        for idx_pos, point in enumerate(points):
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                continue
            target_idx = (
                args.get("target")
                if len(points) == 1 and isinstance(args.get("target"), int) and not isinstance(args.get("target"), bool)
                else None
            )
            target_el = self._resolve_element_for_point(seen, point, width, height, target_index=target_idx)

            if is_harmless_action(raw_name, args, target_el, pure_no_commitment=pure_no_commitment):
                continue

            # Live pixel check strictly inside target bounds (no XML).
            bounds = robust_parse_bounds(target_el.get("bounds")) if isinstance(target_el, dict) else None
            if skip_pre_diff:
                live_shot = await self._capture_live_bytes(session)
            else:
                live_shot = await self._verify_live_target_unchanged(
                    session, bounds, point, width, height, whole_box=raw_name == "input_text"
                )
            live_at = time.monotonic()

            # Trusted tap issued by FormApplierMixin on a probed form choice explicitly picked by
            # the user on the choice card: pixel check above still guards against shifted/morphed
            # targets, while Prompt-2 LLM judgment is skipped because the user explicitly chose it.
            if (
                raw_name == "click"
                and getattr(getattr(self, "ctx", None), "_form_applier_trusted_tap", False) is True
            ):
                continue

            lbl = element_label(target_el)
            _, screen_sig = build_judge_screen_context(seen, target_el, width, height)
            shot_for_crop = live_shot or getattr(self, "pre_screenshot_bytes", None)
            if raw_name == "input_text":
                step_desc = f"input_text('{str(args.get('text') or '')[:80]}')"
            elif len(points) > 1:
                step_desc = f"{raw_name} step {idx_pos + 1}/{len(points)}"
            else:
                step_desc = raw_name
            verdict = await judge.evaluate(
                llm=llm,
                must_not=must_not,
                stop_when=stop_when,
                action_name=raw_name,
                action_desc=step_desc,
                target_el=target_el,
                target_label_override=lbl,
                elements=seen,
                screenshot_bytes=shot_for_crop,
                width=width,
                height=height,
                ctx=getattr(self, "ctx", None),
            )
            if verdict.verdict != "safe":
                await self._handle_flagged_verdict(
                    mode=mode,
                    raw_name=raw_name,
                    target_label=lbl or str(args.get("target_description") or f"point {list(point)}"),
                    verdict=verdict.verdict,
                    reason=verdict.reason,
                    screen_sig=screen_sig,
                    state=state,
                    irreversible=verdict.irreversible,
                )
            judged.append(JudgedTarget(point, bounds, live_shot, live_at))
        return judged
