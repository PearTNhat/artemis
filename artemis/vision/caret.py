"""Text cursor (caret) in a field, from the screenshot only: the field the keyboard types into.

The SVG had no focus state, so the model could not tell which field held the cursor (run 091abac1:
minute digits typed into the Hour box). A caret is one thin vertical bar, at least 45% of the field's
height, standing alone (no ink right beside it). It blinks, so about half of the screenshots show none:
then nothing is marked (never a wrong field). Pure function, geometry only.
"""

from __future__ import annotations

from typing import Any

import numpy as np

MIN_RUN = 0.45  # bar height / field inner height
ISOLATION = 0.25  # columns beside the bar: run below this fraction


def _longest_runs(mask: np.ndarray) -> np.ndarray:
    """Longest vertical run of True per column."""
    h, w = mask.shape
    best = np.zeros(w, np.int32)
    cur = np.zeros(w, np.int32)
    for y in range(h):
        cur = np.where(mask[y], cur + 1, 0)
        best = np.maximum(best, cur)
    return best


def caret_in_box(grey: np.ndarray, box: tuple[int, int, int, int]) -> bool:
    """True when the box (field) shows exactly one caret bar."""
    return caret_x(grey, box) is not None


def caret_x(grey: np.ndarray, box: tuple[int, int, int, int]) -> tuple[int, int] | None:
    """Screen x-range (left, right) of the one caret bar in the box, or None."""
    H, W = grey.shape[:2]
    pad = 4
    x1, y1, x2, y2 = max(0, box[0] + pad), max(0, box[1] + pad), min(W, box[2] - pad), min(H, box[3] - pad)
    if x2 - x1 < 12 or y2 - y1 < 20:
        return None
    crop = grey[y1:y2, x1:x2].astype(np.int16)
    bg = int(np.median(crop))
    runs = _longest_runs(np.abs(crop - bg) > 60)
    ch = y2 - y1
    max_w = max(4, round(W / 240))
    cols = np.flatnonzero(runs >= MIN_RUN * ch)
    if cols.size == 0:
        return None
    bars: list[tuple[int, int]] = []
    start = prev = int(cols[0])
    for c in cols[1:]:
        c = int(c)
        if c != prev + 1:
            bars.append((start, prev))
            start = c
        prev = c
    bars.append((start, prev))
    # the field's own border (thicker / highlighted when focused) is a tall bar at the crop edge, not a caret
    bars = [(a, b) for a, b in bars if a > 3 and b < len(runs) - 4]
    if len(bars) != 1:
        return None
    a, b = bars[0]
    if b - a + 1 > max_w:
        return None
    # a caret sits before, after or between characters: at least one side is clear of tall strokes
    # (run f3e43cfc: the caret touched the "00" right after it and the field was not marked)
    left = [runs[i] for i in range(max(0, a - 6), max(0, a - 2))]
    right = [runs[i] for i in range(b + 3, min(len(runs), b + 7))]
    clear = [side for side in (left, right) if side and max(side) < ISOLATION * ch]
    return (x1 + a, x1 + b + 1) if clear else None


def focused_caret(grey: np.ndarray, elements: list[dict[str, Any]]) -> tuple[int, tuple[int, int]] | None:
    """(index, caret x-range) of the one field/box showing the caret; None if none or ambiguous."""
    hits = []
    for e in elements:
        if e.get("kind") in ("outline", "block") and e.get("bounds"):
            xr = caret_x(grey, tuple(e["bounds"]))
            if xr is not None:
                hits.append((e["index"], xr))
    return hits[0] if len(hits) == 1 else None


def focused_index(grey: np.ndarray, elements: list[dict[str, Any]]) -> int | None:
    """Index of the one field/box showing the caret; None if none or ambiguous."""
    hit = focused_caret(grey, elements)
    return hit[0] if hit else None


def reread_without_caret(img: np.ndarray, box: tuple[int, int, int, int], xr: tuple[int, int]) -> str | None:
    """OCR reads the caret bar as a letter ("|00" -> "loo", run f3e43cfc). Paint the bar with the field's
    background and read the field's text again (local OCR, one line). None when nothing is read."""
    import cv2

    from artemis.utils.local_ocr import local_ocr_settings, read_unread

    x1, y1, x2, y2 = (int(v) for v in box)
    clean = img.copy()
    field = clean[y1 + 4:y2 - 4, x1 + 4:x2 - 4].reshape(-1, 3)
    bg = np.median(field, axis=0).astype(np.uint8)
    clean[y1 + 2:y2 - 2, max(x1, xr[0] - 2):min(x2, xr[1] + 2)] = bg
    pad = 6
    res = [{"position": [{"x": x1 + pad, "y": y1 + pad}, {"x": x2 - pad, "y": y1 + pad},
                         {"x": x2 - pad, "y": y2 - pad}, {"x": x1 + pad, "y": y2 - pad}],
            "text": "", "unread": True}]
    read_unread(cv2.imencode(".png", clean)[1].tobytes(), res, local_ocr_settings())
    text = str(res[0].get("text") or "").strip()
    return text or None


# Characters OCR produces when it reads the caret bar as a glyph.
CARET_GLYPHS = "l|I!i1[]"
_DIGIT_LOOKALIKE = str.maketrans({"o": "0", "O": "0", "D": "0", "Q": "0"})


def _norm(s: str) -> str:
    return s.translate(_DIGIT_LOOKALIKE).replace(" ", "").lower()


def has_caret_glyph(label: str) -> bool:
    """Cheap pre-check: a re-read can only help when the label holds a caret-like glyph."""
    return any(ch in CARET_GLYPHS for ch in label)


def accept_reread(old: str, new: str) -> bool:
    """Take the re-read label only when it is the old one minus ONE caret-like glyph (digits/letter "o"
    look-alikes compared equal: "loo" -> "00"). Anything else (a longer text, a different word) means the
    re-read went wrong (multi-line field, icon, hint) and the first reading is kept."""
    if not new or len(new) >= len(old):
        return False
    target = _norm(new)
    for k, ch in enumerate(old):
        if ch in CARET_GLYPHS and _norm(old[:k] + old[k + 1:]) == target:
            return True
    return False


def _keyboard_accessory(bounds: Any, kb_top: int | None, width: int | None, height: int | None) -> bool:
    """An edge-to-edge bar sitting right on the keyboard (an app's autofill / suggestion bar, L-154): it is
    drawn by the app over the page where the field was before the page scrolled the field into view, so
    the remembered typing point can land on it; it is never the field typed into."""
    if not (kb_top and width and height):
        return False
    x1, _y1, x2, y2 = (int(v) for v in bounds)
    return x1 <= 0.02 * width and x2 >= 0.98 * width and kb_top - 0.15 * height <= y2 <= kb_top + 0.02 * height


class StickyFocus:
    """Keeps the focused field across a frame where the blinking caret is off.

    Carried only when the keyboard is open in both frames and the field/button layout is the same (every
    outline/block bounds within 4 px): then typing still goes to the same field. Any layout change, or a
    closed keyboard, forgets it. One instance per process (the daemon runs one task per process)."""

    TOL = 4

    def __init__(self) -> None:
        self._layout: list[tuple[int, int, int, int]] | None = None
        self._bounds: tuple[int, int, int, int] | None = None
        # where input_text last typed (screen px): the field keeps the keyboard's focus even when typing
        # changed the page (a search filtering the list) and the caret is off in the frame (L-143)
        self._typed: tuple[int, int] | None = None
        # every text typed in this task (newest last): a field typed earlier keeps its text after focus moved
        # on, and OCR still misreads it (run 4ffb4be2: "test@example.com" read "test dexample.com" two fields
        # later, the model retyped the email 5 times)
        self.typed_history: list[str] = []

    def note_typed(self, point: tuple[int, int] | None, text: str | None = None) -> None:
        """input_text typed ``text`` at ``point`` (screen px); None forgets it."""
        self._typed = point
        self._typed_text = text if point is not None else None
        if point is not None and text:
            hist = getattr(self, "typed_history", [])
            self.typed_history = [t for t in hist if t != text][-7:] + [text]

    def typed_text_in(self, bounds: Any) -> str | None:
        """The text input_text last typed, when it typed inside ``bounds`` (and the keyboard stayed open)."""
        text = getattr(self, "_typed_text", None)
        if not text or self._typed is None or not bounds:
            return None
        x, y = self._typed
        return text if bounds[0] <= x <= bounds[2] and bounds[1] <= y <= bounds[3] else None

    def _typed_field(self, elements: list[dict[str, Any]], kb_top: int | None = None,
                     width: int | None = None, height: int | None = None) -> int | None:
        if self._typed is None:
            return None
        x, y = self._typed
        hits = [e for e in elements if e.get("kind") in ("outline", "block") and e.get("bounds")
                and e["bounds"][0] <= x <= e["bounds"][2] and e["bounds"][1] <= y <= e["bounds"][3]
                and not _keyboard_accessory(e["bounds"], kb_top, width, height)]
        if not hits:
            return None
        # the field is the smallest box under the point (a page block around it is larger)
        best = min(hits, key=lambda e: (e["bounds"][2] - e["bounds"][0]) * (e["bounds"][3] - e["bounds"][1]))
        return best["index"]

    @staticmethod
    def _boxes(elements: list[dict[str, Any]]) -> list[tuple[int, int, int, int]]:
        return sorted(tuple(int(v) for v in e["bounds"]) for e in elements
                      if e.get("kind") in ("outline", "block") and e.get("bounds"))

    def _same(self, layout: list[tuple[int, int, int, int]]) -> bool:
        return self._layout is not None and len(layout) == len(self._layout) and all(
            max(abs(a - b) for a, b in zip(p, q)) <= self.TOL for p, q in zip(layout, self._layout))

    def update(self, elements: list[dict[str, Any]], seen: int | None, keyboard_open: bool,
               kb_top: int | None = None, width: int | None = None, height: int | None = None) -> int | None:
        """``seen``: index found by the caret in this frame (or None). Returns the index to mark."""
        layout = self._boxes(elements)
        if seen is not None:
            el = next(e for e in elements if e["index"] == seen)
            self._layout, self._bounds = layout, tuple(int(v) for v in el["bounds"])
            return seen
        carried = None
        if keyboard_open and self._bounds is not None and self._same(layout):
            for e in elements:
                b = e.get("bounds")
                if e.get("kind") in ("outline", "block") and b and max(
                        abs(int(x) - y) for x, y in zip(b, self._bounds)) <= self.TOL:
                    carried = e["index"]
                    break
        if carried is None and keyboard_open:
            carried = self._typed_field(elements, kb_top, width, height)
        if not keyboard_open:
            self._typed = None
            self._typed_text = None
        if carried is None:
            self._layout = self._bounds = None
        else:
            self._layout = layout
        return carried


sticky = StickyFocus()
