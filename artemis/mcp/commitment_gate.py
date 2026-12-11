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
from typing import Any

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


def commitment_block_enabled() -> bool:
    """``ARTEMIS_BLOCK_COMMITMENT_TAPS``: hard-forbid flagged taps (unattended test runs)."""
    return os.environ.get("ARTEMIS_BLOCK_COMMITMENT_TAPS", "").strip().lower() in ("1", "true", "yes", "on")


def run_notes(notes: Any) -> list[str]:
    """Instructions the user typed during the run.

    Corrections given on the rules card before the start ("before start") were
    re-extracted into the confirmed rules, so they are not new instructions.
    """
    out: list[str] = []
    for note in notes or []:
        if isinstance(note, (list, tuple)) and len(note) >= 2:
            label, text = str(note[0] or ""), note[1]
        else:
            label, text = "", note
        if label.strip().lower() == "before start":
            continue
        text = " ".join(str(text or "").split())
        if text:
            out.append(text)
    return out


class CommitmentBlockError(ValueError):
    """Action refusal from the commitment / prohibition gate."""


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
    if not pre_bytes or not live_bytes:
        return False
    if pre_bytes == live_bytes:
        return False
    try:
        from PIL import Image

        pre_img = Image.open(BytesIO(pre_bytes)).convert("RGB")
        live_img = Image.open(BytesIO(live_bytes)).convert("RGB")
    except Exception:  # pylint: disable=broad-exception-caught
        # Synthetic non-image bytes in unit tests: byte inequality means changed.
        return True

    pw, ph = pre_img.size
    lw, lh = live_img.size
    if pw <= 0 or ph <= 0 or lw <= 0 or lh <= 0:
        return False
    if (pw, ph) != (lw, lh):
        live_img = live_img.resize((pw, ph))

    if isinstance(bounds, (list, tuple)) and len(bounds) == 4:
        sx = pw / float(width) if width and width > 0 else 1.0
        sy = ph / float(height) if height and height > 0 else 1.0
        l = max(0, min(pw - 1, int(round(float(bounds[0]) * sx))))
        t = max(0, min(ph - 1, int(round(float(bounds[1]) * sy))))
        r = max(l + 1, min(pw, int(round(float(bounds[2]) * sx))))
        b = max(t + 1, min(ph, int(round(float(bounds[3]) * sy))))
        pre_crop = pre_img.crop((l, t, r, b))
        live_crop = live_img.crop((l, t, r, b))
    else:
        pre_crop = pre_img
        live_crop = live_img

    cw, ch = pre_crop.size
    sw = max(1, min(32, cw))
    sh = max(1, min(32, ch))
    pre_small = pre_crop.resize((sw, sh))
    live_small = live_crop.resize((sw, sh))

    b1 = pre_small.tobytes()
    b2 = live_small.tobytes()
    n_pixels = len(b1) // 3
    if n_pixels <= 0:
        return False
    diff_count = 0
    for i in range(0, n_pixels * 3, 3):
        if max(abs(b1[i] - b2[i]), abs(b1[i + 1] - b2[i + 1]), abs(b1[i + 2] - b2[i + 2])) > tolerance:
            diff_count += 1
    return (diff_count / n_pixels) >= changed_ratio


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
            must_not.extend(f"User instruction typed during the run: {text}" for text in notes)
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
            shot_b64 = await session.screenshot_b64(timeout=5.0)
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
    ) -> bytes:
        """Verifies pixels inside ``bounds`` did not change since the observed frame.

        Retries once after a short settle pause to absorb transient animations.
        Fails closed when the live screen cannot be captured.
        """
        live_bytes = await self._capture_live_bytes(session)
        pre_bytes = getattr(self, "pre_screenshot_bytes", None)
        if not pre_bytes:
            return live_bytes
        check_bounds = bounds or _point_fallback_bounds(point, width, height)
        if not region_pixels_changed(pre_bytes, live_bytes, check_bounds, width, height):
            return live_bytes
        await asyncio.sleep(_LIVE_RETRY_DELAY_S)
        live_retry = await self._capture_live_bytes(session)
        if not region_pixels_changed(pre_bytes, live_retry, check_bounds, width, height):
            return live_retry
        raise CommitmentBlockError(
            f"Commitment gate: the target region at {list(point) if isinstance(point, (list, tuple)) else point} "
            "changed on the live screen before the tap. Re-observe the updated screen before acting."
        )

    async def _guard_morphed_target(
        self,
        session: Any,
        point: Any,
        state: Any,
        index_elements: list[dict[str, Any]] | None,
        args: dict[str, Any] | None = None,
    ) -> None:
        """Mid-burst morphed-target guard using live target-box pixel diff (no XML)."""
        pre_bytes = getattr(self, "pre_screenshot_bytes", None)
        if not pre_bytes or session is None or not hasattr(session, "screenshot_b64"):
            return
        width, height = self._screen_size()
        seen = self._index_elements(state, index_elements)
        t_idx = (args or {}).get("target") if isinstance((args or {}).get("target"), int) else None
        target_el = self._resolve_element_for_point(seen, point, width, height, target_index=t_idx)
        bounds = robust_parse_bounds(target_el.get("bounds")) if isinstance(target_el, dict) else None
        await self._verify_live_target_unchanged(session, bounds, point, width, height)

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
    ) -> None:
        """Applies minimal-card refusal / ask policy for ``forbid`` and ``unsure``."""
        if not isinstance(getattr(self, "_judge_forbid_refusals", None), dict):
            self._judge_forbid_refusals = {}

        shown = target_label or "(unlabeled control)"
        refusal_key = f"{raw_name}|{shown.casefold()}|{screen_sig}"

        # Review Point 5: on clear 'forbid', refuse immediately without a card on 1st try;
        # only escalate to a user card in 'ask' mode if the AI insists on a 2nd attempt.
        if verdict == "forbid":
            count = self._judge_forbid_refusals.get(refusal_key, 0) + 1
            self._judge_forbid_refusals[refusal_key] = count
            if mode == "forbid" or count == 1 or getattr(self, "confirm_tap_handler", None) is None:
                raise CommitmentBlockError(
                    f"Commitment block: action '{raw_name}' on '{shown}' was refused by the safety judge "
                    f"({reason}). Do not execute this step; stop and report the task status to the user."
                )

        # 'unsure' (or 2nd attempt after 'forbid' in ask mode)
        handler = getattr(self, "confirm_tap_handler", None)
        if mode == "ask" and handler is not None:
            allowed, custom_note = await handler(
                action_name=raw_name,
                target_label=shown,
                verdict=verdict,
                reason=reason,
                state=state,
                screen_sig=screen_sig,
            )
            if allowed:
                return
            if custom_note:
                raise CommitmentBlockError(custom_note)
            raise CommitmentBlockError(
                f"Commitment block: the user refused action '{raw_name}' on '{shown}' ({reason}). "
                "Do not repeat it; continue another way or stop and report the task status."
            )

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
        *,
        verify_live_target: bool = False,
    ) -> None:
        """Runs the SVG-only prohibition / commitment gate for an upcoming device action."""
        mode = self._effective_commitment_mode()
        if mode == "allow":
            return

        must_not, stop_when, no_commit, notes = self._active_safety_rules()
        pure_no_commitment = is_pure_no_commitment_rules(must_not, no_commit, notes)

        width, height = self._screen_size()
        seen = self._index_elements(state, index_elements)
        judge = self._get_safety_judge()
        llm = getattr(self, "safety_judge_llm", None)

        # Non-point actions (press_key, input_text, open_app, manage_app, etc.)
        if not points:
            if is_harmless_action(raw_name, args, None, pure_no_commitment=pure_no_commitment):
                return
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
                )
            return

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
                if verify_live_target and not skip_pre_diff:
                    bounds = robust_parse_bounds(target_el.get("bounds")) if isinstance(target_el, dict) else None
                    await self._verify_live_target_unchanged(session, bounds, point, width, height)
                continue

            # Live pixel check strictly inside target bounds (no XML).
            bounds = robust_parse_bounds(target_el.get("bounds")) if isinstance(target_el, dict) else None
            if skip_pre_diff:
                live_shot = await self._capture_live_bytes(session)
            else:
                live_shot = await self._verify_live_target_unchanged(session, bounds, point, width, height)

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
                )
