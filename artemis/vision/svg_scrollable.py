"""Is there unseen content below? Static guess from the SVG element list (no phone XML, no swipe).

The SVG runtime has no accessibility ``scrollable`` flag, so every check that reads
``state.screen_scrollable`` was silently off (L-135). This guesses it from what the screenshot shows:
content cut by the bottom edge of the scroll band, by a pinned bottom bar or by the nav bar means the
page goes on below. ``True`` = seen evidence; ``None`` = no evidence either way. Never ``False``: a page
that fits looks the same as a page scrolled to a clean row boundary.
"""

from __future__ import annotations

from typing import Any

from artemis.vision.svg_swipe import PINNED_MIN_W, PINNED_ZONE, _bounds, scroll_band

_CUT_ROW_TOP = 0.93  # a row cut by the nav bar starts this low
_TAB_ROW_TOP = 0.82  # bottom tab-bar labels sit below this
_CANVAS_AREA = 0.2  # an image this share of the screen is a canvas, not a thumbnail
_TAB_ICON_H = 0.07  # tab icon + padding above its label
_CONTENT_KINDS = {"text", "image", "block", "outline", "card", "badge", "tile", "checkbox", "radio", "switch", "icon"}


def _state(el: dict[str, Any]) -> set[str]:
    return set(str(el.get("data_state") or el.get("state") or "").split())


def _bottom_tab_bar_top(elements: list[dict[str, Any]], width: int, height: int) -> int | None:
    """Top of a bottom navigation bar, or None: the last row on screen, >= 3 short labels spread
    evenly across the width, each with its icon right above it (or merged into it by OCR). Its items
    end at the nav bar like cut content does, but the bar is pinned."""
    labels, icons = [], []
    for el in elements:
        b = _bounds(el)
        if not b or b[1] < height * (_TAB_ROW_TOP - _TAB_ICON_H):
            continue
        kind = str(el.get("data_kind") or el.get("kind") or "")
        if kind == "icon" or (kind in ("block", "image", "text") and not str(el.get("text") or "").strip()):
            icons.append(b)
        elif kind == "text" and b[1] >= height * _TAB_ROW_TOP and (b[3] - b[1]) <= height * 0.09:
            labels.append(b)

    def has_icon(lb: tuple[int, int, int, int]) -> bool:
        if lb[3] - lb[1] >= height * 0.06:  # icon and label read as one box
            return True
        cx = (lb[0] + lb[2]) / 2
        return any(i[0] - width * 0.03 <= cx <= i[2] + width * 0.03 and lb[1] - height * _TAB_ICON_H <= i[3] <= lb[1] + height * 0.01
                   for i in icons)

    for b in labels:
        row = sorted((o for o in labels if abs((o[1] + o[3]) / 2 - (b[1] + b[3]) / 2) <= height * 0.04), key=lambda o: o[0])
        if len(row) < 3 or max(o[2] for o in row) - min(o[0] for o in row) < width * 0.6:
            continue
        if any(o[1] > max(x[3] for x in row) for o in labels):  # a tab bar is the last row
            continue
        if sum(has_icon(o) for o in row) < len(row) - 1:  # OCR may drop one icon
            continue
        return int(min(o[1] for o in row))
    return None


def svg_scrollable(elements: list[dict[str, Any]] | None, width: int, height: int) -> bool | None:
    """``True`` when content is visibly cut at the bottom of the scrollable band, else ``None``."""
    if not elements or not width or not height:
        return None
    _top, band_bottom = scroll_band(elements, width, height)
    tab_top = _bottom_tab_bar_top(elements, width, height)
    if tab_top is not None:
        band_bottom = min(band_bottom, int(tab_top - height * 0.01))
    for el in elements:
        if not isinstance(el, dict):
            continue
        kind = str(el.get("data_kind") or el.get("kind") or "")
        if kind not in _CONTENT_KINDS:
            continue
        b = _bounds(el)
        if not b:
            continue
        l, t, r, btm = b
        pinned = t >= height * PINNED_ZONE and (r - l) >= width * PINNED_MIN_W
        # the tab icons sit just above their labels
        if pinned or (tab_top is not None and t >= tab_top - height * _TAB_ICON_H):  # part of a pinned bar, not page content
            continue
        # a content row drawn under the nav bar / gesture handle: the page runs on behind it. Only rows
        # whose top is already in the bar area (cut rows); a pinned bar or a sheet drawn above the bar
        # starts higher. Icons there are often the system nav keys, not content.
        if "under-nav-bar" in _state(el) and kind != "icon" and t >= height * _CUT_ROW_TOP:
            return True
        # crosses the bottom of the band: cut by a pinned bar or by the nav bar. A full-width box that
        # runs to the bottom is a sheet / panel holding the bar, not a cut row.
        if (r - l) >= width * 0.9 and (btm - t) >= height * 0.25:
            continue
        if t < band_bottom - height * 0.01 and btm > band_bottom + height * 0.01:
            return True
    return None


def has_large_canvas(elements: list[dict[str, Any]] | None, width: int, height: int) -> bool:
    """A big picture area (map, canvas, video, wallpaper) where a probing swipe would move the
    picture itself (a map pin, a launcher page) instead of scrolling a page."""
    for el in elements or []:
        if not isinstance(el, dict) or str(el.get("data_kind") or el.get("kind") or "") != "image":
            continue
        b = _bounds(el)
        if b and (b[2] - b[0]) * (b[3] - b[1]) >= _CANVAS_AREA * width * height:
            return True
    return False
