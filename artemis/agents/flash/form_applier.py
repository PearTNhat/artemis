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

"""Deterministic form option applier driven by the probe screen map (L-172).

After ``ask_user_choice(kind="form_options")`` returns structured selections,
``FormApplierMixin`` walks back over the recorded probe screens (bottom-up when
the probe left the screen at the bottom), relocalizes on each screen via
``scroll_anchor`` anchors without cumulative offset drift, taps each target's
control box directly, verifies the tick with ``tick_pixels``, detects vertical
layout shifts (dynamic forms) with 1D row-profile correlation, and hands back
to the LLM with an exact applied / remaining summary.

Pure helpers live at module scope so unit tests exercise them directly (AGENTS §5).
"""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from statistics import median
import time
from typing import Any

from artemis.agents.flash.dimmed_options import load_screenshot
from artemis.agents.flash.scroll_anchor import (
    _anchor_texts,
    drop_pinned,
    same_scroll_position,
)
from artemis.agents.flash.svg_choice import (
    _box,
    _controls as _svg_controls,
    _flag,
    _kind,
    _same_row,
    _text,
)
from artemis.agents.flash.tick_pixels import tick_change
from artemis.agents.flash.user_choice import fold_choice_label
from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.mcp.observation import observe
from artemis.utils.ai_io_logger import log_diagnostic_event
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_TIMEOUT_S = 90.0
_TRUSTED_KINDS = frozenset({"radio", "checkbox", "switch", "chip"})


def _read_shot_bytes(source: Any) -> bytes | None:
    if isinstance(source, (bytes, bytearray)) and source:
        return bytes(source)
    if isinstance(source, (str, Path)) and str(source):
        p = Path(source)
        if p.is_file():
            try:
                return p.read_bytes()
            except OSError:
                return None
    return None


def extract_swipe_coords(exec_result: Any) -> list[int] | None:
    """Extract normalized ``[x1, y1, x2, y2]`` coordinates from a swipe ToolExecutionResult."""
    meta = getattr(exec_result, "metadata", None)
    if not isinstance(meta, dict):
        return None
    dbg = meta.get("swipe_debug")
    if isinstance(dbg, dict):
        st, en = dbg.get("start"), dbg.get("end")
        if isinstance(st, (list, tuple)) and isinstance(en, (list, tuple)) and len(st) >= 2 and len(en) >= 2:
            return [int(st[0]), int(st[1]), int(en[0]), int(en[1])]
    coords = meta.get("normalized_coordinates") or meta.get("coordinates")
    if isinstance(coords, (list, tuple)) and len(coords) >= 4:
        return [int(v) for v in coords[:4]]
    return None


def record_internal_step(
    ctx: Any,
    *,
    action: str,
    args: dict[str, Any],
    coordinates: list[int] | None,
    pre_shot: Any,
    post_shot: Any,
    result_text: str,
    status: str = "dispatched",
    phase: str = "form_apply",
    ui_tree: Any = None,
    extra: dict[str, Any] | None = None,
) -> Any:
    """Persist an internal system action (form_probe / form_apply) as a real trace step."""
    engine = getattr(ctx, "data_engine", None) if ctx is not None else None
    if engine is None or not getattr(engine, "current_session_id", None) or not hasattr(engine, "record_step"):
        return None
    try:
        action_dict: dict[str, Any] = {"action": action, "args": dict(args)}
        if coordinates:
            action_dict["coordinates"] = [int(v) for v in coordinates]
            action_dict["coordinate_space"] = "normalized"
        meta = {"internal_phase": phase, **(extra or {})}
        return engine.record_step(
            pre_screenshot_bytes=_read_shot_bytes(pre_shot),
            post_screenshot_bytes=_read_shot_bytes(post_shot),
            ui_tree=ui_tree,
            action_taken=action_dict,
            last_execution_result={"status": status, "result": str(result_text or "")[:1000]},
            extra_metadata=meta,
        )
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.debug(f"Could not record {phase} step: {exc}")
        return None


# --------------------------------------------------------------------------- pure helpers


def _all_controls(elements: list[dict[str, Any]], width: int, height: int) -> list[dict[str, Any]]:
    """``svg_choice._controls`` plus ``switch`` controls (settings / mixed forms)."""
    ctrls = list(_svg_controls(elements, width, height))
    used_ids = {id(c["el"]) for c in ctrls}
    texts = [(e, _box(e)) for e in elements if _kind(e) == "text" and _text(e) and _box(e)]
    for e in elements:
        if id(e) in used_ids or _kind(e) != "switch":
            continue
        b = _box(e)
        if not b:
            continue
        label = _text(e)
        label_el = None
        if not label:
            row = [t for t in texts if _same_row(b, t[1])]
            if row:
                # Pick the text closest horizontally (handles switch on right or left).
                row.sort(key=lambda t: min(abs(t[1][2] - b[0]), abs(b[2] - t[1][0])))
                label_el, _ = row[0]
                label = _text(label_el)
        if not label:
            continue
        lb = _box(label_el) if label_el is not None else b
        ctrls.append(
            {
                "el": e,
                "box": b,
                "type": "switch",
                "label": label,
                "detail": "",
                "label_left": min(b[0], lb[0]),
                "label_el": label_el,
            }
        )
    ctrls.sort(key=lambda c: (c["box"][1], c["box"][0]))
    return ctrls


def extract_probe_screen_rows(
    probe_els: list[dict[str, Any]],
    batch: list[dict[str, Any]],
    batch_group_idxs: list[int],
    width: int,
    height: int,
) -> list[dict[str, Any]]:
    """Attach each option row on a probed screen to its merged ``group_idx`` and y-centre.

    ``batch`` and each ``g["options"]`` are already in top-to-bottom screen order, as is
    ``_all_controls``, so a monotone cursor matches repeated labels across two groups on
    the same screen (e.g. Ice level / Sugar level) to their exact rows.
    """
    if not probe_els or not batch:
        return []
    ctrls = _all_controls(probe_els, width, height)
    used: set[int] = set()
    rows: list[dict[str, Any]] = []
    cursor = 0
    for g, group_idx in zip(batch, batch_group_idxs):
        for opt in g.get("options") or []:
            lbl = str(opt.get("label") or "").strip()
            lf = fold_choice_label(lbl)
            if not lf:
                continue
            chosen_idx: int | None = None
            for ci in range(cursor, len(ctrls)):
                if ci not in used and fold_choice_label(ctrls[ci]["label"]) == lf:
                    chosen_idx = ci
                    break
            if chosen_idx is None:
                # Same-row horizontal chips can reorder slightly vs extract_form_groups.
                for ci in range(0, cursor):
                    if ci not in used and fold_choice_label(ctrls[ci]["label"]) == lf:
                        chosen_idx = ci
                        break
            if chosen_idx is None:
                continue
            used.add(chosen_idx)
            if chosen_idx >= cursor:
                cursor = chosen_idx + 1
            b = ctrls[chosen_idx]["box"]
            cy = (b[1] + b[3]) / 2.0
            rows.append(
                {
                    "label": lbl,
                    "label_fold": lf,
                    "y": round(cy, 1),
                    "group_idx": int(group_idx),
                    "unavailable": bool(opt.get("unavailable")),
                }
            )
    rows.sort(key=lambda r: r["y"])
    return rows


def _anchor_match(saved_els: Any, curr_els: Any, height: int) -> tuple[float, int] | None:
    """``(shift_px, agree)`` where ``y_saved ≈ y_curr + shift_px`` (works even when ``shift_px ≈ 0``)."""
    a, b = _anchor_texts(saved_els), _anchor_texts(curr_els)
    common = a.keys() & b.keys()
    if not common:
        return None
    tol = max(6.0, 0.006 * height)
    dys = [a[k] - b[k] for k in common]
    m = float(median(dys))
    agree = sum(1 for d in dys if abs(d - m) <= 3 * tol)
    min_req = 1 if (len(a) <= 2 or len(b) <= 2) else 2
    if agree < min_req:
        return None
    return m, agree


def locate_on_probe_map(
    curr_els: list[dict[str, Any]],
    probe_screens: list[dict[str, Any]],
    curr_idx: int,
    height: int,
) -> tuple[int, float, int] | None:
    """Relocalize ``curr_els`` against recorded probe screens without cumulative drift.

    Searches a local window around ``curr_idx`` first so two screens with identical
    option names (e.g. Topping cup 1 vs Topping cup 2) cannot be confused.
    Returns ``(matched_idx, shift_px, agree)`` where ``y_saved ≈ y_curr + shift_px``.
    """
    n = len(probe_screens)
    if not n or not curr_els:
        return None
    clamped = max(0, min(n - 1, int(curr_idx)))

    def _best_in(indices: list[int]) -> tuple[int, float, int] | None:
        best: tuple[tuple[int, float, int], tuple[int, float, int]] | None = None
        for i in indices:
            res = _anchor_match(probe_screens[i].get("els"), curr_els, height)
            if res is None:
                continue
            shift_px, agree = res
            score = (agree, -abs(shift_px), -abs(i - clamped))
            if best is None or score > best[0]:
                best = (score, (i, shift_px, agree))
        return best[1] if best is not None else None

    lo, hi = max(0, clamped - 2), min(n - 1, clamped + 1)
    local = _best_in(list(range(lo, hi + 1)))
    if local is not None and local[2] >= 2:
        return local
    full = _best_in(list(range(n)))
    return full if full is not None else local


def _is_cut_off_or_covered(el: dict[str, Any], label_el: dict[str, Any] | None) -> bool:
    for node in (el, label_el):
        if not isinstance(node, dict):
            continue
        st = str(node.get("data_state") or node.get("state") or "").lower()
        if "cut-off" in st or "covered" in st:
            return True
    return False


def match_screen_rows(
    curr_els: list[dict[str, Any]],
    probe_screens: list[dict[str, Any]],
    matched_idx: int,
    shift_px: float,
    width: int,
    height: int,
) -> list[dict[str, Any]]:
    """Map visible controls on ``curr_els`` to their ``group_idx`` using the matched probe screen."""
    if not curr_els or not (0 <= matched_idx < len(probe_screens)):
        return []
    # Reference rows from the matched screen plus immediate neighbours (for rows near edges).
    ref_sources: list[tuple[list[dict[str, Any]], float]] = [
        (probe_screens[matched_idx].get("rows") or [], shift_px)
    ]
    for nb in (matched_idx - 1, matched_idx + 1):
        if 0 <= nb < len(probe_screens):
            nb_match = _anchor_match(probe_screens[nb].get("els"), curr_els, height)
            if nb_match is not None:
                ref_sources.append((probe_screens[nb].get("rows") or [], nb_match[0]))

    y_tol = max(40.0, 0.045 * height)
    ctrls = _all_controls(curr_els, width, height)
    matched: list[dict[str, Any]] = []
    for c in ctrls:
        el = c["el"]
        label_el = c.get("label_el")
        if _is_cut_off_or_covered(el, label_el):
            continue
        box = c["box"]
        cy = (box[1] + box[3]) / 2.0
        if cy < 0.04 * height or cy > 0.92 * height:
            continue  # too close to system/bottom chrome
        lf = fold_choice_label(c["label"])
        if not lf:
            continue
        best_ref: tuple[float, dict[str, Any]] | None = None
        for rows, s_px in ref_sources:
            expected_y = cy + s_px
            for r in rows:
                if r.get("label_fold") != lf:
                    continue
                dist = abs(float(r["y"]) - expected_y)
                if dist <= y_tol and (best_ref is None or dist < best_ref[0]):
                    best_ref = (dist, r)
        if best_ref is None:
            continue
        ref = best_ref[1]
        matched.append(
            {
                "group_idx": int(ref["group_idx"]),
                "label": c["label"],
                "label_fold": lf,
                "box": box,
                "index": el.get("index"),
                "kind": c["type"],
                "raw_kind": _kind(el),
                "selected": bool(_flag(el, "checked") or _flag(el, "selected")),
                "unavailable": bool(
                    _flag(el, "unavailable")
                    or (isinstance(label_el, dict) and _flag(label_el, "unavailable"))
                    or ref.get("unavailable")
                ),
                "y": cy,
            }
        )
    return matched


def vertical_layout_shift(
    pre_shot: Any,
    post_shot: Any,
    below_y: float,
    screen_w: int,
    screen_h: int,
    *,
    above_y: float | None = None,
) -> float:
    """Detect vertical layout shifts (dynamic form expansion/collapse) via 1D row-profile correlation.

    Immune to local animations (countdown timers, small badges, tap ripples) because
    they leave the whole-band vertical shift at 0. Returns shift in screen pixels
    (0.0 when the layout stayed put or cannot be measured).
    """
    try:
        import numpy as np

        pre = pre_shot if hasattr(pre_shot, "crop") else load_screenshot(pre_shot)
        post = post_shot if hasattr(post_shot, "crop") else load_screenshot(post_shot)
        if pre is None or post is None or pre.size != post.size:
            return 0.0
        img_w, img_h = pre.size
        scale_y = img_h / max(1, screen_h)
        y1 = int(round((below_y + 4) * scale_y))
        y2 = int(round(0.84 * img_h))
        if y2 - y1 < max(40, int(0.12 * img_h)) and above_y is not None:
            y1 = int(round(0.15 * img_h))
            y2 = int(round((above_y - 4) * scale_y))
        if y2 - y1 < max(40, int(0.12 * img_h)):
            return 0.0

        a = np.asarray(pre.crop((0, y1, img_w, y2)).convert("L"), dtype=np.float32)
        b = np.asarray(post.crop((0, y1, img_w, y2)).convert("L"), dtype=np.float32)

        # Combine row brightness + horizontal edge energy (strong signal on text rows).
        def _profile(arr: Any) -> Any:
            p_mean = arr.mean(axis=1)
            p_grad = np.abs(np.diff(arr, axis=1)).mean(axis=1)
            return p_mean + 2.0 * p_grad

        pa, pb = _profile(a), _profile(b)
        band_h = len(pa)
        max_shift = min(band_h // 3, int(0.25 * img_h))
        if max_shift < 4:
            return 0.0

        def _corr(u: Any, v: Any) -> float:
            u0 = u - u.mean()
            v0 = v - v.mean()
            denom = float(np.linalg.norm(u0) * np.linalg.norm(v0))
            if denom < 1e-6:
                return 1.0
            return float(np.dot(u0, v0) / denom)

        c0 = _corr(pa, pb)
        best_dy = 0
        best_c = c0
        for dy in range(-max_shift, max_shift + 1):
            if dy == 0:
                continue
            if dy > 0:
                c = _corr(pa[:-dy], pb[dy:])
            else:
                k = -dy
                c = _corr(pa[k:], pb[:-k])
            if c > best_c:
                best_c = c
                best_dy = dy

        if best_dy == 0:
            return 0.0
        dy_screen = best_dy / max(1e-6, scale_y)
        min_shift = max(8.0, 0.008 * screen_h)
        if abs(dy_screen) <= min_shift:
            return 0.0
        if best_c < 0.72 or best_c <= c0 + 0.06:
            return 0.0
        return float(dy_screen)
    except Exception:  # pylint: disable=broad-exception-caught
        return 0.0


# --------------------------------------------------------------------------- mixin


class FormApplierMixin:
    """Applies structured ``form_options`` answers directly on the device (L-172)."""

    async def _capture_live_shot_bytes(self, state: Any) -> bytes | None:
        executor = getattr(self, "executor", None)
        session = getattr(executor, "session", None) if executor is not None else None
        if session is None and executor is not None and hasattr(executor, "_session_or_start"):
            # McpActionExecutor keeps its action session private (``_session``); the public name above
            # only exists on test doubles. Without this every "after" shot was the stale pre-tap shot:
            # no tick was ever confirmed and no layout jump seen (run 89c26acd, L-172)
            try:
                session = await executor._session_or_start()  # pylint: disable=protected-access
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logger.debug(f"Form applier could not open the action session: {exc}")
        if session is not None and hasattr(session, "screenshot_b64"):
            try:
                b64 = await session.screenshot_b64(timeout=8.0)
                if b64:
                    return base64.b64decode(b64)
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logger.debug(f"Form applier live screenshot failed: {exc}")
        return None

    async def _refresh_live_state(self, state: Any) -> None:
        obs, _ = await observe(self.ctx, self.controller, settle_ms=350)
        if getattr(obs, "ok", False):
            if getattr(obs, "elements", None) is not None:
                state.indexed_elements = obs.elements
            if getattr(obs, "screenshot_path", None):
                state.latest_screenshot = obs.screenshot_path
            if getattr(obs, "scrollable", None) is not None:
                state.screen_scrollable = obs.scrollable

    async def _restore_probe_top_if_at_bottom(self, state: Any, tc_id: str) -> None:
        """If the probe stayed at the bottom and we are not auto-applying, scroll back up."""
        pmap = getattr(self, "_form_probe_map", None)
        if not isinstance(pmap, dict) or not pmap.get("at_bottom"):
            return
        scrolled = int(pmap.get("scrolled") or 0)
        pmap["at_bottom"] = False
        if scrolled <= 0 or not hasattr(self, "_scroll_form_probe_back"):
            return
        await self._scroll_form_probe_back(
            state,
            scrolled,
            str(tc_id),
            start_els=pmap.get("start_els"),
            span=int(pmap.get("span") or 520),
        )

    async def _apply_form_selections(
        self,
        state: Any,
        tc_id: str,
        *,
        timeout_s: float = _DEFAULT_TIMEOUT_S,
        skip_final_observe: bool = False,
    ) -> dict[str, Any] | None:
        """Scroll and tap each pending structured form selection, verifying ticks by pixels."""
        pmap = getattr(self, "_form_probe_map", None)
        pending = getattr(self, "_pending_form_selections", None)
        executor = getattr(self, "executor", None)
        if (
            not isinstance(pmap, dict)
            or not pmap.get("screens")
            or not isinstance(pending, list)
            or not pending
            or executor is None
            or not hasattr(executor, "execute")
        ):
            await self._restore_probe_top_if_at_bottom(state, tc_id)
            return None

        t0 = time.monotonic()
        deadline = t0 + float(timeout_s)
        device = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
        dev_w = int(getattr(device, "device_width", 0) or 0) or 1000
        dev_h = int(getattr(device, "device_height", 0) or 0) or 1000

        probe_screens: list[dict[str, Any]] = pmap["screens"]
        pinned: set[str] = set(pmap.get("pinned_keys") or ())
        group_titles: list[str] = list(pmap.get("group_titles") or [])
        group_title_folds = [fold_choice_label(t) for t in group_titles]
        start_els = pmap.get("start_els")
        span = int(pmap.get("span") or 520)
        bottom_up = bool(pmap.get("at_bottom"))
        pmap["at_bottom"] = False

        # Resolve each pending selection to its group_idx and the probe screens that contain it.
        targets: list[dict[str, Any]] = []
        for sel in pending:
            if not isinstance(sel, dict) or not sel.get("label"):
                continue
            lf = fold_choice_label(str(sel["label"]))
            gf = fold_choice_label(str(sel.get("group") or ""))
            g_idx: int | None = None
            if gf:
                g_idx = next((i for i, tf in enumerate(group_title_folds) if tf == gf), None)
            screen_hits: list[int] = []
            for sc in probe_screens:
                for r in sc.get("rows") or []:
                    if r.get("label_fold") != lf:
                        continue
                    if g_idx is None or r.get("group_idx") == g_idx:
                        screen_hits.append(int(sc["screen_idx"]))
                        if g_idx is None:
                            g_idx = int(r["group_idx"])
                        break
            targets.append(
                {
                    "sel": sel,
                    "label": str(sel["label"]),
                    "label_fold": lf,
                    "group": str(sel.get("group") or ""),
                    "group_idx": g_idx,
                    "screens": sorted(set(screen_hits)),
                    "done": False,
                    "reason": "",
                }
            )

        curr_idx = len(probe_screens) - 1 if bottom_up else 0
        max_swipes = max(14, int(pmap.get("scrolled") or 0) + 4)
        swipes_done = 0
        taps_done = 0
        stale_swipes = 0
        needs_final_observe = False
        stop_reason = "completed"
        trace_events: list[dict[str, Any]] = []

        try:
            for _step in range(max_swipes + 1):
                if time.monotonic() >= deadline:
                    stop_reason = "timeout"
                    break

                raw_els = getattr(state, "indexed_elements", None) or []
                curr_els = drop_pinned(raw_els, pinned, dev_h)
                loc = locate_on_probe_map(curr_els, probe_screens, curr_idx, dev_h)
                if loc is None:
                    stop_reason = "relocalize_failed"
                    break
                matched_idx, shift_px, agree = loc
                curr_idx = matched_idx
                rows = match_screen_rows(curr_els, probe_screens, matched_idx, shift_px, dev_w, dev_h)

                # Order visible rows along the traversal direction.
                ordered_rows = sorted(rows, key=lambda r: r["y"], reverse=bottom_up)
                pre_shot: Any = getattr(state, "latest_screenshot", None)
                dynamic_stop = False

                for row in ordered_rows:
                    t_item = next(
                        (
                            t
                            for t in targets
                            if not t["done"]
                            and t["label_fold"] == row["label_fold"]
                            and (t["group_idx"] is None or t["group_idx"] == row["group_idx"])
                        ),
                        None,
                    )
                    if t_item is None:
                        continue
                    if time.monotonic() >= deadline:
                        stop_reason = "timeout"
                        dynamic_stop = True
                        break
                    if row["unavailable"]:
                        t_item["done"] = True
                        t_item["reason"] = "unavailable"
                        trace_events.append(
                            {
                                "event": "skip_unavailable",
                                "screen_idx": matched_idx,
                                "group": t_item["group"],
                                "label": t_item["label"],
                            }
                        )
                        continue
                    if row["kind"] == "radio" and row["selected"]:
                        t_item["done"] = True
                        t_item["sel"]["seen"] = True
                        t_item["sel"]["tapped"] = True
                        t_item["sel"]["verified"] = True
                        trace_events.append(
                            {
                                "event": "already_selected",
                                "screen_idx": matched_idx,
                                "group": t_item["group"],
                                "label": t_item["label"],
                            }
                        )
                        continue

                    box = row["box"]
                    cx = int(max(0, min(1000, round(((box[0] + box[2]) / 2.0) * 1000.0 / max(1, dev_w)))))
                    cy = int(max(0, min(1000, round(((box[1] + box[3]) / 2.0) * 1000.0 / max(1, dev_h)))))
                    ctrl_idx = row.get("index")
                    click_args: dict[str, Any] = {
                        "target": ctrl_idx if isinstance(ctrl_idx, int) and not isinstance(ctrl_idx, bool) else [cx, cy],
                        "target_description": t_item["label"],
                    }

                    if pre_shot is None:
                        pre_shot = await self._capture_live_shot_bytes(state)

                    # Trusted form-choice tap (only skips Prompt-2 under pure_no_commitment=True).
                    trusted_flag = row["kind"] in _TRUSTED_KINDS
                    if self.ctx is not None and trusted_flag:
                        self.ctx._form_applier_trusted_tap = True
                    try:
                        res = await executor.execute(
                            "click",
                            click_args,
                            f"{tc_id}_apply_tap_{taps_done + 1}",
                            state,
                            skip_observe=True,
                        )
                    finally:
                        if self.ctx is not None:
                            self.ctx._form_applier_trusted_tap = False

                    self._raise_if_device_offline(exec_result=res)
                    taps_done += 1
                    needs_final_observe = True
                    if getattr(res, "status", "") != "success":
                        t_item["reason"] = str(getattr(res, "text_summary", "") or "tap_failed")[:120]
                        trace_events.append(
                            {
                                "event": "tap_failed",
                                "screen_idx": matched_idx,
                                "label": t_item["label"],
                                "msg": t_item["reason"],
                            }
                        )
                        continue

                    post_shot = await self._capture_live_shot_bytes(state)
                    if post_shot is None:
                        post_shot = getattr(state, "latest_screenshot", None)

                    # 1. Detect vertical layout shift (dynamic form expansion/collapse).
                    shift_dy = (
                        vertical_layout_shift(
                            pre_shot, post_shot, below_y=box[3], screen_w=dev_w, screen_h=dev_h, above_y=box[1]
                        )
                        if pre_shot is not None and post_shot is not None
                        else 0.0
                    )

                    # 2. Verify tick directly inside the control's own box (left or right).
                    t_change = (
                        tick_change(pre_shot, post_shot, [box], dev_w)
                        if pre_shot is not None and post_shot is not None
                        else None
                    )
                    recovered_toggle = False
                    if t_change == "cleared" and row["kind"] in ("checkbox", "switch") and shift_dy == 0.0:
                        if self.ctx is not None and trusted_flag:
                            self.ctx._form_applier_trusted_tap = True
                        try:
                            await executor.execute(
                                "click",
                                click_args,
                                f"{tc_id}_apply_restore_{taps_done + 1}",
                                state,
                                skip_observe=True,
                            )
                        finally:
                            if self.ctx is not None:
                                self.ctx._form_applier_trusted_tap = False
                        taps_done += 1
                        post_retry = await self._capture_live_shot_bytes(state)
                        if post_retry is not None:
                            post_shot = post_retry
                        recovered_toggle = True
                        t_change = "filled"

                    t_item["sel"]["seen"] = True
                    t_item["sel"]["tapped"] = True
                    if t_change == "filled" or row["kind"] in ("radio", "chip") or post_shot is None:
                        t_item["sel"]["verified"] = True
                    t_item["done"] = True
                    group_prefix = f"[{t_item['group']}] " if t_item["group"] else ""
                    record_internal_step(
                        self.ctx,
                        action="click",
                        args={
                            **click_args,
                            "target_description": f"Auto-tick {group_prefix}{t_item['label']}",
                            "phase": "form_apply",
                        },
                        coordinates=[cx, cy],
                        pre_shot=pre_shot,
                        post_shot=post_shot,
                        result_text=(
                            f"Auto-ticked {group_prefix}'{t_item['label']}' "
                            f"(kind={row['kind']}, tick={t_change}, restored={recovered_toggle}, layout_dy={shift_dy:.1f})"
                        ),
                        phase="form_apply",
                        extra={
                            "group": t_item["group"],
                            "label": t_item["label"],
                            "tick": t_change,
                            "recovered_toggle": recovered_toggle,
                            "layout_dy": round(shift_dy, 1),
                        },
                    )
                    trace_events.append(
                        {
                            "event": "tapped",
                            "screen_idx": matched_idx,
                            "group": t_item["group"],
                            "label": t_item["label"],
                            "kind": row["kind"],
                            "tick": t_change,
                            "recovered_toggle": recovered_toggle,
                            "layout_dy": round(shift_dy, 1),
                        }
                    )
                    if post_shot is not None:
                        pre_shot = post_shot

                    if shift_dy != 0.0:
                        stop_reason = "dynamic_layout"
                        dynamic_stop = True
                        break

                if dynamic_stop:
                    break

                remaining_targets = [t for t in targets if not t["done"]]
                if not remaining_targets:
                    stop_reason = "completed"
                    break

                if swipes_done >= max_swipes:
                    stop_reason = "max_swipes"
                    break

                # Pick direction toward the nearest screen holding a remaining target.
                cand_screens = [
                    sc_i
                    for t in remaining_targets
                    for sc_i in t["screens"]
                    if sc_i != curr_idx
                ]
                if not cand_screens:
                    direction = "up" if bottom_up else "down"
                else:
                    if bottom_up:
                        above = [sc_i for sc_i in cand_screens if sc_i < curr_idx]
                        direction = "up" if above else "down"
                    else:
                        below = [sc_i for sc_i in cand_screens if sc_i > curr_idx]
                        direction = "down" if below else "up"

                if direction == "up" and start_els and same_scroll_position(start_els, raw_els, dev_h):
                    stop_reason = "reached_top"
                    break

                pre_swipe_shot = getattr(state, "latest_screenshot", None)
                if self.ctx is not None:
                    self.ctx._form_probe_swipe_override = {
                        "max_span_norm": span,
                        "duration": 700,
                        "hold_ms": 150,
                    }
                try:
                    swipe_res = await executor.execute(
                        "swipe",
                        {"direction": direction},
                        f"{tc_id}_apply_swipe_{swipes_done + 1}",
                        state,
                    )
                finally:
                    if self.ctx is not None:
                        self.ctx._form_probe_swipe_override = None

                self._raise_if_device_offline(exec_result=swipe_res)
                swipes_done += 1
                needs_final_observe = False
                summary_txt = str(getattr(swipe_res, "text_summary", "") or "").lower()
                moved = (
                    getattr(swipe_res, "status", "") == "success"
                    and "no visible change" not in summary_txt
                    and "did not move" not in summary_txt
                )
                post_swipe_shot = getattr(swipe_res, "screenshot_bytes", None) or getattr(state, "latest_screenshot", None)
                record_internal_step(
                    self.ctx,
                    action="swipe",
                    args={
                        "direction": direction,
                        "target_description": f"Form apply scroll {direction} (#{swipes_done})",
                        "phase": "form_apply",
                    },
                    coordinates=extract_swipe_coords(swipe_res),
                    pre_shot=pre_swipe_shot,
                    post_shot=post_swipe_shot,
                    result_text=str(getattr(swipe_res, "text_summary", "") or f"Scrolled {direction}"),
                    status="dispatched" if getattr(swipe_res, "status", "") == "success" else "failed",
                    phase="form_apply",
                    ui_tree=getattr(swipe_res, "ui_elements_text", None),
                )
                trace_events.append(
                    {
                        "event": "swipe",
                        "direction": direction,
                        "from_idx": curr_idx,
                        "moved": moved,
                        "agree": agree,
                    }
                )
                if not moved:
                    stale_swipes += 1
                    if stale_swipes >= 2:
                        stop_reason = "stale_swipes"
                        break
                else:
                    stale_swipes = 0
                    curr_idx = max(0, curr_idx - 1) if direction == "up" else min(len(probe_screens) - 1, curr_idx + 1)

        except (asyncio.CancelledError, DeviceOfflineError):
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"Form applier stopped with error: {exc}")
            stop_reason = f"error:{type(exc).__name__}"

        if needs_final_observe and not skip_final_observe:
            try:
                await self._refresh_live_state(state)
            except (asyncio.CancelledError, DeviceOfflineError):
                raise
            except Exception as obs_err:  # pylint: disable=broad-exception-caught
                logger.debug(f"Form applier final observe failed: {obs_err}")

        # Upgrade tapped-but-unverified picks if final screen shows them checked/selected.
        final_els = getattr(state, "indexed_elements", None) or []
        if final_els:
            for c in _all_controls(final_els, dev_w, dev_h):
                if _flag(c["el"], "checked") or _flag(c["el"], "selected"):
                    cf = fold_choice_label(c["label"])
                    for t in targets:
                        if t["sel"].get("tapped") and t["label_fold"] == cf:
                            t["sel"]["verified"] = True

        # The picks the applier ticked are evidence for the completion check, like picks the model taps itself
        # (runner records those after each tool; the applier runs inside ask_user_choice and skipped it, so
        # MUST DO "… Chọn Topping ly 1, … ly 2" was refused 4 times in run 8cafd4d1, L-172)
        record = getattr(self, "_record_form_pick_evidence", None)
        if callable(record):
            record()

        applied = [
            f"{t['group']}: '{t['label']}'" if t["group"] else f"'{t['label']}'"
            for t in targets
            if t["done"] and not t["reason"]
        ]
        remaining = [
            (
                (f"{t['group']}: '{t['label']}'" if t["group"] else f"'{t['label']}'")
                + f" ({t['reason'] or 'not_found'})"
            )
            for t in targets
            if not t["done"] or t["reason"]
        ]
        elapsed_s = round(time.monotonic() - t0, 3)
        summary = {
            "tc_id": str(tc_id),
            "stop_reason": stop_reason,
            "applied_count": len(applied),
            "total_count": len(targets),
            "applied": applied,
            "remaining": remaining,
            "taps": taps_done,
            "swipes": swipes_done,
            "elapsed_s": elapsed_s,
            "events": trace_events,
        }
        self._persist_form_apply_trace(tc_id, summary)
        return summary

    def _persist_form_apply_trace(self, tc_id: str, summary: dict[str, Any]) -> None:
        sdir, sid = self._diagnostic_log_target() if hasattr(self, "_diagnostic_log_target") else (None, None)
        if sdir is not None:
            try:
                apply_dir = Path(sdir) / "form_apply"
                apply_dir.mkdir(parents=True, exist_ok=True)
                (apply_dir / f"{tc_id}.json").write_text(
                    json.dumps(summary, ensure_ascii=False, default=str, indent=2),
                    encoding="utf-8",
                )
            except OSError:
                pass
        log_diagnostic_event(
            f"Form Apply ({tc_id})",
            [
                f"applied={summary['applied_count']}/{summary['total_count']} stop={summary['stop_reason']} "
                f"taps={summary['taps']} swipes={summary['swipes']} elapsed={summary['elapsed_s']}s",
                *(["remaining=" + "; ".join(summary["remaining"])] if summary["remaining"] else []),
            ],
            session_dir=sdir,
            session_id=sid,
        )
