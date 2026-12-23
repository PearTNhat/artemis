"""What lies behind a popup, found by comparing with the last screen that had none (L-262).

A backdrop darkens everything behind it by one factor and moves nothing, in a light app and in a dark one, where the
popup itself is dark too and one picture alone does not tell. Each element is judged by itself: a player's controls or
a floating button drawn over the backdrop can still be tapped.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

_SCALE = 4
_BLUR = (9, 9)
_STROKE = 12  # how much a stroke differs from what is around it, in grey levels
_FACTORS = (0.15, 0.88)
#: share of the old strokes / of the screen found again, darker by the factor. Recorded popups have 0.5 to 0.8; the
#: nearest other pair (the app drawer over a dimmed wallpaper) has 0.33
_STROKES_KEPT, _SCREEN_KEPT = 0.45, 0.4
_FOREIGN = 0.08


def _light(img_bytes: bytes) -> Any:
    img = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    if img is None or min(img.shape[:2]) < 40 * _SCALE:
        return None
    h, w = img.shape[:2]
    return cv2.resize(img, (w // _SCALE, h // _SCALE), interpolation=cv2.INTER_AREA).max(axis=2).astype(np.float32)


@dataclass(frozen=True)
class Backdrop:
    """The part of the screen that is the earlier page, darkened."""

    dimmed: Any
    key: str = field(default="")

    def hides(self, box: tuple[float, float, float, float]) -> bool:
        """Everything drawn in ``box`` belongs to the page behind the popup."""
        h, w = self.dimmed.shape
        x1, y1 = max(0, int(box[0] // _SCALE)), max(0, int(box[1] // _SCALE))
        x2, y2 = min(w, int(-(-box[2] // _SCALE))), min(h, int(-(-box[3] // _SCALE)))
        part = self.dimmed[y1:y2, x1:x2]
        return bool(part.size) and float(1 - part.mean()) <= _FOREIGN


def find_backdrop(before: Any, now: Any, key: str = "") -> Backdrop | None:
    """``now`` is ``before`` darkened by one factor, apart from what was drawn over it."""
    if before is None or now is None or before.shape != now.shape:
        return None
    old, new = before - cv2.blur(before, _BLUR), now - cv2.blur(now, _BLUR)
    strokes = abs(old) > _STROKE
    lit = strokes & (before >= 50)
    if strokes.mean() < 0.005 or lit.sum() < 200:
        return None
    ratio = now[lit] / before[lit]
    counts, edges = np.histogram(ratio, bins=50, range=(0, 1.25))
    top = int((counts[:-1] + counts[1:]).argmax())
    near = ratio[(ratio >= edges[top]) & (ratio <= edges[top + 2])]
    if not near.size or not _FACTORS[0] <= (k := float(np.median(near))) <= _FACTORS[1]:
        return None
    same = abs(now - k * before) <= 6 + 0.03 * before
    # the strokes must be there again: another page with an even background would fit the brightness alone
    kept = same & (abs(new - k * old) <= 0.3 * k * abs(old) + 1.5)
    if kept[strokes].mean() < _STROKES_KEPT or (kept | (same & ~strokes)).mean() < _SCREEN_KEPT:
        return None
    return Backdrop(same, key)


class BackdropMemory:
    """The last screen without a backdrop; it stays the reference for as long as the popup is open."""

    def __init__(self) -> None:
        self._page: Any = None
        self._id = 0

    def look(self, img_bytes: bytes) -> Backdrop | None:
        now = _light(img_bytes)
        found = find_backdrop(self._page, now, f"{id(self)}:{self._id}")
        if found is None and now is not None:
            self._page, self._id = now, self._id + 1
        return found
