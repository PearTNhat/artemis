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

"""Scroll anchors: measure how far a page moved between two screens (L-167).

Pure functions over element lists (``text`` + ``bounds``). A text that sits once on
each of two consecutive screens is an anchor: its vertical offset is the scroll shift.

- ``scroll_shift``: median offset of the anchors and how many agree. No anchor at
  all after a real swipe means the swipe overshot: rows between the two screens
  were never seen.
- ``pinned_keys``: texts that stay at the same height while the anchors moved a
  lot: a collapsing toolbar title, a sticky bar. Their pixel bounds jitter by a
  few px between screenshots (SVG mode), so exact ``(text, bounds)`` equality
  misses them.
- ``title_is_option_text``: a "group title" that is only its own option's label
  with a badge read first ("Đã hếtTrân Châu Phô Mai" over "Trân Châu Phô Mai Đã hết").
"""

from __future__ import annotations

import re
from statistics import median
from typing import Any

from artemis.agents.flash.user_choice import normalize_choice_label

# Icon placeholders ("(close icon)") and bare prices repeat on every row: not anchors.
_ICON = re.compile(r"^\([^)]*\)$")
_NUMERIC = re.compile(r"^[\s+\-−.,\d%đ₫$€]*$")

# Pinned chrome lives in these bands (share of screen height).
_TOP_BAND = 0.30
_BOTTOM_BAND = 0.75


END_OF_PAGE = "end of the page reached"


def swipe_stood_still(summary: Any) -> bool:
    """The executor's report of a swipe says that the page did not move."""
    said = str(summary or "").lower()
    return any(s in said for s in ("no visible change", "did not move", END_OF_PAGE))


def _key(text: Any) -> str:
    return normalize_choice_label(str(text or ""))


def _pin_key(text: Any) -> str:
    """Pinned-chrome key: letters and digits only. OCR reads a pinned title's punctuation differently from
    one frame to the next ("MUA 1 MÓN MỚI - TẶNG 1 BE.." / "MUA 1 MÓN MỚI TẶNG 1 BE..", run fc0fc166): a
    frame that dropped the dash kept the bar as a group heading that took the rows under it."""
    return re.sub(r"[\W_]+", "", _key(text))


def _bounds(el: Any) -> tuple[int, int, int, int] | None:
    if not isinstance(el, dict):
        return None
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        try:
            return int(b[0]), int(b[1]), int(b[2]), int(b[3])
        except (TypeError, ValueError):
            return None
    return None


def _anchor_elements(els: Any) -> dict[str, dict]:
    """Elements whose text occurs exactly once on the screen, by that text."""
    counts: dict[str, int] = {}
    found: dict[str, dict] = {}
    for el in els or []:
        b = _bounds(el)
        k = _key(el.get("text") if isinstance(el, dict) else "")
        if b is None or len(k) < 3 or _ICON.match(k) or _NUMERIC.match(k):
            continue
        counts[k] = counts.get(k, 0) + 1
        found[k] = el
    return {k: el for k, el in found.items() if counts[k] == 1}


def _anchor_texts(els: Any) -> dict[str, float]:
    """Texts that occur exactly once on the screen, mapped to their vertical centre."""
    return {k: (b[1] + b[3]) / 2 for k, el in _anchor_elements(els).items() if (b := _bounds(el))}


_FRAMED_KINDS = frozenset({"outline", "block", "input", "chip", "button"})
_ROLE_WIDTH_RATIO = 1.3


def _kind_family(el: dict) -> str:
    kind = str(el.get("data_kind") or el.get("kind") or "")
    return "framed" if kind in _FRAMED_KINDS else ("text" if kind in ("", "text") else kind)


def same_role(a: dict, b: dict) -> bool:
    """Two elements with one text on two screens can be the same element. False only on evidence of two roles:
    plain text on one, a framed control on the other, and widths that differ (a section heading in the page,
    then the same words on a chip of a tab bar that got pinned, run f8fa4fee turn 8, L-238). A kind alone may
    flip between two readings of one element; its width does not change when the screen edge cuts it."""
    if {_kind_family(a), _kind_family(b)} != {"text", "framed"}:
        return True
    ba, bb = _bounds(a), _bounds(b)
    if ba is None or bb is None:
        return True
    wa, wb = ba[2] - ba[0], bb[2] - bb[0]
    return min(wa, wb) <= 0 or max(wa, wb) / min(wa, wb) <= _ROLE_WIDTH_RATIO


def shared_anchors(prev_els: Any, curr_els: Any) -> dict[str, tuple[float, float]]:
    """``text -> (y_prev, y_curr)`` for texts found once on each screen, on elements of the same role."""
    a, b = _anchor_elements(prev_els), _anchor_elements(curr_els)
    out = {}
    for k in a.keys() & b.keys():
        ba, bb = _bounds(a[k]), _bounds(b[k])
        if ba and bb and same_role(a[k], b[k]):
            out[k] = ((ba[1] + ba[3]) / 2, (bb[1] + bb[3]) / 2)
    return out


def scroll_shift(prev_els: Any, curr_els: Any, height: int) -> tuple[float | None, int]:
    """``(shift_px, n_agreeing)``: how far the content moved up from ``prev`` to ``curr``.

    Pinned texts (offset ~0) and moving texts both appear, so the shift is the median
    of the offsets that are clearly non-zero; ``(None, 0)`` when no text moved.
    """
    tol = max(6.0, 0.006 * height)
    dys = [ya - yb for ya, yb in shared_anchors(prev_els, curr_els).values()]
    moving = [d for d in dys if abs(d) > 3 * tol]
    if not moving:
        return None, 0
    m = median(moving)
    agree = sum(1 for d in moving if abs(d - m) <= 3 * tol)
    return m, agree


def _in_chrome_band(b: tuple[int, int, int, int], height: int) -> bool:
    return b[1] < height * _TOP_BAND or b[3] > height * _BOTTOM_BAND


def pinned_keys(screens: list[Any], height: int) -> set[str]:
    """Normalized texts that stayed put (within a few px) in the top/bottom band while
    the page under them scrolled, across every consecutive pair of ``screens``."""
    tol = max(6.0, 0.006 * height)
    keys: set[str] = set()
    for prev, curr in zip(screens, screens[1:]):
        shift, n = scroll_shift(prev, curr, height)
        if shift is None or n < 1 or abs(shift) < 0.05 * height:
            continue
        prev_pos: dict[str, list[float]] = {}
        for el in prev or []:
            b = _bounds(el)
            raw = _key(el.get("text") if isinstance(el, dict) else "")
            k = _pin_key(raw)
            # digits only: a price repeated on every row ("+7.000") lines up across two screens by chance
            if b is not None and len(k) >= 3 and not _ICON.match(raw) and not k.isdigit():
                prev_pos.setdefault(k, []).append((b[1] + b[3]) / 2)
        for el in curr or []:
            b = _bounds(el)
            k = _pin_key(el.get("text") if isinstance(el, dict) else "")
            if b is None or k not in prev_pos or not _in_chrome_band(b, height):
                continue
            yc = (b[1] + b[3]) / 2
            if any(abs(yc - py) <= tol for py in prev_pos[k]):
                keys.add(k)
    return keys


def is_pinned(el: Any, keys: set[str], height: int) -> bool:
    """``el`` is pinned chrome: its text is a pinned key, or starts with one (OCR glued the
    pinned title to the row scrolling under it: "<title>Trà Sữa Full Topping M")."""
    if not keys:
        return False
    b = _bounds(el)
    if b is None or not _in_chrome_band(b, height):
        return False
    k = _pin_key(el.get("text") if isinstance(el, dict) else "")
    if not k:
        return False
    return k in keys or any(len(p) >= 8 and k.startswith(p) for p in keys)


def drop_pinned(els: Any, keys: set[str], height: int) -> list[Any]:
    return [e for e in (els or []) if not is_pinned(e, keys, height)]


def title_is_option_text(title: Any, options: Any) -> bool:
    """The group title is one of its own options' labels with the words rotated: a row
    badge read before the label ("Đã hếtTrân Châu Phô Mai" / "Trân Châu Phô Mai Đã hết")."""
    t = "".join(_key(title).split())
    if len(t) < 4:
        return False
    for o in options or []:
        lab = "".join(_key(o.get("label") if isinstance(o, dict) else o).split())
        if lab and len(lab) == len(t) and t in lab + lab:
            return True
    return False


def own_scroll_step(args: Any, exec_result: Any) -> int:
    """+1 / -1 for a page scroll down / up the model made that moved the screen, else 0.

    Only a directional page scroll counts (the executor records ``swipe_debug`` for it): dragging a
    sheet's grab bar, a slider or a banner moved no page. The form probe undoes the counted scrolls,
    and undoing a sheet drag at the top of a page pulled Chrome into a reload that brought the
    closed promo sheet back (device_pages promo_form, run 5567b4ab, L-168)."""
    summary = str(getattr(exec_result, "text_summary", "") or "")
    moved = getattr(exec_result, "status", "") == "success" and "no visible change" not in summary.lower()
    page_scroll = bool((getattr(exec_result, "metadata", None) or {}).get("swipe_debug"))
    if not (moved and page_scroll):
        return 0
    return {"down": 1, "up": -1}.get(str((args or {}).get("direction") or ""), 0)


def same_scroll_position(a: Any, b: Any, height: int) -> bool:
    """Both screens show the page at the same scroll offset: at least 3 texts found once on each sit
    at the same height. Scrolling back stops here: one more pull at the top of a page reloads it."""
    shared = shared_anchors(a, b)
    pa = {k: ya for k, (ya, _) in shared.items()}
    pb = {k: yb for k, (_, yb) in shared.items()}
    common = shared.keys()
    tol = max(6.0, 0.006 * height)
    # pinned chrome (address bar, a pinned title, a sticky action bar) sits at the same height at every
    # offset: only texts in the middle of the screen tell the offset (run f45553c3 stopped 11 swipes
    # short of the top on three pinned texts, L-171)
    middle = [k for k in common if height * _TOP_BAND <= pa[k] <= height * _BOTTOM_BAND]
    return len(middle) >= 2 and all(abs(pa[k] - pb[k]) <= 3 * tol for k in common)
