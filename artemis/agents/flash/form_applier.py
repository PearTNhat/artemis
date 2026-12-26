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
import math
from pathlib import Path
from statistics import median
import time
from typing import Any

from artemis.agents.flash.probe_shots import load_screenshot
from artemis.agents.flash.scroll_anchor import (
    END_OF_PAGE,
    _anchor_texts,
    _bounds,
    drop_pinned,
    same_scroll_position,
    swipe_stood_still,
)
from artemis.agents.flash.form_progress import MAX_SECONDS, FormProgress
from artemis.agents.flash.row_hold import RowNames
from artemis.agents.flash.svg_choice import (
    _box,
    _controls as _svg_controls,
    _flag,
    _kind,
    _same_row,
    _split_mark,
    whole_headings,
    _text,
)
from artemis.agents.flash.scroll_picture import page_move
from artemis.agents.flash.tick_pixels import tick_change
from artemis.agents.flash.user_choice import fold_choice_label
from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.mcp.observation import observe
from artemis.utils.ai_io_logger import log_diagnostic_event
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_MAX_REAPPLY = 2  # system retries per card for picks the first pass never reached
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


def finger_px(exec_result: Any, height: int) -> float | None:
    """How far up or down the finger went in the swipe just made."""
    coords = extract_swipe_coords(exec_result)
    return abs(coords[3] - coords[1]) * height / 1000.0 if coords else None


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
    post_ui_tree: Any = None,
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
            post_ui_tree=post_ui_tree,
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
    _join_label_tails(ctrls, texts, width)
    ctrls.sort(key=lambda c: (c["box"][1], c["box"][0]))
    return ctrls


def _join_label_tails(ctrls: list[dict[str, Any]], texts: list[tuple[dict[str, Any], Any]], width: int) -> None:
    """Read a label OCR split in two the way the stitcher does ("Choco Mint The" + "Mát L"), so a row
    of the saved map (named whole by ``form_stitcher``) still matches the live screen (fc0fc166 replay)."""
    from artemis.agents.flash.form_stitcher import _join_split_line, _label_tail

    taken = {id(c.get("label_el")) for c in ctrls if c.get("label_el") is not None}
    for c in ctrls:
        own = _text(c["el"])
        if not own or c.get("label") != own:
            continue
        b = c["box"]
        tails = sorted(
            (t for t in texts if id(t[0]) not in taken and _same_row(b, t[1])
             and _label_tail(c["label"], _text(t[0]), b, t[1], width)),
            key=lambda t: t[1][0],
        )
        for te, _tb in tails:
            c["label"] = _join_split_line(c["label"], _text(te))
            taken.add(id(te))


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
    from artemis.agents.flash.scroll_anchor import shared_anchors

    a, b = _anchor_texts(saved_els), _anchor_texts(curr_els)
    common = shared_anchors(saved_els, curr_els)
    if not common:
        return None
    tol = max(6.0, 0.006 * height)
    dys = [ya - yb for ya, yb in common.values()]
    m = float(median(dys))
    agree = sum(1 for d in dys if abs(d - m) <= 3 * tol)
    min_req = 1 if (len(a) <= 2 or len(b) <= 2) else 2
    if agree < min_req:
        return None
    return m, agree


def _anchor_collisions(saved_els: Any, curr_els: Any, shift_px: float, height: int) -> int:
    """Rows that ``shift_px`` puts on a different label: "Cup 1" on "Cup 2" when two groups list the same options
    (run f40ea603, L-183). Pinned bars of the live screen do not count: every row passes under them."""
    from artemis.agents.flash.form_stitcher import _label_rows, _shift_conflict_count

    live = [(k, y) for k, y in _label_rows(curr_els) if 0.16 * height <= y <= 0.83 * height]
    return _shift_conflict_count(_label_rows(saved_els), live, shift_px, 2 * max(6.0, 0.006 * height))


def probe_screen_offsets(probe_screens: list[dict[str, Any]], height: int) -> list[float | None]:
    """Page offset (px from the first saved screen) of every saved probe screen, from the anchors two
    neighbours share; None after a pair with no common anchor (the stride planner then falls back)."""
    offs, _segs = probe_screen_segments(probe_screens, height)
    out: list[float | None] = []
    for o, sg in zip(offs, _segs):
        out.append(o if sg == 0 else None)
    return out


def probe_screen_segments(probe_screens: list[dict[str, Any]], height: int) -> tuple[list[float], list[int]]:
    """``(offsets, segments)``: a pair with no common anchor starts a new segment whose offsets restart at
    0, so one lost anchor no longer erases every offset after it (run 70babe43: the last screens, 187 px
    apart, had no offset and a full stride flew past them). Offsets compare only within one segment."""
    from artemis.agents.flash.form_stitcher import pair_scroll_shift

    offs: list[float] = [0.0] if probe_screens else []
    segs: list[int] = [0] if probe_screens else []
    for i in range(1, len(probe_screens)):
        if "shift" in probe_screens[i]:
            res = probe_screens[i]["shift"]
            # One anchor can align a sparse visual row, but cannot justify a long swipe.
            if res is not None and res[1] < 2:
                res = None
        else:
            a, b = probe_screens[i - 1].get("els"), probe_screens[i].get("els")
            res = _anchor_match(a, b, height)
            if res is None or res[0] < -0.018 * height or _anchor_collisions(a, b, res[0], height):
                ps = pair_scroll_shift(a or [], b or [], height)
                res = ps if ps is not None and ps[1] >= 2 else None
        if res is None:
            offs.append(0.0)
            segs.append(segs[-1] + 1)
        else:
            offs.append(offs[-1] + res[0])
            segs.append(segs[-1])
    return offs, segs


# a long stride may cover 85% of the scroll band: the landing needs no anchor shared with the screen before
# it, because the applier relocalizes it on every saved probe screen (they tile the whole page)
STRIDE_TRAVEL = 0.85
STRIDE_MAX_SPAN = 800
STRIDE_MIN_SPAN = 60  # a shorter no-fling drag may not move the page at all


def stride_span_norm(
    offsets: list[float | None], curr_idx: int, target_idx: int, base_span: int, height: int,
    max_span: int = STRIDE_MAX_SPAN,
    segments: list[int] | None = None,
) -> tuple[int, int]:
    """``(span_norm, landing_idx)`` for one no-fling drag from saved screen ``curr_idx`` toward ``target_idx``.

    The drag goes straight to the saved screen holding the next pick, skipping the screens between (no
    pick on them); the scroll band may cut it shorter, and the next look relocalizes wherever it landed.
    ``landing_idx`` is the saved screen nearest the planned landing. Without a measured gap (no offsets,
    or a lost anchor between the two screens) it keeps the probe's own stride."""
    step = 1 if target_idx > curr_idx else -1
    n = len(offsets)
    o_curr = offsets[curr_idx] if 0 <= curr_idx < n else None
    o_tgt = offsets[target_idx] if 0 <= target_idx < n else None
    if segments is not None and 0 <= curr_idx < n and 0 <= target_idx < n and segments[curr_idx] != segments[target_idx]:
        o_tgt = None  # offsets restart after a lost anchor: no distance across it
    if height <= 0 or o_curr is None or o_tgt is None:
        return base_span, curr_idx + step
    # The measured gap, not the probe's stride: at the page end the last probe swipe moved only what was
    # left (~190 px), and a full stride from there flew past that screen and hid its rows under the bottom
    # bar (run 70babe43: "Mức đá -> Ít" missed). A no-fling drag moves the page by the finger's distance.
    measured = round(abs(o_tgt - o_curr) * 1000.0 / height)
    span = max(STRIDE_MIN_SPAN, min(max_span, measured))
    planned = o_curr + step * span * height / 1000.0
    known = [
        k for k in range(n)
        if offsets[k] is not None and (segments is None or segments[k] == segments[curr_idx])
    ]
    landing = min(known, key=lambda k: abs(offsets[k] - planned))  # type: ignore[operator]
    if (landing - curr_idx) * step <= 0:
        landing = curr_idx + step
    return span, landing


def drag_toward_pick(
    targets: list[dict[str, Any]], probe_screens: list[dict[str, Any]], page_pos: tuple[float, int],
    offsets: list[float], segments: list[int], height: int, bottom_up: bool,
) -> tuple[str, int, int] | None:
    """``(direction, span_norm, landing_idx)`` toward the nearest pick, by its place on the page (L-299).

    The page may stop between two saved screens and be recognised as either of them plus a shift, so the
    number of the recognised screen does not tell which way a pick lies. ``None``: no pick has a place in this
    stretch of the page."""
    pos, seg = page_pos
    ways: dict[str, list[tuple[float, float]]] = {"up": [], "down": []}  # (how far off, drag that shows it)
    for t in targets:
        for i in t["screens"]:
            if segments[i] != seg:
                continue
            for row in probe_screens[i].get("rows") or []:
                if row.get("label_fold") == t["label_fold"] and row.get("group_idx") == t["group_idx"]:
                    off = offsets[i] + float(row["y"]) - pos - height / 2.0
                    way = "up" if off < 0 else "down"
                    to_screen = (offsets[i] - pos) * (-1 if way == "up" else 1)
                    ways[way].append((to_screen if to_screen * 1000.0 >= STRIDE_MIN_SPAN * height else math.inf, abs(off)))
    if not ways["up"] and not ways["down"]:
        return None
    way = ("up" if ways["up"] else "down") if bottom_up else ("down" if ways["down"] else "up")
    to_screen, off = min(ways[way])
    px = to_screen if to_screen < math.inf else off
    span = max(STRIDE_MIN_SPAN, min(STRIDE_MAX_SPAN, round(px * 1000.0 / height)))
    planned = pos + (-1 if way == "up" else 1) * span * height / 1000.0
    return way, span, min((k for k in range(len(offsets)) if segments[k] == seg), key=lambda k: abs(offsets[k] - planned))


def locate_on_probe_map(
    curr_els: list[dict[str, Any]],
    probe_screens: list[dict[str, Any]],
    curr_idx: int,
    height: int,
    motion: dict[str, Any] | None = None,
) -> tuple[int, float, int] | None:
    """Relocalize ``curr_els`` against recorded probe screens without cumulative drift.

    Searches a local window around ``curr_idx`` first so two screens with identical
    option names (e.g. Topping cup 1 vs Topping cup 2) cannot be confused.
    Returns ``(matched_idx, shift_px, agree)`` where ``y_saved ≈ y_curr + shift_px``.

    ``motion`` (``offsets``, ``segments``, ``prev_pos``, ``prev_seg``, ``direction``, ``max_px``): the drag
    just made. A match whose page position contradicts it (moved the wrong way, or farther than the drag)
    is a twin list elsewhere on the page and is skipped (run 1ad2dd24: after a long stride the applier
    kept matching "Topping ly 2" while the page was on "Topping ly 1", and lost 4 picks).
    """
    n = len(probe_screens)
    if not n or not curr_els:
        return None
    clamped = max(0, min(n - 1, int(curr_idx)))

    def _fits_motion(i: int, shift_px: float) -> bool:
        if not motion:
            return True
        offs, segs = motion.get("offsets"), motion.get("segments")
        prev, prev_seg = motion.get("prev_pos"), motion.get("prev_seg")
        if offs is None or segs is None or prev is None or not (0 <= i < len(offs)) or segs[i] != prev_seg:
            return True  # no common axis with the last known position: cannot judge
        implied = offs[i] + shift_px
        if motion.get("move_px") is not None:  # the pictures measured it: groups of the same names look alike
            return abs(implied - prev - motion["move_px"]) <= 0.05 * height
        moved = (prev - implied) if motion.get("direction") == "up" else (implied - prev)
        return -0.08 * height <= moved <= float(motion.get("max_px") or height) + 0.15 * height

    def _best_in(indices: list[int]) -> tuple[tuple[int, float, int] | None, int]:
        """The best match and its collisions with differently named rows (a twin group has at least one)."""
        best: tuple[tuple[int, int, float, int], tuple[int, float, int]] | None = None
        for i in indices:
            res = _anchor_match(probe_screens[i].get("els"), curr_els, height)
            if res is None:
                continue
            shift_px, agree = res
            if not _fits_motion(i, shift_px):
                continue
            clash = _anchor_collisions(probe_screens[i].get("els"), curr_els, shift_px, height)
            score = (-clash, agree, -abs(shift_px), -abs(i - clamped))
            if best is None or score > best[0]:
                best = (score, (i, shift_px, agree))
        return (best[1], -best[0][0]) if best is not None else (None, 0)

    lo, hi = max(0, clamped - 2), min(n - 1, clamped + 1)
    local, clash = _best_in(list(range(lo, hi + 1)))
    if local is not None and local[2] >= 2 and not clash:
        return local
    full, _ = _best_in(list(range(n)))
    return full if full is not None else local


def _locate_after_drag(
    els: list[dict[str, Any]], probe_screens: list[dict[str, Any]], curr_idx: int, height: int,
    motion: dict[str, Any] | None,
) -> tuple[int, float, int] | None:
    """``locate_on_probe_map`` held to the drag just made; with a move measured on the pictures, that place even
    where no name was recognised (L-299)."""
    loc = locate_on_probe_map(els, probe_screens, curr_idx, height, motion=motion)
    if loc is not None or motion is None:
        return loc
    if motion.get("move_px") is None:
        return locate_on_probe_map(els, probe_screens, curr_idx, height)
    pos, offsets = motion["prev_pos"] + motion["move_px"], motion["offsets"]
    here = [i for i, seg in enumerate(motion["segments"]) if seg == motion["prev_seg"]]
    i = min(here, key=lambda k: abs(offsets[k] - pos))
    return i, pos - offsets[i], 2


def _is_cut_off_or_covered(el: dict[str, Any], label_el: dict[str, Any] | None) -> bool:
    for node in (el, label_el):
        if not isinstance(node, dict):
            continue
        st = str(node.get("data_state") or node.get("state") or "").lower()
        if "cut-off" in st or "covered" in st:
            return True
    return False


def visible_group_headings(curr_els: Any, group_title_folds: list[str]) -> list[tuple[float, int]]:
    """``(top_y, group_idx)`` of every group heading on the live screen; a title two groups share is skipped."""
    if not group_title_folds:
        return []
    out: list[tuple[float, int]] = []
    for el in whole_headings(curr_els):
        if (b := _bounds(el)) is None:
            continue
        f = fold_choice_label(_split_mark(str(el.get("text") or ""))[0])
        if not f:
            continue
        hits = [i for i, tf in enumerate(group_title_folds) if tf and tf == f]
        if len(hits) == 1:
            out.append((float(b[1]), hits[0]))
    return sorted(out)


def heading_group_above(headings: list[tuple[float, int]], row_top: float) -> int | None:
    """The group of the nearest heading above ``row_top``; None when no heading is visible above the row."""
    above = [g for y, g in headings if y < row_top]
    return above[-1] if above else None


def match_screen_rows(
    curr_els: list[dict[str, Any]],
    probe_screens: list[dict[str, Any]],
    matched_idx: int,
    shift_px: float,
    width: int,
    height: int,
    group_title_folds: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Map visible controls on ``curr_els`` to their ``group_idx`` using the matched probe screen.

    With ``group_title_folds``, a group heading seen on the live screen above a row decides its group: groups
    that list the same options make the screen match ambiguous, and the heading does not lie (L-217).
    """
    if not curr_els or not (0 <= matched_idx < len(probe_screens)):
        return []
    headings = visible_group_headings(curr_els, group_title_folds or [])
    # Reference rows from the matched screen plus immediate neighbours (for rows near edges).
    ref_sources: list[tuple[list[dict[str, Any]], float]] = [
        (probe_screens[matched_idx].get("rows") or [], shift_px)
    ]
    for nb in (matched_idx - 1, matched_idx + 1):
        if 0 <= nb < len(probe_screens):
            nb_match = _anchor_match(probe_screens[nb].get("els"), curr_els, height)
            if nb_match is not None and not _anchor_collisions(
                probe_screens[nb].get("els"), curr_els, nb_match[0], height
            ):
                ref_sources.append((probe_screens[nb].get("rows") or [], nb_match[0]))

    y_tol = max(40.0, 0.045 * height)
    # A name the form has once is that row wherever it stands: a title that wraps after a tick moves only what is
    # under it, and no single shift fits the screen any more (run 6bdd96a1, L-340).
    once: dict[str, dict[str, Any] | None] = {}
    for r in (r for screen in probe_screens for r in screen.get("rows") or []):
        known = once.setdefault(r["label_fold"], r)
        if known is not None and known["group_idx"] != r["group_idx"]:
            once[r["label_fold"]] = None
    ctrls = _all_controls(curr_els, width, height)
    matched: list[dict[str, Any]] = []
    from artemis.agents.flash.form_stitcher import name_alone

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
        ref = best_ref[1] if best_ref else once.get(lf)
        if ref is None:
            continue
        g_idx = int(ref["group_idx"])
        owner = heading_group_above(headings, box[1])
        if owner is not None and owner != g_idx:
            # the screen match put this row in a twin group ("Cup 1" rows on the "Cup 2" screen, run 21687d99:
            # Cup 1's pick was ticked in Cup 2): the heading above it on the live screen names its group
            g_idx = owner
        matched.append(
            {
                "group_idx": g_idx,
                "label": c["label"],
                "label_fold": lf,
                "box": box,
                "index": el.get("index"),
                "kind": c["type"],
                "raw_kind": _kind(el),
                "empty": bool({"unchecked", "unselected", "off"} & set(str(el.get("data_state") or "").split())),
                "selected": bool(_flag(el, "checked") or _flag(el, "selected")),
                "unavailable": bool(
                    _flag(el, "unavailable")
                    or (isinstance(label_el, dict) and _flag(label_el, "unavailable"))
                    or ref.get("unavailable")
                ),
                # a name that is a row of its own means that row
                "name": "" if (name := name_alone(c["label"], box, curr_els, height)) in once else name,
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


def tick_after_layout_shift(
    pre_shot: Any,
    post_shot: Any,
    box: tuple[int, int, int, int],
    shift_dy: float,
    screen_w: int,
    screen_h: int,
    t_change: str | None,
) -> tuple[str | None, bool]:
    """The tick reading of a tap after which the page moved by ``shift_dy`` px (L-206).

    Run a97e3859: the tap ticked 'Phô Mai Cheddar', then the page jumped 351 px up (a focused note box kept
    in view as the price bar changed). Read at the row's old place the tick looked "cleared", the pick
    stayed unverified, and the model went to tick it again. The row is read again where the shift carried
    it; a "filled" there wins. Returns ``(reading, measured_at_moved_place)``.
    """
    if not shift_dy or t_change == "filled" or pre_shot is None or post_shot is None:
        return t_change, False
    moved = (box[0], round(box[1] + shift_dy), box[2], round(box[3] + shift_dy))
    if moved[1] < 0 or moved[3] > screen_h:
        return t_change, False  # the row left the screen: nothing to read
    t_moved = tick_change(post_shot=post_shot, pre_shot=pre_shot, boxes=[moved], screen_w=screen_w,
                          pre_boxes=[box])
    if t_moved == "filled":
        return "filled", True
    return t_change, False


def _rows_of(target: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows on the screen that are this pick, by name and group."""
    return [
        r for r in rows
        if target["group_idx"] in (None, r["group_idx"]) and (
            r["label_fold"] == target["label_fold"]
            # the words that say it is sold out are read as part of the name (L-342)
            or (r.get("unavailable") and r.get("name") == target["label_fold"]))
    ]


def _confirm_from_rows(target: dict[str, Any], rows: list[dict[str, Any]]) -> bool:
    """A tapped pick is verified when its own row is drawn as selected."""
    sel = target["sel"]
    if not target["done"] or not sel.get("tapped") or sel.get("verified"):
        return False
    if not any(r["empty" if sel.get("off") else "selected"] for r in _rows_of(target, rows)):
        return False
    sel["verified"] = True
    return True


class ExtraTicks:
    """Options that were empty and turned on while the system ticked, though the user did not pick them: a page that
    moves between the last look and the tap puts another row under it (L-276)."""

    def __init__(self, targets: list[dict[str, Any]], titles: list[str]) -> None:
        self._targets, self._titles = targets, titles
        self._empty: set[tuple[int, str]] = set()
        self._on: dict[tuple[int, str], str] = {}

    def look(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            key = (r["group_idx"], r["label_fold"])
            if any(_rows_of(t, [r]) for t in self._targets):
                continue
            if r["empty"]:
                self._empty.add(key)
                self._on.pop(key, None)
            elif r["selected"] and key in self._empty:
                title = self._titles[key[0]] if 0 <= key[0] < len(self._titles) else ""
                self._on[key] = f"{title}: '{r['label']}'" if title else f"'{r['label']}'"

    def names(self) -> list[str]:
        return list(self._on.values())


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

    async def _frame_bytes(self, shot: Any, state: Any) -> bytes | None:
        """Screenshot bytes for a shot kept as bytes or as a file path; a live capture otherwise."""
        if isinstance(shot, (bytes, bytearray)) and shot:
            return bytes(shot)
        if isinstance(shot, str) and shot:
            try:
                with open(shot, "rb") as fh:
                    data = fh.read()
                if data:
                    return data
            except OSError:
                pass
        return await self._capture_live_shot_bytes(state)

    async def _refresh_live_state(self, state: Any) -> bool:
        """``True`` when the screen was read now; on ``False`` ``state`` still holds the previous screen."""
        obs, _ = await observe(self.ctx, self.controller, settle_ms=350)
        if not getattr(obs, "ok", False):
            return False
        if getattr(obs, "elements", None) is None:
            return False
        state.indexed_elements = obs.elements
        state.indexed_points = [el.get("center") for el in obs.elements]
        if getattr(obs, "screenshot_path", None):
            state.latest_screenshot = obs.screenshot_path
        if getattr(obs, "scrollable", None) is not None:
            state.screen_scrollable = obs.scrollable
        return True

    async def _close_keyboard(self, state: Any, tc_id: str) -> bool:
        """``True`` when a keyboard was open and the page was read again without it."""
        from artemis.mcp.actuators.adb import _keyboard_shown

        if await _keyboard_shown(self.controller) is not True:  # Back would leave the page
            return False
        res = await self.executor.execute("press_key", {"key": "back"}, tc_id, state)
        self._raise_if_device_offline(exec_result=res)
        return await self._refresh_live_state(state) is not False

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
            track=pmap.get("track"),
            span=int(pmap.get("span") or 520),
        )

    async def _check_mid_apply_user_note(self, initial_note_count: int) -> bool:
        """Returns True if the user sent a new note after the applier started ticking.

        Actively polls the injected-instruction file because FlashRunner's turn loop
        does not run while the applier is ticking.
        """
        read_fn = getattr(self, "_read_injected_instruction", None)
        if callable(read_fn):
            ctx = getattr(self, "ctx", None)
            de = getattr(ctx, "data_engine", None) if ctx is not None else None
            if de is not None and getattr(de, "base_dir", None):
                ledger_ = getattr(ctx, "transcript_ledger", None)
                label = ledger_.elapsed_label() if ledger_ is not None else ""
                try:
                    new_injected, guidance = await read_fn(label or None)
                except Exception:  # pylint: disable=broad-exception-caught
                    new_injected, guidance = None, None
                if new_injected:
                    # Reading consumes the file: hand the text and its guidance to the next turn too.
                    self._stashed_injection = (new_injected, guidance)
                    classify_fn = getattr(self, "_classify_and_note_user_instruction", None)
                    if callable(classify_fn):
                        await classify_fn(new_injected, label)
                    elif hasattr(self, "_note_user_instruction"):
                        self._note_user_instruction(new_injected, label)
                    return True  # counted even when the notes list is full (trimmed) or deduplicated
        notes = getattr(getattr(self, "user_rules", None), "notes", None) or []
        return len(notes) > initial_note_count

    async def _reapply_pending_form_selections(self, state: Any, tc_id: str) -> str | None:
        """Tick the user's picks the applier never reached, before the model is asked to (run 06fb4b07).

        The model was told "scroll to them" and instead asked the card again and reported done four times. The
        system knows where each pick is on the saved form map, so it goes there itself, at most twice per card.
        Only picks never tapped are tried: tapping a checkbox again would clear it. Returns a short report, or
        ``None`` when there was nothing to do.
        """
        pending = getattr(self, "_pending_form_selections", None)
        pmap = getattr(self, "_form_probe_map", None)
        if not isinstance(pending, list) or not isinstance(pmap, dict) or not pmap.get("screens"):
            return None
        todo = [sel for sel in pending if isinstance(sel, dict) and not sel.get("tapped") and not sel.get("verified")]
        tries = int(getattr(self, "_form_reapply_tries", 0) or 0)
        if not todo or tries >= _MAX_REAPPLY:
            return None
        self._form_reapply_tries = tries + 1
        self._pending_form_selections = todo  # same dicts: their flags update the full list
        try:
            out = await self._apply_form_selections(state, f"{tc_id}_reapply")
        finally:
            self._pending_form_selections = pending
        if not out:
            return None
        return f"System ticked {out.get('applied_count', 0)} of the {len(todo)} form picks still to apply."

    async def _pending_picks_refusal(
        self, name: str, args: dict, state: Any, *, index_elements: list[dict] | None = None, context: str
    ) -> str | None:
        """The pending-form-picks guard, after the system tried to tick those picks itself."""
        note = self._check_pending_form_selections_guard(
            name, args, state, index_elements=index_elements, context=context, commit=False
        )
        if note is None:
            return None
        done = await self._reapply_pending_form_selections(state, f"guard_{name}")
        if done is None:
            self._commit_form_refusal()  # counted only when the system could not do the work itself (L-229)
            return note
        self._form_refusal_to_commit = None
        if context != "complete":
            # Never let a retry budget release a tap aimed at the old page.
            self._last_guard_event = {"guard": "pending_form_selections", "screen_moved": True}
            return f"{done} The screen has moved: look at the new screen before tapping."
        again = self._check_pending_form_selections_guard(name, args, state, context=context)
        return None if again is None else f"{done} {again}"

    async def _apply_form_selections(
        self,
        state: Any,
        tc_id: str,
        *,
        timeout_s: float = MAX_SECONDS,
        skip_final_observe: bool = False,
        recheck: bool = False,
    ) -> dict[str, Any] | None:
        """Scroll and tap each pending structured form selection, verifying ticks by pixels.

        ``recheck``: the picks were tapped already; look at each row, and tap only one drawn empty (L-269)."""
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
        progress = FormProgress(t0, t0 + min(float(timeout_s), MAX_SECONDS))
        initial_note_count = len(getattr(getattr(self, "user_rules", None), "notes", None) or [])
        mid_apply_note_arrived = False
        device = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
        dev_w = int(getattr(device, "device_width", 0) or 0) or 1000
        dev_h = int(getattr(device, "device_height", 0) or 0) or 1000

        probe_screens: list[dict[str, Any]] = pmap["screens"]
        pinned: set[str] = set(pmap.get("pinned_keys") or ())
        pinned_boxes: list[tuple[int, int, int, int]] = list(pmap.get("pinned_boxes") or ())
        group_titles: list[str] = list(pmap.get("group_titles") or [])
        group_title_folds = [fold_choice_label(t) for t in group_titles]
        start_els = pmap.get("start_els")
        span = int(pmap.get("span") or 520)
        bottom_up = bool(pmap.get("at_bottom"))
        pmap["at_bottom"] = False

        preselected: list[dict[str, Any]] = []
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

        # A radio pick the probe already saw selected under its own title needs no trip (L-184).
        for t_item in targets:
            if t_item["group_idx"] is None:
                continue
            for sc_i in t_item["screens"]:
                if any(
                    r["kind"] == "radio" and r["selected"] and r["label_fold"] == t_item["label_fold"]
                    and r["group_idx"] == t_item["group_idx"]
                    for r in match_screen_rows(
                        probe_screens[sc_i].get("els") or [], probe_screens, sc_i, 0.0, dev_w, dev_h
                    )
                ):
                    t_item["done"] = True
                    t_item["sel"].update(seen=True, tapped=True, verified=True)
                    preselected.append(t_item)
                    break

        curr_idx = len(probe_screens) - 1 if bottom_up else 0
        last_motion: dict[str, Any] | None = None  # the last drag, to reject twin-list matches
        located_motion: dict[str, Any] | None = None  # the drag the last look has already placed
        page_pos: tuple[float, int] | None = None
        screen_offsets, screen_segments = probe_screen_segments(probe_screens, dev_h)
        swipes_done = 0
        taps_done = 0
        stale_swipes = 0
        stationary = 0
        needs_final_observe = False
        stop_reason = "completed"
        trace_events: list[dict[str, Any]] = [
            {"event": "already_selected_on_probe", "group": t["group"], "label": t["label"]} for t in preselected
        ]

        # A tick that resizes the page (a price line, a "you save" bar) shifts the rows below it. The applier
        # used to stop on the first shift and hand the rest to the model, which never finished them (run
        # 06fb4b07: 1 of 10 picks). Read the screen again and go on; stop only when shifts keep coming.
        max_layout_shifts = 2 * len(targets) + 2
        layout_shifts = 0
        look_again: list[dict[str, Any]] = []  # tapped picks whose tick the next look at the page decides
        page_jumped = False
        extra_ticks = ExtraTicks(targets, [str(t or "") for t in pmap.get("group_titles") or []])

        def page_elements() -> list[dict[str, Any]]:
            els = drop_pinned(getattr(state, "indexed_elements", None) or [], pinned, dev_h)
            if pinned_boxes:
                from artemis.agents.flash.form_stitcher import drop_geometric_pinned

                els = drop_geometric_pinned(els, pinned_boxes, dev_h)
            return els

        try:
            while True:
                if time.monotonic() >= progress.deadline:
                    stop_reason = "timeout"
                    break

                raw_els = getattr(state, "indexed_elements", None) or []
                curr_els = page_elements()
                loc = _locate_after_drag(curr_els, probe_screens, curr_idx, dev_h, last_motion)
                if page_jumped:
                    page_jumped = False
                    seen_rows = [] if loc is None else match_screen_rows(
                        curr_els, probe_screens, loc[0], loc[1], dev_w, dev_h, group_title_folds)
                    if any(not t["done"] and not _rows_of(t, seen_rows) for t in targets) \
                            and await self._close_keyboard(state, f"{tc_id}_apply_kb_{layout_shifts}"):
                        trace_events.append({"event": "keyboard_closed"})
                        continue
                if loc is None:
                    stop_reason = "relocalize_failed"
                    break
                matched_idx, shift_px, agree = loc
                located_motion = last_motion
                curr_idx = matched_idx
                previous_pos = page_pos
                page_pos = (screen_offsets[matched_idx] + shift_px, screen_segments[matched_idx])
                # A successful swipe response alone cannot prove movement on the probe map.
                if last_motion and previous_pos == page_pos and agree >= 2:
                    stationary += 1
                else:
                    stationary = 0
                rows = match_screen_rows(
                    curr_els, probe_screens, matched_idx, shift_px, dev_w, dev_h, group_title_folds
                )

                for t_item in targets:
                    if _confirm_from_rows(t_item, rows):
                        progress.last_progress = time.monotonic()
                    elif t_item in look_again and any(r["selected" if t_item["sel"].get("off") else "empty"] for r in _rows_of(t_item, rows)) \
                            and int(t_item["sel"].get("sent") or 0) < 2:
                        t_item["done"] = False
                look_again = []
                extra_ticks.look(rows)

                progress.observe(time.monotonic(), matched_idx, page_pos[0], screen_offsets,
                                 screen_segments, dev_h, targets, rows)
                # Order visible rows along the traversal direction.
                ordered_rows = sorted(rows, key=lambda r: r["y"], reverse=bottom_up)
                pre_shot: Any = getattr(state, "latest_screenshot", None)
                names_read: RowNames | None = None
                dynamic_stop = False
                relocate = False

                for row in ordered_rows:
                    t_item = next((t for t in targets if not t["done"] and _rows_of(t, [row])), None)
                    if t_item is None:
                        continue
                    limit = progress.stop_reason(time.monotonic())
                    if limit:
                        stop_reason = limit
                        dynamic_stop = True
                        break
                    if row["unavailable"]:
                        t_item["done"] = True
                        t_item["reason"] = "unavailable"
                        # App itself locked/disabled this option (e.g. group cap reached or sold out,
                        # run de0134c1): release it from the hard CTA guard so the agent does not loop
                        # trying to tick a disabled box.
                        t_item["sel"]["seen"] = True
                        t_item["sel"]["verified"] = True
                        t_item["sel"]["unavailable_skipped"] = True
                        trace_events.append(
                            {
                                "event": "skip_unavailable",
                                "screen_idx": matched_idx,
                                "group": t_item["group"],
                                "label": t_item["label"],
                            }
                        )
                        continue
                    if recheck and not row["selected"] and (not row["empty"] or int(t_item["sel"].get("sent") or 0) >= 2):
                        t_item["done"] = True
                        trace_events.append({"event": "still_unclear", "group": t_item["group"], "label": t_item["label"]})
                        continue
                    off = bool(t_item["sel"].get("off"))  # the user unticked it on the card
                    if off and not row["selected"]:
                        t_item["done"] = True
                        t_item["sel"].update(seen=True, verified=row["empty"])
                        trace_events.append({"event": "already_clear", "group": t_item["group"], "label": t_item["label"]})
                        continue
                    if row["selected"] and not off:  # another tap would clear a checkbox
                        t_item["done"] = True
                        t_item["sel"]["seen"] = True
                        t_item["sel"]["tapped"] = True
                        t_item["sel"]["verified"] = True
                        progress.last_progress = time.monotonic()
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

                    if names_read is None and (picture := load_screenshot(pre_shot)) is not None:
                        names_read = RowNames(
                            picture, [r["box"] for r in rows], _all_controls(curr_els, dev_w, dev_h), curr_els, dev_w)
                    if pre_shot is None:
                        pre_shot = await self._capture_live_shot_bytes(state)
                    # The gate compares the target box with the executor's "observed" frame. That frame is
                    # still the one from before the probe scrolled the page, so every tick looked like
                    # "target changed" and was refused (run acd1d347). Hand it the frame these rows come from.
                    gate_frame = await self._frame_bytes(pre_shot, state)
                    if gate_frame and hasattr(executor, "pre_screenshot_bytes"):
                        executor.pre_screenshot_bytes = gate_frame

                    if not mid_apply_note_arrived:
                        mid_apply_note_arrived = await self._check_mid_apply_user_note(initial_note_count)

                    # Trusted form-choice tap: skips Prompt-2 (pixel check still runs) unless
                    # a brand-new user note arrived after the choice card was answered.
                    trusted_flag = (row["kind"] in _TRUSTED_KINDS) and not mid_apply_note_arrived
                    if self.ctx is not None and trusted_flag:
                        self.ctx._form_applier_trusted_tap = True
                    executor.applier_tap = True
                    try:
                        res = await executor.execute(
                            "click",
                            click_args,
                            f"{tc_id}_apply_tap_{taps_done + 1}",
                            state,
                            skip_observe=True,
                        )
                    finally:
                        executor.applier_tap = False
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
                    t_change, read_moved = tick_after_layout_shift(
                        pre_shot, post_shot, box, shift_dy, dev_w, dev_h, t_change
                    )
                    # 3. A tick counts only beside its own name: rows are evenly spaced, so another row can sit
                    # where this one was (L-276).
                    after = load_screenshot(post_shot) if names_read is not None else None
                    # no picture that shows anything: where the rows are now is not known
                    name_here = others_here = after is None and t_change is not None
                    if names_read is not None and after is not None:
                        name_here, others_here = names_read.compare(after, box, shift_dy if read_moved else 0)
                    page_moved = shift_dy != 0.0 or not (name_here and others_here)

                    t_item["sel"]["seen"] = True
                    t_item["sel"]["tapped"] = True
                    t_item["sel"]["sent"] = int(t_item["sel"].get("sent") or 0) + 1
                    if t_change == ("cleared" if off else "filled") and name_here and (others_here or read_moved):
                        progress.last_progress = time.monotonic()
                        t_item["sel"]["verified"] = True
                    elif page_moved or t_change == ("filled" if off else "cleared"):
                        look_again.append(t_item)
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
                            f"(kind={row['kind']}, tick={t_change}, page_moved={page_moved}, layout_dy={shift_dy:.1f})"
                        ),
                        phase="form_apply",
                        extra={
                            "group": t_item["group"],
                            "label": t_item["label"],
                            "tick": t_change,
                            "page_moved": page_moved,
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
                            "off": off,
                            "tick": t_change,
                            "page_moved": page_moved,
                            "layout_dy": round(shift_dy, 1),
                            "tick_read_moved": read_moved,
                        }
                    )
                    if post_shot is not None:
                        pre_shot = post_shot

                    if page_moved or look_again:
                        page_jumped = page_moved
                        layout_shifts += 1
                        if layout_shifts > max_layout_shifts:
                            stop_reason = "dynamic_layout"
                            dynamic_stop = True
                        else:
                            relocate = True
                        break

                if dynamic_stop:
                    break
                if relocate:
                    # the rows on screen moved: read them again before the next tap, no drag
                    if await self._refresh_live_state(state) is False:
                        stop_reason = "screen_unread"
                        break
                    last_motion = None
                    needs_final_observe = False
                    trace_events.append({"event": "relocate_after_layout_shift", "count": layout_shifts})
                    continue

                remaining_targets = [t for t in targets if not t["done"]]
                if not remaining_targets:
                    stop_reason = "completed"
                    break

                limit = progress.stop_reason(time.monotonic())
                if limit:
                    stop_reason = limit
                    break

                if stationary >= 3:
                    stop_reason = "stale_swipes"
                    break

                # Pick direction toward the nearest screen holding a remaining target.
                cand_screens = [
                    sc_i
                    for t in remaining_targets
                    for sc_i in t["screens"]
                    if sc_i != curr_idx
                ]
                drag = drag_toward_pick(
                    remaining_targets, probe_screens, page_pos, screen_offsets, screen_segments, dev_h, bottom_up
                )
                if drag is not None:
                    direction = drag[0]
                elif not cand_screens:
                    direction = "up" if bottom_up else "down"
                else:
                    if bottom_up:
                        above = [sc_i for sc_i in cand_screens if sc_i < curr_idx]
                        direction = "up" if above else "down"
                    else:
                        below = [sc_i for sc_i in cand_screens if sc_i > curr_idx]
                        direction = "down" if below else "up"

                # a lower group with the same options also looks like the top, unless the pictures placed it
                below_top = last_motion is not None and last_motion.get("move_px") is not None \
                    and page_pos[1] == screen_segments[0] and page_pos[0] > 0.1 * dev_h
                if direction == "up" and not below_top and start_els and same_scroll_position(start_els, raw_els, dev_h):
                    stop_reason = "reached_top"
                    break
                # Nothing was mapped above the first probe screen, so no pick can be there. Dragging down
                # at the top of a scroll view is "pull to refresh" in browsers and many lists: it reloaded
                # the page and cleared every tick (run 1ad2dd24, a lost applier still searching upward).
                if direction == "up" and curr_idx == 0 and shift_px <= 0.1 * dev_h:
                    stop_reason = "reached_top"
                    break

                # one long drag over saved screens holding no pick (L-172 speed-up)
                ahead = [sc_i for sc_i in cand_screens if (sc_i < curr_idx if direction == "up" else sc_i > curr_idx)]
                target_idx = (max(ahead) if direction == "up" else min(ahead)) if ahead else (
                    curr_idx - 1 if direction == "up" else curr_idx + 1
                )
                step_span, landing_idx = drag[1:] if drag is not None else stride_span_norm(
                    screen_offsets, curr_idx, target_idx, span, dev_h, segments=screen_segments
                )

                pre_swipe_shot = getattr(state, "latest_screenshot", None)
                if self.ctx is not None:
                    self.ctx._form_probe_swipe_override = {
                        "max_span_norm": step_span,
                        **({"travel": STRIDE_TRAVEL} if step_span > span else {}),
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
                moved = getattr(swipe_res, "status", "") == "success" and not swipe_stood_still(summary_txt)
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
                    post_ui_tree=getattr(swipe_res, "ui_elements_text", None),
                )
                trace_events.append(
                    {
                        "event": "swipe",
                        "direction": direction,
                        "from_idx": curr_idx,
                        "to_idx": landing_idx,
                        "span": step_span,
                        "moved": moved,
                        "agree": agree,
                    }
                )
                last_motion = None if page_pos is None else {
                    "offsets": screen_offsets,
                    "segments": screen_segments,
                    "prev_pos": page_pos[0],
                    "prev_seg": page_pos[1],
                    "direction": direction,
                    "max_px": (step_span * dev_h / 1000.0) if moved else 0.0,
                    "move_px": page_move(raw_els, getattr(state, "indexed_elements", None) or [],
                                         pre_swipe_shot, post_swipe_shot, dev_h, direction, finger_px(swipe_res, dev_h)),
                }
                if END_OF_PAGE in summary_txt:
                    stop_reason = "end_of_page"  # proven by swipes from two places: another one changes nothing
                    break
                if not moved:
                    stale_swipes += 1
                    if stale_swipes >= 2:
                        stop_reason = "stale_swipes"
                        break
                else:
                    stale_swipes = 0
                    curr_idx = max(0, min(len(probe_screens) - 1, landing_idx))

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

        # Tapped picks whose tick was not read yet: the last look at the page decides, by name and group.
        if taps_done:
            final_els = page_elements()
            # without a drag since the last look, the page is still where that look found it
            held = last_motion if located_motion is not last_motion else page_pos and {
                "offsets": screen_offsets, "segments": screen_segments, "prev_pos": page_pos[0], "prev_seg": page_pos[1],
                "direction": "", "move_px": 0.0,
            }
            loc = _locate_after_drag(final_els, probe_screens, curr_idx, dev_h, held or None)
            if loc is not None:
                rows = match_screen_rows(
                    final_els, probe_screens, loc[0], loc[1], dev_w, dev_h, group_title_folds)
                for t_item in targets:
                    _confirm_from_rows(t_item, rows)
                extra_ticks.look(rows)

        # The picks the applier ticked are evidence for the completion check, like picks the model taps itself
        # (runner records those after each tool; the applier runs inside ask_user_choice and skipped it, so
        # MUST DO "… Chọn Topping ly 1, … ly 2" was refused 4 times in run 8cafd4d1, L-172)
        record = getattr(self, "_record_form_pick_evidence", None)
        if callable(record):
            record()

        targets = [t for t in targets if not t["sel"].get("off")]  # told apart: ``preselected.cleared_note``
        applied = [
            f"{t['group']}: '{t['label']}'" if t["group"] else f"'{t['label']}'"
            for t in targets
            if t["done"] and not t["reason"] and t["sel"].get("verified")
        ]
        unconfirmed = [
            f"{t['group']}: '{t['label']}'" if t["group"] else f"'{t['label']}'"
            for t in targets
            if t["done"] and not t["reason"] and not t["sel"].get("verified")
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
            "unconfirmed": unconfirmed,
            "extra": extra_ticks.names(),
            "remaining": remaining,
            "taps": taps_done,
            "swipes": swipes_done,
            "elapsed_s": elapsed_s,
            "idle_s": round(time.monotonic() - progress.last_progress, 3),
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
                *(["unconfirmed=" + "; ".join(summary["unconfirmed"])] if summary["unconfirmed"] else []),
                *(["extra=" + "; ".join(summary["extra"])] if summary["extra"] else []),
                *(["remaining=" + "; ".join(summary["remaining"])] if summary["remaining"] else []),
            ],
            session_dir=sdir,
            session_id=sid,
        )
