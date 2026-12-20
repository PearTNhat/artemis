"""A banner drawn over the top of the app (heads-up notification, in-app banner), from pixels only.

Emulator, Clock timer over Settings: a heads-up card ("-00:01 / Time's up" with Stop / Add 1 min) slid
over the Settings title. The SVG had no box for the card, only its pieces, so Stop / Add 1 min read as
buttons of the Settings page and the title under the card was gone. A heads-up may stay on screen for a
long time (a ringing timer stays until Stop), so it is not waited out like a toast: it is marked, the
model is told it is not part of the app, and it can hide it with one swipe.

Two independent signals, the stronger first:

* ``diff``: compared with the previous screenshot, a region at the top changed while the rest of the
  screen did not: something was drawn over an unchanged page.
* ``shape``: a filled card with rounded corners and side margins, starting right under the status bar,
  in a colour different from the page. Used when there is no comparable previous screenshot.

App-agnostic: pixels and geometry only, no text, no accessibility tree.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable

import numpy as np

STATUS_BAR = 0.035  # of the height: status icons / clock change by themselves, ignored by the diff
NAV_BAR = 0.95
CELL = 8  # px cells of the diff
PIXEL_DIFF = 24  # a pixel changed: one colour channel moved by more than this
CELL_CHANGED = 0.15  # a cell changed: this share of its pixels changed
MAX_TOP = 0.08  # the banner starts this close to the top (right under the status bar)
MAX_BOTTOM = 0.45  # and ends above this
MIN_W = 0.6  # narrower banners (tablet / landscape heads-up, in-app banners) must then be centred
CENTRE_TOL = 0.06  # |box centre - screen centre| / width
MIN_H = 0.045  # about one line of text with padding
OUTSIDE_CHANGED = 0.01  # share of the cells outside the banner that may change (a blinking caret...)
QUIET_BELOW = 0.08  # of the height: the band right under the banner must not change (the page itself did not move)
FAR_CHANGED = 0.15  # share of the cells that may change past that quiet band: an autoplay video / carousel of the
                    # page, apart from the banner (run 16f0c81f: a video ad mid-page changed 6.6%, L-218)
BG_DIFF = 30  # a card pixel differs from the page background by more than this
APPEARED = 0.5  # share of the card's pixels that changed when it is new on the page
MIN_FILL = 0.75  # the card's outline fills this share of its box (rounded corners cut a little)
SOLID = 0.5  # one colour covers this share of the box: a solid card (not an outline, a wallpaper, a page)
MIN_H_SHAPE = 0.06  # shape alone: a little taller than a one-line strip (search pills are excluded separately)
MARGIN = 4  # px: a banner has side margins, an app bar spans the full width
WAIT_MAX_S = 7.0  # fallback when a flick did not move it: a heads-up folds back after about 5 s
HIDE_SETTLE_S = 0.35  # the flicked banner slides up into the shade
WAIT_POLL_S = 0.4
WAIT_FADE_S = 0.3  # let the slide-out finish
SAME_BOX_PX = 24  # a banner seen again at about the same place: the one that did not close


def _bgr(img: Any) -> np.ndarray | None:
    try:
        arr = np.asarray(img)
        return arr[:, :, :3].astype(np.int16) if arr.ndim == 3 else None
    except Exception:  # pylint: disable=broad-exception-caught
        return None


def _banner_size(box: tuple[int, int, int, int], w: int, h: int, min_h: float) -> bool:
    x1, y1, x2, y2 = box
    return (x2 - x1) >= MIN_W * w and (y2 - y1) >= min_h * h and abs((x1 + x2) / 2 - w / 2) <= CENTRE_TOL * w


def page_background(img: np.ndarray) -> np.ndarray:
    """Page colour: the left margin strip of the lower half (lists and cards rarely touch the edge)."""
    h, w = img.shape[:2]
    return np.median(img[int(0.5 * h): int(0.9 * h), : max(2, w // 60)].reshape(-1, 3), axis=0)


def solid_card(img: np.ndarray, box: tuple[int, int, int, int], bg: np.ndarray) -> bool:
    """One colour covers most of the box and it is not the page colour.

    Rejects what only resembles a card: an outlined field (empty inside), a patterned chat wallpaper, page
    content redrawn after a tap, the page uncovered when a banner leaves."""
    x1, y1, x2, y2 = box
    crop = img[y1:y2, x1:x2].reshape(-1, 3)
    if crop.size == 0:
        return False
    q = (crop // 16).astype(np.int32)
    keys = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    values, counts = np.unique(keys, return_counts=True)
    top = int(counts.argmax())
    if counts[top] < SOLID * len(keys):
        return False
    colour = crop[keys == values[top]].mean(axis=0)
    return float(np.abs(colour - bg).max()) > BG_DIFF


def card_in(img: np.ndarray, box: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    """Box of the largest region of the box's dominant colour (a translucent banner darkens the page around it,
    so the changed area is larger than the card itself)."""
    import cv2

    x1, y1, x2, y2 = box
    crop = img[y1:y2, x1:x2]
    if crop.size == 0:
        return None
    flat = crop.reshape(-1, 3)
    q = (flat // 16).astype(np.int32)
    keys = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    values, counts = np.unique(keys, return_counts=True)
    colour = flat[keys == values[int(counts.argmax())]].mean(axis=0)
    mask = (np.abs(crop - colour).max(axis=2) <= BG_DIFF).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    x, y, cw, ch = cv2.boundingRect(max(contours, key=cv2.contourArea))
    return x1 + x, y1 + y, x1 + x + cw, y1 + y + ch


def changed_card(img: np.ndarray, moved: np.ndarray, box: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    """Box of the largest region of the changed pixels' dominant colour. Unlike ``card_in`` it leaves out an app bar
    of a near colour that did not change, so a dark banner over a dark header is not taken for one full-width block
    (run 16f0c81f: a translucent heads-up over a green header, L-218)."""
    import cv2

    x1, y1, x2, y2 = box
    crop, m = img[y1:y2, x1:x2], moved[y1:y2, x1:x2]
    flat = crop[m]
    if flat.size == 0:
        return None
    q = (flat // 16).astype(np.int32)
    keys = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    values, counts = np.unique(keys, return_counts=True)
    colour = flat[keys == values[int(counts.argmax())]].mean(axis=0)
    mask = ((np.abs(crop - colour).max(axis=2) <= BG_DIFF) & m).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    x, y, cw, ch = cv2.boundingRect(max(contours, key=cv2.contourArea))
    return x1 + x, y1 + y, x1 + x + cw, y1 + y + ch


def _far_changes_only(cells: np.ndarray, outside: np.ndarray, below: int, h: int) -> bool:
    """The changes outside the banner are all far below it, past a band that did not change, and cover a small
    share of the screen: content of the page playing by itself (a video, a carousel), not the page moving."""
    quiet_end = below + int(QUIET_BELOW * h) // CELL
    if cells[below:quiet_end].any() or outside[:below].sum() > OUTSIDE_CHANGED * cells.size:
        return False
    return outside[quiet_end:].sum() <= FAR_CHANGED * cells.size


def is_pill(mask_or_img: np.ndarray, box: tuple[int, int, int, int], fill: np.ndarray) -> bool:
    """Both ends fully rounded (search bar, toast): the corner probe at 12% of the height shows the page."""
    x1, y1, x2, y2 = box
    d = max(2, int(0.12 * (y2 - y1)))
    probe = mask_or_img[min(y2 - 1, y1 + d), min(x2 - 1, x1 + d)].astype(np.float32)
    return float(np.abs(probe - fill).max()) > BG_DIFF


def banner_by_diff(prev: Any, cur: Any) -> tuple[int, int, int, int] | None:
    """Box of a region at the top that changed while the rest of the screen stayed the same."""
    a, b = _bgr(prev), _bgr(cur)
    if a is None or b is None or a.shape != b.shape:
        return None
    h, w = b.shape[:2]
    moved = np.abs(a - b).max(axis=2) > PIXEL_DIFF
    y0, y9 = int(STATUS_BAR * h), int(NAV_BAR * h)
    moved[:y0] = False
    moved[y9:] = False
    rows, cols = h // CELL, w // CELL
    cells = moved[: rows * CELL, : cols * CELL].reshape(rows, CELL, cols, CELL).mean(axis=(1, 3)) > CELL_CHANGED
    if not cells.any():
        return None
    ys, xs = np.nonzero(cells)
    # the banner: changed cells in the top part; everything below it must be (almost) unchanged
    top = cells[: int(MAX_BOTTOM * h) // CELL]
    if not top.any():
        return None
    tys, txs = np.nonzero(top)
    x1, y1, x2, y2 = txs.min() * CELL, tys.min() * CELL, (txs.max() + 1) * CELL, (tys.max() + 1) * CELL
    if y1 > MAX_TOP * h or (x2 - x1) < MIN_W * w or (y2 - y1) < MIN_H * h:
        return None
    outside = cells.copy()
    outside[tys.min(): tys.max() + 1, txs.min(): txs.max() + 1] = False
    if outside.sum() > OUTSIDE_CHANGED * cells.size and not _far_changes_only(cells, outside, tys.max() + 1, h):
        return None  # the page itself changed (navigation, scroll): not an overlay
    del ys, xs
    card = changed_card(b, moved, (int(x1), int(y1), int(x2), int(y2)))
    if card is None or not _banner_size(card, w, h, MIN_H):
        card = card_in(b, (int(x1), int(y1), int(x2), int(y2)))
    if card is None or not _banner_size(card, w, h, MIN_H):
        return None
    cx1, cy1, cx2, cy2 = card
    if moved[cy1:cy2, cx1:cx2].mean() < APPEARED:
        return None  # it was there before and only a detail moved: a countdown in the header of a promo
                     # sheet of the app (run bb54c25d: 1.4% of the box), not something new over the page
    return card if solid_card(b, card, page_background(b)) else None  # a card appeared (not: one left)


FILL_TOL = 14  # a pixel of the card's own fill colour (card split from an app bar of a near colour)
FILL_COLOURS = 3  # most common colours of the top band tried as a card fill


def _card_in_mask(
    img: np.ndarray, mask: np.ndarray, y0: int, bg: np.ndarray
) -> tuple[tuple[int, int, int, int] | None, bool]:
    """(card box or None, whether a wide region starting at the top was seen at all)."""
    import cv2

    h, w = img.shape[:2]
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    wide = False
    for c in contours:
        x, y, cw, ch = cv2.boundingRect(c)
        y += y0
        if cw < MIN_W * w or ch < MIN_H_SHAPE * h or y > MAX_TOP * h:
            continue
        wide = True
        if cv2.contourArea(c) < MIN_FILL * cw * ch:
            continue
        corner = mask[y - y0 + 2, x + 2] if 0 <= y - y0 + 2 < mask.shape[0] else 1
        if corner:
            continue  # square corner: part of the page layout
        box = card_in(img, (int(x), int(y), int(x + cw), int(y + ch)))  # drop text touching the card
        if box is None or not _banner_size(box, w, h, MIN_H_SHAPE):
            continue
        if box[0] < MARGIN or box[2] > w - MARGIN:
            continue  # full-width app bar / header, not a floating card. Checked on the card itself:
                      # its shadow can join a full-width divider of the page (run 4399a689, L-178)
        x, y, cw, ch = box[0], box[1], box[2] - box[0], box[3] - box[1]
        if not solid_card(img, box, bg):
            continue
        fill = np.median(img[y + ch // 2, x: x + cw].reshape(-1, 3), axis=0).astype(np.float32)
        if is_pill(img, box, fill):
            continue  # search bar / toast shape, not a notification card
        return box, True
    return None, wide


def _band_colours(band: np.ndarray, bg: np.ndarray) -> list[np.ndarray]:
    """Most common colours of the band (coarse bins), page background excluded."""
    q = (band[::4, ::4] // 8).reshape(-1, 3).astype(np.int32)  # 32 bins a channel, every 4th pixel
    counts = np.bincount(q[:, 0] * 1024 + q[:, 1] * 32 + q[:, 2], minlength=32768)
    out = []
    for key in np.argsort(-counts)[: FILL_COLOURS * 8]:
        if not counts[key]:
            break
        colour = np.array([key // 1024, (key // 32) % 32, key % 32], np.int16) * 8 + 4
        if np.abs(colour - bg).max() > BG_DIFF and all(np.abs(colour - o).max() > FILL_TOL for o in out):
            out.append(colour)
        if len(out) >= FILL_COLOURS:
            break
    return out


def banner_by_shape(cur: Any) -> tuple[int, int, int, int] | None:
    """Box of a rounded, margin-inset card right under the status bar, coloured unlike the page.

    First the region unlike the page background; when that region also holds an app bar of a near colour
    (a dark heads-up over a dark browser toolbar: one full-width block with square corners), the card is
    split out by its own fill colour (emulator, Chrome, L-178)."""
    img = _bgr(cur)
    if img is None:
        return None
    h, w = img.shape[:2]
    y0, y9 = int(STATUS_BAR * h), int(MAX_BOTTOM * h)
    bg = page_background(img)
    band = img[y0:y9]
    box, wide = _card_in_mask(img, (np.abs(band - bg).max(axis=2) > BG_DIFF).astype(np.uint8), y0, bg)
    if box is not None or not wide:
        return box  # no wide region at the top: nothing a card could be split out of
    for colour in _band_colours(band, bg):
        box, _ = _card_in_mask(img, (np.abs(band - colour).max(axis=2) <= FILL_TOL).astype(np.uint8), y0, bg)
        if box is not None:
            return box
    return None


def find_banner(prev: Any, cur: Any) -> tuple[tuple[int, int, int, int], str] | None:
    """(box, how) of a banner over the top of the app, ``how`` = "diff" or "shape"; None when there is none."""
    box = banner_by_diff(prev, cur) if prev is not None else None
    if box is not None:
        return box, "diff"
    box = banner_by_shape(cur)
    return (box, "shape") if box is not None else None


async def wait_banner_gone(
    grab: Callable[[], Awaitable[Any]], first_image: Any, box: tuple[int, int, int, int],
    max_wait_s: float = WAIT_MAX_S,
) -> bool:
    """Poll screenshots until the banner region changes (the banner left: a notification from outside the
    app is waited out, not acted on, L-178). False when it stays (a ringing timer) or no frame can be read."""
    from artemis.vision.transient_message import _region, gone

    before = _region(first_image, box)
    if before is None:
        return False
    deadline = time.monotonic() + max_wait_s
    while time.monotonic() < deadline:
        await asyncio.sleep(WAIT_POLL_S)
        try:
            verdict = gone(before, _region(await grab(), box))
        except Exception:  # pylint: disable=broad-exception-caught
            return False
        if verdict is None:
            return False
        if verdict:
            await asyncio.sleep(WAIT_FADE_S)
            return True
    return False


def same_box(a: Any, b: Any) -> bool:
    return (isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b) == 4
            and all(abs(int(x) - int(y)) <= SAME_BOX_PX for x, y in zip(a, b)))


def cleared_note(how: str) -> str:
    done = "flicked up into the notification shade" if how == "hidden" else "waited out until it closed"
    return (f"A notification from outside this app covered the top of the screen; it was {done} and the "
            f"screen below was captured after it.")


def hide_gesture(box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Pixel flick (x1, y1, x2, y2) that hides a banner: from its lower part straight up past its top edge
    (emulator: a 280 px flick in 200 ms put a heads-up back into the shade; the page did not scroll)."""
    x1, y1, x2, y2 = box
    cx = (x1 + x2) // 2
    return cx, y2 - max(8, (y2 - y1) // 5), cx, max(2, y1 - 40)


def inside(el: dict[str, Any], box: tuple[int, int, int, int]) -> bool:
    c = el.get("center")
    if not (isinstance(c, (list, tuple)) and len(c) == 2):
        return False
    return box[0] <= c[0] <= box[2] and box[1] <= c[1] <= box[3]


def note(box: tuple[int, int, int, int], how: str, elements: list[dict[str, Any]]) -> str:
    """One line for the model: which data-i belong to the banner and what it says."""
    members = [e for e in elements if inside(e, box)]
    ids = ", ".join(str(e["index"]) for e in members) or "none"
    text = " / ".join(str(e.get("text") or "").strip() for e in members if str(e.get("text") or "").strip())
    sure = "it appeared over the unchanged page" if how == "diff" else "it looks like a card floating over the app"
    return (
        f"Banner over the top of the screen, from outside this app ({sure}; likely a notification that did "
        f"not close by itself): data-i {ids}: \"{text}\". Ignore it: its text is not part of the page, and "
        f"do not tap it unless the task is about it. If it hides something you need, put it away with "
        f"swipe(target=<one of its data-i>, direction='down')."
    )
