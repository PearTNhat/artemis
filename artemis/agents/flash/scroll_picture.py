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

"""How far the page moved between two screens, measured on the pictures (L-297).

OCR reads the same row in two ways often enough that names alone cannot tell "the page stood still" from
"nothing is shared". The drawing does not change with the reading, so it places the screens; the names decide
only where the drawing is unclear. ``None`` means nobody knows: such a screen is never glued on by a guess.

Groups drawn alike ("Cup 2", "Cup 3") fit each other perfectly in the wrong place, so the direction and the
length of the drag say which fit is the real one: a held drag carries the page as far as the finger.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from artemis.agents.flash.probe_shots import load_screenshot

_COMPARED_W = 320
_BODY = (0.13, 0.84)  # of the height: without the status bar, a title bar and a bottom action bar
_NUDGE = 0.022  # of the height: how far a page may settle against the swipe
_STILL = 0.0045  # of the height: a move this short is a page that did not move
_STILL_ROWS = 0.8  # share of the drawn rows that stayed: the page stood still, whatever moves inside it
_CLEAR, _CLEAR_LEAD = 0.6, 0.2  # the drawing alone decides
_HINT, _HINT_LEAD = 0.4, 0.1  # with names that agree; without them, a contradiction
_SAME_MOVE = 0.006  # of the height
_SLOP = 0.06  # of the height: what a page may lag behind the finger
_MIN_BAND = 0.18  # of the height: a shorter moving part is an animation, not a page


def _strokes(shot: Any) -> np.ndarray | None:
    """Horizontal strokes of the page body: text and boxes, whatever the background or the brightness."""
    from PIL import Image

    image = shot if isinstance(shot, Image.Image) else load_screenshot(shot)
    if image is None:
        return None
    size = (_COMPARED_W, round(image.height * _COMPARED_W / image.width))
    drawn = np.asarray(image.convert("L").resize(size, Image.Resampling.BOX), dtype=np.float32)
    top, bottom = (int(v * size[1]) for v in _BODY)
    return np.abs(np.diff(drawn, axis=0))[top:bottom, : int(_COMPARED_W * 0.97)]


def _moving_part(a: np.ndarray, b: np.ndarray, full: float) -> tuple[int, int] | None:
    """The first and the last row that changed; ``None`` when the page stood still."""
    drawn = np.maximum(a.mean(axis=1), b.mean(axis=1))
    changed = np.abs(a - b).mean(axis=1) > np.maximum(0.35 * drawn, 0.4)
    inked = drawn > 0.4
    if not (changed & inked).any() or (inked & ~changed).sum() >= _STILL_ROWS * inked.sum():
        return None
    rows = np.flatnonzero(changed & inked)
    first, last = int(rows[0]), int(rows[-1]) + 1
    if last - first < _MIN_BAND * full:
        return 0, len(a)
    return first, last


def _best_moves(
    a: np.ndarray, b: np.ndarray, full: float, way: str | None, finger: float | None
) -> tuple[int, float, float]:
    """``(rows, fit, fit of the runner-up)``; positive when the page went on toward its bottom.
    ``finger``: rows the held drag covered."""
    n = len(a)
    reach, nudge = int(n * 0.9), round(_NUDGE * full)
    lo = -nudge if way == "down" else -reach
    hi = nudge if way == "up" else reach
    fits = []
    for d in range(lo, hi + 1):
        x, y = (a[d:], b[: n - d]) if d >= 0 else (a[: n + d], b[-d:])
        norm = float(np.sqrt(float((x * x).sum()) * float((y * y).sum())))
        fits.append((float((x * y).sum()) / norm if norm > 0 else 0.0, d))
    fit, move = max(fits)
    if finger:
        sign = -1 if way == "up" else 1
        followed = [(f, d) for f, d in fits if finger - _SLOP * full <= sign * d <= finger + 0.01 * full]
        if followed and max(followed)[0] >= max(_CLEAR, fit - _CLEAR_LEAD):
            fit, move = max(followed)
            fits = followed  # the other fits are rows drawn alike elsewhere
    return move, fit, max((f for f, d in fits if abs(d - move) > 6), default=0.0)


def _drawn_alike(a: np.ndarray, b: np.ndarray, full: float, way: str | None, finger: float) -> bool:
    """The page looks the same but fits even better where the finger took it: it moved one whole group on."""
    moved, fit, _ = _best_moves(a, b, full, way, finger)
    here = float((a * b).sum()) / max(1e-6, float(np.sqrt(float((a * a).sum()) * float((b * b).sum()))))
    return abs(moved) >= finger - _SLOP * full and fit > here


def _within(els: Any, top: float, bottom: float) -> list[Any]:
    return [e for e in els or [] if isinstance(e, dict) and e.get("bounds") and top <= (e["bounds"][1] + e["bounds"][3]) / 2 <= bottom]


def _named_moves(before: Any, after: Any, height: int, way: str | None) -> tuple[list[float], float | None]:
    """The moves the names suggest, and the one they are sure enough of to stand alone."""
    from artemis.agents.flash.form_stitcher import pair_scroll_shift
    from artemis.agents.flash.scroll_anchor import drop_pinned, pinned_keys, scroll_shift

    keys = pinned_keys([before, after], height)
    a, b = drop_pinned(before, keys, height), drop_pinned(after, keys, height)
    sign = -1 if way == "up" else 1  # it only reads a page that goes down
    paired = pair_scroll_shift(b, a, height) if way == "up" else pair_scroll_shift(a, b, height)
    moved, _ = scroll_shift(before, after, height)
    moves = [sign * paired[0]] if paired else []
    if moved is not None:
        moves.append(moved)
    return moves, sign * paired[0] if paired and paired[1] >= 3 else None


def page_move(
    before: Any, after: Any, before_shot: Any, after_shot: Any, height: int, way: str | None, finger: float | None = None
) -> float | None:
    """Pixels the page moved toward its bottom (negative: toward its top), ``None`` when unknown.

    ``way``: the direction the system swiped, ``None`` when several swipes lie between the two screens.
    ``finger``: how many pixels of the screen that drag covered, when it was held to its end."""
    a, b = _strokes(before_shot), _strokes(after_shot)
    if a is None or b is None or a.shape != b.shape:
        return None
    full = len(a) / (_BODY[1] - _BODY[0])
    if a.mean() > 0.05 and b.mean() > 0.05:
        part = _moving_part(a, b, full)
        if part is None and not (finger and _drawn_alike(a, b, full, way, finger * full / height)):
            return 0.0
        first, last = part or (0, len(a))
        if last - first < len(a):  # a header that takes a third of the screen stands still, the page under it does not
            top = int(_BODY[0] * full)
            before, after = (_within(els, (top + first) * height / full, (top + last) * height / full) for els in (before, after))
        rows, fit, second = _best_moves(a[first:last], b[first:last], full, way, finger and finger * full / height)
    else:
        rows, fit, second = 0, 0.0, 0.0
    move = 0.0 if abs(rows) <= _STILL * full else rows * height / full
    if fit >= _CLEAR and fit - second >= _CLEAR_LEAD:
        return move
    named, sure = _named_moves(before, after, height, way)
    if fit >= _HINT and any(abs(m - move) <= _SAME_MOVE * height for m in named):
        return move
    if fit >= _HINT and fit - second >= _HINT_LEAD:
        return None
    return sure


@dataclass
class Place:
    """Where a screen sits on the page: ``y`` compares only within one ``stretch``."""

    stretch: int
    y: float
    els: Any = None
    shot: Any = None


class PageTrack:
    """Follows the device over the page, so every screen read gets its place whatever the order of the swipes."""

    def __init__(self, els: Any, shot: Any, height: int):
        self.height = height
        self.stretches = 1
        self.here = Place(0, 0.0, els, shot)
        self.pictured = load_screenshot(shot) is not None

    def follow(self, els: Any, shot: Any, way: str, finger: float | None = None) -> float | None:
        """The device was swiped ``way`` and shows ``els`` now."""
        self.pictured = self.pictured and load_screenshot(shot) is not None
        move = page_move(self.here.els, els, self.here.shot, shot, self.height, way, finger) if self.pictured else None
        if move is None:
            self.here = Place(self.stretches, 0.0, els, shot)
            self.stretches += 1
        else:
            self.here = Place(self.here.stretch, self.here.y + move, els, shot)
        return move

    def join(self, known: Place, lost: list[Place]) -> bool:
        """Ties the stretch the device is on to ``known`` when the two screens share a part of the page."""
        here = self.here
        if here.stretch == known.stretch:
            return True
        for way in ("down", "up"):
            move = page_move(known.els, here.els, known.shot, here.shot, self.height, way)
            if move is not None:
                shift, old = known.y + move - here.y, here.stretch
                for place in {id(p): p for p in (*lost, here)}.values():
                    if place.stretch == old:
                        place.stretch, place.y = known.stretch, place.y + shift
                return True
        return False

    def at_start(self) -> bool:
        return self.here.stretch == 0 and abs(self.here.y) <= _NUDGE * self.height

    def same_place(self, a: Place, b: Place) -> bool:
        return a.stretch == b.stretch and abs(a.y - b.y) <= _SAME_MOVE * self.height


def page_order(places: list[Place]) -> tuple[list[int], list[float | None]]:
    """The screens from the top of the page down, and the move from each to the next (``None`` across a hole)."""
    order = sorted(range(len(places)), key=lambda i: (places[i].stretch, places[i].y))
    ordered = [places[i] for i in order]
    return order, [b.y - a.y if a.stretch == b.stretch else None for a, b in zip(ordered, ordered[1:])]
