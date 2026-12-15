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
from pathlib import Path
import re
from typing import Any

from artemis.agents.flash.dimmed_options import (
    apply_unavailable_to_options,
    flag_dimmed_options,
    screenshot_of,
)
from artemis.agents.flash.user_choice import (
    build_option_groups,
    extract_form_groups,
    merge_form_options_across_screens,
    normalize_choice_label,
)
from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.graph.state import State
from artemis.utils.ai_io_logger import log_diagnostic_event
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)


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
        max_swipes: int = 6,
    ) -> None:
        """Swipe down a scrollable option sheet up to ``max_swipes`` times to collect all groups.

        Runs at zero extra LLM cost before showing the choice card; merges newly
        revealed below-the-fold groups and options into ``norm_args`` and leaves
        ``state.indexed_elements`` pointing at the live post-scroll screen.
        """
        self._form_probe_note = None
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
            # No probe: still lock the options drawn dimmed on this screen (L-107).
            els = getattr(state, "indexed_elements", None)
            dimmed = flag_dimmed_options(
                els,
                extract_form_groups(els, width=dev_w, height=dev_h),
                getattr(state, "latest_screenshot", None),
                width=dev_w,
                height=dev_h,
            )
            if dimmed:
                apply_unavailable_to_options(norm_args.get("options") or [], dimmed)
            return

        await self._undo_own_scroll(state, tc_id)
        accum: list[dict[str, Any]] = []
        seen_by_key: dict[tuple[str, str], dict[str, Any]] = {}

        def _merge_batch(batch: list[dict[str, Any]], decisions: list[dict[str, Any]] | None = None) -> int:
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
                if target is None and nt and accum:
                    stem_twin = _stem_twin(g, accum)
                    if stem_twin is not None:
                        target = stem_twin
                        decision = "merged_mark_read_as_digit"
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
                    if cand_labels_set and any(
                        cand_labels_set.issubset(
                            {
                                normalize_choice_label(o.get("label", ""))
                                for o in (prev_g.get("options") or [])
                                if o.get("label")
                            }
                        )
                        for prev_g in accum
                    ):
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
                if target is None:
                    new_entry = {
                        "title": title,
                        "rule": rule,
                        "multi_select": g.get("multi_select"),
                        "max_select": g.get("max_select"),
                        "options": [dict(o) for o in (g.get("options") or []) if o.get("label")],
                    }
                    accum.append(new_entry)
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
                    existing_labels = {
                        normalize_choice_label(o.get("label", "")) for o in target["options"]
                    }
                    step_added = 0
                    for o in g.get("options") or []:
                        lbl = str(o.get("label") or "").strip()
                        nl = normalize_choice_label(lbl)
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
        init_batch = extract_form_groups(init_els, width=dev_w, height=dev_h)
        init_dimmed = flag_dimmed_options(
            init_els, init_batch, getattr(state, "latest_screenshot", None), width=dev_w, height=dev_h
        )
        init_decisions: list[dict[str, Any]] = []
        _merge_batch(init_batch, init_decisions)
        probe_steps: list[dict[str, Any]] = [
            {
                "step": "initial",
                "direction": None,
                "status": "ok",
                "changed": True,
                "msg": "initial_screen",
                "screenshot_path": _snapshot_shot("initial", None),
                "groups": _batch_summary(init_batch),
                **({"dimmed": [list(d) for d in init_dimmed]} if init_dimmed else {}),
                "merge_decisions": init_decisions,
                "elements": _compact_els(init_els),
            }
        ]

        def _sig(els: Any) -> tuple[tuple[str, tuple[int, ...] | None], ...]:
            if not isinstance(els, list):
                return ()
            return tuple(
                (str(e.get("text") or ""), tuple(e.get("bounds") or ()))
                for e in els
                if isinstance(e, dict)
            )

        prev_sig = _sig(getattr(state, "indexed_elements", None))
        stale_swipes = 0
        scrolled = 0
        stop_reason = "max_swipes"
        for step_idx in range(1, max_swipes + 1):
            try:
                if self.ctx is not None:
                    self.ctx._form_probe_swipe_override = {"max_span_norm": 360, "duration": 550}
                try:
                    res = await executor.execute(
                        "swipe", {"direction": "down"}, f"{tc_id}_form_probe_{step_idx}", state
                    )
                finally:
                    if self.ctx is not None:
                        self.ctx._form_probe_swipe_override = None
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
            changed = (
                status_val == "success"
                and "no visible change" not in summary
                and "did not move when swiped" not in summary
                and curr_sig != prev_sig
            )
            shot_ref = _snapshot_shot(f"down_{step_idx}", res)
            res_meta = getattr(res, "metadata", None) or {}
            swipe_dbg = res_meta.get("swipe_debug") if isinstance(res_meta.get("swipe_debug"), dict) else None
            if not changed:
                if "did not move when swiped" in summary:
                    stop_reason = "did_not_move"
                elif "no visible change" in summary:
                    stop_reason = "no_visible_change"
                elif status_val != "success":
                    stop_reason = f"status_{status_val}"
                else:
                    stop_reason = "unchanged_sig"
                probe_steps.append(
                    {
                        "step": f"down_{step_idx}",
                        "direction": "down",
                        "status": status_val,
                        "changed": False,
                        "msg": summary,
                        **({"swipe_debug": swipe_dbg} if swipe_dbg else {}),
                        "screenshot_path": shot_ref,
                        "groups": [],
                        "merge_decisions": [],
                        "elements": _compact_els(curr_els),
                    }
                )
                break
            # Elements in the top/bottom chrome that keep identical (text, bounds)
            # across a real scroll are genuinely pinned chrome (e.g. Back button, sticky title/CTA).
            pinned_chrome = set(prev_sig) & set(curr_sig)
            prev_sig = curr_sig
            scrolled += 1
            sh_eff = int(dev_h or 0) or max(
                (int(e["bounds"][3]) for e in (curr_els or []) if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4),
                default=1000,
            )
            probe_els = [
                e for e in (curr_els or [])
                if not (
                    isinstance(e, dict)
                    and isinstance(e.get("bounds"), (list, tuple))
                    and len(e["bounds"]) == 4
                    and (str(e.get("text") or ""), tuple(e.get("bounds") or ())) in pinned_chrome
                    and (e["bounds"][1] < sh_eff * 0.18 or e["bounds"][3] > sh_eff * 0.85)
                )
            ]
            batch = extract_form_groups(probe_els, width=dev_w, height=dev_h)
            step_dimmed = flag_dimmed_options(
                probe_els, batch, screenshot_of(res, state), width=dev_w, height=dev_h
            )
            step_decisions: list[dict[str, Any]] = []
            added = _merge_batch(batch, step_decisions)
            probe_steps.append(
                {
                    "step": f"down_{step_idx}",
                    "direction": "down",
                    "status": status_val,
                    "changed": True,
                    "msg": summary,
                    **({"swipe_debug": swipe_dbg} if swipe_dbg else {}),
                    "screenshot_path": shot_ref,
                    "groups": _batch_summary(batch),
                    **({"dimmed": [list(d) for d in step_dimmed]} if step_dimmed else {}),
                    "merge_decisions": step_decisions,
                    "added_options": added,
                    "elements": _compact_els(curr_els),
                }
            )
            if added == 0:
                stale_swipes += 1
                if stale_swipes >= 2:
                    stop_reason = "stale_swipes"
                    break
            else:
                stale_swipes = 0

        back_steps: list[dict[str, Any]] = []
        if scrolled:
            back_steps = await self._scroll_form_probe_back(
                state,
                scrolled,
                str(tc_id),
                snapshot_fn=_snapshot_shot,
                compact_fn=_compact_els,
            )
        else:
            self._form_probe_note = (
                " Note: the form could not be scrolled; groups below may be missing from this card."
            )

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

        if not accum:
            return
        max_form = getattr(self, "_user_choice_max_form_options", 60)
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

    async def _undo_own_scroll(self, state: State, tc_id: str) -> int:
        """Swipe back up as many times as the model itself scrolled this page down before asking (net count
        kept by the runner), so the probe collects from the top groups (run 665aac6d: the model scrolled first,
        the card lacked "Kích cỡ" and "Lượng đá"). Never more swipes than the model made: an extra pull at the
        top of a page would refresh it. Returns the swipes made."""
        n = int(getattr(self, "_own_scroll_down", 0) or 0)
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
            if getattr(res, "status", "") != "success" or "no visible change" in summary \
                    or "did not move when swiped" in summary:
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

        prev_back_sig = _back_sig()
        for step_idx in range(1, scrolled + 1):
            try:
                if self.ctx is not None:
                    self.ctx._form_probe_swipe_override = {"max_span_norm": 380, "duration": 550}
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
        self._form_probe_note = (
            f" Before asking, the system scrolled this form down {scrolled} time(s) to collect "
            f"every option group and scrolled back up {back} time(s); the screen may not sit "
            "exactly where it was, so locate each group by its header on the current screen."
        )
        return back_steps

