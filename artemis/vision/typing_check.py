"""Did typed text land? Screenshot-only check for input_text (no accessibility tree).

Run f6af3753: the paste was swallowed (the keyboard only showed the clipboard as a suggestion chip), the
field stayed empty, yet input_text reported success because SVG mode could not read the field, so the
next typing tier never ran and the contact was saved without a name. The check compares the screen
above the keyboard right before the text is sent with the screen after: typed text (or password dots)
changes the field's pixels; an identical screen means nothing landed. Pure functions + one async probe.
"""

from __future__ import annotations

from typing import Any

import numpy as np

CELL = 8  # px, on the 1/4-scale grey image
CHANGED = 6.0  # mean abs grey difference of one cell


def signature(img: Any, kb_top: int | None) -> np.ndarray | None:
    """1/4-scale grey image of the screen between the status bar and the keyboard (or 90% of the height)."""
    try:
        import cv2

        arr = np.asarray(img.convert("L")) if hasattr(img, "convert") else np.asarray(img)
        if arr.ndim == 3:
            arr = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
        h = arr.shape[0]
        y1 = int(0.06 * h)
        y2 = int(kb_top) - 2 if kb_top and 0.2 * h < kb_top < h else int(0.9 * h)
        crop = arr[y1:y2]
        if crop.size == 0:
            return None
        return cv2.resize(crop, (max(1, crop.shape[1] // 4), max(1, crop.shape[0] // 4)),
                          interpolation=cv2.INTER_AREA).astype(np.int16)
    except Exception:  # pylint: disable=broad-exception-caught
        return None


def changed(before: np.ndarray | None, after: np.ndarray | None) -> bool | None:
    """True when some 8x8 cell changed, False when none did, None when undecidable."""
    if before is None or after is None or before.shape != after.shape:
        return None
    diff = np.abs(before - after)
    h, w = diff.shape
    hc, wc = h // CELL * CELL, w // CELL * CELL
    if hc == 0 or wc == 0:
        return bool(diff.mean() > CHANGED)
    cells = diff[:hc, :wc].reshape(hc // CELL, CELL, wc // CELL, CELL).mean(axis=(1, 3))
    return bool(cells.max() > CHANGED)
