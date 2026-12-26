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

"""Scroll-probing mixin for collecting multi-screen ``form_options`` groups."""

import json
from difflib import SequenceMatcher
from pathlib import Path
import re
from typing import Any

from artemis.agents.flash.probe_shots import screenshot_of
from artemis.agents.flash.unavailable_options import apply_unavailable_to_options, unavailable_pairs
from artemis.agents.flash.scroll_anchor import (
    END_OF_PAGE,
    drop_pinned,
    pinned_keys,
    same_scroll_position,
    scroll_shift,
    swipe_stood_still,
    title_is_option_text,
)
from artemis.agents.flash.scroll_picture import PageTrack, page_order
from artemis.agents.flash.user_choice import (
    build_option_groups,
    extract_form_groups,
    fold_choice_label,
    merge_form_options_across_screens,
    normalize_choice_label,
)
from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.graph.state import State
from artemis.utils.ai_io_logger import log_diagnostic_event
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)


def _same_form_viewport(before: Any, after: Any, height: int) -> bool:
    from artemis.agents.flash.form_stitcher import _same_line_reading
    from artemis.agents.flash.svg_choice import _box, _kind, _same_row, without_overlay
    from artemis.utils.screen_diff import flatten_hierarchy

    old = without_overlay(flatten_hierarchy(before))
    new = without_overlay(flatten_hierarchy(after))
    if not same_scroll_position(old, new, height):
        return False

    def rows(elements):
        return [(e, b) for e in elements if _kind(e) != "icon" and (b := _box(e))]

    def controls(items):
        return sorted(
            (b[1], b[0], _kind(e), fold_choice_label(e.get("text") or ""))
            for e, b in items
            if _kind(e) in {"radio", "checkbox", "switch", "chip", "input"} or e.get("editable")
        )

    a, b = rows(old), rows(new)
    left, right = controls(a), controls(b)
    if len(left) != len(right):
        return False
    tolerance = max(6, height * 0.006)
    for (y, x, kind, label), (ny, nx, new_kind, name) in zip(left, right):
        if kind != new_kind or max(abs(y - ny), abs(x - nx)) > tolerance:
            return False
        if not _same_line_reading(label, name):
            return False

    # OCR can split a row into several fragments, but a new line needs another look.
    for e, box in b:
        aligned = [old for old, prev in a if _same_row(box, prev)]
        if not aligned:
            return False
        if e.get("bold") and not any(
            _same_line_reading(fold_choice_label(e.get("text") or ""), fold_choice_label(old.get("text") or ""))
            for old in aligned
        ):
            return False
    return True


def _rows_read_first(before: Any, after: Any) -> list[dict[str, Any]]:
    """The rows of controls a page that stood still shows only on the second look."""
    from artemis.agents.flash.svg_choice import _box, _kind, _same_row, without_overlay

    def controls(els):
        return [b for e in without_overlay(els or []) if _kind(e) in {"radio", "checkbox", "switch"} and (b := _box(e))]

    old = controls(before)
    new = [b for b in controls(after) if not any(_same_row(b, o) and abs(b[0] - o[0]) < b[2] - b[0] for o in old)]
    return [e for e in after or [] if isinstance(e, dict) and (eb := _box(e)) and any(_same_row(b, eb) for b in new)]


def _title_y(els: Any, title: str) -> float | None:
    """Centre y of the text element that reads ``title`` (folded, ratio >= 0.8; a trailing "*" mark ignored)."""
    want = fold_choice_label(title)
    best: tuple[float, float] | None = None
    for e in els or []:
        b = e.get("bounds") if isinstance(e, dict) else None
        text = fold_choice_label(str(e.get("text") or "").rstrip(" *")) if isinstance(e, dict) else ""
        if not want or not text or not isinstance(b, (list, tuple)) or len(b) != 4:
            continue
        r = SequenceMatcher(None, want, text).ratio()
        if r >= 0.8 and (best is None or r > best[0]):
            best = (r, (b[1] + b[3]) / 2.0)
    return best[1] if best else None


def _label_y(els: Any, label: str) -> float | None:
    """Centre y of the one text element whose folded text is ``label`` (or starts with it: a row's detail
    glued to its name); None when absent or ambiguous (two rows read the same)."""
    want = fold_choice_label(label)
    ys = []
    for e in els or []:
        b = e.get("bounds") if isinstance(e, dict) else None
        text = fold_choice_label(str(e.get("text") or "")) if isinstance(e, dict) else ""
        if want and text and isinstance(b, (list, tuple)) and len(b) == 4 and (text == want or text.startswith(want)):
            ys.append((b[1] + b[3]) / 2.0)
    return ys[0] if len(ys) == 1 else None


def overlap_group(
    labels: list[str], where: dict[str, Any] | None
) -> tuple[int | None, bool]:
    """``(group_idx, all_overlap)`` for a headerless cluster at the top of a screen: its rows that the
    previous screen showed at ``y + shift`` (the same rows, moved by the scroll) give the group they were
    attached to there (``where["prev_assign"]``: folded label -> group index on the previous screen). By
    position, not by name: twin groups list the same names ("Topping ly 1" / "Topping ly 2"), and the
    newest group is not the one these rows continue (run fc0fc166: the end of "Topping ly 1" above the
    heading "Chọn Ly Tặng" was merged into "Chọn Ly Tặng")."""
    if not where or where.get("shift") is None or not labels:
        return None, False
    shift = float(where["shift"])
    tol = max(12.0, 0.02 * float(where.get("height") or 1000))
    assign = where.get("prev_assign") or {}
    idx: int | None = None
    n_overlap = 0
    for lb in labels:
        y = _label_y(where.get("els"), lb)
        y_prev = _label_y(where.get("prev_els"), lb)
        if y is None or y_prev is None or abs((y_prev - shift) - y) > tol:
            continue
        n_overlap += 1
        if idx is None and fold_choice_label(lb) in assign:
            idx = assign[fold_choice_label(lb)]
    return idx, idx is not None and n_overlap == len(labels)


def _misread_twin(
    g: dict[str, Any], accum: list[dict[str, Any]], where: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """The last group again, its heading misread on this screen ("Chọn Ly Mua" / "Chọn Ly viua", run 6e5b39b7):
    the folded titles are close (ratio >= 0.8), carry the same digits, this group repeats at least two of the
    last group's options (the rows both screens show), and its heading sits where the last group's heading
    moved to (``where``: the previous screen's and this screen's elements plus the scroll shift between them,
    from the anchors). Numbered twins ("Topping ly 1" / "Topping ly 2") differ in a digit; "Mức đá" / "Mức
    đường" are further apart (0.67); lettered twins ("Size A" / "Size B") are close in text but sit lower on
    the page. Without a measured shift nothing is merged."""
    if not accum or not where or where.get("shift") is None:
        return None
    prev = accum[-1]
    a, b = fold_choice_label(str(g.get("title") or "")), fold_choice_label(str(prev.get("title") or ""))
    if not a or not b or a == b or re.findall(r"\d", a) != re.findall(r"\d", b):
        return None
    if SequenceMatcher(None, a, b).ratio() < 0.8:
        return None

    def labels(grp: dict[str, Any]) -> set[str]:
        return {normalize_choice_label(o.get("label", "")) for o in (grp.get("options") or []) if o.get("label")}

    if len(labels(g) & labels(prev)) < 2:
        return None
    y_prev = _title_y(where.get("prev_els"), str(prev.get("title") or ""))
    y_cur = _title_y(where.get("els"), str(g.get("title") or ""))
    if y_prev is None or y_cur is None:
        return None
    tol = max(12.0, 0.02 * float(where.get("height") or 1000))
    return prev if abs((y_prev - float(where["shift"])) - y_cur) <= tol else None


def _stem_twin(g: dict[str, Any], accum: list[dict[str, Any]]) -> dict[str, Any] | None:
    """An earlier group that is this one with the heading's required mark read differently: one title is the
    other plus a lone digit ("Lượng đá 4" / "Lượng đá": OCR reads the small "*" as "4" on one screen and as "+"
    on the next, Chrome form run 4b86e24c) and both list the same options. Numbered groups ("Chọn Ly 1",
    "Chọn Ly 2") always carry their digit, so neither is the bare stem of the other."""
    def split(title: str) -> tuple[str, str]:
        parts = title.strip().rsplit(" ", 1)
        if len(parts) == 2 and len(parts[1]) == 1 and parts[1].isdigit():
            return normalize_choice_label(parts[0]), parts[1]
        return normalize_choice_label(title), ""

    def labels(grp: dict[str, Any]) -> set[str]:
        return {normalize_choice_label(o.get("label", "")) for o in (grp.get("options") or []) if o.get("label")}

    stem, digit = split(str(g.get("title") or ""))
    mine = labels(g)
    if not stem or not mine:
        return None
    for prev in reversed(accum):
        p_stem, p_digit = split(str(prev.get("title") or ""))
        if p_stem == stem and bool(digit) != bool(p_digit) and labels(prev) == mine:
            if not digit:
                prev["title"] = g.get("title")  # keep the title without the stray digit
            return prev
    return None


class FormProbeMixin:
    """Scrolls option sheets to collect off-screen ``form_options`` groups at zero LLM cost."""

    async def _collect_form_groups_across_scrolls(
        self,
        state: State,
        norm_args: dict[str, Any],
        tc_id: str,
        *,
        # a real customization form on a tall phone took 14 swipes and did not reach its end (run fc0fc166,
        # ~22% of the screen per no-fling drag); the probe still stops on 2 swipes without a new option or
        # on a page that does not move, so a short form does not pay for the cap
        max_swipes: int = 40,
        keep_at_bottom: bool = False,
    ) -> None:
        """Swipe down a scrollable option sheet up to ``max_swipes`` times to collect all groups.

        Runs at zero extra LLM cost before showing the choice card; merges newly
        revealed below-the-fold groups and options into ``norm_args`` and leaves
        ``state.indexed_elements`` pointing at the live post-scroll screen.
        When ``keep_at_bottom=True``, skips scrolling back to the top so
        ``FormApplierMixin`` can apply choices bottom-up in one pass (2x total
        traversal instead of 3x).
        """
        self._form_probe_note = None
        self._form_probe_map = None
        if norm_args.get("kind") != "form_options":
            return
        device = getattr(self.ctx, "device", None)
        dev_w = getattr(device, "device_width", None)
        dev_h = getattr(device, "device_height", None)
        executor = getattr(self, "executor", None)
        if (
            # None = unknown (SVG mode, L-135): probe anyway, the first swipe that moves nothing stops it
            getattr(state, "screen_scrollable", None) is False
            or executor is None
            or not hasattr(executor, "execute")
        ):
            # No probe: still lock the options the SVG reader marked disabled on this screen (L-107, L-214).
            els = getattr(state, "indexed_elements", None)
            flagged = unavailable_pairs(extract_form_groups(els, width=dev_w, height=dev_h))
            if flagged:
                apply_unavailable_to_options(norm_args.get("options") or [], flagged)
            return

        is_permission_dialog = False
        focus_fn = getattr(self, "_focused_package_for_screen", None)
        if callable(focus_fn):
            from artemis.agents.flash.permission_guard import SYSTEM_PERMISSION_PACKAGES

            try:
                focused_pkg = await focus_fn(state)
            except Exception:  # pylint: disable=broad-exception-caught
                focused_pkg = ""
            # a consent dialog of the app is one too: its buttons act at once (L-350)
            is_permission_dialog = focused_pkg in SYSTEM_PERMISSION_PACKAGES or (
                getattr(self, "_dialog_consent", None) is not None and await self._open_dialog(state) is not None)

        if not is_permission_dialog:
            await self._undo_own_scroll(state, tc_id)
        accum: list[dict[str, Any]] = []
        seen_by_key: dict[tuple[str, str], dict[str, Any]] = {}
        prev_screen_labels: set[str] = set()  # option labels of the screen merged just before

        def _merge_batch(
            batch: list[dict[str, Any]],
            decisions: list[dict[str, Any]] | None = None,
            group_idxs_out: list[int] | None = None,
            where: dict[str, Any] | None = None,
        ) -> int:
            added = 0
            all_headerless_prefix = True
            for pos, g in enumerate(batch):
                title = str(g.get("title") or "").strip()
                rule = str(g.get("rule") or "").strip()
                nt = normalize_choice_label(title)
                nr = normalize_choice_label(rule)
                if nt or nr:
                    all_headerless_prefix = False
                key = (nt, nr)
                decision = ""
                target = seen_by_key.get(key) if (nt or nr) else None
                if target is not None:
                    decision = "matched_key"
                if target is None and nt and accum and nt != normalize_choice_label(accum[-1].get("title")) \
                        and fold_choice_label(title) == fold_choice_label(str(accum[-1].get("title") or "")):
                    # the previous group's heading read with other marks ("Chọn" / "Chon", L-167)
                    target = accum[-1]
                    decision = "merged_title_marks"
                if target is None and nt and accum:
                    stem_twin = _stem_twin(g, accum)
                    if stem_twin is not None:
                        target = stem_twin
                        decision = "merged_mark_read_as_digit"
                if target is None and nt and accum:
                    misread = _misread_twin(g, accum, where)
                    if misread is not None:
                        target = misread
                        decision = "merged_misread_title"
                if target is None and nt and accum:
                    # Merge same-titled groups when one side scrolled/clipped its rule text
                    # (e.g. "Đá" with "Optional, max 1" then "Đá" with empty rule).
                    if normalize_choice_label(accum[-1].get("title")) == nt:
                        target = accum[-1]
                        decision = "merged_same_title_prev"
                    elif not nr:
                        for prev_g in reversed(accum):
                            if normalize_choice_label(prev_g.get("title")) == nt:
                                target = prev_g
                                decision = "merged_same_title_missing_rule"
                                break
                    elif not any(normalize_choice_label(prev_g.get("rule")) for prev_g in accum if normalize_choice_label(prev_g.get("title")) == nt):
                        for prev_g in reversed(accum):
                            if normalize_choice_label(prev_g.get("title")) == nt:
                                target = prev_g
                                decision = "merged_same_title_filled_rule"
                                break
                cand_labels_list = [
                    normalize_choice_label(o.get("label", ""))
                    for o in (g.get("options") or [])
                    if o.get("label")
                ]
                cand_labels_set = set(cand_labels_list)
                if target is None and all_headerless_prefix and not nt and not nr and accum and cand_labels_set:
                    raw_labels = [str(o.get("label") or "") for o in (g.get("options") or []) if o.get("label")]
                    cont_idx, all_seen = overlap_group(raw_labels, where)
                    if cont_idx is not None and 0 <= cont_idx < len(accum):
                        if all_seen:
                            # rows the previous screen showed, moved by the scroll: already counted
                            if group_idxs_out is not None:
                                group_idxs_out.append(cont_idx)
                            if decisions is not None:
                                decisions.append({"title": title, "opts": len(cand_labels_list),
                                                  "action": "dropped_overlap_rows",
                                                  "target_title": str(accum[cont_idx].get("title") or ""),
                                                  "added": 0})
                            continue
                        target = accum[cont_idx]
                        decision = "continued_prev_screen_group"
                if target is None and all_headerless_prefix and not nt and not nr and accum and cand_labels_set:
                    # For headerless top-of-screen clusters, compare only against the
                    # latest group accum[-1]: if every option is already in accum[-1] it
                    # is scroll overlap (drop so it cannot spawn a blank-title group);
                    # otherwise it is accum[-1]'s trailing options (merge into accum[-1]
                    # even if an earlier group shared identical option labels).
                    last_labels = {
                        normalize_choice_label(o.get("label", ""))
                        for o in (accum[-1].get("options") or [])
                        if o.get("label")
                    }
                    if cand_labels_set.issubset(last_labels):
                        if group_idxs_out is not None:
                            group_idxs_out.append(len(accum) - 1)
                        if decisions is not None:
                            decisions.append(
                                {
                                    "title": title,
                                    "opts": len(cand_labels_list),
                                    "action": "dropped_subset_of_last",
                                    "target_title": str(accum[-1].get("title") or ""),
                                    "added": 0,
                                }
                            )
                        continue
                    target = accum[-1]
                    decision = "merged_into_last_headerless"
                if target is None and not nt and not nr and accum:
                    earlier_idx = next(
                        (
                            pi
                            for pi in range(len(accum) - 1, -1, -1)
                            if cand_labels_set
                            and cand_labels_set.issubset(
                                {
                                    normalize_choice_label(o.get("label", ""))
                                    for o in (accum[pi].get("options") or [])
                                    if o.get("label")
                                }
                            )
                        ),
                        None,
                    )
                    if earlier_idx is not None:
                        if group_idxs_out is not None:
                            group_idxs_out.append(earlier_idx)
                        if decisions is not None:
                            decisions.append(
                                {
                                    "title": title,
                                    "opts": len(cand_labels_list),
                                    "action": "dropped_subset_of_earlier",
                                    "target_title": "",
                                    "added": 0,
                                }
                            )
                        continue
                    for prev_g in accum:
                        prev_labels = {normalize_choice_label(o.get("label", "")) for o in (prev_g.get("options") or [])}
                        if cand_labels_set & prev_labels:
                            target = prev_g
                            decision = "merged_overlapping_headerless"
                            break
                prev_tail = {
                    fold_choice_label(o.get("label", "")) for o in (accum[-1].get("options") or [])[-3:]
                } if accum else set()
                head_rows = [fold_choice_label(lb) for lb in cand_labels_list[:2]]
                over_overlap = bool(head_rows) and head_rows[0] in prev_tail and (
                    not nr or (len(head_rows) == 2 and head_rows[1] in prev_tail)
                )  # a clipped price on the misread line can pose as a rule ("TO.UUU", run 27b58d27)
                # only the top group of a screen can sit on the rows the previous screen ended with; a heading
                # lower down is a real group even when its labels repeat the one above ("Mức đá" / "Mức
                # đường": Bình thường, Ít, Không; run 824c2d3b)
                if target is None and nt and pos == 0 and over_overlap:
                    # a rule-less "heading" whose first row is one of the previous group's last rows (the rows
                    # two screens share): a line clipped by the pinned bar and misread ("nasuarring" in run
                    # 37481589, "Hau nong ad li tay…" in 37eac4da), not a new group; a real group never
                    # starts with the previous group's last option (L-167)
                    target = accum[-1]
                    decision = "merged_misread_heading_over_overlap"
                if target is None:
                    new_entry = {
                        "title": title,
                        "rule": rule,
                        "multi_select": g.get("multi_select"),
                        "max_select": g.get("max_select"),
                        "options": [dict(o) for o in (g.get("options") or []) if o.get("label")],
                    }
                    accum.append(new_entry)
                    if group_idxs_out is not None:
                        group_idxs_out.append(len(accum) - 1)
                    if nt or nr:
                        seen_by_key[key] = new_entry
                    added += len(new_entry["options"])
                    if decisions is not None:
                        decisions.append(
                            {
                                "title": title,
                                "opts": len(new_entry["options"]),
                                "action": "new_group",
                                "target_title": title,
                                "added": len(new_entry["options"]),
                            }
                        )
                else:
                    if group_idxs_out is not None:
                        group_idxs_out.append(next((i for i, a in enumerate(accum) if a is target), len(accum) - 1))
                    existing_labels = {
                        normalize_choice_label(o.get("label", "")) for o in target["options"]
                    }
                    # an option of the previous screen (the overlap rows) read with other marks on this
                    # one is the same option, unless both spellings are on this screen (L-167)
                    this_screen = {normalize_choice_label(o.get("label", "")) for o in g.get("options") or []}
                    overlap_folds = {
                        fold_choice_label(lb): lb for lb in prev_screen_labels if lb not in this_screen
                    }
                    step_added = 0
                    for o in g.get("options") or []:
                        lbl = str(o.get("label") or "").strip()
                        nl = normalize_choice_label(lbl)
                        if nl not in existing_labels and overlap_folds.get(fold_choice_label(lbl)) in existing_labels:
                            continue
                        if o.get("unavailable") and nl in existing_labels:
                            # Seen under the bar first, measured dimmed now (L-107).
                            for prev_o in target["options"]:
                                if normalize_choice_label(prev_o.get("label", "")) == nl:
                                    prev_o["unavailable"] = True
                        if lbl and nl not in existing_labels:
                            existing_labels.add(nl)
                            target["options"].append(dict(o))
                            added += 1
                            step_added += 1
                    if not target.get("rule") and rule:
                        target["rule"] = rule
                    if target.get("multi_select") is None and isinstance(g.get("multi_select"), bool):
                        target["multi_select"] = g["multi_select"]
                    if target.get("max_select") is None and isinstance(g.get("max_select"), int):
                        target["max_select"] = g["max_select"]
                    if decisions is not None:
                        decisions.append(
                            {
                                "title": title,
                                "opts": len(cand_labels_list),
                                "action": decision or "merged",
                                "target_title": str(target.get("title") or ""),
                                "added": step_added,
                            }
                        )
            return added

        self._last_form_probe_summary: dict[str, Any] | None = None
        sdir, sid = self._diagnostic_log_target()
        safe_probe_id = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(tc_id or "probe")).strip("_")[:64] or "probe"
        probe_dir: Path | None = None
        if sdir is not None:
            try:
                probe_dir = Path(sdir) / "form_probe" / safe_probe_id
                probe_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                probe_dir = None

        def _compact_els(els: Any) -> list[dict[str, Any]]:
            if not isinstance(els, list):
                return []
            keep_keys = ("index", "text", "bounds", "class", "is_icon", "is_ocr", "ocr_label", "checked", "checkable", "selected", "is_hint", "under_bar")
            return [
                {k: e[k] for k in keep_keys if k in e and e[k] not in (None, False)}
                for e in els
                if isinstance(e, dict)
            ]

        def _snapshot_shot(tag: str, res: Any) -> str | None:
            spath = getattr(res, "screenshot_path", None) if res is not None else None
            if isinstance(spath, (str, Path)) and spath:
                try:
                    if Path(spath).is_file():
                        return str(spath)
                except OSError:
                    pass
            else:
                state_shot = getattr(state, "latest_screenshot", None)
                if res is None and isinstance(state_shot, (str, Path)) and state_shot:
                    try:
                        if Path(state_shot).is_file():
                            return str(state_shot)
                    except OSError:
                        pass
            raw_bytes = getattr(res, "screenshot_bytes", None) if res is not None else None
            if probe_dir is not None and isinstance(raw_bytes, (bytes, bytearray)) and raw_bytes:
                try:
                    out_file = probe_dir / f"step_{tag}.jpg"
                    out_file.write_bytes(bytes(raw_bytes))
                    return str(out_file)
                except OSError:
                    pass
            return str(spath) if isinstance(spath, (str, Path)) and spath else None

        def _batch_summary(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [
                {
                    "title": str(g.get("title") or ""),
                    "rule": str(g.get("rule") or ""),
                    "options": [str(o.get("label") or "") for o in (g.get("options") or []) if o.get("label")],
                }
                for g in batch
            ]

        init_els = getattr(state, "indexed_elements", None)
        sh_eff = int(dev_h or 0) or max(
            (
                int(e["bounds"][3])
                for e in (init_els or [])
                if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
            ),
            default=1000,
        )
        # Every screen seen, in page order (top to bottom), with its screenshot; groups are
        # merged from these after the probe, once the pinned chrome is known (L-167).
        screens: list[dict[str, Any]] = [
            {
                "step": "initial",
                "direction": None,
                "status": "ok",
                "changed": True,
                "msg": "initial_screen",
                "screenshot_path": _snapshot_shot("initial", None),
                "els": init_els,
            }
        ]
        track = PageTrack(init_els, getattr(state, "latest_screenshot", None), sh_eff)
        screens[0]["place"] = track.here
        seen_labels: set[tuple[str, int]] = set()

        def _new_labels(els: Any, offset: float) -> int:
            """Options not seen before, keyed by label and position on the page (screen y + how far the
            page has scrolled, from the anchors): the same name in a later group ("Topping ly 2" lists the
            toppings of "Topping ly 1") is new; counting by name alone ended the probe early (L-167)."""
            keys = pinned_keys([s["els"] for s in screens], sh_eff)
            kept = drop_pinned(els, keys, sh_eff)
            names = {
                fold_choice_label(o.get("label", ""))
                for g in extract_form_groups(kept, width=dev_w, height=dev_h)
                for o in g.get("options") or []
            }
            bucket = max(1.0, 0.04 * sh_eff)
            n = 0
            for e in kept:
                b = e.get("bounds") if isinstance(e, dict) else None
                f = fold_choice_label(str(e.get("text") or "")) if isinstance(e, dict) else ""
                if not f or f not in names or not isinstance(b, (list, tuple)) or len(b) != 4:
                    continue
                key = (f, round(((b[1] + b[3]) / 2 + offset) / bucket))
                if key not in seen_labels:
                    seen_labels.add(key)
                    n += 1
            return n

        page_offset = 0.0  # how far the page has scrolled from the first screen, in px
        _new_labels(init_els, page_offset)

        def _sig(els: Any) -> tuple[tuple[str, tuple[int, ...] | None], ...]:
            if not isinstance(els, list):
                return ()
            return tuple(
                (str(e.get("text") or ""), tuple(e.get("bounds") or ()))
                for e in els
                if isinstance(e, dict)
            )

        from artemis.agents.flash.form_applier import extract_swipe_coords, finger_px, record_internal_step

        async def _probe_swipe(direction: str, span: int, tag: str) -> Any:
            pre_shot = getattr(state, "latest_screenshot", None)
            if self.ctx is not None:
                # hold_ms: the finger pauses before lifting, so the list stops where it was
                # dragged to instead of flinging ~1.7x further (L-167).
                self.ctx._form_probe_swipe_override = {
                    "max_span_norm": span,
                    "duration": 700,
                    "hold_ms": 150,
                }
            try:
                res = await executor.execute("swipe", {"direction": direction}, f"{tc_id}_form_probe_{tag}", state)
            finally:
                if self.ctx is not None:
                    self.ctx._form_probe_swipe_override = None
            post_shot = getattr(res, "screenshot_bytes", None) or getattr(state, "latest_screenshot", None)
            record_internal_step(
                self.ctx,
                action="swipe",
                args={
                    "direction": direction,
                    "target_description": f"Form probe scroll {direction} ({tag})",
                    "phase": "form_probe",
                },
                coordinates=extract_swipe_coords(res),
                pre_shot=pre_shot,
                post_shot=post_shot,
                result_text=str(getattr(res, "text_summary", "") or f"Probe swipe {direction}"),
                status="dispatched" if getattr(res, "status", "") == "success" else "failed",
                phase="form_probe",
                post_ui_tree=getattr(res, "ui_elements_text", None),
            )
            return res

        prev_sig = _sig(init_els)
        device_els = init_els
        stale_swipes = 0
        scrolled = 0  # net swipes down, undone afterwards
        span = 520  # ~40% of the screen per swipe; the anchor check catches a skipped stretch
        gaps = 0
        stop_reason = "system_permission_dialog" if is_permission_dialog else "max_swipes"
        end_steps: list[dict[str, Any]] = []
        side_steps: list[dict[str, Any]] = []  # revisits: logged, not merged
        recorded_sigs = {prev_sig}
        page_end_sig = None  # the screen on which the end of the page was proven
        effective_max_swipes = 0 if is_permission_dialog else max_swipes
        for step_idx in range(1, effective_max_swipes + 1):
            try:
                res = await _probe_swipe("down", span, str(step_idx))
            except DeviceOfflineError:
                raise
            except Exception as exc:
                logger.debug(f"Form probe swipe {step_idx} skipped: {exc}")
                stop_reason = f"exception:{type(exc).__name__}"
                break
            self._raise_if_device_offline(exec_result=res)
            summary = str(getattr(res, "text_summary", "") or "")
            status_val = str(getattr(res, "status", "") or "")
            curr_els = getattr(state, "indexed_elements", None)
            curr_sig = _sig(curr_els)
            at_end = END_OF_PAGE in summary.lower()
            before = track.here
            move = track.follow(curr_els, screenshot_of(res, state), "down", finger_px(res, sh_eff))
            first_read = _rows_read_first(device_els, curr_els) if move == 0 else []
            same_end = at_end and not first_read and (
                move == 0 or (not track.pictured and _same_form_viewport(device_els, curr_els, sh_eff))
            )
            changed = (
                status_val == "success"
                and not same_end
                and "no visible change" not in summary
                and "did not move when swiped" not in summary
                and curr_sig != prev_sig
            )
            shot_ref = _snapshot_shot(f"down_{step_idx}", res)
            res_meta = getattr(res, "metadata", None) or {}
            swipe_dbg = res_meta.get("swipe_debug") if isinstance(res_meta.get("swipe_debug"), dict) else None
            if not changed:
                if same_end and status_val == "success":
                    stop_reason = "page_end"
                elif "did not move when swiped" in summary:
                    stop_reason = "did_not_move"
                elif "no visible change" in summary:
                    stop_reason = "no_visible_change"
                elif status_val != "success":
                    stop_reason = f"status_{status_val}"
                else:
                    stop_reason = "unchanged_sig"
                end_steps.append(
                    {
                        "step": f"down_{step_idx}",
                        "direction": "down",
                        "status": status_val,
                        "changed": False,
                        "msg": summary,
                        **({"swipe_debug": swipe_dbg} if swipe_dbg else {}),
                        "screenshot_path": shot_ref,
                        "els": curr_els,
                    }
                )
                break
            prev_els = device_els
            prev_sig = curr_sig
            scrolled += 1
            if at_end:
                page_end_sig = curr_sig
            known = next((s for s in screens if track.same_place(s["place"], track.here)), None) if track.pictured else None
            if curr_sig in recorded_sigs or (
                known is not None and before is not known["place"] and not _rows_read_first(known["els"], curr_els)
            ):
                # Back on a screen already read (after a gap check): nothing new to merge.
                device_els = curr_els
                side_steps.append(
                    {
                        "step": f"down_{step_idx}",
                        "direction": "down",
                        "status": status_val,
                        "changed": True,
                        "msg": "revisit: " + summary,
                        "screenshot_path": shot_ref,
                        "els": curr_els,
                    }
                )
                if curr_sig == page_end_sig:  # proving it again costs two more swipes (L-283)
                    stop_reason = "page_end_revisited"
                    break
                stale_swipes += 1
                if stale_swipes >= 2:
                    stop_reason = "stale_swipes"
                    break
                continue
            screen = {
                "step": f"down_{step_idx}",
                "direction": "down",
                "status": status_val,
                "changed": True,
                "msg": summary,
                **({"swipe_debug": swipe_dbg} if swipe_dbg else {}),
                "screenshot_path": shot_ref,
                # the same rows read a second time only bring a second reading of their names
                "els": first_read if move == 0 else curr_els,
                "place": track.here,
            }
            # Anchor check: rows present on both screens give the real scroll distance.
            shift, n_anchor = scroll_shift(prev_els, curr_els, sh_eff)
            screen["anchor"] = {"shift_px": shift, "anchors": n_anchor, "span": span}
            recovered: dict[str, Any] | None = None
            device_els = curr_els
            if track.pictured:
                shift = move
            if (move is None if track.pictured else n_anchor == 0) and gaps < 3:
                # Nothing from the last screen is still visible: the page may have jumped
                # past rows nobody saw. Go back half a swipe to read them, then swipe shorter.
                gaps += 1
                span = max(220, int(span * 0.7))
                try:
                    back_res = await _probe_swipe("up", max(160, span // 2), f"gap_{step_idx}")
                except DeviceOfflineError:
                    raise
                except Exception as exc:
                    logger.debug(f"Form probe gap recovery skipped: {exc}")
                    back_res = None
                if back_res is not None:
                    self._raise_if_device_offline(exec_result=back_res)
                    gap_els = getattr(state, "indexed_elements", None)
                    gap_sig = _sig(gap_els)
                    track.follow(gap_els, screenshot_of(back_res, state), "up", finger_px(back_res, sh_eff))
                    if track.pictured:
                        track.join(before, [screen["place"]])
                    if str(getattr(back_res, "status", "")) == "success" and gap_sig != curr_sig:
                        device_els = gap_els
                        prev_sig = gap_sig
                        if gap_sig in recorded_sigs:
                            # Back on the previous screen exactly: the page moves in whole
                            # screens (two screens that abut), so there was no gap to read.
                            scrolled -= 1
                            gaps = 3
                        else:
                            recovered = {
                                "step": f"gap_{step_idx}",
                                "direction": "up",
                                "status": "success",
                                "changed": True,
                                "msg": str(getattr(back_res, "text_summary", "") or ""),
                                "screenshot_path": _snapshot_shot(f"gap_{step_idx}", back_res),
                                "els": gap_els,
                                "place": track.here,
                            }
            elif shift is not None and shift > 0.62 * sh_eff:
                # Moved much further than dragged (fling on a device without the no-fling
                # drag): shorten the next swipes so consecutive screens keep overlapping.
                span = max(220, int(span * 0.8))
            if recovered is not None and not track.pictured:
                from artemis.agents.flash.form_stitcher import gap_screen_is_above

                if gap_screen_is_above([x["els"] for x in screens[:-1]], prev_els, curr_els, recovered["els"]):
                    logger.info("[FormProbe] the swipe back went above the previous screen: no gap screen")
                    recovered = None
            if recovered is not None:
                # Page order: the recovered rows sit between the previous screen and this one.
                screens.append(recovered)
                recorded_sigs.add(_sig(recovered["els"]))
            screens.append(screen)
            recorded_sigs.add(curr_sig)
            est = span * sh_eff / 1000.0  # no anchor: assume the page moved as far as the finger
            added = 0
            if recovered is not None:
                back_shift, _ = scroll_shift(prev_els, recovered["els"], sh_eff)
                added += _new_labels(recovered["els"], page_offset + (back_shift if back_shift is not None else est / 2))
            page_offset += shift if shift is not None else est
            added += _new_labels(curr_els, page_offset)
            if recovered is not None:
                # the device shows the recovered screen now: the next swipe starts from there
                rec_shift, _ = scroll_shift(recovered["els"], curr_els, sh_eff)
                page_offset -= rec_shift if rec_shift is not None else est / 2
            screen["added_options"] = added
            if added == 0:
                stale_swipes += 1
                if stale_swipes >= 2:
                    stop_reason = "stale_swipes"
                    break
            else:
                stale_swipes = 0

        moves: list[float | None] | None = None
        if track.pictured:
            order, moves = page_order([s["place"] for s in screens])
            screens = [screens[i] for i in order]

        # Merge every screen now that the pinned chrome is known: a sticky title that first
        # appears after the first swipe is not a group header on any screen (L-167).
        final_pinned = pinned_keys([s["els"] for s in screens], sh_eff)
        remember = getattr(self, "_remember_seen_texts", None)
        if callable(remember):
            for s in screens:
                remember(s["els"])  # for the quoted-text reminder: the probe saw these, the model did not
        # Also chrome kept at the very same (text, bounds) across a real scroll, text or not
        # (a back arrow, a pinned icon), in the top/bottom chrome bands.
        exact_pinned: set[tuple[str, tuple[int, ...]]] = set()
        for a, b in zip(screens, screens[1:]):
            exact_pinned |= set(_sig(a["els"])) & set(_sig(b["els"]))

        def _exact_chrome(e: Any) -> bool:
            bnd = e.get("bounds") if isinstance(e, dict) else None
            return (
                isinstance(bnd, (list, tuple))
                and len(bnd) == 4
                and (str(e.get("text") or ""), tuple(bnd)) in exact_pinned
                and (bnd[1] < sh_eff * 0.18 or bnd[3] > sh_eff * 0.85)
            )

        from artemis.agents.flash.form_applier import extract_probe_screen_rows

        grouping_mode = str(getattr(self, "_form_grouping", "stitch") or "stitch")
        probe_steps: list[dict[str, Any]] = []
        probe_map_screens: list[dict[str, Any]] = []
        pinned_boxes: list[tuple[int, int, int, int]] = []

        stitched: dict[str, Any] | None = None
        if grouping_mode == "stitch":
            from artemis.agents.flash.form_stitcher import stitch_and_group

            try:
                stitched = stitch_and_group(
                    [s["els"] for s in screens],
                    width=dev_w or 1000,
                    height=sh_eff,
                    moves=moves,
                )
            except Exception as exc:  # a layout the stitcher cannot read must not cost the card
                logger.warning(f"[FormProbe] stitch grouping failed, using legacy merge: {exc}")
                stitched = None
            if not stitched or not stitched.get("groups"):
                logger.info("[FormProbe] stitch grouping found no group, using legacy merge")
                stitched = None

        if stitched is not None:
            accum.extend(stitched["groups"])
            final_pinned = set(stitched["pinned_keys"])
            pinned_boxes = list(stitched.get("pinned_boxes") or [])
            probe_map_screens = list(stitched["probe_screens"])
            for s in screens:
                step = {k: v for k, v in s.items() if k not in ("els", "place")}
                step.update(
                    {
                        "groups": _batch_summary(accum),
                        "merge_decisions": [{"action": "stitch", "added": 0}],
                        "added_options": 0,
                        "elements": _compact_els(s["els"]),
                    }
                )
                probe_steps.append(step)
            if probe_steps:
                total_opts = sum(len(g.get("options") or []) for g in accum)
                probe_steps[-1]["added_options"] = total_opts
                probe_steps[-1]["merge_decisions"][0]["added"] = total_opts
        else:
            prev_screen_labels.clear()
            prev_probe_els: list[dict[str, Any]] | None = None
            prev_assign: dict[str, int] = {}
            for idx, s in enumerate(screens):
                probe_els = drop_pinned(s["els"], final_pinned, sh_eff)
                if idx > 0:
                    probe_els = [e for e in probe_els if not _exact_chrome(e)]
                # where this screen sits against the previous one (a misread heading must be the moved one)
                where = None
                if prev_probe_els is not None:
                    shift, n_agree = scroll_shift(prev_probe_els, probe_els, sh_eff)
                    # one anchor may pair two rows of twin groups that share a name: trust 2 or more
                    where = {"prev_els": prev_probe_els, "els": probe_els,
                             "shift": shift if n_agree >= 2 else None, "height": sh_eff,
                             "prev_assign": prev_assign}
                prev_probe_els = probe_els
                batch = extract_form_groups(probe_els, width=dev_w, height=dev_h)
                for g in batch:
                    if g.get("title") and title_is_option_text(g.get("title"), g.get("options")):
                        g["title"] = ""  # a row's badge read before its label, not a header
                decisions: list[dict[str, Any]] = []
                batch_group_idxs: list[int] = []
                added = _merge_batch(batch, decisions, batch_group_idxs, where)
                prev_assign = {
                    fold_choice_label(str(o.get("label") or "")): gi
                    for bg, gi in zip(batch, batch_group_idxs)
                    for o in bg.get("options") or []
                    if o.get("label")
                }
                rows = extract_probe_screen_rows(
                    probe_els, batch, batch_group_idxs, width=dev_w or 1000, height=sh_eff
                )
                probe_map_screens.append({"screen_idx": idx, "els": probe_els, "rows": rows})
                prev_screen_labels.clear()
                prev_screen_labels.update(
                    normalize_choice_label(o.get("label", "")) for g in batch for o in g.get("options") or []
                )
                step = {k: v for k, v in s.items() if k not in ("els", "place")}
                step.update(
                    {
                        "groups": _batch_summary(batch),
                        "merge_decisions": decisions,
                        "added_options": added,
                        "elements": _compact_els(s["els"]),
                    }
                )
                probe_steps.append(step)
        for s in side_steps + end_steps:
            step = {k: v for k, v in s.items() if k not in ("els", "place")}
            step.update({"groups": [], "merge_decisions": [], "elements": _compact_els(s["els"])})
            probe_steps.append(step)
        if final_pinned:
            probe_steps[0]["pinned"] = sorted(final_pinned)

        back_steps: list[dict[str, Any]] = []
        at_bottom = False
        if scrolled and not keep_at_bottom:
            back_steps = await self._scroll_form_probe_back(
                state,
                scrolled,
                str(tc_id),
                snapshot_fn=_snapshot_shot,
                compact_fn=_compact_els,
                start_els=init_els,
                track=track,
                span=span,
            )
        elif scrolled and keep_at_bottom:
            at_bottom = True
        elif not is_permission_dialog:
            self._form_probe_note = (
                " Note: the form could not be scrolled; groups below may be missing from this card."
            )

        if accum and not is_permission_dialog:  # its buttons act at once: nothing there is ticked (L-278)
            self._form_probe_map = {
                "start_els": init_els,
                "track": track,
                "pinned_keys": set(final_pinned),
                "pinned_boxes": pinned_boxes,
                "scrolled": scrolled,
                "span": span,
                "at_bottom": at_bottom,
                "group_titles": [str(g.get("title") or "").strip() for g in accum],
                "screens": probe_map_screens,
            }

        if stitched and (stitched.get("unnamed") or any(s.get("segment", 0) for s in probe_map_screens)):
            norm_args["question"] = f'Có đoạn chưa đọc đủ, một số lựa chọn có thể bị thiếu. {norm_args.get("question", "")}'
            self._form_probe_note = " Some of the form could not be placed or read. The card may be incomplete."

        all_steps = probe_steps + back_steps
        back_count = sum(1 for s in back_steps if s.get("changed"))
        summary_steps = [
            {
                "step": s["step"],
                "dir": s.get("direction"),
                "changed": s.get("changed"),
                "msg": str(s.get("msg") or "")[:120],
                **({"swipe_debug": s["swipe_debug"]} if s.get("swipe_debug") else {}),
                **({"merge_decisions": s["merge_decisions"]} if s.get("merge_decisions") else {}),
                **({"dimmed": s["dimmed"]} if s.get("dimmed") else {}),
                "groups": [
                    {"title": g["title"], "rule": g["rule"], "n": len(g["options"])}
                    for g in (s.get("groups") or [])
                ],
                **({"screenshot_path": s["screenshot_path"]} if s.get("screenshot_path") else {}),
            }
            for s in all_steps
        ]
        probe_payload = {
            "tc_id": str(tc_id),
            "scrolled": scrolled,
            "back": back_count,
            "stop_reason": stop_reason,
            "steps": summary_steps,
        }
        if probe_dir is not None:
            try:
                probe_file = probe_dir / "probe.json"
                probe_file.write_text(
                    json.dumps(
                        {
                            "tc_id": str(tc_id),
                            "scrolled": scrolled,
                            "back": back_count,
                            "stop_reason": stop_reason,
                            "merged_groups": [
                                {"title": g.get("title"), "rule": g.get("rule"), "n": len(g.get("options") or [])}
                                for g in accum
                            ],
                            "steps": all_steps,
                        },
                        ensure_ascii=False,
                        default=str,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                probe_payload["trace_file"] = str(probe_file)
            except OSError:
                pass
        self._last_form_probe_summary = probe_payload
        diag_lines = [
            f"scrolled={scrolled}, back={back_count}, stop_reason={stop_reason}",
            *[
                f"{s['step']} ({s.get('dir') or '-'}): changed={s['changed']} | msg={s['msg']!r}"
                + (
                    f" | swipe={s['swipe_debug'].get('start')}->{s['swipe_debug'].get('end')} adj={s['swipe_debug'].get('adjustments')}"
                    if s.get("swipe_debug")
                    else ""
                )
                + (f" | groups={[g['title'] or '<none>' for g in s['groups']]}" if s.get("groups") else "")
                + (f" | dimmed={[d[1] for d in s['dimmed']]}" if s.get("dimmed") else "")
                + (
                    f" | merge={[d['action'] + ':' + (d.get('target_title') or '<none>') + '(+' + str(d['added']) + ')' for d in s['merge_decisions']]}"
                    if s.get("merge_decisions")
                    else ""
                )
                for s in summary_steps
            ],
        ]
        if probe_payload.get("trace_file"):
            diag_lines.append(f"trace_file={probe_payload['trace_file']}")
        log_diagnostic_event(
            f"Form Probe ({tc_id})",
            diag_lines,
            session_dir=sdir,
            session_id=sid,
        )

        if norm_args.get("kind") == "form_options" and not is_permission_dialog:
            from artemis.agents.flash.form_extras import detect_form_extras

            try:
                extras = detect_form_extras([(s["els"], s["place"].shot) for s in screens])
            except Exception as exc:  # the card is still useful without them
                logger.warning(f"[FormProbe] note / quantity detection failed: {exc}")
                extras = {}
            if extras:
                from artemis.agents.flash.form_extras import merge_text_fields

                prev = dict(norm_args.get("extras") or {})
                merged = {**prev, **extras}
                # the model's boxes and the boxes found on the page, once each (L-220)
                fields = merge_text_fields(
                    [f for f in extras.get("fields") or []], prev.get("fields"), merged.get("note"),
                )
                if fields:
                    merged["fields"] = fields
                else:
                    merged.pop("fields", None)
                norm_args["extras"] = merged

        if not accum or is_permission_dialog:
            return
        max_form = getattr(self, "_user_choice_max_form_options", 100)
        ai_base_snapshot = [
            {
                "id": o.get("id"),
                "label": o.get("label"),
                "group": o.get("group"),
                "group_rule": o.get("group_rule"),
            }
            for o in (norm_args.get("options") or [])
            if isinstance(o, dict)
        ]
        from artemis.agents.flash.form_card_trim import groups_from_memory

        accum = groups_from_memory(accum, (getattr(self, "_form_memory", None) or {}).get("groups") or [])
        merged_opts = merge_form_options_across_screens(
            norm_args["options"], accum, max_options=max_form
        )
        groups = build_option_groups(merged_opts)
        norm_args["options"] = merged_opts
        if groups:
            norm_args["groups"] = groups
            norm_args["multi_select"] = bool(
                norm_args.get("multi_select") or len(groups) > 1 or any(g.get("multi_select") for g in groups)
            )
            if len(groups) == 1 and groups[0].get("max_select"):
                norm_args["max_select"] = groups[0]["max_select"]
            elif len(groups) > 1:
                norm_args.pop("max_select", None)
        merged_snapshot = [
            {
                "id": o.get("id"),
                "label": o.get("label"),
                "group": o.get("group"),
                "group_rule": o.get("group_rule"),
            }
            for o in merged_opts
        ]
        if probe_dir is not None:
            try:
                (probe_dir / "choice_merge.json").write_text(
                    json.dumps(
                        {
                            "ai_options": ai_base_snapshot,
                            "extracted_groups": [
                                {"title": g.get("title"), "rule": g.get("rule"), "options": [o.get("label") for o in (g.get("options") or [])]}
                                for g in accum
                            ],
                            "final_options": merged_snapshot,
                            "final_groups": norm_args.get("groups"),
                        },
                        ensure_ascii=False,
                        default=str,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except OSError:
                pass
        log_diagnostic_event(
            f"Choice Merge ({tc_id})",
            [
                f"ai_options={[(o.get('id'), o.get('group'), o.get('label')) for o in ai_base_snapshot]}",
                f"extracted={[(g.get('title'), g.get('rule'), len(g.get('options') or [])) for g in accum]}",
                f"final={[(o.get('id'), o.get('group'), o.get('label')) for o in merged_snapshot]}",
            ],
            session_dir=sdir,
            session_id=sid,
        )

    def _record_page_scroll(self, before: list, after: list, step: int) -> None:
        """Compare consecutive observations across gestures, never across the scroll itself."""
        from artemis.agents.flash.stop_point_guard import same_screen, screen_keys

        previous = getattr(self, "_own_scroll_keys", None)
        count = int(getattr(self, "_own_scroll_down", 0) or 0)
        if not previous or not same_screen(previous, screen_keys(before)):
            count = 0
        self._own_scroll_keys = screen_keys(after)
        self._own_scroll_down = max(0, count + step) if self._own_scroll_keys else 0

    async def _undo_own_scroll(self, state: State, tc_id: str) -> int:
        """Swipe back up as many times as the model itself scrolled this page down before asking (net count
        kept by the runner), so the probe collects from the top groups (run 665aac6d: the model scrolled first,
        the card lacked "Kích cỡ" and "Lượng đá"). Never more swipes than the model made: an extra pull at the
        top of a page would refresh it. Returns the swipes made."""
        n = int(getattr(self, "_own_scroll_down", 0) or 0)
        keys = getattr(self, "_own_scroll_keys", None)
        if n and keys:
            from artemis.agents.flash.stop_point_guard import same_screen, screen_keys

            if not same_screen(keys, screen_keys(getattr(state, "indexed_elements", None) or [])):
                # the model scrolled another page (a menu), then a tap opened this one (the item's options):
                # pulling this one down would refresh or close it (run 37370bba)
                self._own_scroll_down = 0
                return 0
        executor = getattr(self, "executor", None)
        done = 0
        for k in range(1, min(n, 8) + 1):
            try:
                res = await executor.execute("swipe", {"direction": "up"}, f"{tc_id}_form_probe_top_{k}", state)
            except DeviceOfflineError:
                raise
            except Exception as exc:
                logger.debug(f"Form probe undo-scroll {k} skipped: {exc}")
                break
            self._raise_if_device_offline(exec_result=res)
            summary = str(getattr(res, "text_summary", "") or "")
            if getattr(res, "status", "") != "success" or swipe_stood_still(summary):
                break
            done += 1
        self._own_scroll_down = 0
        return done

    async def _scroll_form_probe_back(
        self,
        state: State,
        scrolled: int,
        tc_id: str,
        *,
        snapshot_fn: Any = None,
        compact_fn: Any = None,
        start_els: Any = None,
        span: int = 520,
        track: PageTrack | None = None,
    ) -> list[dict[str, Any]]:
        """Swipes back up as many times as the form probe swiped down (L-092).

        Not pixel-exact (fling momentum differs), only back near the top of the
        form so the model applies the first groups without hunting for them; the
        answer tells the model the system scrolled.
        """
        executor = getattr(self, "executor", None)
        back = 0
        back_steps: list[dict[str, Any]] = []

        def _back_sig() -> tuple[tuple[str, tuple[int, ...] | None], ...]:
            els = getattr(state, "indexed_elements", None)
            if not isinstance(els, list):
                return ()
            return tuple(
                (str(e.get("text") or ""), tuple(e.get("bounds") or ()))
                for e in els
                if isinstance(e, dict)
            )

        from artemis.agents.flash.form_applier import extract_swipe_coords, finger_px, record_internal_step

        prev_back_sig = _back_sig()
        for step_idx in range(1, scrolled + 1):
            pre_back_shot = getattr(state, "latest_screenshot", None)
            try:
                if self.ctx is not None:
                    # same no-fling drag as the way down, so N swipes come back N swipes (L-167)
                    self.ctx._form_probe_swipe_override = {"max_span_norm": span, "duration": 700, "hold_ms": 150}
                try:
                    res = await executor.execute(
                        "swipe", {"direction": "up"}, f"{tc_id}_form_probe_back_{step_idx}", state
                    )
                finally:
                    if self.ctx is not None:
                        self.ctx._form_probe_swipe_override = None
            except DeviceOfflineError:
                raise
            except Exception as exc:
                logger.debug(f"Form probe swipe-back {step_idx} skipped: {exc}")
                break
            self._raise_if_device_offline(exec_result=res)
            post_back_shot = getattr(res, "screenshot_bytes", None) or getattr(state, "latest_screenshot", None)
            record_internal_step(
                self.ctx,
                action="swipe",
                args={
                    "direction": "up",
                    "target_description": f"Form probe scroll back ({step_idx})",
                    "phase": "form_probe",
                },
                coordinates=extract_swipe_coords(res),
                pre_shot=pre_back_shot,
                post_shot=post_back_shot,
                result_text=str(getattr(res, "text_summary", "") or "Probe scroll back up"),
                status="dispatched" if getattr(res, "status", "") == "success" else "failed",
                phase="form_probe",
                post_ui_tree=getattr(res, "ui_elements_text", None),
            )
            summary = str(getattr(res, "text_summary", "") or "")
            status_val = str(getattr(res, "status", "") or "")
            curr_back_sig = _back_sig()
            changed = (
                status_val == "success"
                and curr_back_sig != prev_back_sig
                and "did not move when swiped" not in summary
                and "no visible change" not in summary
            )
            back_steps.append(
                {
                    "step": f"back_{step_idx}",
                    "direction": "up",
                    "status": status_val,
                    "changed": changed,
                    "msg": summary,
                    "screenshot_path": snapshot_fn(f"back_{step_idx}", res) if snapshot_fn else None,
                    "groups": [],
                    "elements": compact_fn(getattr(state, "indexed_elements", None)) if compact_fn else [],
                }
            )
            if not changed:
                break
            prev_back_sig = curr_back_sig
            back += 1
            dev_h = int(getattr(getattr(self.ctx, "device", None), "device_height", 0) or 0) or 1000
            now_els = getattr(state, "indexed_elements", None)
            if track is not None:
                track.follow(now_els, screenshot_of(res, state), "up", finger_px(res, dev_h))
            if track.at_start() if track is not None and track.pictured and track.here.stretch == 0 else (
                start_els and same_scroll_position(start_els, now_els, dev_h)
            ):
                # back where the probe started: one more pull at the top of a page reloads it
                # (Chrome pull-to-refresh, run 5567b4ab), so stop here
                back_steps[-1]["at_start"] = True
                break
        self._form_probe_note = (
            f" Before asking, the system scrolled this form down {scrolled} time(s) to collect "
            f"every option group and scrolled back up {back} time(s); the screen may not sit "
            "exactly where it was, so locate each group by its header on the current screen."
        )
        return back_steps

