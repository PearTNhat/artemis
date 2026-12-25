"""Symbols the text recogniser cannot read, in short lines: a leading "≥" / "≤" and a trailing coloured star.

VietOCR has no "≥", "≤" or "★" in its vocabulary. A rating chip "≥4★" is read as "44" (the ≥ looks like a 4) and
"5★" as "5x", so a filter row "5★ ≥4★ ≥3★" turns into "5x 44 33" and the model cannot pick "4 stars and up".

  split_symbols(img, r)   before recognition: narrow the line box to the digits, note what was cut off
  reattach(items)         after recognition: put the symbols back into the text and give the box its full width

Both use only pixels (connected components, ink colour); the star is confirmed by the icon namer. Nothing here is
tied to an app. Ported from report/svg_enhance_test/run_bench.py (case_14).
"""
from __future__ import annotations

import cv2
import numpy as np

_COLOR_GAP = 85.0  # ink colour distance between the trailing glyph and the text (yellow star vs grey digits: > 200)


def detect_ge_le(mask: np.ndarray) -> str:
    """'≥' / '≤' / '' for the ink mask of one glyph: two stacked parts, a chevron on top and a flat bar below."""
    h, w = mask.shape
    if h < 12 or w < 8:
        return ""
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    ccs = [(st[j, 0], st[j, 1], st[j, 2], st[j, 3], st[j, 4], j) for j in range(1, n) if st[j, 4] >= 4]
    if len(ccs) != 2:
        return ""
    top, bot = sorted(ccs, key=lambda c: c[1])
    if not (bot[1] >= top[1] + top[3] - 2 and bot[2] >= 2.2 * bot[3] and bot[3] <= 0.28 * h):
        return ""
    if not 0.65 * top[2] <= bot[2] <= 1.35 * top[2]:
        return ""
    tm = (lab[top[1]:top[1] + top[3], top[0]:top[0] + top[2]] == top[5]).astype(np.uint8)
    th, tw = tm.shape
    if th < 8 or tw < 6:
        return ""
    r1, r2, cw, rh = int(0.32 * th), int(0.68 * th), max(2, tw // 3), max(2, th // 3)
    left_mid, right_mid = tm[r1:r2, :cw].mean(), tm[r1:r2, -cw:].mean()
    left_ends = (tm[:rh, :max(2, tw // 2)].mean() + tm[-rh:, :max(2, tw // 2)].mean()) / 2
    right_ends = (tm[:rh, -max(2, tw // 2):].mean() + tm[-rh:, -max(2, tw // 2):].mean()) / 2
    if left_mid <= 0.08 and right_mid >= 0.25 and left_ends >= 0.15:  # ">" opens to the left
        return "≥"
    if right_mid <= 0.08 and left_mid >= 0.25 and right_ends >= 0.15:
        return "≤"
    return ""


def _box(r: dict):
    pts = r.get("position") or []
    if not pts:
        return None
    xs, ys = [p["x"] for p in pts], [p["y"] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _set_box(r: dict, x1: int, y1: int, x2: int, y2: int) -> None:
    r["position"] = [{"x": x1, "y": y1}, {"x": x2, "y": y1}, {"x": x2, "y": y2}, {"x": x1, "y": y2}]


def split_symbols(img: np.ndarray, r: dict, is_star=None) -> dict:
    """Short line ending in a star drawn in another colour and/or starting with ≥ / ≤: return a copy whose box holds
    only the rest, with _star / _prefix / _full_x noted for reattach(). Else r unchanged. A trailing coloured glyph
    that is not a star is left in the line: cutting it would change which lines later filters keep."""
    is_star = is_star or _is_star
    b = _box(r)
    if b is None:
        return r
    H, W = img.shape[:2]
    x1, y1, x2, y2 = max(0, b[0]), max(0, b[1]), min(W, b[2]), min(H, b[3])
    w, h = x2 - x1, y2 - y1
    if w < 1.1 * h or h < max(16, int(0.0125 * H)) or w > 6 * h:  # only short chips / labels
        return r
    crop = img[y1:y2, x1:x2].astype(np.int16)
    bg = np.median(np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]]), axis=0)
    ink = np.linalg.norm(crop - bg, axis=2) > 35
    cols = np.flatnonzero(ink.any(axis=0))
    if len(cols) == 0:
        return r
    atoms, a0, prev = [], int(cols[0]), int(cols[0])  # runs of inked columns
    for c in cols[1:]:
        c = int(c)
        if c - prev > 1:
            atoms.append((a0, prev + 1))
            a0 = c
        prev = c
    atoms.append((a0, prev + 1))
    if not 2 <= len(atoms) <= 6:
        return r
    out, tx1, tx2 = dict(r), x1, x2
    last = atoms[-1]
    if 0.45 * h <= last[1] - last[0] <= 1.5 * h:
        m_last, m_rest = ink[:, last[0]:last[1]], ink[:, :last[0]]
        if m_last.any() and m_rest.any():
            gap = np.linalg.norm(crop[:, last[0]:last[1]][m_last].mean(axis=0) - crop[:, :last[0]][m_rest].mean(axis=0))
            rows = np.flatnonzero(m_last.any(axis=1))
            tbox = (x1 + last[0], y1 + int(rows[0]), x1 + last[1], y1 + int(rows[-1]) + 1)
            if gap >= _COLOR_GAP and rows[-1] - rows[0] + 1 >= 0.4 * h and is_star(img, tbox):
                out["_star"] = True
                atoms = atoms[:-1]
                tx2 = x1 + (atoms[-1][1] + last[0]) // 2
    if len(atoms) >= 2:
        first = atoms[0]
        rows = np.flatnonzero(ink[:, first[0]:first[1]].any(axis=1))
        sym = detect_ge_le(ink[int(rows[0]):int(rows[-1]) + 1, first[0]:first[1]]) if len(rows) else ""
        if sym:
            out["_prefix"] = sym
            tx1 = x1 + (first[1] + atoms[1][0]) // 2
    if (tx1, tx2) == (x1, x2):
        return r
    _set_box(out, tx1, y1, tx2, y2)
    out["_full_x"] = (x1, x2)
    return out


def starts_with_star(img: np.ndarray, box, is_star=None) -> bool:
    """The first glyph of a line is a star for the icon model, which needs it cut out tightly."""
    x1, y1, x2, y2 = box
    crop = img[y1:y2, x1:x2].astype(np.int16)
    if crop.size == 0:
        return False
    ink = np.linalg.norm(crop - np.median(crop.reshape(-1, 3), axis=0), axis=2) > 60
    n, _, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
    h = y2 - y1
    glyphs = sorted((st[j] for j in range(1, n) if 0.25 * h <= st[j, 3] and 0.25 * h <= st[j, 2] <= h), key=lambda c: c[0])
    if not glyphs or glyphs[0][0] > h:
        return False
    x, y, w, g = (int(v) for v in glyphs[0][:4])
    return (is_star or _is_star)(img, (x1 + x, y1 + y, x1 + x + w, y1 + y + g))


def _is_star(img: np.ndarray, box) -> bool:
    from PIL import Image

    from . import icon_names
    H, W = img.shape[:2]
    x1, y1, x2, y2 = box
    p = int(0.25 * max(x2 - x1, y2 - y1))
    crop = Image.fromarray(np.ascontiguousarray(img[max(0, y1 - p):min(H, y2 + p), max(0, x1 - p):min(W, x2 + p), ::-1]))
    return "star" in icon_names.name_crops([crop])[0][0].lower()


def reattach(items: list[dict]) -> None:
    """After recognition: "≥" before the text, " ★" after it, and the box widened back to the side that holds a
    symbol again (else "≥4 ★" is squeezed into the digit's width when drawn, and the "4" crossbar spans the narrow
    box like a strike line)."""
    for it in items:
        full = it.pop("_full_x", None)
        pref, star = it.pop("_prefix", None), it.pop("_star", False)
        text = str(it.get("text") or "").strip()
        if full is None or not text:
            continue
        b = _box(it)
        nx1, nx2 = b[0], b[2]
        if pref:
            if not text.startswith(pref):
                text = pref + text
            nx1 = full[0]
        if star:
            if "★" not in text:
                text += " ★"
            nx2 = full[1]
        it["text"] = text
        _set_box(it, nx1, b[1], nx2, b[3])


def _fold_alpha_word(tok: str) -> str:
    import unicodedata

    if len(tok) < 2 or not tok.isalpha():
        return ""
    s = unicodedata.normalize("NFKD", tok.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in s if not unicodedata.combining(c)).casefold()


def clean_repeated_ocr_words(text: str, min_run: int = 4) -> str:
    """Collapses OCR hallucination runs of >=min_run consecutive identical
    alphabetic words (length >= 2, accent/case-insensitive), preserving digits
    and single-character tokens (L-192)."""
    if not text or " " not in text:
        return text
    tokens = text.split()
    if len(tokens) < min_run:
        return text
    import unicodedata

    out: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        key = _fold_alpha_word(tokens[i])
        if not key:
            out.append(tokens[i])
            i += 1
            continue
        j = i + 1
        while j < n and _fold_alpha_word(tokens[j]) == key:
            j += 1
        if j - i >= min_run:
            out.append(tokens[i])
            if j == n - 1 and len(tokens[j]) == 1 and tokens[j].isalpha():
                tail = unicodedata.normalize("NFKD", tokens[j].replace("đ", "d").replace("Đ", "D")).casefold()
                if key.startswith(tail):
                    j += 1
            i = j
        else:
            out.extend(tokens[i:j])
            i = j
    return " ".join(out)
