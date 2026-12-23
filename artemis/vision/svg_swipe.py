"""Obstacle-aware scroll swipes for SVG observation (no accessibility tree).

The XML path (``safe_swipe_in_norm``, ``_keep_vertical_swipe_above_keyboard``) reads the tree to keep
a scroll off the keyboard and off pinned bars; with screenshot-only observation that tree is gone,
so a swipe crossed the keyboard (glide typing) or started on a pinned bottom bar and did not scroll.
Here the obstacles come from what is left:

* the soft keyboard: its top edge from ``dumpsys window InputMethod`` (read when the screen is
  observed, :func:`keyboard_top`), never from the UI tree;
* pinned bars: wide elements of the SVG list sitting at the bottom of the screen (Sticky Bottom CTA /
  Primary Action Bar, bottom navigation, a chat input bar). The scrollable area is what lies above;
* small controls (floating buttons, icons): the swipe neither starts nor ends on one.

App-agnostic: geometry only, no text. Pure functions except :func:`keyboard_top`.
"""

from __future__ import annotations

import re
from typing import Any

_TOUCHABLE_RE = re.compile(r"touchable region=SkRegion\(((?:\(\d+,\d+,\d+,\d+\))+)\)")
_RECT_RE = re.compile(r"\((\d+),(\d+),(\d+),(\d+)\)")

# Fractions of the screen height / width.
TOP_BAR = 0.15  # status bar + app bar: never start a vertical scroll up there
NAV_BAR = 0.94  # gesture/nav bar below this
MIN_BAND = 0.35  # a pinned-bar cut may not leave less than this to scroll in
MIN_KB_BAND = 0.08  # above the keyboard, at least this much is needed
KB_STRIP = 0.12  # a row of elements touching the keyboard top within this height is the app's keyboard accessory
PINNED_ZONE = 0.70  # a pinned bar starts below this
PINNED_MIN_W = 0.5
SMALL_W, SMALL_H = 0.3, 0.12
TRAVEL = 0.6  # a scroll moves 60% of the band (40% stays visible as an anchor)
MIN_TRAVEL = 0.25
MIN_ROWS = 3  # fewer texts than this in the band: a picture, a video, a canvas; nothing to keep in sight

#: A page swipe that stops where the finger stops. A lift in motion lost every row of the screen before in 63 of 283
#: recorded scrolls, this drag in none of 6 (L-263).
HELD_DRAG = {"max_span_norm": 450, "duration": 700, "hold_ms": 150}


def parse_keyboard_top(input_method_dump: str, window_dump: str, height: int) -> int | None:
    """Top edge (px) of the soft keyboard, or None when it is hidden or cannot be read."""
    if "mInputShown=true" not in (input_method_dump or ""):
        return None
    m = _TOUCHABLE_RE.search(window_dump or "")
    if not m:
        return None
    rects = [tuple(int(v) for v in r) for r in _RECT_RE.findall(m.group(1))]
    # The region can list a small floating piece first (a keyboard popup / clipboard bubble at (16,334,128,446)
    # over a Chrome form, 2026-12-14): its top is not the keyboard's. The keyboard is the widest piece.
    widest = max(r[2] - r[0] for r in rects)
    top = min(r[1] for r in rects if r[2] - r[0] >= 0.8 * widest)
    return top if 0 < top < height else None


async def keyboard_top(controller: Any, height: int) -> int | None:
    """Keyboard top edge via ``dumpsys`` (two short shell calls, ~50 ms); None if hidden/unknown."""
    driver = getattr(controller, "_driver", None)
    if driver is None or not hasattr(driver, "execute_shell"):
        return None
    try:
        ime = await driver.execute_shell("dumpsys input_method | grep -m1 mInputShown", timeout_seconds=3.0)
        if "mInputShown=true" not in str(ime or ""):
            return None
        win = await driver.execute_shell(
            "dumpsys window InputMethod | grep -m1 'touchable region'", timeout_seconds=3.0
        )
    except Exception:  # pylint: disable=broad-exception-caught
        return None
    return parse_keyboard_top(str(ime), str(win), height)


def _bounds(el: dict[str, Any]) -> tuple[int, int, int, int] | None:
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        try:
            return int(b[0]), int(b[1]), int(b[2]), int(b[3])
        except (TypeError, ValueError):
            return None
    return None


def scroll_band(
    elements: list[dict[str, Any]] | None,
    width: int,
    height: int,
    kb_top: int | None = None,
    container: tuple[int, int, int, int] | None = None,
) -> tuple[int, int]:
    """Vertical band ``(top, bottom)`` in px where a scroll can run: below the app bar, above the
    keyboard, the nav bar and any pinned bottom bar, inside ``container`` when given."""
    top = int(height * TOP_BAR)
    bottom = int(height * NAV_BAR)
    if container:
        top = max(top, container[1])
        bottom = min(bottom, container[3])
    if kb_top:
        kb_bottom = kb_top - int(height * 0.02)
        # an app's keyboard accessory (Chrome's autofill bar: saved e-mail chip, key / card icons) is drawn by
        # the app right on top of the keyboard and moves with it; dumpsys gives only the keyboard's own top.
        # A swipe started there scrolled that bar instead of the page (run eff188b1, turn 11).
        strip = [b for b in (_bounds(el) for el in elements or []) if b and b[3] <= kb_top + int(height * 0.02)
                 and ((b[1] >= kb_top - int(height * KB_STRIP) and b[3] >= kb_top - int(height * 0.03))  # touches it
                      or (b[0] <= 0.02 * width and b[2] >= 0.98 * width  # or an edge-to-edge bar (<= 15% tall) near it
                          and b[3] >= kb_top - int(height * 0.15) and b[3] - b[1] <= int(height * 0.15)))]
        if strip:
            kb_bottom = min(kb_bottom, min(b[1] for b in strip) - int(height * 0.02))
        if kb_bottom - top >= int(height * MIN_KB_BAND):
            bottom = min(bottom, kb_bottom)
    for el in elements or []:
        b = _bounds(el)
        if not b:
            continue
        l, t, r, btm = b
        if t < height * PINNED_ZONE or (r - l) < width * PINNED_MIN_W or t >= bottom:
            continue
        cut = t - int(height * 0.02)
        if cut - top >= int(height * MIN_BAND):
            bottom = min(bottom, cut)
    return top, bottom


def _crosses(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    """``a`` overlaps ``b`` (a real part of ``a``, not a touching edge) without containing it or lying inside
    it: drawn over it. A badge whose edge meets a floating button 2 px deep does not count (run 17c78cf3)."""
    iw, ih = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if iw <= 0 or ih <= 0 or iw * ih < 0.15 * max(1, (a[2] - a[0]) * (a[3] - a[1])):
        return False
    inside = a[0] >= b[0] and a[1] >= b[1] and a[2] <= b[2] and a[3] <= b[3]
    holds = b[0] >= a[0] and b[1] >= a[1] and b[2] <= a[2] and b[3] <= a[3]
    return not inside and not holds


def _floating(b: tuple[int, int, int, int], elements: list[dict[str, Any]], height: int) -> bool:
    """A short button drawn across other elements (a floating pill over two cards, run 17c78cf3 "GrabMore"):
    wider than a small control, but a touch on it, or right next to it, is caught by the button."""
    if (b[3] - b[1]) >= height * SMALL_H:
        return False
    return sum(1 for o in elements if (ob := _bounds(o)) and ob != b and _crosses(b, ob)) >= 2


def _rows(elements: list[dict[str, Any]] | None, top: int, bottom: int) -> list[tuple[int, int]]:
    """``(top, bottom)`` of the texts that lie whole in the band."""
    return [(b[1], b[3]) for el in elements or [] if str(el.get("text") or "").strip() and not el.get("is_hint")
            and (b := _bounds(el)) and top <= b[1] and b[3] <= bottom]


def has_rows(elements: list[dict[str, Any]] | None, width: int, height: int, kb_top: int | None = None) -> bool:
    return len(_rows(elements, *scroll_band(elements, width, height, kb_top))) >= MIN_ROWS


def _on_small_control(x: int, y: int, elements: list[dict[str, Any]] | None, width: int, height: int) -> bool:
    for el in elements or []:
        b = _bounds(el)
        if not b:
            continue
        l, t, r, btm = b
        if (r - l) < width * SMALL_W and (btm - t) < height * SMALL_H and l <= x <= r and t <= y <= btm:
            return True
    return False


def _on_floating(x: int, y: int, elements: list[dict[str, Any]] | None, height: int) -> bool:
    """On (or within a finger's width of) a button drawn over the list."""
    els = elements or []
    pad = int(height * 0.02)
    for el in els:
        b = _bounds(el)
        if b and b[0] - pad <= x <= b[2] + pad and b[1] - pad <= y <= b[3] + pad and _floating(b, els, height):
            return True
    return False


def safe_swipe(
    finger_direction: str,
    elements: list[dict[str, Any]] | None,
    width: int,
    height: int,
    kb_top: int | None = None,
    container: tuple[int, int, int, int] | None = None,
    avoid_x: int | None = None,
    max_span_norm: int | float | None = None,
    travel: float | None = None,
    retry: bool = False,
    still_zones: list[tuple[int, int, int, int]] | None = None,
) -> tuple[int, int, int, int] | None:
    """Start/end px of a scroll swipe that stays off the keyboard, pinned bars and small controls.

    ``finger_direction`` is the finger movement ('up' scrolls the page down). None for an unknown
    direction (the caller keeps its own computation). ``max_span_norm`` caps a vertical swipe at that
    many thousandths of the screen height (a form probe scrolls in short steps so no group header is
    skipped). ``travel`` (fraction of the band, at most 0.85) replaces the default 60% for a caller that
    relocalizes the landing itself and needs no anchor left on screen (the form applier's long strides).
    ``retry``: the first swipe did not move the page (something at its start caught the touch): start from the
    middle of the band with a shorter stroke, away from the bottom where floating buttons and bars sit (L-201).
    ``still_zones``: boxes seen standing still while the page scrolled (drawn over the list, L-201): no touch-down.

    Only the touch-down point matters: Android gives the drag to the list as soon as the finger moves, whatever
    control lies under it inside the list (a card, a carousel, a button); only a control drawn over the list
    from outside it keeps the drag. Checked on the phone: a start on the "Món ngon phải thử" carousel scrolled
    the Grab shop page, a start next to the floating "GrabMore" pill did not. So the end point is free, and a
    clear start is preferred, with floating buttons and still zones never used.
    """
    d = str(finger_direction or "").strip().lower()
    top, bottom = scroll_band(elements, width, height, kb_top, container)
    left = container[0] if container else 0
    right = container[2] if container else width
    band = max(1, bottom - top)
    if d in ("up", "down"):
        frac = TRAVEL if not travel else max(0.1, min(0.85, float(travel)))
        rows = [] if travel else _rows(elements, top, bottom)
        travel = int(band * frac)
        if len(rows) >= MIN_ROWS:  # the last row the page moves away from stays in the band
            way = max(r[0] for r in rows) - top if d == "up" else bottom - min(r[1] for r in rows)
            travel = min(travel, max(int(band * MIN_TRAVEL), way))
        if max_span_norm:
            travel = min(travel, int(height * float(max_span_norm) / 1000))
        low = bottom - int(band * 0.12)  # start of a finger-up swipe, near the band bottom
        if retry:
            travel = min(travel, int(band * 0.4))
            low = top + int(band * 0.7)
        high = low - travel
        # the touch-down height, then others further into the band when a button floats over every column there
        shifts = [0, int(band * 0.15), int(band * 0.3)]
        starts = [low - s for s in shifts] if d == "up" else [high + s for s in shifts]

        def stroke(y: int) -> int:
            return max(top, y - travel) if d == "up" else min(bottom, y + travel)

        xs = [0.5, 0.35, 0.65, 0.2, 0.8]
        if avoid_x is not None:
            xs.sort(key=lambda f: -abs(left + (right - left) * f - avoid_x))
        pad = int(height * 0.02)
        zones = [z for z in still_zones or () if len(z) == 4]

        def blocked(x: int, y: int) -> bool:  # never: a floating button or a still zone under the touch-down point
            if any(z[0] - pad <= x <= z[2] + pad and z[1] - pad <= y <= z[3] + pad for z in zones):
                return True
            return _on_floating(x, y, elements, height)

        columns = [int(left + (right - left) * f) for f in xs]
        for y in starts:
            clear = [x for x in columns if not blocked(x, y)]
            if clear:
                # best: nothing small under the finger; a control inside the list still scrolls the list
                x = next((x for x in clear if not _on_small_control(x, y, elements, width, height)), clear[0])
                return x, y, x, stroke(y)
        return columns[0], starts[0], columns[0], stroke(starts[0])
    if d in ("left", "right"):
        span = right - left
        x_hi = right - int(span * 0.15)
        x_lo = left + int(span * 0.15)
        x1, x2 = (x_hi, x_lo) if d == "left" else (x_lo, x_hi)
        y_mid = (container[1] + container[3]) // 2 if container else (top + bottom) // 2
        y_mid = max(top, min(bottom, y_mid))
        free = [y for dy in (0, -int(band * 0.15), int(band * 0.15)) if not _on_floating(x1, y := y_mid + dy, elements, height)]
        y = next((y for y in free if not _on_small_control(x1, y, elements, width, height)), (free or [y_mid])[0])
        return x1, y, x2, y
    return None


def slider_drag(bounds: list[int] | tuple[int, ...], current: str | None, to_percent: float) -> tuple[int, int, int, int]:
    """Pixel drag (x1, y1, x2, y2) that sets a horizontal slider to ``to_percent``.

    ``bounds`` = the slider's track box (SVG ``data-kind="slider"``), ``current`` = its ``data-state``
    ("53%") when known. The drag starts on the knob (current value) and ends on the wanted point of the
    track, so the model never converts screen pixels to 0-1000 coordinates (run 4f1308ab: pixel x=420
    sent as 420 per mille, two drags landed on the wrong spot)."""
    x1, y1, x2, y2 = (int(v) for v in bounds)
    cy = (y1 + y2) // 2
    p = max(0.0, min(100.0, float(to_percent))) / 100.0
    dest = round(x1 + p * (x2 - x1))
    try:
        cur = float(str(current or "").strip().rstrip("%")) / 100.0
        start = round(x1 + max(0.0, min(1.0, cur)) * (x2 - x1))
    except ValueError:
        start = dest  # unknown knob: press on the wanted point (the knob jumps there) and hold
    if start == dest:
        start = dest + (6 if dest < x2 - 6 else -6)
    return start, cy, dest, cy
