"""Name an icon from the screenshot by matching it against the Material Icons glyphs (image only, no XML).

Templates are rendered once from the official Material Icons fonts in assets/material (Apache-2.0, Google):
filled (MaterialIcons-Regular) and outlined (MaterialIconsOutlined-Regular). Each glyph and the icon crop are
binarised, cropped to their ink, and scaled into a 32x32 box keeping the aspect ratio. The score is a symmetric
tolerant overlap: the share of each mask's ink that lies within 1px of the other mask's ink, averaged.

    name, score, margin = IconMatcher().match(rgb_crop)

`name` is None when the best score is low or another glyph with a different name is almost as good.
"""

from __future__ import annotations

import os
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "material")
FONTS = [("MaterialIcons-Regular.ttf", "MaterialIcons-Regular.codepoints"),
         ("MaterialIconsOutlined-Regular.otf", "MaterialIconsOutlined-Regular.codepoints")]
N = 32


def _norm_mask(m: np.ndarray) -> np.ndarray | None:
    """Crop a bool mask to its ink and fit it, centred, into an N x N box (aspect kept)."""
    ys, xs = np.nonzero(m)
    if len(xs) < 4:
        return None
    m = m[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
    h, w = m.shape
    k = (N - 2) / max(h, w)
    nh, nw = max(1, round(h * k)), max(1, round(w * k))
    im = Image.fromarray((m * 255).astype(np.uint8)).resize((nw, nh), Image.BILINEAR)
    out = np.zeros((N, N), bool)
    y0, x0 = (N - nh) // 2, (N - nw) // 2
    out[y0: y0 + nh, x0: x0 + nw] = np.asarray(im) > 96
    return out


def _dilate(m: np.ndarray) -> np.ndarray:
    d = m.copy()
    d[..., 1:, :] |= m[..., :-1, :]
    d[..., :-1, :] |= m[..., 1:, :]
    d[..., :, 1:] |= m[..., :, :-1]
    d[..., :, :-1] |= m[..., :, 1:]
    return d


def _otsu(g: np.ndarray) -> float:
    hist = np.bincount(g.ravel(), minlength=256).astype(float)
    p = hist / hist.sum()
    omega = np.cumsum(p)
    mu = np.cumsum(p * np.arange(256))
    with np.errstate(divide="ignore", invalid="ignore"):
        s = (mu[-1] * omega - mu) ** 2 / (omega * (1 - omega))
    return float(np.nanargmax(s))


def crop_mask(rgb: Image.Image) -> np.ndarray | None:
    """Ink of an icon crop: the pixels on the minority side of an Otsu split of the grey levels."""
    g = np.asarray(rgb.convert("L"))
    if g.size < 16 or g.max() - g.min() < 40:
        return None
    t = _otsu(g)
    dark = g <= t
    ink = dark if dark.mean() <= 0.5 else ~dark
    return _norm_mask(ink)


@lru_cache(maxsize=1)
def _templates():
    names, masks = [], []
    seen = set()
    for font_file, cp_file in FONTS:
        fp = os.path.join(ASSETS, font_file)
        if not os.path.exists(fp):
            continue
        font = ImageFont.truetype(fp, 96)
        for line in open(os.path.join(ASSETS, cp_file), encoding="utf-8"):
            name, hexcp = line.split()
            im = Image.new("L", (128, 128), 0)
            ImageDraw.Draw(im).text((16, 16), chr(int(hexcp, 16)), font=font, fill=255)
            m = _norm_mask(np.asarray(im) > 128)
            if m is None:
                continue
            key = (name, m.tobytes())
            if key in seen:
                continue
            seen.add(key)
            names.append(name)
            masks.append(m)
    T = np.stack(masks)
    return names, T, _dilate(T), T.reshape(len(T), -1).sum(1)


class IconMatcher:
    def __init__(self, min_score: float = 0.80, min_margin: float = 0.02):
        self.min_score, self.min_margin = min_score, min_margin

    def match(self, rgb: Image.Image):
        a = crop_mask(rgb)
        if a is None:
            return None, 0.0, 0.0
        names, T, dT, nT = _templates()
        dA = _dilate(a)
        na = a.sum()
        a_in_t = (a[None] & dT).reshape(len(T), -1).sum(1) / na
        t_in_a = (T & dA[None]).reshape(len(T), -1).sum(1) / np.maximum(nT, 1)
        score = (a_in_t + t_in_a) / 2
        order = np.argsort(-score)
        best = order[0]
        bname = names[best]
        other = next((score[i] for i in order[1:] if not _same_family(names[i], bname)), 0.0)
        margin = float(score[best] - other)
        ok = score[best] >= self.min_score and margin >= self.min_margin
        return (bname if ok else None), float(score[best]), margin


def _same_family(a: str, b: str) -> bool:
    """'search' / 'search_off', 'favorite' / 'favorite_border' count as the same name for the margin test."""
    ra, rb = a.split("_")[0], b.split("_")[0]
    return ra == rb


def words(name: str) -> str:
    """Glyph name in plain words: 'account_circle' -> 'account circle'."""
    return name.replace("_", " ")
