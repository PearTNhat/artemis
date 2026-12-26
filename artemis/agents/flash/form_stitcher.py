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

"""Page-stitching form grouper: pairwise spatial deduplication + single-pass visual grouping.

Replaces incremental per-screen group merging with a 4-stage geometric pipeline
(``docs/KE_HOACH_GHEP_TRANG_FORM_VA_INPUT.md``):

1. Detect pinned chrome (both text keys and geometric top/bottom boxes so price-changing
   bottom CTAs stay filtered).
2. Measure scroll shifts on cleaned screens. Start a separate coordinate system at each gap.
3. Deduplicate repeated controls and text rows across consecutive screen pairs via
   Union-Find (never merging two items from the same screen, immune to cumulative drift),
   electing each cluster's label by interior margin -> frequency -> length (language-agnostic).
4. Score headings within each connected segment using verified visual signals (``bold``,
   text box height, left margin, adjacent rule chip, vertical gap, followed closely by an
   option row) and emit both ``groups`` and ``probe_map`` for ``FormApplierMixin``.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from itertools import groupby
import re
from statistics import median
from typing import Any

from artemis.agents.flash.scroll_anchor import (
    _bounds,
    drop_pinned,
    pinned_keys,
    title_is_option_text,
)
from artemis.agents.flash.svg_choice import (
    _box,
    _chip_candidate,
    _dimmed_boxes,
    _flag,
    _kind,
    _multi,
    _rule_text,
    _same_row,
    _split_mark,
    _text,
    whole_headings,
    without_overlay,
)
from artemis.agents.flash.user_choice import fold_choice_label, normalize_choice_label

_PRICE_RE = re.compile(r"^[+\-−]?\d[\d.,]*\s*(?:đ|₫|d|k)?$", re.IGNORECASE)
_TOP_CHROME_BAND = 0.21
_BOTTOM_CHROME_BAND = 0.83
_MEASURED = 2  # counts like two agreeing anchors: enough to plan a swipe on


# --------------------------------------------------------------------------- chrome & pair shifts


def geometric_pinned_boxes(screens: list[list[dict[str, Any]]], height: int) -> list[tuple[int, int, int, int]]:
    """Boxes in the top/bottom bands that stay at the exact same coordinates across multiple scrolls.

    Requires at least ``min_hits`` pairs (2 on multi-screen forms) so a scrolling option row
    that happens to land at the same screen-y once never gets mistaken for pinned chrome.
    """
    if len(screens) < 2 or height <= 0:
        return []
    tol = max(6, int(round(0.006 * height)))
    counts: dict[tuple[int, int, int, int], int] = {}
    real_scrolls = 0
    for prev, curr in zip(screens, screens[1:]):
        shift_info = pair_scroll_shift(prev, curr, height)
        if shift_info is None or abs(shift_info[0]) < 0.05 * height:
            continue
        real_scrolls += 1
        prev_boxes = [
            b
            for e in (prev or [])
            if isinstance(e, dict) and (b := _bounds(e)) is not None
            and (b[3] <= height * _TOP_CHROME_BAND or b[1] >= height * _BOTTOM_CHROME_BAND)
        ]
        matched_this_pair: set[tuple[int, int, int, int]] = set()
        for e in curr or []:
            b = _bounds(e) if isinstance(e, dict) else None
            if b is None or not (b[3] <= height * _TOP_CHROME_BAND or b[1] >= height * _BOTTOM_CHROME_BAND):
                continue
            for pb in prev_boxes:
                if (
                    abs(b[0] - pb[0]) <= tol
                    and abs(b[1] - pb[1]) <= tol
                    and abs(b[2] - pb[2]) <= tol
                    and abs(b[3] - pb[3]) <= tol
                ):
                    matched_this_pair.add(pb)
                    break
        for pb in matched_this_pair:
            counts[pb] = counts.get(pb, 0) + 1
    min_hits = 2 if real_scrolls >= 3 else 1
    return [b for b, c in counts.items() if c >= min_hits]


def drop_geometric_pinned(
    els: list[dict[str, Any]], boxes: list[tuple[int, int, int, int]], height: int
) -> list[dict[str, Any]]:
    if not boxes or not els:
        return list(els or [])
    tol = max(8, int(round(0.008 * height)))
    out = []
    for e in els:
        b = _bounds(e) if isinstance(e, dict) else None
        if b is not None and any(
            abs(b[0] - pb[0]) <= tol
            and abs(b[1] - pb[1]) <= tol
            and abs(b[2] - pb[2]) <= tol
            and abs(b[3] - pb[3]) <= tol
            for pb in boxes
        ):
            continue
        out.append(e)
    return out


def _same_line_reading(a: str, b: str) -> bool:
    """Two folded readings that may be the same text line: same digits, and either close spelling or
    one is the head / tail of the other (a label cut at the screen edge, or one OCR line split in two)."""
    a, b = (re.sub(r"\bo\b", "0", t) for t in (a, b))  # OCR reads a lone "0" as "O" and back (L-281)
    if a == b:
        return True
    if re.findall(r"\d", a) != re.findall(r"\d", b):
        return False
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 4 and (long_.startswith(short) or long_.endswith(short)):
        return True
    # a whole word split off the line ("luu" + "y cho quan" read as one line on the next screen, run e4c5b0d4)
    if len(short) >= 2 and (long_.startswith(short + " ") or long_.endswith(" " + short)):
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.72


def _shift_conflict_count(
    prev_rows: list[tuple[str, float]],
    curr_rows: list[tuple[str, float]],
    shift: float,
    tol: float,
) -> int:
    """Count rows in ``prev`` that land right on a DIFFERENT label in ``curr`` under ``shift``.

    Ignores co-planar elements on the same row (e.g. a heading and its right-aligned rule
    badge) when the label itself already matches at that ``y``.
    """
    conflicts = 0
    prev_keys = [(k, y - shift) for k, y in prev_rows]
    for kp, yp in prev_rows:
        target_y = yp - shift
        # the row lands on a reading of itself (OCR variation or a cut label): other text on that line
        # (a price misread as letters, a badge) is not a collision
        # A line that another row of ``prev`` lands on exactly is that row, not a reading of this one: the badge
        # "Pick 1" on the heading's line hid the collision "Cup 1" / "Cup 2" (run f40ea603, L-183).
        if any(
            abs(target_y - yc) <= tol
            and _same_line_reading(kp, kc)
            and (kp == kc or not any(k2 == kc and abs(y2 - yc) <= tol for k2, y2 in prev_keys))
            for kc, yc in curr_rows
        ):
            continue
        for kc, yc in curr_rows:
            if abs(target_y - yc) <= tol and kp != kc:
                if any(kp2 == kc and abs((yp2 - shift) - yc) <= tol for kp2, yp2 in prev_rows):
                    continue
                if not _same_line_reading(kp, kc):
                    conflicts += 1
                    break
    return conflicts


def _label_rows(els: Any) -> list[tuple[str, float]]:
    """Folded labels with their vertical centre, without icons, prices and very short texts."""
    out: list[tuple[str, float]] = []
    for el in els or []:
        if not isinstance(el, dict) or (eb := _bounds(el)) is None:
            continue
        raw = _split_mark(str(el.get("text") or ""))[0]
        k = fold_choice_label(raw)
        if len(k) < 3 or k.startswith("(") or _PRICE_RE.match(k):
            continue
        out.append((k, (eb[1] + eb[3]) / 2.0))
    return out


def gap_screen_is_above(older: list[Any], prev_els: Any, curr_els: Any, gap_els: Any) -> bool:
    """The screen read after the probe's half swipe back up lies above the previous screen, not in the gap
    between it and the current one: it shows a label seen only once so far, on a screen older than the previous
    one (device run 7f6fc0f6: a short page went back to its top and every option came out twice)."""
    seen: dict[str, int] = {}
    for els in older:
        for k, _ in _label_rows(els):
            seen[k] = seen.get(k, 0) + 1
    near = {k for k, _ in _label_rows(prev_els)} | {k for k, _ in _label_rows(curr_els)}
    return any(seen.get(k) == 1 and k not in near for k, _ in _label_rows(gap_els))


def _off_edge_rows(
    rows_a: list[tuple[str, float]], rows_b: list[tuple[str, float]], height: int
) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    """``rows_a`` without its bottom text line and ``rows_b`` without its top one (a row cut by the edge)."""
    edge = 0.03 * height
    a_max = max((y for _, y in rows_a), default=0.0)
    b_min = min((y for _, y in rows_b), default=0.0)
    ca = [(k, y) for k, y in rows_a if y < a_max - edge]
    cb = [(k, y) for k, y in rows_b if y > b_min + edge]
    return ca, cb


def pair_scroll_shift(prev_els: Any, curr_els: Any, height: int) -> tuple[float, int] | None:
    """``(shift_px, n_agree)`` requiring >= 2 agreeing anchors (``y_prev ≈ y_curr + shift_px``).

    Strips trailing required marks (``*``) when matching anchors, rejects candidate shifts
    that collide distinct labels (group aliasing), and treats a bottomed-out swipe as
    ``(0.0, n_still)``.

    The screens come in page order, so the page never moved back: a negative shift is two groups that list the
    same options matched onto each other ("Cup 1" onto "Cup 2", run f40ea603, L-183).
    """
    def _unique_map(rows: list[tuple[str, float]]) -> dict[str, float]:
        counts: dict[str, int] = {}
        pos: dict[str, float] = {}
        for k, y in rows:
            counts[k] = counts.get(k, 0) + 1
            pos[k] = y
        return {k: y for k, y in pos.items() if counts[k] == 1}

    rows_a = _label_rows(prev_els)
    rows_b = _label_rows(curr_els)
    a, b = _unique_map(rows_a), _unique_map(rows_b)
    tol = max(6.0, 0.006 * height)
    # Collisions are not judged on the last text line of the screen before nor on the first line of the one
    # after: a row cut by the screen edge comes out as OCR scraps ("chaco", "- non") that would collide with the
    # whole row and void the true shift (run 21687d99: a long fling left "Chọn Ly 2" twice on the card, L-217)
    ca, cb = _off_edge_rows(rows_a, rows_b, height)

    # 1. Try unique anchors first (requires 0 conflicts so accidental 1x-each generic labels
    #    like 'Chọn 1' + 'Bình thường' cannot alias two different groups).
    ua = a.keys() & b.keys()
    if ua:
        u_shifts = [s for k in ua if (s := a[k] - b[k]) >= -3 * tol]
        best_u_shift: float | None = None
        best_u_count = 0
        for s in u_shifts:
            cluster = [x for x in u_shifts if abs(x - s) <= tol]
            if len(cluster) > best_u_count:
                best_u_count = len(cluster)
                best_u_shift = float(median(cluster))
        if best_u_shift is not None and (
            (best_u_count >= 2 and _shift_conflict_count(ca, cb, best_u_shift, 2 * tol) == 0)
            or (
                best_u_count >= 3
                and (abs(best_u_shift) <= 3 * tol or 0.18 * height <= best_u_shift <= 0.85 * height)
            )
        ):
            return (0.0, best_u_count) if abs(best_u_shift) <= 3 * tol else (best_u_shift, best_u_count)

    # 2. Fallback when < 2 unique anchors overlap: use all labels with conflict checking
    #    to prevent aliasing repeated option lists across different groups.
    cands: list[float] = [a[k] - b[k] for k in ua]
    by_a: dict[str, list[float]] = {}
    by_b: dict[str, list[float]] = {}
    for k, y in rows_a:
        by_a.setdefault(k, []).append(y)
    for k, y in rows_b:
        by_b.setdefault(k, []).append(y)
    for k in by_a.keys() & by_b.keys():
        if len(by_a[k]) > 1 or len(by_b[k]) > 1:
            for ya in by_a[k]:
                for yb in by_b[k]:
                    cands.append(ya - yb)
    cands = [c for c in cands if c >= -3 * tol]
    if not cands:
        return None

    best_shift: float | None = None
    best_agree = 0
    best_score: tuple[int, int, float] = (-999, 0, 0.0)
    seen_cands: list[float] = []
    for c in cands:
        if any(abs(c - s) <= tol for s in seen_cands):
            continue
        seen_cands.append(c)
        # Count distinct labels agreeing on shift c (avoid 1 repeated badge inflating the count).
        matched_keys = {
            k
            for k in by_a.keys() & by_b.keys()
            if any(abs((ya - yb) - c) <= 3 * tol for ya in by_a[k] for yb in by_b[k])
        }
        agree = len(matched_keys)
        if agree < 1:
            continue
        conflicts = _shift_conflict_count(ca, cb, c, 2 * tol)
        in_stride = 1.0 if (abs(c) <= 3 * tol or 0.18 * height <= c <= 0.85 * height) else 0.0
        # A short shift is normal for the last swipe at the page end (it moves only what is left): with no
        # collision it only loses ties; 4 points made a lone 1-label match beat a 4-label short one and
        # left the last group twice on the card (run caa16367: "Mức đường" x2, its pick tapped in "Mức đá").
        net = agree - 2 * conflicts - (0 if in_stride else (20 if conflicts > 0 else 2))
        sc = (net, agree, in_stride)
        if sc > best_score:
            best_score = sc
            best_shift = float(
                median(
                    [
                        ya - yb
                        for k in matched_keys
                        for ya in by_a[k]
                        for yb in by_b[k]
                        if abs((ya - yb) - c) <= 3 * tol
                    ]
                )
            )
            best_agree = agree

    if best_shift is None or best_score[0] < 1:
        return None
    if best_agree < 2:
        # Allow a single-anchor match ONLY when 0 conflicts and a plausible forward scroll.
        if (
            best_score[0] < 1
            or not (0.18 * height <= best_shift <= 0.85 * height)
            or _shift_conflict_count(ca, cb, best_shift, 2 * tol) > 0
        ):
            return None
    return (0.0, best_agree) if abs(best_shift) <= 3 * tol else (best_shift, best_agree)


# --------------------------------------------------------------------------- per-screen extraction


def _is_rule_chip_beside_heading(
    chip_el: dict[str, Any],
    chip_box: tuple[int, int, int, int],
    texts: list[tuple[dict[str, Any], tuple[int, int, int, int]]],
    width: int,
) -> bool:
    """A pill/block on the right end of the same row as a left-aligned bold/large heading
    is that heading's rule badge (e.g. 'Pick 1', 'Chọn 1'), never a selectable option chip."""
    for te, tb in texts:
        if not _same_row(chip_box, tb):
            continue
        if tb[2] <= chip_box[0] and tb[0] <= 0.20 * width and chip_box[0] >= 0.50 * width:
            if te.get("bold") or (tb[3] - tb[1]) >= (chip_box[3] - chip_box[1]) * 0.75:
                return True
    return False


def _label_tail(label: str, txt: str, ctrl: tuple[int, int, int, int], tb: tuple[int, int, int, int], width: int) -> bool:
    """``txt`` is the rest of the control's own label that OCR read as a separate line: a word on the
    label side of the control, left of the price column, and not already in the label. Without it two
    rows "X Mát M" / "X Mát L" both read "X" and collapse into one option."""
    if not txt or not txt[0].isalpha():
        return False
    if tb[0] < ctrl[2] or tb[0] > width * 0.6:
        return False
    f_txt, f_lbl = fold_choice_label(txt), fold_choice_label(label)
    if not f_txt:
        return False
    if f_txt in f_lbl or f_txt.replace(" ", "") in f_lbl.replace(" ", ""):
        return False
    txt_words, lbl_words = set(f_txt.split()), set(f_lbl.split())
    if txt_words and txt_words <= lbl_words:
        return False
    return True


def _join_split_line(head: str, tail: str) -> str:
    """Join two halves of one OCR line, dropping the letters both halves read at the cut ("Th" + "hạch")."""
    for k in range(min(3, len(head), len(tail)), 0, -1):
        if fold_choice_label(head[-k:]) == fold_choice_label(tail[:k]):
            return head + tail[k:]
    # a lower-case start continues the cut word; otherwise the halves are separate words
    return head + tail if tail[:1].islower() else head + " " + tail


def name_alone(label: str, box: tuple[int, int, int, int], elements: Any, height: int) -> str:
    """The option's name without the words of its state ("sold out"), when the screen also shows it as its own line at
    the option; else ''. Matching the start of the label instead takes "Pearl" for "Pearl Sugar sold out" (L-347)."""
    fold = fold_choice_label(label) + " "
    names = [
        t for e in elements or []
        if isinstance(e, dict) and _kind(e) == "text" and (b := _box(e)) and (t := fold_choice_label(_text(e)))
        and fold != t + " " and fold.startswith(t + " ") and abs((b[1] + b[3]) - (box[1] + box[3])) / 2 <= 0.035 * height
    ]
    return max(names, key=len, default="")


def _screen_items(
    els: list[dict[str, Any]],
    width: int,
    height: int,
    content_band: tuple[float, float] | None = None,
) -> list[dict[str, Any]]:
    """Extract candidate option rows (controls) and standalone text lines from one cleaned screen."""
    texts = [(e, _box(e)) for e in els if _kind(e) == "text" and _text(e) and _box(e)]
    dimmed_ids = {id(e) for e in _dimmed_boxes(els)}
    used_text: set[int] = set()
    items: list[dict[str, Any]] = []

    for e in els:
        b = _box(e)
        if not b:
            continue
        k = _kind(e)
        if id(e) in dimmed_ids:
            k = "checkbox" if "square" in str(e.get("text") or e.get("data_icon") or "") else "radio"
        if k in ("radio", "checkbox", "switch"):
            label, detail, label_el = _text(e), [], None
            row = [
                t
                for t in texts
                if _same_row(b, t[1]) and id(t[0]) not in used_text
                and (not _text(t[0]).startswith("+") or _PRICE_RE.match(_text(t[0])))
            ]
            if row:
                # The converter already names the control (``data-label``): keep that name. Another text on
                # the row (a status badge drawn before the control, the tail of a label OCR split in two) is
                # only detail; taking the nearest one as the name turned sold-out rows into the badge.
                own = bool(label)
                left_aligned = (b[0] + b[2]) / 2.0 < width / 2.0
                row.sort(
                    key=lambda t: (
                        # with no own name, the label sits on the open side of the control
                        (t[1][0] < b[0]) if left_aligned else (t[1][2] > b[2]),
                        min(abs(t[1][0] - b[2]), abs(b[0] - t[1][2])),
                        t[1][0],
                    )
                )
                for te, tb in row:
                    txt = _text(te)
                    if label and (normalize_choice_label(label) + " ").startswith(normalize_choice_label(txt) + " "):
                        used_text.add(id(te))
                    elif _PRICE_RE.match(txt):
                        detail.append(txt)
                    elif not own and label_el is None:
                        label, label_el = txt, te
                    elif own and _label_tail(label, txt, b, tb, width):
                        label = _join_split_line(label, txt)
                        used_text.add(id(te))
                    elif own or abs(tb[0] - b[0]) < width * 0.45:
                        detail.append(txt)
                        used_text.add(id(te))
            if not label:
                continue
            if label_el is not None:
                used_text.add(id(label_el))
            lb = _box(label_el) if label_el is not None else b
            items.append(
                {
                    "item_type": "option",
                    "ctrl_type": k,
                    "label": label,
                    "fold": fold_choice_label(label),
                    "norm": normalize_choice_label(label),
                    "detail": ", ".join(detail),
                    "box": b,
                    "label_box": lb,
                    "y": (b[1] + b[3]) / 2.0,
                    "x_left": min(b[0], lb[0]),
                    "selected": bool(_flag(e, "checked") or _flag(e, "selected")),
                    "unavailable": bool(
                        _flag(e, "unavailable")
                        or (isinstance(label_el, dict) and _flag(label_el, "unavailable"))
                    ),
                    "name": name_alone(label, b, els, height),
                }
            )
        elif _chip_candidate(e, b, width, height) and not _is_rule_chip_beside_heading(e, b, texts, width):
            lbl = _text(e)
            items.append(
                {
                    "item_type": "option",
                    "ctrl_type": "chip",
                    "label": lbl,
                    "fold": fold_choice_label(lbl),
                    "norm": normalize_choice_label(lbl),
                    "detail": "",
                    "box": b,
                    "label_box": b,
                    "y": (b[1] + b[3]) / 2.0,
                    "x_left": b[0],
                    "selected": bool(_flag(e, "checked") or _flag(e, "selected")),
                    "unavailable": bool(_flag(e, "unavailable")),
                }
            )

    ctrl_boxes = [it["box"] for it in items]
    from artemis.agents.flash.form_extras import is_text_box

    input_boxes = [(b, _split_mark(_text(e))[0]) for e in els if is_text_box(e) and (b := _box(e))]
    top_edge, bot_edge = content_band if content_band else (0.04 * height, 0.94 * height)
    for e, b in texts:
        if id(e) in used_text:
            continue
        txt = _text(e)
        if not txt or _PRICE_RE.match(txt):
            continue
        if any(_same_row(b, cb) for cb in ctrl_boxes):
            continue
        # Ignore price-bearing rows (e.g. an unrecognized sold-out row)
        has_price_right = any(
            _same_row(b, ob) and ob[0] > b[2] and _PRICE_RE.match(_text(o))
            for o, ob in texts
        )
        if has_price_right:
            continue
        st_str = str(e.get("data_state") or "").lower()
        clipped = (
            "cut-off" in st_str
            or b[1] < top_edge + 0.028 * height
            or b[3] > bot_edge - 0.025 * height
        )
        rule = _rule_text(b, els, height)
        items.append(
            {
                "item_type": "text",
                "label": txt,
                "fold": fold_choice_label(txt),
                "norm": normalize_choice_label(txt),
                "rule": rule,
                "box": b,
                "y": (b[1] + b[3]) / 2.0,
                "x_left": b[0],
                "text_h": float(b[3] - b[1]),
                "bold": bool(e.get("bold")),
                "names_box": any(name == _split_mark(txt)[0] and 0 <= ib[1] - b[3] <= ib[3] - ib[1] for ib, name in input_boxes),
                "clipped": clipped,
            }
        )

    items.sort(key=lambda it: (it["y"], it["x_left"]))
    return items


# --------------------------------------------------------------------------- pairwise dedup (Union-Find)


def _x_overlap_ratio(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ov = min(a[2], b[2]) - max(a[0], b[0])
    if ov <= 0:
        return 0.0
    return ov / max(1.0, float(min(a[2] - a[0], b[2] - b[0])))


def _in_same_place(item: dict[str, Any], others: list[dict[str, Any]], shift: float, tol: float) -> int | None:
    """The item drawn where ``item`` is, however its name was read: only for screens placed by their pictures."""
    x, y = item["box"][0], item["y"] + shift
    near = [
        (abs(o["y"] - y), n) for n, o in enumerate(others)
        if o["item_type"] == item["item_type"] and abs(o["y"] - y) <= tol / 2 and abs(o["box"][0] - x) <= tol / 2
    ]
    return min(near)[1] if near else None


def _has_unnamed_control(page: list[dict[str, Any]], screen_items: list[list[dict[str, Any]]], tol: float) -> bool:
    """A tick box whose name no screen could read: the list would lack it without a word (L-297)."""
    named = [
        (page[n]["segment"], page[n]["offset"] + it["y"], it["box"][0])
        for n, items in enumerate(screen_items) for it in items if it["item_type"] == "option"
    ]
    for screen in page:
        for e in screen["els"]:
            b = _box(e)
            if not b or _text(e) or _kind(e) not in ("radio", "checkbox", "switch"):
                continue
            y = screen["offset"] + (b[1] + b[3]) / 2.0
            if not any(s == screen["segment"] and abs(ny - y) <= tol and abs(x - b[0]) <= tol for s, ny, x in named):
                return True
    return False


def _without_half_read_rows(
    items: list[dict[str, Any]], page: list[dict[str, Any]], width: int, tol: float
) -> list[dict[str, Any]]:
    """Drops what another screen shows to be part of a row: the text of a cut option is no heading, and the badge
    of a heading is no option (L-297). Only for screens placed by their pictures."""

    def beside(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return (
            a["screen_idx"] != b["screen_idx"]
            and page[a["screen_idx"]]["segment"] == page[b["screen_idx"]]["segment"]
            and abs(a["y_page"] - b["y_page"]) <= tol / 2
        )

    controls = [i for i in items if i["item_type"] == "option" and i["ctrl_type"] != "chip"]
    headings = [i for i in items if i["item_type"] == "text" and i["bold"] and i["x_left"] <= 0.2 * width]

    def half_read(i: dict[str, Any]) -> bool:
        if i["item_type"] == "text":
            return any(beside(i, c) for c in controls)
        return i["ctrl_type"] == "chip" and i["x_left"] >= 0.5 * width and any(beside(i, h) for h in headings)

    return [i for i in items if not half_read(i)]


def _without_lines_of_headings(items: list[dict[str, Any]], page: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A screen that cuts a heading of several lines shows some of its lines alone (L-301)."""
    tall = [i for i in items if i["item_type"] == "text" and i["bold"]]

    def is_line_of(i: dict[str, Any], whole: dict[str, Any]) -> bool:
        return (
            i is not whole and i["fold"] in whole["fold"] and 1.7 * i["text_h"] <= whole["text_h"]
            and page[i["screen_idx"]]["segment"] == page[whole["screen_idx"]]["segment"]
            and abs(i["y_page"] - whole["y_page"]) <= whole["text_h"] / 2
        )

    return [i for i in items if i["item_type"] != "text" or not any(is_line_of(i, w) for w in tall)]


def _dedup_and_order(
    screen_items: list[list[dict[str, Any]]],
    page: list[dict[str, Any]],
    width: int,
    height: int,
    measured: bool = False,
) -> list[dict[str, Any]]:
    """Pairwise Union-Find deduplication across consecutive screens + global ordering."""
    flat: list[dict[str, Any]] = []
    idx_map: dict[tuple[int, int], int] = {}
    for s_idx, items in enumerate(screen_items):
        for r_idx, it in enumerate(items):
            gid = len(flat)
            node = dict(it)
            node["gid"] = gid
            node["screen_idx"] = s_idx
            node["local_idx"] = r_idx
            flat.append(node)
            idx_map[(s_idx, r_idx)] = gid

    parent = list(range(len(flat)))
    cluster_screens: list[set[int]] = [{flat[i]["screen_idx"]} for i in range(len(flat))]

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> bool:
        ra, rb = find(a), find(b)
        if ra == rb:
            return False
        if cluster_screens[ra] & cluster_screens[rb]:
            return False  # never merge two nodes from the same screen
        if ra > rb:
            ra, rb = rb, ra
        parent[rb] = ra
        cluster_screens[ra] |= cluster_screens[rb]
        return True

    tol_y = max(20.0, 0.018 * height)
    if measured:
        for k in range(1, len(screen_items)):
            for ci, c_it in enumerate(screen_items[k]):
                for j in range(k - 1, -1, -1):
                    if page[j]["segment"] != page[k]["segment"]:
                        break
                    pi = _in_same_place(c_it, screen_items[j], page[k]["offset"] - page[j]["offset"], tol_y)
                    if pi is not None:
                        union(idx_map[(j, pi)], idx_map[(k, ci)])
                        break
    for k in range(1, len(screen_items)):
        sh = page[k]["shift"]
        if sh is None:
            continue  # unanchored boundary: do not merge across it
        shift_px = sh[0]
        prev_items = screen_items[k - 1]
        curr_items = screen_items[k]
        for ci, c_it in enumerate(curr_items):
            target_y = c_it["y"] + shift_px
            best: tuple[float, int] | None = None
            for pi, p_it in enumerate(prev_items):
                if p_it["item_type"] != c_it["item_type"]:
                    continue
                dy = abs(p_it["y"] - target_y)
                if dy > tol_y:
                    continue
                box_p = p_it.get("label_box") or p_it["box"]
                box_c = c_it.get("label_box") or c_it["box"]
                if _x_overlap_ratio(box_p, box_c) < 0.25 and abs(p_it["x_left"] - c_it["x_left"]) > 0.12 * width:
                    continue
                if p_it["fold"] != c_it["fold"]:
                    # Only merge readings of the SAME row/heading: OCR variations ("Củ"/"Cú", "Mua"/"viua")
                    # or a label cut at the screen edge; never differently numbered items (Chọn Ly 1 vs 2)
                    # nor distinct labels ("Mức đá" vs "Mức đường", "Ít" vs "Sữa yến mạch").
                    if not _same_line_reading(p_it["fold"], c_it["fold"]):
                        continue
                    if dy > 0.75 * tol_y:
                        continue
                score = dy - (8.0 if p_it["fold"] == c_it["fold"] else 0.0)
                if best is None or score < best[0]:
                    best = (score, pi)
            if best is not None:
                union(idx_map[(k - 1, best[1])], idx_map[(k, ci)])

    clusters: dict[int, list[dict[str, Any]]] = {}
    for gid in range(len(flat)):
        clusters.setdefault(find(gid), []).append(flat[gid])

    def _pick_representative(members: list[dict[str, Any]]) -> dict[str, Any]:
        # Language-agnostic election: (1) interior margin farthest from top/bottom edges,
        # (2) most frequent folded spelling, (3) longest non-truncated label.
        freq: dict[str, int] = {}
        for m in members:
            f = m.get("fold") or ""
            freq[f] = freq.get(f, 0) + 1

        folds = {m.get("fold") or "" for m in members}

        def _cut(f: str) -> bool:
            # the head / tail of a longer reading in the same cluster: cut at the screen edge or split by OCR
            return any(len(o) > len(f) >= 4 and (o.startswith(f) or o.endswith(f)) for o in folds)

        def _rank(m: dict[str, Any]) -> tuple[int, float, int, int]:
            b = m["box"]
            margin = min(b[1] / max(1.0, float(height)), (height - b[3]) / max(1.0, float(height)))
            interior = 1.0 if margin >= 0.08 else margin * 10.0
            f = m.get("fold") or ""
            return (0 if _cut(f) else 1, interior, freq.get(f, 0), len(m.get("label") or ""))

        return max(members, key=_rank)

    merged: list[dict[str, Any]] = []
    for members in clusters.values():
        rep = dict(_pick_representative(members))
        rep["y_page"] = float(median(m["y"] + page[m["screen_idx"]]["offset"] for m in members))
        rep["bold"] = any(m.get("bold") for m in members)
        rep["unavailable"] = any(m.get("unavailable") for m in members)
        rep["selected"] = any(m.get("selected") for m in members)
        if rep["item_type"] == "text":
            rules = [m.get("rule") or "" for m in members if m.get("rule")]
            rep["rule"] = max(rules, key=len) if rules else ""
            rep["text_h"] = max(float(m.get("text_h") or 0.0) for m in members)
            rep["clipped"] = all(bool(m.get("clipped")) for m in members)
        rep["screen_refs"] = [(m["screen_idx"], round(float(m["y"]), 1)) for m in members]
        merged.append(rep)

    if measured:
        merged = _without_half_read_rows(merged, page, width, tol_y)
    merged = _without_lines_of_headings(merged, page)
    merged.sort(key=lambda it: (page[it["screen_idx"]]["segment"], it["y_page"], it["x_left"]))
    return merged


# --------------------------------------------------------------------------- single-pass visual grouping


def _settle_twin_headings(items: list[dict[str, Any]], idxs: list[int], tol_y: float) -> list[int]:
    """One heading read two ways on two screens ("Cup 3" / "Cup 2") stays two items on one page line, because
    differently numbered texts are never merged. Keep one: the reading no other heading has, then the one seen
    on more screens (L-183)."""
    runs: list[list[int]] = []
    for i in idxs:
        near = runs and abs(items[i]["y_page"] - items[runs[-1][-1]]["y_page"]) <= tol_y
        between = runs and any(items[k]["item_type"] == "option" for k in range(runs[-1][-1], i))
        if near and not between and abs(items[i]["x_left"] - items[runs[-1][-1]]["x_left"]) <= tol_y:
            runs[-1].append(i)
        else:
            runs.append([i])
    out = []
    for run in runs:
        others = {items[i]["fold"] for i in idxs if i not in run}
        keep = max(run, key=lambda i: (items[i]["fold"] not in others, len(items[i].get("screen_refs") or [])))
        items[keep]["rule"] = items[keep].get("rule") or next((items[i]["rule"] for i in run if items[i].get("rule")), "")
        items[run[-1]], items[keep] = items[keep], items[run[-1]]  # the last one is followed by the options
        out.append(run[-1])
    return out


def stitch_and_group(
    screens: list[list[dict[str, Any]]],
    *,
    width: int,
    height: int,
    moves: list[float | None] | None = None,
) -> dict[str, Any]:
    """Stitch ``screens`` pairwise and group options in one visual pass.

    ``moves``: how far the page went from each screen to the next one, measured on the pictures (L-297);
    without it the names measure it.

    Returns ``{"groups": [...], "pinned_keys": set[str], "pinned_boxes": list[tuple],
    "probe_screens": list[dict]}``.
    """
    if not screens:
        return {"groups": [], "pinned_keys": set(), "pinned_boxes": [], "probe_screens": []}
    screens = [without_overlay(s) for s in screens]

    p_keys = pinned_keys(screens, height)
    p_boxes = geometric_pinned_boxes(screens, height)
    top_chrome = max((pb[3] for pb in p_boxes if pb[3] < height * _TOP_CHROME_BAND), default=0.04 * height)
    bot_chrome = min((pb[1] for pb in p_boxes if pb[1] > height * _BOTTOM_CHROME_BAND), default=0.94 * height)
    content_band = (float(top_chrome), float(bot_chrome))
    cleaned_screens = [
        drop_geometric_pinned(drop_pinned(s, p_keys, height), p_boxes, height)
        for s in screens
    ]
    page: list[dict[str, Any]] = []
    segment, offset = 0, 0.0
    for i, els in enumerate(cleaned_screens):
        if not i:
            shift = None
        elif moves is not None:
            shift = None if (move := moves[i - 1]) is None else (move, _MEASURED)
        else:
            shift = pair_scroll_shift(cleaned_screens[i - 1], els, height)
        if i and shift is None:
            segment += 1
            offset = 0.0
        elif shift is not None:
            offset += shift[0]
        page.append({"screen_idx": i, "els": els, "rows": [], "segment": segment, "offset": offset, "shift": shift})

    items = [_screen_items(whole_headings(s, width), width, height, content_band=content_band) for s in cleaned_screens]
    stitched = _dedup_and_order(items, page, width, height, measured=moves is not None)
    groups: list[dict[str, Any]] = []
    for _, chunk in groupby(stitched, key=lambda it: page[it["screen_idx"]]["segment"]):
        _group_segment(list(chunk), width, height, groups, page, items)
    for screen in page:
        screen["rows"].sort(key=lambda r: r["y"])
    unnamed = moves is not None and _has_unnamed_control(page, items, 0.012 * height)
    return {"groups": groups, "pinned_keys": p_keys, "pinned_boxes": p_boxes, "probe_screens": page, "unnamed": unnamed}


def _continues_group(previous: list[dict], current: list[dict], group: dict, height: int) -> bool:
    """A headerless tail may continue a list without providing a reliable scroll distance."""
    prior = [o for o in previous if o["item_type"] == "option"]
    if not prior or not current:
        return False
    if all(o["ctrl_type"] == "chip" for o in current):
        return (
            not group["title"] and len(prior) == len(current) >= 2
            and all(a["box"] == b["box"] and a["norm"] == b["norm"] and b["y"] >= height * _BOTTOM_CHROME_BAND
                    for a, b in zip(prior, current))
        )
    if not group["multi_select"] or not group["rule"] or len(current) < 2:
        return False
    last = max(prior, key=lambda o: o["y"])
    if last["y"] < height / 2 or current[0]["y"] > height * _TOP_CHROME_BAND:
        return False
    tol = max(6, 0.006 * height)
    return all(
        o["ctrl_type"] == last["ctrl_type"]
        and abs(o["box"][0] - last["box"][0]) <= tol
        and abs(o["box"][2] - last["box"][2]) <= tol
        for o in current
    )


def _already_listed(title: str, options: list[dict], groups: list[dict], screen: dict) -> bool:
    """A stretch at an unknown place that repeats a listed group adds nothing; one of another title is a twin."""
    if not screen["segment"]:
        return False
    names = {normalize_choice_label(o["label"]) for o in options}
    return any(
        names <= {normalize_choice_label(o["label"]) for o in g["options"]}
        and (not title or fold_choice_label(title) == fold_choice_label(g["title"]))
        for g in groups
    )


def _group_segment(
    stitched: list[dict[str, Any]], width: int, height: int, groups: list[dict[str, Any]],
    page: list[dict[str, Any]], screen_items: list[list[dict[str, Any]]],
) -> None:
    options = [it for it in stitched if it["item_type"] == "option"]
    if not options:
        return

    opt_hs = [float(o["label_box"][3] - o["label_box"][1]) for o in options if o.get("label_box")]
    med_opt_h = float(median(opt_hs)) if opt_hs else max(20.0, 0.025 * height)
    row_gaps = [
        options[i]["y_page"] - options[i - 1]["y_page"]
        for i in range(1, len(options))
        if options[i]["y_page"] - options[i - 1]["y_page"] > 8.0
    ]
    med_row_gap = float(median(row_gaps)) if row_gaps else max(40.0, 0.05 * height)
    ctrl_col_x = float(median(o["x_left"] for o in options))

    # Score text items as group headings using measured visual signals.
    heading_idxs: list[int] = []
    for idx, it in enumerate(stitched):
        if it["item_type"] != "text":
            continue
        if it.get("clipped"):
            continue  # only seen clipped right under a pinned bar (garbled OCR line)
        lbl_str = str(it.get("label") or "")
        if len(lbl_str) > 48 or it.get("text_h", 0.0) > (3.6 if it.get("bold") and it.get("rule") else 2.2) * med_opt_h:
            continue  # multi-line promotional description, not a group heading
        # a bold line or a line paired with a rule text ("Tuỳ chọn", "Chọn 1") is rarely a fragment: its OCR box
        # may come out a few px shorter than a checkbox's square label_box (run cd13fd68 / 169974ef: "Ghi chú
        # thêm" read 32-35 px high against a 46 px checkbox med_opt_h; its checkboxes joined the radio group above)
        min_h = (0.65 if (it.get("bold") or it.get("rule")) else 0.82) * med_opt_h
        if it.get("text_h", 0.0) < min_h or it["x_left"] > 0.35 * width:
            continue  # fragment or right-aligned badge, not a left-aligned group heading
        # Must be followed closely by an option row before the next heading candidate.
        next_opt = next((stitched[j] for j in range(idx + 1, len(stitched)) if stitched[j]["item_type"] == "option"), None)
        if next_opt is None:
            continue
        dist_to_opt = next_opt["y_page"] - it["y_page"]
        if dist_to_opt > max(2.6 * med_row_gap, 0.18 * height):
            continue  # e.g. dish title at top of page separated from options by image & description

        score = 0.0
        if it.get("bold"):
            score += 2.0
        if it.get("text_h", 0.0) >= 1.15 * med_opt_h:
            score += 1.5
        if it["x_left"] <= ctrl_col_x + 0.04 * width:
            score += 1.0
        if it.get("rule"):
            score += 1.5
        if it.get("names_box"):
            if next_opt["ctrl_type"] in ("radio", "chip"):
                continue  # the box is its content; only a switch or tick box can stand in for the box (L-281)
            score += 1.5
        if idx > 0 and (it["y_page"] - stitched[idx - 1]["y_page"]) >= 1.35 * med_row_gap:
            score += 0.75

        if score >= 2.0:
            heading_idxs.append(idx)

    heading_idxs = _settle_twin_headings(stitched, heading_idxs, max(20.0, 0.018 * height))

    first = min(i for o in options for i, _ in o["screen_refs"])
    continuation = (
        not heading_idxs and first > 0 and page[first]["shift"] is None
        and bool(groups) and any(r["group_idx"] == len(groups) - 1 for r in page[first - 1]["rows"])
        and _continues_group(screen_items[first - 1], options, groups[-1], height)
    )

    def _emit_group(title_raw: str, rule_raw: str, grp_opts: list[dict[str, Any]]) -> None:
        if not grp_opts:
            return
        clean_title, had_mark = _split_mark(title_raw)
        if clean_title and title_is_option_text(clean_title, grp_opts):
            clean_title = ""
        rule = rule_raw or ("required" if had_mark else "")
        ctrl_kinds = [o["ctrl_type"] for o in grp_opts]
        kind = "chip" if all(k == "chip" for k in ctrl_kinds) else (
            "checkbox" if ctrl_kinds.count("checkbox") >= ctrl_kinds.count("radio") else "radio"
        )
        opts_out: list[dict[str, Any]] = []
        seen_norms: set[str] = set()
        g_idx = len(groups) - 1 if continuation else len(groups)
        for o in grp_opts:
            nl = o["norm"]
            if not o["label"] or nl in seen_norms:
                continue
            seen_norms.add(nl)
            entry: dict[str, Any] = {"label": o["label"]}
            if o.get("selected"):
                entry["selected"] = True
            detail = [d for d in (o.get("detail") or "", "already selected" if o.get("selected") else "") if d]
            if detail:
                entry["detail"] = ", ".join(detail)
            if o.get("unavailable"):
                entry["unavailable"] = True
                if o.get("name"):
                    entry["name"] = o["name"]
            opts_out.append(entry)
            for s_idx, y_scr in o.get("screen_refs") or []:
                page[s_idx]["rows"].append(
                    {
                        "label": o["label"],
                        "label_fold": o["fold"],
                        "y": y_scr,
                        "group_idx": g_idx,
                        "unavailable": bool(o.get("unavailable")),
                    }
                )
        if not opts_out or (not continuation and _already_listed(clean_title, opts_out, groups, page[first])):
            return
        if continuation:
            existing = {normalize_choice_label(o["label"]) for o in groups[-1]["options"]}
            groups[-1]["options"].extend(o for o in opts_out if normalize_choice_label(o["label"]) not in existing)
            return
        multi, max_sel = _multi(kind, opts_out, rule)
        groups.append(
            {
                "title": clean_title,
                "rule": rule,
                "multi_select": multi,
                "max_select": max_sel,
                "options": opts_out,
                "required": title_raw.rstrip().endswith("*"),
            }
        )

    if not heading_idxs:
        _emit_group("", "", options)
    else:
        # Any options before the very first heading belong to a headerless top group.
        leading = [it for it in stitched[: heading_idxs[0]] if it["item_type"] == "option"]
        if leading:
            _emit_group("", "", leading)
        for hi, start_idx in enumerate(heading_idxs):
            end_idx = heading_idxs[hi + 1] if hi + 1 < len(heading_idxs) else len(stitched)
            head_it = stitched[start_idx]
            slice_opts = [it for it in stitched[start_idx + 1 : end_idx] if it["item_type"] == "option"]
            _emit_group(head_it["label"], head_it.get("rule") or "", slice_opts)
