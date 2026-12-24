"""Clean the crop of an icon that floats over a photo before naming it.

A floating button (share / cart / ⋮ on a product photo, controls on a video) is a translucent disc with a white or
black glyph; the crop around it also holds the photo and the text printed on it, and the namers then answer from
the clutter (share -> "arrow back ios", ⋮ -> "brand opera"). Here the glyph is redrawn black on white:
ink = unsaturated pixels far in brightness from the button fill, inside the disc found by a Hough circle.

Only used when the ring around the icon is busy (photo behind it) and a round button is found; an icon on a plain background keeps its normal
crop. Pure pixel rules, nothing tied to an app.
"""
from __future__ import annotations

import cv2
import numpy as np

PLAIN_MIN = 0.6  # share of the ring around the icon close to its main colour: plain UI (even with text) ~0.75+


def is_busy(img_bgr: np.ndarray, box, pad: float = 0.25) -> bool:
    """The icon sits on a photo: few pixels of the ring around it share one colour (text on a plain background
    still leaves most of the ring at the background colour)."""
    H, W = img_bgr.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in box)
    p = int(pad * max(x2 - x1, y2 - y1))
    X1, Y1, X2, Y2 = max(0, x1 - p), max(0, y1 - p), min(W, x2 + p), min(H, y2 + p)
    c = img_bgr[Y1:Y2, X1:X2].astype(np.int16)
    if c.shape[0] < 8 or c.shape[1] < 8:
        return False
    ring = np.ones(c.shape[:2], bool)
    ring[max(0, y1 - Y1):y2 - Y1, max(0, x1 - X1):x2 - X1] = False
    if ring.sum() < 20:
        return False
    px = c[ring]
    main = np.median(px, axis=0)
    return bool((np.abs(px - main).max(axis=1) <= 18).mean() < PLAIN_MIN)


def _disc(img_bgr: np.ndarray, box):
    """(cx, cy, r) of the round button inside box (absolute pixels), or None. The face is the circle with the most
    even rim contrast; only circles filling most of the box's short side count."""
    H, W = img_bgr.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in box)
    side = min(x2 - x1, y2 - y1)
    p = int(0.15 * side)
    X1, Y1 = max(0, x1 - p), max(0, y1 - p)
    g = cv2.cvtColor(img_bgr[Y1:min(H, y2 + p), X1:min(W, x2 + p)], cv2.COLOR_BGR2GRAY)
    g = cv2.GaussianBlur(g, (5, 5), 1.2)
    cs = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT, dp=1, minDist=side, param1=80, param2=25,
                          minRadius=int(0.3 * side), maxRadius=int(0.6 * side))
    if cs is None:
        return None
    cx, cy, r = (float(v) for v in cs[0][0])
    cx, cy = X1 + cx, Y1 + cy
    return (cx, cy, r) if _round_rim(img_bgr, cx, cy, r) else None


def _round_rim(img_bgr: np.ndarray, cx: float, cy: float, r: float, need: float = 0.75) -> bool:
    """A real round button over a photo: just inside and just outside its rim differ in most directions, and the
    photo right outside is not one colour. A circle drawn on a launcher tile (gear, clock face) has the tile's one
    colour around it."""
    H, W = img_bgr.shape[:2]
    a = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    def ring(k):
        x = np.clip(np.round(cx + k * r * np.cos(a)).astype(int), 0, W - 1)
        y = np.clip(np.round(cy + k * r * np.sin(a)).astype(int), 0, H - 1)
        return img_bgr[y, x].astype(np.int16)
    inner, outer = ring(0.88), ring(1.15)
    if outer.mean(axis=1).std() < 14:  # one colour right outside: a circle drawn on a tile, not a button on a photo
        return False
    return bool((np.abs(inner - outer).max(axis=1) > 25).mean() >= need)


def clean_crop(img_bgr: np.ndarray, box):
    """PIL RGB image of the glyph (black on white), or None when the icon is not on a busy background or no clean
    glyph separates from the fill."""
    from PIL import Image
    if not is_busy(img_bgr, box):
        return None
    x1, y1, x2, y2 = (int(v) for v in box)
    if min(x2 - x1, y2 - y1) < 12:
        return None
    d = _disc(img_bgr, box)  # floating buttons are round; no circle -> leave the crop as it is
    if d is None:
        return None
    cx, cy, r = d
    H, W = img_bgr.shape[:2]
    x1, y1, x2, y2 = max(0, int(cx - r)), max(0, int(cy - r)), min(W, int(cx + r)), min(H, int(cy + r))
    c = img_bgr[y1:y2, x1:x2]
    h, w = c.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    cv2.circle(mask, (int(cx - x1), int(cy - y1)), int(0.85 * r), 1, -1)  # inside the rim: no photo
    hsv = cv2.cvtColor(c, cv2.COLOR_BGR2HSV)
    v, s = hsv[:, :, 2].astype(np.int16), hsv[:, :, 1]
    fill = np.median(v[mask > 0])
    ink = (mask > 0) & (s < 60) & (np.abs(v - fill) > 60)
    frac = ink[mask > 0].mean()
    if not 0.03 <= frac <= 0.5:
        return None
    out = np.full((h, w), 255, np.uint8)  # cut at the disc, no margin: with a white margin Dekho calls share
    out[ink] = 0                           # "trending up" and SigLIP "arrow left to arc"
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_GRAY2RGB))
