"""Transient messages (toast / snackbar) in screenshot-only observation.

Run ce21fd03: right after saving an alarm, an "Alarm set for ..." pill covered the lower half of the new
alarm card. The SVG merged the message into the card, the half-hidden "9:15" became icons ("four",
"number 5"), the model only saw the OLD alarm's "9:00", believed its own alarm was saved wrong and edited
the pre-existing alarm. The message is not a system window (``dumpsys window`` does not list it: the app
draws it), so it is found in the image. A candidate is a block with text that is

* a real pill: both ends fully rounded (the corners of its box show the page behind it, a card's do not),
* filled with a neutral colour (toast / snackbar use the inverse surface; a primary button uses the accent),
* wide, low (one or two lines of text), centred horizontally in the lower part of the screen.

A candidate is only trusted once it CLOSES BY ITSELF: the observation waits (max 4 s, a few cheap
screenshots of the pill region), captures the screen again and tells the model the message text on its own
line. A candidate that does not close is a real control: remembered (position + text), not waited for again.
App-agnostic: geometry and pixels only, no text.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable

import numpy as np

MIN_W = 0.55  # of the screen width
CENTRE_TOL = 0.06  # |pill centre - screen centre| / width
MIN_H, MAX_H = 0.035, 0.10  # of the screen height
TOP_LIMIT, BOTTOM_LIMIT = 0.35, 0.95  # the pill centre sits between these fractions of the height
NEUTRAL_SAT = 60  # HSV saturation (0-255) of the fill: grey / near-black / near-white
CORNER = 0.1  # corner probe, as a fraction of the pill height, inward from each box corner
CORNER_DIFF = 25.0  # a corner probe differs from the fill by more than this: it shows the page behind
PIXEL_DIFF = 24  # a pixel changed: one colour channel moved by more than this
GONE_FRACTION = 0.35  # this share of the pill region changed: the message is gone
MAX_WAIT_S = 4.0
POLL_S = 0.35
FADE_S = 0.3

_permanent: set[tuple] = set()  # (position, text) of pills that did not close: real controls


def _box(el: dict[str, Any]) -> tuple[int, int, int, int] | None:
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        try:
            return int(b[0]), int(b[1]), int(b[2]), int(b[3])
        except (TypeError, ValueError):
            return None
    return None


def _key(box: tuple[int, int, int, int], text: str) -> tuple:
    return (*(v // 16 for v in box), text.strip())


def pill_with_neutral_fill(img: np.ndarray, box: tuple[int, int, int, int]) -> bool:
    """BGR image: the box is a pill (all four corner probes off the fill) filled with a neutral colour."""
    x1, y1, x2, y2 = box
    h = y2 - y1
    region = img[y1:y2, x1:x2].reshape(-1, 3).astype(np.float32)
    if h < 8 or region.size == 0:
        return False
    fill = np.median(region, axis=0)
    if float(fill.max() - fill.min()) / max(1.0, float(fill.max())) * 255 > NEUTRAL_SAT:
        return False
    d = max(2, int(CORNER * h))
    probes = [(y1 + d, x1 + d), (y2 - 1 - d, x1 + d), (y1 + d, x2 - 1 - d), (y2 - 1 - d, x2 - 1 - d)]
    rows, cols = img.shape[:2]
    for y, x in probes:
        if not (0 <= y < rows and 0 <= x < cols):
            return False
        if float(np.abs(img[y, x].astype(np.float32) - fill).max()) <= CORNER_DIFF:
            return False  # the corner is filled: a card / square button, not a pill
    return True


def find_message_pill(
    elements: list[dict[str, Any]] | None, width: int, height: int, img: np.ndarray | None = None
) -> dict[str, Any] | None:
    """The element that may be a transient message drawn over the page (still to be confirmed by waiting)."""
    if not elements or width <= 0 or height <= 0 or img is None:
        return None
    for el in elements:
        box = _box(el) if isinstance(el, dict) else None
        text = str(el.get("text") or "").strip() if box else ""
        if box is None or str(el.get("data_kind") or "") != "block" or not text:
            continue
        x1, y1, x2, y2 = box
        w, h = x2 - x1, y2 - y1
        if w < MIN_W * width or not MIN_H * height <= h <= MAX_H * height:
            continue
        if abs((x1 + x2) / 2 - width / 2) > CENTRE_TOL * width:
            continue
        if not TOP_LIMIT * height < (y1 + y2) / 2 < BOTTOM_LIMIT * height:
            continue
        if _key(box, text) in _permanent:
            continue
        if pill_with_neutral_fill(img, box):
            return el
    return None


def _region(img: Any, box: tuple[int, int, int, int]) -> np.ndarray | None:
    """RGB crop of the pill box (colour kept: a grey pill over a blue card has the same brightness)."""
    try:
        arr = np.asarray(img.convert("RGB")) if hasattr(img, "convert") else np.asarray(img)
        if arr.ndim == 2:
            arr = np.stack([arr] * 3, axis=2)
        x1, y1, x2, y2 = box
        crop = arr[max(0, y1):max(0, y2), max(0, x1):max(0, x2), :3]
        return crop.astype(np.int16) if crop.size else None
    except Exception:  # pylint: disable=broad-exception-caught
        return None


def gone(before: np.ndarray | None, after: np.ndarray | None) -> bool | None:
    """True when much of the pill region changed colour (the message left), False when still there, None if unknown.

    Measured on the emulator: the message leaving over a blue card changed the grey level by only 14 on
    average, but every pixel's colour moved; the fraction of clearly changed pixels tells the two apart."""
    if before is None or after is None or before.shape != after.shape:
        return None
    moved = np.abs(before - after).max(axis=2) > PIXEL_DIFF
    return float(moved.mean()) > GONE_FRACTION


async def wait_message_gone(
    grab: Callable[[], Awaitable[Any]], first_image: Any, box: tuple[int, int, int, int], text: str = ""
) -> bool:
    """Poll screenshots until the pill region changes (message closed). False if it stays: a real control."""
    before = _region(first_image, box)
    if before is None:
        return False
    deadline = time.monotonic() + MAX_WAIT_S
    while time.monotonic() < deadline:
        await asyncio.sleep(POLL_S)
        try:
            verdict = gone(before, _region(await grab(), box))
        except Exception:  # pylint: disable=broad-exception-caught
            return False
        if verdict is None:
            return False
        if verdict:
            await asyncio.sleep(FADE_S)  # let the fade-out finish
            return True
    _permanent.add(_key(box, text))
    return False


def note(text: str) -> str:
    return f'Transient message (closed by itself; the screen below was captured after it): "{text.strip()}"'
