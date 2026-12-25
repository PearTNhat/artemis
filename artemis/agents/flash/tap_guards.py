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

"""Pre-execution tap guards and pick-escape card mixin for FlashRunner."""

import re
import sys
from typing import Any

from artemis.agents.flash.item_choice_guard import _is_plus, picture_title
from artemis.agents.flash.required_field_guard import is_bottom_cta
from artemis.agents.flash.tap_context import icon_names_box, is_title_of, is_typed_box, named_card_label, names_another
from artemis.agents.flash.tap_targets import named_beside, names_exactly, other_name, tap_targets
from artemis.agents.flash.user_choice import wait_for_user_choice
from artemis.mcp.screen_effect import action_had_no_effect
from artemis.utils.ai_io_logger import log_diagnostic_event
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)


def _wait_for_user_choice_fn():
    """Resolve ``wait_for_user_choice`` via ``runner`` when loaded so test patches apply."""
    mod = sys.modules.get("artemis.agents.flash.runner")
    return getattr(mod, "wait_for_user_choice", wait_for_user_choice) if mod is not None else wait_for_user_choice




def top_bar_icon(bounds: Any, width: int, height: int) -> bool:
    """A small icon in the top app bar: back / close / menu beside the screen title.

    The title on the same row is not the icon's name: a tap described as the title but sent to that
    icon navigates away. Rows in a list (checkbox + label, "+" + item name) are below the bar.
    """
    if not (isinstance(bounds, (list, tuple)) and len(bounds) == 4 and width and height):
        return False
    x1, _y1, x2, y2 = bounds
    return y2 <= 0.12 * height and (x2 - x1) <= 0.15 * width


def icon_caption_pair(icon_bounds: Any, label_bounds: Any) -> bool:
    """True when a label is the caption of an unlabeled icon tile: stacked right above or below it.

    Launcher grids, service shortcuts and category tiles draw a picture with its name under (or over)
    it; tapping the picture opens the same thing as tapping the name (run acd1d347: [8] picture,
    [10] "Đồ ăn" 45 px under it, the tap refused as "unlabeled control"). The two boxes must overlap
    horizontally over most of the narrower one, and the vertical gap must be under the picture's
    own height, so a label of the next tile or row does not count.
    """
    if not (
        isinstance(icon_bounds, (list, tuple)) and len(icon_bounds) == 4
        and isinstance(label_bounds, (list, tuple)) and len(label_bounds) == 4
    ):
        return False
    ix1, iy1, ix2, iy2 = icon_bounds
    lx1, ly1, lx2, ly2 = label_bounds
    iw, ih, lw = ix2 - ix1, iy2 - iy1, lx2 - lx1
    if iw <= 0 or ih <= 0 or lw <= 0:
        return False
    overlap_x = min(ix2, lx2) - max(ix1, lx1)
    if overlap_x < 0.5 * min(iw, lw):
        return False
    gap = ly1 - iy2 if ly1 >= iy2 else (iy1 - ly2 if ly2 <= iy1 else -1)
    return 0 <= gap <= max(0.6 * ih, 8)


def card_corner_icon_pair(icon_bounds: Any, label_bounds: Any, screen_w: int = 0) -> bool:
    """True when a compact action icon (e.g. a '+' button at the bottom-right corner of a grid card's photo)
    sits directly above its own card's title (run adca94c7: [13] '(add icon)' at [1100, 780, 1202, 880]
    above [15] 'COMBO 5 LY BEST' at [693, 953, 1096, 994]). Never matches an icon in a different card column."""
    if not (
        isinstance(icon_bounds, (list, tuple)) and len(icon_bounds) == 4
        and isinstance(label_bounds, (list, tuple)) and len(label_bounds) == 4
    ):
        return False
    ix1, iy1, ix2, iy2 = icon_bounds
    lx1, ly1, lx2, _ly2 = label_bounds
    iw, ih = ix2 - ix1, iy2 - iy1
    if iw <= 0 or ih <= 0 or not (0.5 <= iw / ih <= 2.0):
        return False
    sw = int(screen_w or 0) or max(ix2, lx2, 1000)
    if iw > 0.20 * sw or ih > 0.20 * sw:
        return False
    gap = ly1 - iy2
    if not (0 <= gap <= max(1.2 * ih, 20)):
        return False
    return lx1 <= ix1 and (ix2 - lx1) <= 0.48 * sw and ix2 <= lx2 + max(1.6 * iw, 0.16 * sw)


def row_thumbnail_icon_pair(icon_bounds: Any, label_bounds: Any, listed: list[dict] | None,
                            screen_h: int = 0, screen_w: int = 0) -> bool:
    """True when a compact action icon and a title belong to the same thumbnail list row (L-215).

    A menu / result row draws a picture on one side and, beside it, the title on top, the description and
    price under it and a '+' at the row's bottom corner (run 28e8879e: picture [30] at y 1609-1924, title
    [28] at y 1630-1675, '(add icon)' [34] at y 1820-1922). The icon sits far under the title, so the
    same-row and card-corner checks miss it. The row's picture ties them: both centres lie within the
    vertical span of one row-sized picture that sits beside them, with no other row thumbnail between
    them (so a 2-column grid cannot cross-pair column 1's title with column 2's icon)."""
    if not (
        isinstance(icon_bounds, (list, tuple)) and len(icon_bounds) == 4
        and isinstance(label_bounds, (list, tuple)) and len(label_bounds) == 4
    ):
        return False
    ix1, iy1, ix2, iy2 = icon_bounds
    lx1, ly1, lx2, ly2 = label_bounds
    iw, ih = ix2 - ix1, iy2 - iy1
    if iw <= 0 or ih <= 0 or ly2 <= ly1 or not (0.4 <= iw / ih <= 2.5):
        return False
    sw = int(screen_w or 0) or max(ix2, lx2, 1000)
    if iw > 0.22 * sw or ih > 0.22 * sw:
        return False
    icy, lcy = (iy1 + iy2) / 2, (ly1 + ly2) / 2
    sh = int(screen_h or 0) or 2000
    thumbs: list[tuple[float, float, float, float]] = []
    for el in listed or []:
        if not isinstance(el, dict) or str(el.get("data_kind") or el.get("kind") or "").lower() != "image":
            continue
        b = el.get("bounds")
        if not (isinstance(b, (list, tuple)) and len(b) == 4):
            continue
        px1, py1, px2, py2 = b
        if 0 < py2 - py1 <= 0.25 * sh:
            thumbs.append((px1, py1, px2, py2))
    for px1, py1, px2, py2 in thumbs:
        if not (py1 <= icy <= py2 and py1 <= lcy <= py2):
            continue
        left_thumb = px2 <= min(ix1, lx1) and ix1 >= lx1
        right_thumb = px1 >= max(ix2, lx2)
        if not (left_thumb or right_thumb):
            continue
        span_lo = px2 if left_thumb else min(ix1, lx1)
        span_hi = max(ix2, lx2) if left_thumb else px1
        intervening = False
        for qx1, qy1, qx2, qy2 in thumbs:
            if (qx1, qy1, qx2, qy2) == (px1, py1, px2, py2):
                continue
            ov_y = min(py2, qy2) - max(py1, qy1)
            if ov_y <= 0.3 * min(py2 - py1, qy2 - qy1):
                continue
            qcx = (qx1 + qx2) / 2
            if span_lo < qcx < span_hi:
                intervening = True
                break
        if not intervening:
            return True
    return False


class TapGuardsMixin:
    """Refuses mis-aimed, clipped-bottom, declined-option, and unasked-pick taps."""

    #: Taps whose point lies below this share of the height may land on a bar or
    #: sheet pinned over the bottom of a scrolling page.
    _CLIPPED_BAND_NORM = 780
    #: Half-height of the row band a recorded no-effect tap blocks (0-1000).
    _CLIPPED_ROW_HALF_NORM = 22

    def _track_clipped_bottom_tap(
        self,
        name: str,
        exec_result: Any,
        meta: dict,
        pre_elements: list[dict] | None,
        post_elements: list[dict] | None,
        state: Any,
    ) -> None:
        """L-098: remember a no-effect tap in the bottom band of a scrolling page.

        A sheet or bar pinned over the page bottom (often absent from the
        accessibility tree) eats taps on the rows it covers while the tree still
        lists those rows. Rows are remembered by their vertical band, so a retap
        through another index or x on the same row is caught. The memory goes
        when the screen moves (scroll, new screen); waits keep it.
        """
        rows = getattr(self, "_clipped_tap_rows", None)
        if rows is None:
            rows = self._clipped_tap_rows = []
        if name.startswith("wait"):
            return
        post_keys = self._screen_text_keys(post_elements)
        if rows:
            ref = rows[-1].get("keys") or set()
            moved = name in ("swipe", "scroll", "press_key", "manage_app") and getattr(exec_result, "status", "") == "success"
            union = ref | post_keys
            if moved or not union or len(ref & post_keys) / len(union) < 0.8:
                rows.clear()
        if name not in ("click", "long_press") or getattr(exec_result, "status", "") != "success":
            return
        if not action_had_no_effect(getattr(exec_result, "text_summary", "") or "", meta or {}):
            return
        pt = self._norm_point((meta or {}).get("target_coordinates"))
        if pt is None or pt[1] < self._CLIPPED_BAND_NORM:
            return
        if not getattr(state, "screen_scrollable", False):
            return  # nothing to scroll: a bottom button that does nothing is the executor's business
        rows.append({"y": pt[1], "keys": post_keys or self._screen_text_keys(pre_elements), "refused": False})
        del rows[:-6]

    def _clipped_bottom_retap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """L-098/L-099: refuse once a tap on a row a pinned bottom bar covers.

        Known up front when the list marks the target ``under_bar`` (the bar is
        in the tree, L-099); otherwise learned from a bottom-band tap that did
        nothing (L-098).
        """
        if name not in ("click", "long_press", "click_sequence") or not isinstance(args, dict):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        under = self._under_bar_target(name, args, listed)
        if under is not None:
            seen = getattr(self, "_under_bar_refused", None)
            if seen is None:
                seen = self._under_bar_refused = set()
            key = (str(under.get("text") or ""), tuple(under.get("bounds") or ()))
            if key not in seen:
                seen.add(key)
                self._last_guard_event = {
                    "guard": "under_bottom_bar",
                    "target": args.get("target") or args.get("targets") or args.get("sequence"),
                    "target_desc": args.get("target_description") or args.get("target_descriptions"),
                    "under_bar": under.get("index"),
                }
                label = str(under.get("text") or "").strip()
                named = f" [{under.get('index')}] '{label}'" if label else f" [{under.get('index')}]"
                return (
                    f"Tap not sent:{named} lies under a bar pinned to the bottom of the screen "
                    "(marked 'under bottom bar' in the list), so the tap would land on the bar "
                    "instead. Scroll gently first (swipe direction='down') to lift it above the "
                    "bar, then tap it by its NEW index. Repeat this exact tap only if the "
                    "screenshot shows it clearly uncovered."
                )
        rows = getattr(self, "_clipped_tap_rows", None)
        if not rows:
            return None
        if name == "click_sequence":
            # L-100: every tap of a sequence, not only single taps (L-098 gap).
            points = list(args.get("targets") or []) + list(args.get("sequence") or [])
        else:
            points = [args.get("target")]
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sh = int(getattr(dev, "device_height", 0) or 0)
        y_norms: list[float] = []
        for target in points:
            if isinstance(target, list) and len(target) == 1 and isinstance(target[0], int):
                target = target[0]
            if isinstance(target, int) and not isinstance(target, bool):
                el = next((e for e in (listed or []) if isinstance(e, dict) and e.get("index") == target), None)
                b = el.get("bounds") if isinstance(el, dict) else None
                if isinstance(b, (list, tuple)) and len(b) == 4 and sh > 0:
                    y_norms.append((b[1] + b[3]) / 2 * 1000.0 / sh)
            else:
                pt = self._norm_point(target)
                if pt is not None:
                    y_norms.append(pt[1])
        if not y_norms:
            return None
        keys = self._screen_text_keys(listed)
        for row in rows:
            if row["refused"] or all(abs(y - row["y"]) > self._CLIPPED_ROW_HALF_NORM for y in y_norms):
                continue
            ref = row.get("keys") or set()
            union = ref | keys
            if union and len(ref & keys) / len(union) < 0.8:
                continue
            row["refused"] = True
            self._last_guard_event = {
                "guard": "clipped_bottom_retap",
                "target": args.get("target") or args.get("targets") or args.get("sequence"),
                "target_desc": args.get("target_description"),
                "row_y": row["y"],
            }
            return (
                f"Tap not sent: a tap on this row (y\u2248{row['y']}) near the screen bottom already did nothing, "
                "and the screen has not moved since. Look at the screenshot around the \u25cb mark: a bar, "
                "sheet or button pinned to the bottom is probably drawn over this row, so taps land on it "
                "instead. Scroll gently first (swipe direction='down') to lift the row clear of the bottom "
                "bar, then tap it again on the new screen. If the target IS the bottom bar's own button, it "
                "is disabled: a required option is still unset. Repeat this exact tap only if you are sure "
                "nothing covers it."
            )
        return None

    #: How far (0-1000 of the height) one automatic lift may scroll a covered row.
    _ROW_LIFT_SPAN_NORM = 250

    def _tap_target_element(self, name: str, args: dict, listed: list[dict] | None) -> dict | None:
        """The listed element a single tap aims at (by index or by point)."""
        if name not in ("click", "long_press") or not isinstance(listed, list):
            return None
        t = args.get("target")
        if isinstance(t, list) and len(t) == 1:
            t = t[0]
        if isinstance(t, int) and not isinstance(t, bool):
            return next((e for e in listed if isinstance(e, dict) and e.get("index") == t), None)
        pt = self._norm_point(t)
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sw = int(getattr(dev, "device_width", 0) or 0)
        sh = int(getattr(dev, "device_height", 0) or 0)
        if pt is None or sw <= 0 or sh <= 0:
            return None
        px, py = pt[0] * sw / 1000.0, pt[1] * sh / 1000.0
        hits = [
            e for e in listed
            if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
            and e["bounds"][0] <= px <= e["bounds"][2] and e["bounds"][1] <= py <= e["bounds"][3]
        ]
        return min(hits, key=lambda e: (e["bounds"][2] - e["bounds"][0]) * (e["bounds"][3] - e["bounds"][1])) if hits else None

    async def _lift_covered_row(
        self, name: str, args: dict, index_elements: list[dict] | None, state: Any, tc_id: str
    ) -> str | None:
        """L-101: after refusing a tap on a covered row, scroll it above the bar ourselves.

        The model was told to swipe direction='down' and swiped 'up' ("scroll up to
        reveal"), burying the row deeper (run 80dbe8d5). The system knows the right
        direction, so it lifts the row and hands back the row's NEW indices. Returns
        the note for the refused tap, or None to keep the guard's own note.
        """
        if getattr(state, "screen_scrollable", None) is not True:
            return None
        executor = getattr(self, "executor", None)
        if executor is None or not hasattr(executor, "execute"):
            return None
        from artemis.clients.screen_client_factory import DeviceOfflineError

        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        target = self._tap_target_element(name, args, listed)
        label_el = None
        if isinstance(target, dict):
            if str(target.get("text") or "").strip() and not target.get("ocr_label"):
                label_el = target
            else:
                tb = target.get("bounds")
                same_row = [
                    e for e in listed or []
                    if isinstance(e, dict) and e is not target and str(e.get("text") or "").strip()
                    and not e.get("is_ocr") and self._elements_share_row(target, e)
                ]
                if same_row and isinstance(tb, (list, tuple)) and len(tb) == 4:
                    label_el = min(same_row, key=lambda e: abs(e["bounds"][0] - tb[2]))
        label = str(label_el.get("text") or "").strip() if isinstance(label_el, dict) else ""

        ctx = getattr(self, "ctx", None)
        try:
            if ctx is not None:
                ctx._form_probe_swipe_override = {"max_span_norm": self._ROW_LIFT_SPAN_NORM, "duration": 550}
            try:
                res = await executor.execute("swipe", {"direction": "down"}, f"{tc_id}_row_lift", state)
            finally:
                if ctx is not None:
                    ctx._form_probe_swipe_override = None
        except DeviceOfflineError:
            raise
        except Exception as exc:
            logger.debug(f"Row lift skipped: {exc}")
            return None
        raise_offline = getattr(self, "_raise_if_device_offline", None)
        if callable(raise_offline):
            raise_offline(exec_result=res)
        summary = str(getattr(res, "text_summary", "") or "")
        rows = getattr(self, "_clipped_tap_rows", None)
        if isinstance(rows, list):
            rows.clear()  # the page moved: rows learned on the old layout are stale
        sdir, sid = self._diagnostic_log_target()
        log_diagnostic_event(
            "Row lift above bottom bar",
            [f"label={label!r}", f"status={getattr(res, 'status', '')}", f"msg={summary[:120]!r}"],
            session_dir=sdir,
            session_id=sid,
        )
        res_meta = getattr(res, "metadata", None) or {}
        if (
            getattr(res, "status", "") != "success"
            or action_had_no_effect(summary, res_meta)
            or "did not move when swiped" in summary
            or res_meta.get("screen_unchanged") is True
        ):
            return (
                "Tap not sent: the row sits under the bar pinned to the bottom of the screen. The "
                "system tried to scroll it up, but the page did not move (it may be the end of the "
                "list). Check the screenshot before tapping it again."
            )
        new_list = getattr(state, "indexed_elements", None) or []
        if name == "click_sequence":
            return self._lifted_sequence_note(args, new_list)
        new_label = None
        if label:
            cands = [e for e in new_list if isinstance(e, dict) and str(e.get("text") or "").strip() == label]
            old_y = label_el["bounds"][1] if isinstance(label_el, dict) and label_el.get("bounds") else None
            if cands:
                new_label = min(cands, key=lambda e: abs(e["bounds"][1] - old_y) if old_y is not None else 0)
        where = "Tap not sent: it was under the bar pinned to the bottom, so the system scrolled the page up a little."
        if new_label is None:
            return f"{where} Indices changed: find the row on the new screen and tap it by its NEW index."
        parts = [f"'{label}' is now [{new_label.get('index')}]"]
        if isinstance(target, dict) and target is not label_el:
            ob = target.get("bounds")
            ctrl = [
                e for e in new_list
                if isinstance(e, dict) and e is not new_label and self._elements_share_row(new_label, e)
                and isinstance(ob, (list, tuple)) and len(ob) == 4
                and abs((e["bounds"][0] + e["bounds"][2]) - (ob[0] + ob[2])) <= 120
            ]
            if ctrl:
                parts.append(f"the control you aimed at is now [{ctrl[0].get('index')}]")
        still = bool(new_label.get("under_bar"))
        tail = (
            " It is still under the bar: the page may have reached its end."
            if still
            else " Tap it by the NEW index."
        )
        return f"{where} " + "; ".join(parts) + "." + tail

    def _lifted_sequence_note(self, args: dict, new_list: list) -> str:
        """L-104: a refused click_sequence sent none of its taps; name every one.

        Run ec488adf turn 9: three picks were sent in one sequence, the third was
        under the bar, the whole sequence was refused and the page lifted; the
        note spoke of "the row" only, and the model re-tapped two of the three.
        """
        from artemis.mcp.action_executor import _fold

        descs = [str(d or "").strip() for d in (args.get("target_descriptions") or [])]
        n = len(args.get("targets") or []) + len(args.get("sequence") or []) or len(descs)
        head = (
            f"Tap not sent: none of the {n} taps of this sequence was sent, because one lies under the "
            "bar pinned to the bottom; the system scrolled the page up a little, so all indices changed."
        )
        if not descs:
            return head + " Find each target on the new screen and tap it again by its NEW index."
        labeled = [
            (e, _fold(self._strip_price_suffix(str(e.get("text") or ""))).strip())
            for e in new_list
            if isinstance(e, dict) and str(e.get("text") or "").strip() and not e.get("is_ocr")
        ]
        parts = []
        for d in descs:
            fd = _fold(d)
            hits = [(e, t) for e, t in labeled if len(t) >= 3 and t in fd]
            if hits:
                e = max(hits, key=lambda h: len(h[1]))[0]
                where = " (still under the bar)" if e.get("under_bar") else ""
                parts.append(f"'{d}' → row [{e.get('index')}] '{e.get('text')}'{where}")
            else:
                parts.append(f"'{d}' → not on this screen now (scroll to find it)")
        return head + " Tap ALL of them again: " + "; ".join(parts) + "."

    def _under_bar_target(self, name: str, args: dict, listed: list[dict] | None) -> dict | None:
        """The listed element marked ``under_bar`` that this tap would hit, if any."""
        if not isinstance(listed, list):
            return None
        by_idx = {e.get("index"): e for e in listed if isinstance(e, dict)}
        targets: list[Any] = []
        if name == "click_sequence":
            targets = list(args.get("targets") or []) + list(args.get("sequence") or [])
        else:
            targets = [args.get("target")]
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sw = int(getattr(dev, "device_width", 0) or 0)
        sh = int(getattr(dev, "device_height", 0) or 0)
        for t in targets:
            if isinstance(t, list) and len(t) == 1:
                t = t[0]
            if isinstance(t, int) and not isinstance(t, bool):
                el = by_idx.get(t)
                if isinstance(el, dict) and el.get("under_bar"):
                    return el
                continue
            pt = self._norm_point(t)
            if pt is None or sw <= 0 or sh <= 0:
                continue
            px, py = pt[0] * sw / 1000.0, pt[1] * sh / 1000.0
            hits = [
                e for e in listed
                if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4
                and e["bounds"][0] <= px <= e["bounds"][2] and e["bounds"][1] <= py <= e["bounds"][3]
            ]
            # A point on the bar's own content (its button, an OCR line) is a real bar tap.
            if hits and all(e.get("under_bar") for e in hits):
                return min(hits, key=lambda e: (e["bounds"][2] - e["bounds"][0]) * (e["bounds"][3] - e["bounds"][1]))
        return None

    def _own_query_field_tap(self, name: str, args: dict, index_elements: Any, state: Any) -> str | None:
        """Refuse once a tap on the field holding the agent's own typed text (``typed_field_guard``)."""
        from artemis.agents.flash.typed_field_guard import own_query_field_note

        target = args.get("target") if isinstance(args, dict) else None
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        if not isinstance(target, int) or isinstance(target, bool):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        target_el = next((el for el in listed or [] if isinstance(el, dict) and el.get("index") == target), None)
        if target_el is None:
            return None
        refused = getattr(self, "_own_field_refused", None)
        if not isinstance(refused, set):
            refused = self._own_field_refused = set()
        typed = getattr(getattr(self, "executor", None), "_typed_values", None)
        dev = getattr(getattr(self, "ctx", None), "device", None)
        return own_query_field_note(
            name, target, target_el,
            self._is_input_el(target_el) or str(target_el.get("data_kind") or "") == "input"
            or is_typed_box(target_el, listed, typed, int(getattr(dev, "device_width", 0) or 0)),
            typed, refused,
        )

    def _query_drift_tap(self, name: str, args: dict, index_elements: Any, state: Any) -> str | None:
        """Refuse once a row that drops a word of the agent's typed query (``typed_field_guard``)."""
        from artemis.agents.flash.typed_field_guard import added_words_verdict, query_drift_verdict

        target = args.get("target") if isinstance(args, dict) else None
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        if not isinstance(target, int) or isinstance(target, bool):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        target_el = next((el for el in listed or [] if isinstance(el, dict) and el.get("index") == target), None)
        if target_el is None or self._is_input_el(target_el) or str(target_el.get("data_kind") or "") == "input":
            return None
        tb = target_el.get("bounds")
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sw = int(getattr(dev, "device_width", 0) or 0)
        sh = int(getattr(dev, "device_height", 0) or 0)
        if not sw or not sh:
            all_b = [e.get("bounds") for e in listed or [] if isinstance(e, dict) and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
            sw = sw or (max((int(b[2]) for b in all_b), default=0) or 1000)
            sh = sh or (max((int(b[3]) for b in all_b), default=0) or 1000)
        # A pinned bottom CTA button (e.g. "Kiểm tra địa chỉ") is never a search suggestion/result row (run 2cc0de39)
        t_kind = str(target_el.get("data_kind") or target_el.get("kind") or "").lower()
        if (t_kind in ("block", "outline") and isinstance(tb, (list, tuple)) and len(tb) == 4
                and tb[1] >= sh * 0.82 and (tb[2] - tb[0]) >= sw * 0.45):
            return None
        row_text = self._row_text_from(target_el, listed)
        from artemis.mcp.action_executor import _fold

        # the rating line of the card the model named is a tap on that card (L-331)
        row_text += " " + named_card_label(_fold(str(args.get("target_description") or "")), target_el, listed, sw)
        # the user picked this row on a card: the search is done, the choice is theirs (Grab run 17c78cf3)
        own = _fold(self._strip_price_suffix(str(target_el.get("text") or ""))).strip()
        if own and any(c and (c in own or own in c) for c in getattr(self, "_chosen_pick_items", None) or ()):
            return None
        refused = getattr(self, "_query_drift_refused", None)
        if not isinstance(refused, set):
            refused = self._query_drift_refused = set()
        # Only judge drift while the typed query is still inside an active search field on this screen;
        # a store/cart header repeating the shop name is not a search screen (run 2cc0de39).
        search_icons = [
            el for el in listed or []
            if isinstance(el, dict) and str(el.get("icon") or "").lower() == "search"
        ]
        search_fields = [
            el for el in listed or []
            if isinstance(el, dict) and not el.get("is_keyboard") and (
                self._is_input_el(el)
                or str(el.get("data_kind") or "") == "input"
                or (
                    str(el.get("data_kind") or el.get("kind") or "").lower() in ("block", "outline")
                    and isinstance(el.get("bounds"), (list, tuple)) and len(el["bounds"]) == 4
                    and el["bounds"][1] <= sh * 0.20
                    and any(self._elements_share_row(el, ic) for ic in search_icons)
                )
            )
        ]
        screen_text = " ".join(
            str(el.get(k) or "")
            for el in search_fields
            for k in ("text", "content_desc", "data_label")
        )
        other_rows = [
            (int(el["index"]), self._row_text_from(el, listed))
            for el in listed or []
            if isinstance(el, dict) and isinstance(el.get("index"), int) and el is not target_el
            and not el.get("is_keyboard") and not self._is_input_el(el)
            and str(el.get("data_kind") or "") != "input"
        ]
        typed = getattr(getattr(self, "executor", None), "_typed_values", None)
        verdict = query_drift_verdict(
            name, target, row_text, typed, refused, screen_text=screen_text, other_rows=other_rows,
        ) or added_words_verdict(target_el, listed, typed, screen_text, self._user_words(), refused)
        if not verdict:
            return None
        if verdict["action"] == "redirect":
            # one row reads the whole query: tap it instead of spending an AI turn (L-219)
            args["target"] = verdict["index"]
            args["target_description"] = verdict["row"]
            self._redirect_note = verdict["note"]
            self._redirect = {"guard": "query_drift_tap", "asked": row_text, "tapped": verdict["row"]}
            return None
        return verdict["note"]

    def _row_text_from(self, el: dict, listed: Any) -> str:
        """``el``'s text followed by the texts on its row to its right (a suggestion / result row)."""
        eb = el.get("bounds")
        row = [el] + [
            o for o in listed or []
            if isinstance(o, dict) and o is not el and not o.get("is_keyboard")
            and not self._is_input_el(o)
            and self._elements_share_row(el, o)
            and isinstance(o.get("bounds"), (list, tuple)) and isinstance(eb, (list, tuple))
            and o["bounds"][0] >= eb[0]
        ]
        row.sort(key=lambda o: o["bounds"][0] if isinstance(o.get("bounds"), (list, tuple)) else 0)
        return " ".join(str(o.get("text") or o.get("content_desc") or "") for o in row).strip()

    def _mis_aimed_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """L-084: refuse once a tap whose description names another listed element.

        The model sends an index plus its own description; only the index decides
        where the tap lands. When the description names a different element of
        the same list ("Food") and not the one at the index ("Car"), the tap is
        not sent and the model gets both indices. An unlabeled target, or a
        description naming nothing in the list, is left alone: wording may differ
        from the app's language, so only an exact label match counts.
        """
        if name not in ("click", "long_press", "input_text"):
            return None
        desc = str(args.get("target_description") or "").strip()
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if not isinstance(listed, list):
            return None
        target = args.get("target")
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        if name != "input_text":
            # a point over a listed element is checked like its index (shared resolver, L-231)
            dev = getattr(getattr(self, "ctx", None), "device", None)
            aimed_at = tap_targets(
                name, args, listed, int(getattr(dev, "device_width", 0) or 0), int(getattr(dev, "device_height", 0) or 0)
            )
            target = aimed_at[0].index if len(aimed_at) == 1 else None
        if not desc or not isinstance(target, int) or isinstance(target, bool):
            return None
        from artemis.mcp.action_executor import _fold

        def _label(el: dict) -> str:
            return " ".join(
                str(
                    el.get("text")
                    or el.get("content_desc")
                    or el.get("hint")
                    or el.get("nearby_label")
                    or ""
                ).split()
            )

        target_el = next(
            (el for el in listed if isinstance(el, dict) and el.get("index") == target), None
        )
        if target_el is None:
            logger.debug(f"Mis-aim check: index {target} not in the turn's list ({len(listed)} items)")
            return None
        own = _fold(_label(target_el))
        aimed = _fold(desc)
        if own and own in aimed:
            return None
        # A filled input's text is its value, not its name: its hint / nearby
        # label names it (run 14f76ca1 refused "Phone number field" on a field
        # holding "0912000333"). Any of the element's names matching passes.
        names = [
            _fold(" ".join(str(target_el.get(k) or "").split()))
            for k in ("text", "content_desc", "hint", "nearby_label", "resource_id")
        ]
        aimed_nospace = re.sub(r"\s+", "", aimed)
        name_words = set()
        for nm in names:
            if len(nm) >= 2 and nm in aimed:
                return None
            nm_nospace = re.sub(r"\s+", "", nm)
            if len(nm_nospace) >= 4 and (nm_nospace in aimed_nospace or aimed_nospace in nm_nospace):
                return None
            name_words |= set(re.findall(r"[^\W_]{3,}", nm))
        other = "" if name == "input_text" else other_name(aimed, target_el, listed)
        another = name != "input_text" and names_another(aimed, target_el, listed)
        if not other and not another and name_words & set(re.findall(r"[^\W_]{3,}", aimed)):
            return None
        best: tuple[int, dict] | None = None
        for el in listed:
            if not isinstance(el, dict) or el is target_el or el.get("is_keyboard"):
                continue
            if name != "input_text" and self._is_input_el(el):
                continue  # Never redirect a tap onto an input/search field (b95ea0d0 Turns 15-16)
            lab = _fold(_label(el))
            lab_no_price = _fold(self._strip_price_suffix(_label(el)))
            candidates_lab = [lab] + ([lab_no_price] if lab_no_price and lab_no_price != lab else [])
            for cand_lab in candidates_lab:
                if len(cand_lab) < 3 or cand_lab == own:
                    continue
                if name == "input_text" and (is_title_of(el, target_el) or cand_lab in _fold(str(args.get("text") or ""))):
                    continue  # the box's own title, or the words being typed: neither is another element (L-331)
                if re.search(r"(?<!\w)" + re.escape(cand_lab) + r"(?!\w)", aimed):
                    if best is None or len(cand_lab) > best[0]:
                        best = (len(cand_lab), el)
        if best is None and other:
            return self._other_name_tap(desc, target, aimed, other)
        if best is None:
            row_note = None if own else self._row_label_mismatch(desc, target, target_el, listed, state, aimed, _label)
            if row_note:
                return row_note
            return self._unseen_target_tap(
                desc, target, target_el, listed, state, aimed, own, _label, action_name=name
            )
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sw_hint = int(getattr(dev, "device_width", None) or 0)
        sh_hint = int(getattr(dev, "device_height", None) or 0)
        # SVG observation synthesises '(add icon)' / '(close icon)' for unlabeled icon controls (L-169) and
        # preserves ``card_id`` from ``<g data-kind="card">``: when both elements carry ``card_id``, trust the
        # SVG card structure directly (same card -> allow; different cards -> never pair geometrically).
        unlabeled_or_icon = not own or (own.startswith("(") and own.endswith(" icon)"))
        if unlabeled_or_icon and named_card_label(aimed, target_el, listed, sw_hint):
            return None  # the button of the card that carries this name (L-331)
        t_card = target_el.get("card_id")
        b_card = best[1].get("card_id")
        if unlabeled_or_icon and t_card is not None and b_card is not None:
            if t_card == b_card:
                return None
        elif unlabeled_or_icon and (
            (
                self._elements_share_row(target_el, best[1])
                and not top_bar_icon(target_el.get("bounds"), sw_hint, sh_hint)
            )
            or self._point_inside_box(target_el, best[1])
            or icon_caption_pair(target_el.get("bounds"), best[1].get("bounds"))
            or (
                str(target_el.get("data_kind") or "").lower() != "image"
                and not top_bar_icon(target_el.get("bounds"), sw_hint, sh_hint)
                and (
                    row_thumbnail_icon_pair(target_el.get("bounds"), best[1].get("bounds"), listed, sh_hint, sw_hint)
                    or card_corner_icon_pair(target_el.get("bounds"), best[1].get("bounds"), sw_hint)
                )
            )
        ):
            return None  # adjacent, enclosed, caption or card-corner label names this unlabeled option/add button
        if unlabeled_or_icon and any(
            not self._is_input_el(el)
            and self._point_inside_box(target_el, el)
            and (
                len(_fold(self._strip_price_suffix(_label(el)))) >= 3
                and re.search(
                    r"(?<!\w)" + re.escape(_fold(self._strip_price_suffix(_label(el)))) + r"(?!\w)",
                    aimed,
                )
            )
            for el in listed
            if isinstance(el, dict) and el is not target_el and not el.get("is_keyboard")
        ):
            return None
        refused = getattr(self, "_mis_aim_refused", None)
        if not isinstance(refused, set):
            refused = self._mis_aim_refused = set()
        other = best[1]
        title = None if own else picture_title(target_el, listed, sw_hint, sh_hint)
        if (name != "input_text" and unlabeled_or_icon and t_card is None and not title and not _is_plus(target_el, sw_hint)
                and not is_bottom_cta(other, sw_hint, sh_hint) and names_exactly(aimed, _fold(_label(other)))
                and sum(isinstance(e, dict) and _fold(_label(e)) == _fold(_label(other)) for e in listed) == 1):
            # the named element is the only one of its name, the tapped one has none: no turn is needed (L-272)
            args["target"] = other["index"]
            self._redirect_note = (
                f"[{target}] has no name; '{_label(other)}' is [{other['index']}], so the tap was sent there.")
            self._redirect = {"guard": "mis_aimed_tap", "asked": "", "tapped": _label(other)}
            return None
        # in other words it is still the same tap (L-259); a picture of another item is not (L-260)
        key = (target, aimed if own else _fold(_label(other)), title)
        if key in refused:
            return None  # said twice: the model insists, never trap it
        refused.add(key)
        what = f"'{_label(target_el)}'" if own else "an unlabeled control"
        extra_hint = "Send the index of the element you mean."
        if title:
            what = f"the picture of '{title}'"
            extra_hint = f"To open '{title}', send this tap again; else send the index of the element you mean."
        tb = target_el.get("bounds")
        ob = other.get("bounds")
        if (
            isinstance(tb, (list, tuple))
            and len(tb) == 4
            and isinstance(ob, (list, tuple))
            and len(ob) == 4
        ):
            boxes = [
                el["bounds"]
                for el in listed
                if isinstance(el, dict)
                and isinstance(el.get("bounds"), (list, tuple))
                and len(el["bounds"]) == 4
            ]
            dev = getattr(self.ctx, "device", None) if hasattr(self, "ctx") else None
            sw = int(getattr(dev, "device_width", None) or 0) or (max((b[2] for b in boxes), default=0) or 1000)
            sh = int(getattr(dev, "device_height", None) or 0) or (max((b[3] for b in boxes), default=0) or 1000)
            h_ov = min(tb[2], ob[2]) - max(tb[0], ob[0])
            same_row = self._elements_share_row(target_el, other)
            if not own and not same_row and h_ov < -sw * 0.12:
                extra_hint = (
                    f"[{target}] is in a different column/card from [{other.get('index')}]. "
                    f"Tap [{other.get('index')}] directly to open the item, or scroll slightly "
                    "(direction='down') if its own button is covered or cut off."
                )
            elif own and h_ov > 0 and abs((tb[1] + tb[3]) / 2 - (ob[1] + ob[3]) / 2) < sh * 0.14:
                extra_hint = (
                    f"[{target}] may be covering part of [{other.get('index')}]'s card. "
                    f"Tap [{other.get('index')}] directly to open the item, or scroll slightly "
                    "(direction='down') to uncover it."
                )
        self._last_guard_event = {
            "guard": "mis_aimed_tap",
            "reason": "named_other_element",
            "target": target,
            "target_desc": desc,
            "matched_index": other.get("index"),
            "matched_text": _label(other),
            "matched_bounds": other.get("bounds"),
        }
        return (
            f"Tap not sent: you described the target as '{desc}', but [{target}] is "
            f"{what}. '{_label(other)}' is [{other.get('index')}]. {extra_hint}"
        )

    def _wrong_group_pick_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """L-103: a user pick tapped in a group where the user did not pick it.

        Options repeat across groups (one topping list per cup). When the tapped
        row's label is a pick of another group, and the nearest group title
        visible above the row is a remembered group where the user did not
        choose that label, the tap is refused once (run 62a3f568 turn 13:
        'Trân Châu Trắng', picked for cup 2, was ticked in cup 1's list).

        In a single-choice group the tap would also replace the pick the user made there, so insisting does
        not pass (L-184, run f94b1dc0: the second identical tap turned cup 2 into another drink). It passes
        only when the user wrote something after answering the card: they may have changed their mind.
        """
        if name not in ("click", "click_sequence", "long_press"):
            return None
        mem = getattr(self, "_form_memory", None)
        pending = getattr(self, "_pending_form_selections", None) or []
        if not isinstance(mem, dict) or not mem.get("groups") or not pending:
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if not isinstance(listed, list):
            return None
        # index or [x, y], anywhere in a click_sequence: one resolver for every guard (L-229)
        dev = getattr(getattr(self, "ctx", None), "device", None)
        targets = [
            t.index for t in tap_targets(
                name, args, listed, int(getattr(dev, "device_width", 0) or 0), int(getattr(dev, "device_height", 0) or 0)
            ) if t.index is not None
        ]
        chosen_in = {
            self._label_fold(g.get("title")): {self._label_fold(c) for c in g.get("chosen") or []}
            for g in mem["groups"]
        }
        pick_groups: dict[str, list[str]] = {}
        for sel in pending:
            if isinstance(sel, dict) and sel.get("group"):
                pick_groups.setdefault(self._label_fold(sel.get("label")), []).append(str(sel["group"]))
        soft: tuple[dict, str] | None = None
        for idx in targets:
            el = next((e for e in listed if isinstance(e, dict) and e.get("index") == idx), None)
            if el is None:
                continue
            row_el = el if self._label_fold(el.get("text") or el.get("content_desc")) else None
            if row_el is None:
                row_el = next(
                    (
                        e
                        for e in listed
                        if isinstance(e, dict)
                        and e is not el
                        and self._label_fold(e.get("text") or e.get("content_desc")) in pick_groups
                        and self._elements_share_row(el, e)
                    ),
                    None,
                )
            if row_el is None:
                continue
            lab = self._label_fold(row_el.get("text") or row_el.get("content_desc"))
            if lab not in pick_groups:
                continue
            owner = self._owning_form_group(row_el, listed)
            if owner is None or owner not in chosen_in or lab in chosen_in[owner]:
                continue
            # no memory of its own: guard_policy pauses a guess once and lets the resend run with a note; a tap
            # that would replace the user's pick is always refused (L-227)
            replaces_pick = self._tap_replaces_user_pick(owner, row_el, listed)
            owner_title = next(
                (str(g.get("title")) for g in mem["groups"] if self._label_fold(g.get("title")) == owner), owner
            )
            wanted = ", ".join(f"'{g}'" for g in pick_groups[lab])
            event = {
                "guard": "wrong_group_pick_tap",
                "target": idx,
                "label": row_el.get("text"),
                "row_group": owner_title,
                "replaces_pick": replaces_pick,
                "picked_for": pick_groups[lab],
            }
            if replaces_pick:
                self._last_guard_event = event
                kept = ", ".join(f"'{c}'" for g in mem["groups"] if self._label_fold(g.get("title")) == owner
                                 for c in g.get("chosen") or [])
                order = [self._label_fold(g.get("title")) for g in mem["groups"]]
                want = self._label_fold(pick_groups[lab][0])
                way = "up" if want in order and order.index(want) < order.index(owner) else "down"
                return (
                    f"Tap not sent: [{idx}] '{row_el.get('text') or row_el.get('content_desc')}' is in the "
                    f"single-choice group '{owner_title}', where the user picked {kept}: this tap would replace "
                    f"that pick. The user picked it only for {wanted}. Swipe direction='{way}' until the title "
                    f"{wanted} is on screen, then check whether its row is already selected. Sending this tap "
                    "again will be refused again."
                )
            # a guess: keep looking, a later target of the sequence may replace a pick (L-228: the order of a
            # click_sequence must not decide whether the user's pick is protected)
            if soft is None:
                soft = (event, (
                    f"Tap not sent: [{idx}] '{row_el.get('text') or row_el.get('content_desc')}' is in the group "
                    f"'{owner_title}', but the user picked it only for {wanted}. The same name appears in several "
                    "groups: tap it under the group the user picked it for (scroll to that group's title first). "
                    "If this really is the right group, send the same action again."
                ))
        if soft is not None:
            self._last_guard_event = soft[0]
            return soft[1]
        return None

    def _tap_replaces_user_pick(self, owner: str, row_el: dict, listed: list[dict]) -> bool:
        """The row is in single-choice group ``owner`` (folded title, readable above the row) where the user
        picked something else, and the user has written nothing since the card was answered."""
        mem = getattr(self, "_form_memory", None) or {}
        group = next((g for g in mem.get("groups") or [] if self._label_fold(g.get("title")) == owner), None)
        if not group or not group.get("chosen") or group.get("multi_select") is not False:
            return False
        notes = getattr(getattr(self, "user_rules", None), "notes", None) or []
        if len(notes) != int(mem.get("notes_at_answer") or 0):
            return False
        top = (row_el.get("bounds") or [0, 0])[1]
        return any(
            isinstance(e, dict) and e is not row_el and len(e.get("bounds") or ()) == 4 and e["bounds"][1] <= top
            and self._label_fold(e.get("text") or e.get("content_desc")) == owner
            for e in listed
        )

    def _named_option(self, aimed: str) -> str:
        """The longest user pick / name offered on the last form card that the folded description contains
        (or that contains it); empty when it names none. Card names are kept past the next action, so a typed
        answer still counts (run a1c38791, L-178)."""
        from artemis.mcp.action_executor import _fold

        picks = [
            _fold(str(sel.get("label") or "")).strip()
            for sel in (getattr(self, "_pending_form_selections", None) or [])
            if isinstance(sel, dict)
        ]
        picks += list(getattr(self, "_card_option_labels", None) or ())
        hits = [p for p in picks if p and len(p) >= 3 and (p in aimed or aimed in p)]
        return max(hits, key=len) if hits else ""

    def _row_label_mismatch(
        self,
        desc: str,
        target: int,
        target_el: dict,
        listed: list,
        state: Any,
        aimed: str,
        label_fn: Any,
    ) -> str | None:
        """L-102: an unlabeled control is named by the label on its own row.

        A checkbox/radio has no text; its row label says what it selects. When
        the description shares no word with that label, the model is using this
        control in place of an option it does not see (run 41350249 turn 9:
        "Trân Châu Phô Mai" sent to the box of the "Pudding Trứng Sữa" row; the
        words of the wanted name were all on screen in other labels, so the
        word-level unseen check passed). Refused once; the same call goes through.
        """
        from artemis.mcp.action_executor import _fold

        aimed_words = set(re.findall(r"[^\W\d_]{3,}", aimed))
        if not aimed_words:
            return None
        row_labels = []
        for el in listed:
            if not isinstance(el, dict) or el is target_el or el.get("is_keyboard") or self._is_input_el(el):
                continue
            lab = label_fn(el)
            if not re.search(r"[^\W\d_]{2,}", lab):
                continue  # a price or count names nothing
            if self._elements_share_row(target_el, el):
                row_labels.append(lab)
        if not row_labels:
            return None
        row_words = set()
        for lab in row_labels:
            row_words |= set(re.findall(r"[^\W\d_]{3,}", _fold(lab)))
        # a description naming an option the card offered / the user picked is compared by the whole name:
        # one shared word is not the same option ("Kem Trứng Khè" vs the row "Pudding Trứng Sữa", run a1c38791)
        named = self._named_option(aimed)
        if named:
            row_folds = [_fold(self._strip_price_suffix(lab)).strip() for lab in row_labels]
            if any(named in rf or rf in named for rf in row_folds if len(rf) >= 3):
                return None
        elif aimed_words & row_words:
            return None
        # Only a description that names an option is judged: it shares a word
        # with another label on screen, or it is one of the user's form picks.
        # A control described by its purpose ("Add button", "plus icon") names
        # no option and is left alone.
        other_words = set()
        for el in listed:
            if isinstance(el, dict) and el is not target_el and not el.get("is_keyboard"):
                other_words |= set(re.findall(r"[^\W\d_]{3,}", _fold(label_fn(el))))
        if not named and len(aimed_words & other_words) < 2:
            return None
        refused = getattr(self, "_mis_aim_refused", None)
        if not isinstance(refused, set):
            refused = self._mis_aim_refused = set()
        key = (target, aimed)
        if key in refused:
            return None
        refused.add(key)
        row = row_labels[0]
        self._last_guard_event = {
            "guard": "mis_aimed_tap",
            "reason": "row_label_differs",
            "target": target,
            "target_desc": desc,
            "row_label": row,
        }
        return (
            f"Tap not sent: you described the target as '{desc}', but [{target}] is the control "
            f"of the row '{row}'. Tap the control on the row that shows the name you mean; "
            "if no row shows it, it is not on screen yet: scroll to find it first. "
            "If this row really is what you mean, send the same action again."
        )

    def _other_name_tap(self, desc: str, target: int, aimed: str, label: str) -> str | None:
        """Refused once, as every guess about a name: the OCR may have misread the number."""
        refused = getattr(self, "_mis_aim_refused", None)
        if not isinstance(refused, set):
            refused = self._mis_aim_refused = set()
        if (target, aimed) in refused:
            return None
        refused.add((target, aimed))
        self._last_guard_event = {
            "guard": "mis_aimed_tap", "reason": "other_name", "target": target, "target_desc": desc, "label": label}
        return (
            f"Tap not sent: you described the target as '{desc}', but the name of [{target}] is '{label}'. They are "
            "different items. Use the index of the one you mean, or scroll to it. If the screenshot shows that "
            f"[{target}] is the right one, send the same action again."
        )

    def _unseen_target_tap(
        self,
        desc: str,
        target: int,
        target_el: dict,
        listed: list,
        state: Any,
        aimed: str,
        own: str,
        label_fn: Any,
        action_name: str = "",
    ) -> str | None:
        """L-084: the description names something this screen does not show.

        Only while more of the screen may be hidden (scrollable, or a keyboard
        open): the model is about to use another element in place of a target
        it cannot see (run 561ca3db: "Phone field" sent to [10] "Company", then
        to [8], an unlabeled picture). Refused once; the same call goes through.
        """
        keyboard_open = any(isinstance(el, dict) and el.get("is_keyboard") for el in listed)
        logger.debug(
            f"Unseen-target check [{target}] '{desc}': own={own!r} keyboard={keyboard_open} "
            f"scrollable={getattr(state, 'screen_scrollable', None)} listed={len(listed)}"
        )
        if not keyboard_open and getattr(state, "screen_scrollable", None) is not True:
            return None
        if action_name == "input_text":
            from artemis.agents.flash.form_extras import is_text_box

            # For input_text aimed at a real text box (editable / data_kind='input' / EditText),
            # target_description describes the box's role (e.g. "search box for food") rather
            # than verbatim on-screen text (L-194, run 06fb4b07 step 11). Click stays checked.
            if is_text_box(target_el):
                return None
        words = {w for w in re.findall(r"\w{3,}", aimed)}
        if not words:
            return None
        from artemis.mcp.action_executor import _fold

        screen_text = " ".join(
            _fold(label_fn(el)) for el in listed if isinstance(el, dict) and not el.get("is_keyboard")
        )
        # While the keyboard is open, input_text targets the active field: skip
        # unseen-word checks when the target is already focused or when the UI tree
        # exposed no editable form fields (e.g. a search box read only via OCR), so
        # multi-field forms with XML input nodes ("Phone" vs "Company") stay protected.
        if action_name == "input_text" and keyboard_open:
            has_xml_input = any(
                isinstance(el, dict)
                and not el.get("is_keyboard")
                and (bool(el.get("editable")) or "edittext" in str(el.get("class") or "").lower())
                for el in listed
            )
            if bool(target_el.get("focused")) or not has_xml_input:
                return None
        # input_text aimed at something that is not an input field (a search "bar"
        # drawn as text): the executor taps it once and types only if an input
        # field takes focus (L-093), so the wording check would only cost a turn
        # (db7586c2 turn 3: "search bar" vs "What shall we deliver?"). Input
        # fields themselves stay checked ("Phone" typed into "Company", 561ca3db).
        if action_name == "input_text" and not (
            bool(target_el.get("editable"))
            or "edittext" in str(target_el.get("class") or "").lower()
            or "autocompletetextview" in str(target_el.get("class") or "").lower()
            or target_el.get("is_ocr")
            or target_el.get("hint")
        ):
            return None
        unseen = sorted(w for w in words if w not in screen_text)
        if not unseen or named_beside(aimed, target_el, listed) or icon_names_box(aimed, target_el, listed):
            return None
        raw_label = str(label_fn(target_el) or "").strip()
        is_svg_icon_label = bool(re.match(r"^\([^()]+\s+icon\)$", raw_label, re.IGNORECASE))
        if own and not is_svg_icon_label:
            if words & set(re.findall(r"\w{3,}", own)):
                return None
            what = f"[{target}] is '{raw_label}'"
        else:
            if own and (words & set(re.findall(r"\w{3,}", own))):
                return None
            bounds = target_el.get("bounds")
            width = getattr(getattr(self.ctx, "device", None), "device_width", None) or 0
            if not (isinstance(bounds, (list, tuple)) and len(bounds) == 4 and width):
                return None
            if (bounds[2] - bounds[0]) < 0.2 * width:
                return None  # a small icon: described by its purpose, not checkable here
            what = (
                f"[{target}] is '{raw_label}'"
                if own
                else f"[{target}] is an unlabeled control (check the screenshot: is it really that?)"
            )
        refused = getattr(self, "_mis_aim_refused", None)
        if not isinstance(refused, set):
            refused = self._mis_aim_refused = set()
        key = (target, aimed)
        if key in refused:
            return None
        refused.add(key)
        self._last_guard_event = {
            "guard": "unseen_target_tap",
            "reason": "words_not_on_screen",
            "target": target,
            "target_desc": desc,
            "unseen_words": unseen[:6],
        }
        how = "close the keyboard (press_key BACK) and scroll" if keyboard_open else "scroll"
        return (
            f"Tap not sent: you described the target as '{desc}', but {what}, and nothing on "
            f"this screen is called that. If it is not on screen yet, find it first: {how} "
            "(direction='down'), then use its index. Do not use another element in its place. "
            "If this element really is what you mean, send the same action again."
        )

    def _declined_option_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """L-081: refuse once a tap on an option the user just declined.

        After a free-text answer to an ``ask_user_choice`` card, the user has not
        picked any of its options. The first action that taps one of them is not
        sent; the model gets the user's words back. An option the instruction
        itself names (its label, or its number) stays tappable.
        """
        pending = getattr(self, "_declined_choice", None)
        if not pending or pending.get("refused") or name not in ("click", "long_press", "click_sequence"):
            return None
        from artemis.mcp.action_executor import _fold

        said = _fold(pending.get("text") or "")
        said_numbers = set(re.findall(r"\d+", said))
        parts = [str(args.get("target_text") or ""), str(args.get("target_description") or "")]
        target = args.get("target")
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        if isinstance(target, int) and not isinstance(target, bool):
            listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
            for el in listed or []:
                if isinstance(el, dict) and el.get("index") == target:
                    parts.append(str(el.get("text") or el.get("content_desc") or ""))
                    break
        aimed = _fold(" ".join(parts))
        if not aimed.strip():
            return None
        for opt in pending.get("options") or []:
            label = _fold(opt.get("label") or "").strip()
            if len(label) < 3 or label not in aimed:
                continue
            if label in said or (opt.get("id") and opt["id"] in said_numbers):
                return None  # the user's own words point at this option
            pending["refused"] = True
            return (
                f"Tap not sent: '{opt.get('label')}' is one of the options you asked about, and the "
                f'user did not pick it. The user said: "{pending.get("text")}". Do what the user '
                "said first (going back is press_key('BACK'))."
            )
        return None

    def _unasked_comparable_item_tap(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
    ) -> str | None:
        """A tap on a comparable item on screen that the user has not been asked about, or against their answer."""
        if name not in ("click", "long_press", "click_sequence"):
            return None
        if not getattr(self, "user_choice_enabled", False) or getattr(self, "_controlled_try", False):
            return None
        ask_on_choice, _ = self._current_user_choice_mode()
        if not ask_on_choice:
            return None
        from artemis.agents.flash.item_choice_guard import addable_cards
        from artemis.agents.flash.svg_choice import card_item_at, svg_comparable_cards
        from artemis.mcp.action_executor import _fold

        on_screen = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        w, h = self._screen_size(on_screen)
        single = addable_cards(on_screen, w, h)
        # one product card is no list to compare, but opening it is a choice all the same
        items = getattr(self, "_pending_comparable_pick", None) or [title for _, title in single]
        if not items:
            return None

        parts = [str(args.get("target_text") or ""), str(args.get("target_description") or "")]
        target = args.get("target")
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        target_el = None
        if isinstance(target, int) and not isinstance(target, bool) and isinstance(listed, list):
            for el in listed:
                if isinstance(el, dict) and el.get("index") == target:
                    target_el = el
                    parts.append(str(el.get("text") or el.get("content_desc") or ""))
                    break
        if isinstance(target_el, dict) and target_el.get("pinned_bar"):
            return None  # the sticky bottom bar (basket, checkout) is not an item of the list (run 37370bba)
        aimed = _fold(" ".join(parts))
        if not aimed.strip():
            return None
        matched_item = None
        matched_reason = "description_match"
        matched_row_el = None
        for item in items:
            it_fold = _fold(item).strip()
            # Strip trailing price if comma-joined (e.g. "Trà Sữa Kem Trứng Khè M, 33.000")
            head = it_fold.split(",")[0].strip()
            if len(head) >= 4 and (head in aimed or any(tok in aimed for tok in [head] if len(tok) >= 4)):
                matched_item = item
                break
        if matched_item is None and target_el is not None and isinstance(listed, list):
            # 1. SVG <g data-kind="card"> identity (L-211/L-212): tapping any element (including '(add icon)'
            # or photo) inside the same card as a comparable item matches that item directly, even for short
            # 2-3 char names ('Mai', 'Phở', 'Trà').
            t_cid = target_el.get("card_id")
            if t_cid is not None:
                card_els = [
                    el for el in listed
                    if isinstance(el, dict) and el.get("card_id") == t_cid
                    and str(el.get("data_kind") or el.get("kind") or "").lower() not in ("image", "icon")
                ]
                card_texts = [
                    str(el.get("text") or "").strip()
                    for el in card_els
                    if str(el.get("text") or "").strip()
                    and not (str(el.get("text") or "").strip().startswith("(") and str(el.get("text") or "").strip().endswith(" icon)"))
                ]
                card_joined = _fold(" ".join(card_texts)).strip()
                if card_joined:
                    for it in items:
                        it_head = _fold(it).split(",")[0].strip()
                        if len(it_head) >= 2 and (
                            it_head == card_joined
                            or it_head in card_joined
                            or (len(card_joined) >= 2 and card_joined in it_head)
                        ):
                            matched_item = it
                            matched_reason = "card_id_match"
                            matched_row_el = card_els[0] if card_els else None
                            break
            # 2. Geometric fallback for non-card layouts: only infer adjacent row item when the tapped
            # control is unlabeled or a synthetic SVG icon ('(add icon)'), never a named button like 'Basket'.
            target_own_text = str(target_el.get("text") or target_el.get("content_desc") or "").strip()
            target_is_unlabeled = (
                not target_own_text
                or bool(target_el.get("ocr_label"))
                or (target_own_text.startswith("(") and target_own_text.endswith(" icon)"))
            )
            tb = target_el.get("bounds")
            cards = [*svg_comparable_cards(listed, w, h), *single]
            if matched_item is None and cards and isinstance(tb, (list, tuple)) and len(tb) == 4:
                matched_item = card_item_at(((tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2), cards, w, h)
                matched_reason = "card_area_match"
            elif matched_item is None and target_is_unlabeled and isinstance(tb, (list, tuple)) and len(tb) == 4:
                for el in listed:
                    if not isinstance(el, dict) or el is target_el:
                        continue
                    eb = el.get("bounds")
                    et = _fold(str(el.get("text") or ""))
                    if not (isinstance(eb, (list, tuple)) and len(eb) == 4) or len(et) < 4:
                        continue
                    if not any(_fold(it).split(",")[0].strip() in et or et in _fold(it) for it in items):
                        continue
                    if self._elements_share_row(target_el, el) or self._point_inside_box(target_el, el) or (
                        abs((tb[0] + tb[2]) / 2 - (eb[0] + eb[2]) / 2) <= max(150, abs(eb[2] - eb[0]))
                        and abs(eb[1] - tb[3]) <= 120
                    ):
                        matched_item = str(el.get("text") or "")
                        matched_reason = "adjacent_row_match"
                        matched_row_el = el
                        break
        if matched_item is None:
            return None

        from artemis.agents.flash.pick_answer import (
            CONTRARY_TAPS_BEFORE_REASK,
            chosen_covers,
            contrary_tap_note,
        )

        chosen_items = getattr(self, "_chosen_pick_items", None) or set()
        # User already chose this item via pick_item (b95ea0d0 Step 17); a typed pick may be part of the name
        if chosen_items and chosen_covers(_fold(self._strip_price_suffix(matched_item)).strip(), chosen_items):
            return None

        list_key = frozenset(_fold(it).strip() for it in items)
        if list_key in (getattr(self, "_pick_escape_screens", None) or set()):
            return None  # the user let the AI choose / skip on this list (L-100)

        # L-203: the user already answered for this list and the tap aims at another item of it. Do not
        # ask again (run c56058f0 showed the same card 4 times): refuse with where the pick is; only after
        # several such taps ask once more, in case the pick was a slip.
        picked = [it for it in items if chosen_covers(self._label_fold(it), chosen_items)] if chosen_items else []
        if picked:
            counts = getattr(self, "_contrary_pick_taps", None)
            if not isinstance(counts, dict):
                counts = self._contrary_pick_taps = {}
            counts[list_key] = counts.get(list_key, 0) + 1
            self._last_guard_event = {
                "guard": "unasked_comparable_item",
                "reason": "contrary_to_user_pick",
                "target": target,
                "matched_item": matched_item,
                "user_pick": picked[0],
                "contrary_taps": counts[list_key],
            }
            if counts[list_key] >= CONTRARY_TAPS_BEFORE_REASK:
                counts[list_key] = 0
                self._pick_escape_request = {
                    "items": list(items),
                    "matched": matched_item,
                    "list_key": list_key,
                    "reason": f"Bạn đã chọn '{self._strip_price_suffix(picked[0])[:60]}' nhưng AI vẫn định "
                              f"bấm '{matched_item[:60]}'. Bạn muốn món nào?",
                }
                return "Tap not sent: the user is choosing from these items."
            return contrary_tap_note(
                [self._strip_price_suffix(p) for p in picked], self._strip_price_suffix(matched_item),
                listed if isinstance(listed, list) else None, self._label_fold,
            )

        # ``ListChoiceMixin`` turns this into the pick card or lets the tap go
        self._last_guard_event = {
            "guard": "unasked_comparable_item",
            "reason": matched_reason,
            "target": target,
            "target_desc": args.get("target_description"),
            "matched_item": matched_item,
            "matched_index": matched_row_el.get("index") if isinstance(matched_row_el, dict) else None,
            "candidate_count": len(items),
        }
        return "Tap not sent: the user is choosing from these items."

    async def _open_pick_escape_card(self, state: Any) -> str:
        """Show the user the comparable items the model tried to tap unasked (L-100 step 1).

        Returns the tool note for the refused tap. "Để AI tự chọn" (``auto``), or a
        typed instruction that names none of the items, frees this list for good.
        """
        req = getattr(self, "_pick_escape_request", None) or {}
        self._pick_escape_request = None
        items = [str(it) for it in req.get("items") or [] if str(it).strip()]
        list_key = req.get("list_key") or frozenset()
        if not items:
            return "Tap not sent: ask the user first with ask_user_choice(kind='pick_item')."
        self._dead_end_user_turn()
        norm_args = {
            "question": "Chọn mục nào trong danh sách này?",
            "options": self._complete_pick_options([{"id": str(i + 1), "label": it} for i, it in enumerate(items)]),
        }
        matched = str(req.get("matched") or "")
        engine = getattr(self.ctx, "data_engine", None)
        session_id = getattr(engine, "current_session_id", None) if engine is not None else None

        async def show_card(rows: list[dict[str, Any]], question: str, screenshot: Any) -> tuple[dict[str, Any], float]:
            return await _wait_for_user_choice_fn()(
                trace_dir=self._user_choice_trace_dir(),
                session_id=str(session_id) if session_id else None,
                kind="pick_item",
                question=question,
                options=rows,
                reason=str(req.get("reason") or f"AI định bấm '{matched[:60]}' mà chưa hỏi bạn."),
                screenshot_path=screenshot,
                data_engine=engine,
                poll_interval_s=float(getattr(self, "_user_choice_poll_interval_s", 0.5)),
            )

        answer, waited_s = await self._ask_from_list(
            show_card, norm_args, state, "pick_escape", getattr(state, "latest_screenshot", None))
        options = norm_args["options"]
        items = [str(o["label"]) for o in options]
        timing = getattr(self, "_turn_timing", None)
        if isinstance(timing, dict):
            timing["user_wait_s"] = round(float(timing.get("user_wait_s") or 0.0) + waited_s, 3)
        if getattr(self, "_wf", None) is not None:
            self._wf.note_user_choice()
        self._force_image = True

        ans_type = answer.get("type")
        labels: list[str] = []
        if ans_type in ("option", "options"):
            labels = [str(x) for x in (answer.get("labels") or ([answer.get("label")] if answer.get("label") else [])) if x]
        elif ans_type == "custom":
            hit = self._match_custom_pick(self._label_fold(answer.get("text")), options)
            if hit:
                labels = [hit]
        back = await self._settle_goal_lines(labels[0], items) if labels else None
        if back:
            earlier = self._match_custom_pick(self._label_fold(back["item"]), options) if back["item"] else None
            labels, ans_type = ([earlier] if earlier else []), "back"
        if labels:
            from artemis.agents.flash.pick_answer import chosen_covers, where_note

            chosen = getattr(self, "_chosen_pick_items", None)
            if not isinstance(chosen, set):
                chosen = self._chosen_pick_items = set()
            # a new answer for this list replaces the earlier one (L-203: the user may change a slipped pick)
            chosen -= {c for c in chosen if any(chosen_covers(self._label_fold(it), {c}) for it in items)}
            chosen.update(self._label_fold(lb) for lb in labels)
            if hasattr(self, "_remember_pick_answer"):
                self._remember_pick_answer(labels)
            counts = getattr(self, "_contrary_pick_taps", None)
            if isinstance(counts, dict):
                counts.pop(list_key, None)
            labels_clean = [self._strip_price_suffix(lb) for lb in labels]
            pick_applied = None
            if len(labels_clean) == 1 and hasattr(self, "_apply_pick_selection"):
                await self._read_after_wait(state)
                pick_applied = await self._apply_pick_selection(
                    labels_clean[0], state, "pick_escape", skip_observe=False
                )
            if isinstance(pick_applied, dict) and pick_applied.get("applied"):
                self._pick_escape_applied = {**pick_applied, "picked_by_user": True}
                from artemis.agents.flash.pick_applier import opened_note

                note = opened_note(pick_applied)
            else:
                note = (
                    "Tap not sent: the user was shown these items and chose "
                    + ", ".join(f"'{lb}'" for lb in labels_clean)
                    + ". "
                    + where_note(labels_clean[0], getattr(state, "indexed_elements", None), self._label_fold)
                )
        else:
            escaped = getattr(self, "_pick_escape_screens", None)
            if not isinstance(escaped, set):
                escaped = self._pick_escape_screens = set()
            all_items = frozenset(self._label_fold(it) for it in items)
            if ans_type == "back":
                note = f"Tap not sent. {back['text']}"
            elif ans_type == "custom":
                # L-103: a typed answer naming none of the items is an instruction
                # ("show me more options"), not a release: this list stays guarded,
                # so tapping one of its items brings the card back (run 62a3f568
                # turn 7 tapped the store right after "cho tôi thêm lựa chọn nữa").
                text = str(answer.get("text") or "").strip()
                ledger_ = getattr(self.ctx, "transcript_ledger", None)
                label = ledger_.elapsed_label() if ledger_ is not None else ""
                if hasattr(self, "_classify_and_note_user_instruction"):
                    await self._classify_and_note_user_instruction(text, label)
                else:
                    self._note_user_instruction(text, label)
                note = (
                    f"Tap not sent: the user did not pick any of these items; they said: '{text}'. "
                    "Do what they asked (for example scroll or search for more items, then ask again "
                    "with ask_user_choice(kind='pick_item') listing the items now on screen). "
                    "Tapping one of these items without asking brings the question back."
                )
            elif ans_type == "manual":
                escaped.update((list_key, all_items))
                note = "Tap not sent: the user is operating the phone; look at the new screen before acting."
            else:
                escaped.update((list_key, all_items))
                note = (
                    "Tap not sent: the user lets you choose here. Pick what best fits the goal, state "
                    "the deciding criterion in your thought, then tap it."
                )
        sdir, sid = self._diagnostic_log_target()
        log_diagnostic_event(
            "Pick escape card",
            [f"matched={matched!r}", f"answer={ans_type}", f"labels={labels!r}", f"n_items={len(items)}"],
            session_dir=sdir,
            session_id=sid,
        )
        return note

