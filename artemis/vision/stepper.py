"""Quantity steppers ("−  1  +") read from the screenshot only (L-157).

The converter has no notion of a stepper: on the test form page (run 1677de7e) the "−" box came out as an
unchecked checkbox, the "+" box as a badge "t", the number between them was lost and one unnamed icon spanned the
three boxes. Here, by shape only (any app, any language):

  * a button is a small square-ish element (4-14% of the screen width) whose inner glyph is a single horizontal bar
    ("−") or a horizontal and a vertical bar crossing at the centre ("+");
  * a stepper is a "−" and a "+" on one row, "+" to the right, at most ~4 button widths apart;
  * the value is what sits between them: an element already there is kept, otherwise the gap is read by OCR
    (digits only) and added as a numbered text.

``apply_steppers(svgs, els, img, width)`` rewrites the two buttons as ``data-kind="block"`` with label "−" / "+",
adds the value text and drops an unnamed icon spanning the whole stepper. Pure helpers are module level.
"""

from __future__ import annotations

import re
from html import escape
from typing import Any

import cv2
import numpy as np


def _ink(img: np.ndarray, box: tuple[int, int, int, int], inset: float) -> np.ndarray | None:
    h_img, w_img = img.shape[:2]
    x1, y1, x2, y2 = box
    dx, dy = int(inset * (x2 - x1)), int(inset * (y2 - y1))
    X1, Y1, X2, Y2 = max(0, x1 + dx), max(0, y1 + dy), min(w_img, x2 - dx), min(h_img, y2 - dy)
    if X2 - X1 < 8 or Y2 - Y1 < 8:
        return None
    crop = img[Y1:Y2, X1:X2].astype(np.int16)
    if crop.ndim == 2:
        crop = crop[..., None]
    ch, cw = crop.shape[:2]
    # Sample background from the inner disc so a filled circular button inside a wider box
    # still takes its own dark fill as the background (corners outside the circle are dropped
    # by _without_edge_strokes).
    yy, xx = np.ogrid[:ch, :cw]
    r2 = (0.38 * min(ch, cw)) ** 2
    inner = (yy - ch / 2.0) ** 2 + (xx - cw / 2.0) ** 2 <= r2
    sample = crop[inner] if inner.any() else crop.reshape(-1, crop.shape[-1])
    bg = np.median(sample, axis=0)
    dist = np.linalg.norm(crop - bg, axis=-1)
    # Filled dark button (light sign on dark fill, e.g. white "+" on dark green/black circle):
    # invert luminance so light strokes on a dark fill are detected like dark strokes on light.
    if crop.shape[-1] >= 3:
        gray = 0.114 * crop[..., 0] + 0.587 * crop[..., 1] + 0.299 * crop[..., 2]
        bg_luma = float(0.114 * bg[0] + 0.587 * bg[1] + 0.299 * bg[2])
    else:
        gray = crop[..., 0].astype(float)
        bg_luma = float(bg[0])
    if bg_luma < 175.0:
        inv_bg = 255.0 - bg_luma
        inv_gray = 255.0 - gray
        return ((dist > 55) | ((inv_bg - inv_gray) > 40)).astype(np.uint8)
    return (dist > 60).astype(np.uint8)


def _without_edge_strokes(ink: np.ndarray) -> np.ndarray:
    """The crop without strokes that touch its edge: a round button whose element box is larger than the drawn
    ring puts arcs of the ring in the crop corners (device page qty_note, 18/12: box 96 px, ring 78 px; the "−"
    and "+" were read as plain images)."""
    n, lab = cv2.connectedComponents(ink, connectivity=8)
    if n <= 2:
        return ink
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    return (ink.astype(bool) & ~np.isin(lab, list(edge))).astype(np.uint8) if edge else ink


def glyph_sign(img: np.ndarray | None, box: Any, width: int) -> str | None:
    """"−" or "+" when the element ``box`` is a small button whose only glyph is a minus / plus sign, else None."""
    if img is None or not box:
        return None
    x1, y1, x2, y2 = (int(v) for v in box)
    bw, bh = x2 - x1, y2 - y1
    if not (0.04 * width <= max(bw, bh) <= 0.14 * width and 0.7 <= bw / max(bh, 1) <= 1.4):
        return None
    ink = _ink(img, (x1, y1, x2, y2), 0.18)  # inside the frame: the glyph only
    if ink is None or ink.sum() < 6:
        return None
    ink = _without_edge_strokes(ink)
    if ink.sum() < 6:
        return None
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    if n != 2:  # exactly one stroke group
        return None
    x, y, w, h, area = (int(v) for v in st[1])
    ch, cw = ink.shape
    cx, cy = x + w / 2.0, y + h / 2.0
    if abs(cx - cw / 2.0) > 0.2 * cw or abs(cy - ch / 2.0) > 0.2 * ch:
        return None  # not centred
    if w >= 2.5 * h and area >= 0.6 * w * h and w >= 0.25 * cw:
        return "−"
    if 0.7 <= w / max(h, 1) <= 1.4 and w >= 0.25 * cw:
        m = lab[y:y + h, x:x + w] == 1
        t = max(1, int(round(0.2 * min(w, h))))
        mid_row, mid_col = m[h // 2 - t:h // 2 + t + 1], m[:, w // 2 - t:w // 2 + t + 1]
        corners = [m[:t, :t], m[:t, -t:], m[-t:, :t], m[-t:, -t:]]
        if mid_row.any(axis=0).mean() >= 0.85 and mid_col.any(axis=1).mean() >= 0.85 \
                and max(c.mean() for c in corners) <= 0.2:
            return "+"
    return None


_engine = None


def _ocr():
    global _engine
    if _engine is None:
        try:
            from artemis.utils import local_ocr

            _engine = local_ocr._get_engine(local_ocr.local_ocr_settings()) or False
        except Exception:
            _engine = False
    return _engine or None


def _tight_ink_box(img: np.ndarray, box: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    """Tight bounding box around the ink inside ``box`` (a narrow digit like '1' sitting inside
    a wide blank gap between '−' and '+' is missed by OCR unless cropped closer to the ink)."""
    h_img, w_img = img.shape[:2]
    x1, y1, x2, y2 = max(0, box[0]), max(0, box[1]), min(w_img, box[2]), min(h_img, box[3])
    if x2 - x1 < 8 or y2 - y1 < 8:
        return None
    crop = img[y1:y2, x1:x2].astype(np.int16)
    if crop.ndim == 2:
        crop = crop[..., None]
    bg = np.median(crop.reshape(-1, crop.shape[-1]), axis=0)
    mask = np.linalg.norm(crop - bg, axis=-1) > 45
    ys, xs = np.nonzero(mask)
    if xs.size < 6:
        return None
    bh = max(8, int(ys.max() - ys.min()) + 1)
    pad = max(6, int(0.35 * bh))
    return (
        max(x1, x1 + int(xs.min()) - pad),
        max(y1, y1 + int(ys.min()) - pad),
        min(x2, x1 + int(xs.max()) + 1 + pad),
        min(y2, y1 + int(ys.max()) + 1 + pad),
    )


def read_value(img: np.ndarray, box: tuple[int, int, int, int]) -> str:
    """Digits shown in ``box`` (the gap between the two buttons), "" when none is read confidently."""
    eng = _ocr()
    if eng is None:
        return ""
    tight = _tight_ink_box(img, box)
    candidates: list[tuple[tuple[int, int, int, int], float]] = []
    if tight is not None:
        candidates.append((tight, 0.0))
    candidates.extend([(box, 0.12), (box, 0.05)])
    for (x1, y1, x2, y2), f in candidates:
        dx, dy = int(f * (x2 - x1)), int(f * (y2 - y1))
        c = img[y1 + dy:y2 - dy, x1 + dx:x2 - dx]
        if c.size == 0:
            continue
        c = cv2.copyMakeBorder(cv2.resize(c, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC), 12, 12, 12, 12,
                               cv2.BORDER_REPLICATE)
        try:
            res = eng(c, use_det=False, use_cls=False, use_rec=True)[0] or []
        except Exception:
            return ""
        if res:
            text, score = str(res[0][0]).strip(), float(res[0][1])
            if score >= 0.8 and re.fullmatch(r"\d{1,4}", text):
                return text
    return ""


def find_steppers(img: np.ndarray | None, els: list[dict[str, Any]], width: int) -> list[dict[str, Any]]:
    """[{minus, plus, value_el, gap_icons, gap}] for each "−" / "+" pair on one row (els use the converter's ``bounds``)."""
    signs = [(e, glyph_sign(img, e.get("bounds"), width)) for e in els if e.get("bounds")]
    minus = [e for e, s in signs if s == "−"]
    plus = [e for e, s in signs if s == "+"]
    out, used = [], set()
    for m in minus:
        mb = m["bounds"]
        mw, mh = mb[2] - mb[0], mb[3] - mb[1]
        best = None
        for p in plus:
            pb = p["bounds"]
            if id(p) in used or pb[0] <= mb[2] or abs((pb[1] + pb[3]) - (mb[1] + mb[3])) / 2 > 0.3 * mh:
                continue
            if pb[0] - mb[2] > 6 * mw:
                continue
            gap_cand = (mb[2], min(mb[1], pb[1]), pb[0], max(mb[3], pb[3]))
            mid_els = [
                e for e in els
                if e is not m and e is not p and e.get("bounds")
                and gap_cand[0] - 2 <= (e["bounds"][0] + e["bounds"][2]) / 2 <= gap_cand[2] + 2
                and gap_cand[1] - 2 <= (e["bounds"][1] + e["bounds"][3]) / 2 <= gap_cand[3] + 2
            ]
            # A wide gap with non-digit text labels between the two signs is two separate controls, not a stepper.
            if any(
                str(e.get("label") or "").strip() and not re.fullmatch(r"\d{1,4}", str(e.get("label") or "").strip())
                for e in mid_els
            ):
                continue
            if best is None or pb[0] < best["bounds"][0]:
                best = p
        if best is None:
            continue
        used.add(id(best))
        gap = (mb[2], min(mb[1], best["bounds"][1]), best["bounds"][0], max(mb[3], best["bounds"][3]))
        mid = [
            e for e in els
            if e is not m and e is not best and e.get("bounds")
            and gap[0] - 2 <= (e["bounds"][0] + e["bounds"][2]) / 2 <= gap[2] + 2
            and gap[1] - 2 <= (e["bounds"][1] + e["bounds"][3]) / 2 <= gap[3] + 2
        ]
        inside = [e for e in mid if re.fullmatch(r"\d{1,4}", str(e.get("label") or "").strip())]
        gap_icons = [e for e in mid if e not in inside and e.get("kind") == "icon"]
        out.append({
            "minus": m,
            "plus": best,
            "value_el": inside[0] if inside else None,
            "gap_icons": gap_icons,
            "gap": gap,
        })
    return out


def _replace_line(svg: str, index: int, new: str) -> str:
    lines = svg.split("\n")
    for k, ln in enumerate(lines):
        if f'data-i="{index}"' in ln and re.search(rf'\bdata-i="{index}"', ln):
            lines[k] = new
            break
    return "\n".join(lines)


def _drop_line(svg: str, index: int) -> str:
    return "\n".join(ln for ln in svg.split("\n") if not re.search(rf'\bdata-i="{index}"', ln))


def apply_steppers(svgs: tuple[str, str], els: list[dict[str, Any]], img: np.ndarray | None,
                   width: int) -> tuple[str, str]:
    """Rewrite each stepper found in ``els`` / ``svgs`` (trimmed, full); ``els`` is changed in place."""
    trimmed, full = svgs
    steppers = find_steppers(img, els, width)
    if not steppers:
        return trimmed, full
    nxt = max((int(e["index"]) for e in els), default=0) + 1
    unit = max(1.0, width / 360.0)
    for st in steppers:
        for e, sign in ((st["minus"], "−"), (st["plus"], "+")):
            x1, y1, x2, y2 = (int(v) for v in e["bounds"])
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
            tag = (f'<g data-kind="block" data-i="{e["index"]}" data-label="{sign}"><rect x="{x1}" y="{y1}"'
                   f' width="{x2 - x1}" height="{y2 - y1}" rx="4" fill="none" stroke="#000" stroke-width="2"/>'
                   f'<text x="{cx}" y="{cy + int(8 * unit)}" font-size="{int(20 * unit)}" text-anchor="middle">'
                   f'{sign}</text></g>')
            trimmed, full = (_replace_line(t, int(e["index"]), tag) for t in (trimmed, full))
            e.update(kind="block", label=sign, state="")
            e.pop("icon", None)
        x1, y1, x2, y2 = st["gap"]
        # an unnamed icon drawn over the whole stepper (the three frames as one path) says nothing: drop it
        for e in list(els):
            b = e.get("bounds")
            if (e.get("kind") == "icon" and not str(e.get("label") or "").strip() and not e.get("icon") and b
                    and b[0] <= st["minus"]["bounds"][0] + 4 and b[2] >= st["plus"]["bounds"][2] - 4
                    and abs(b[1] - y1) <= 6 and abs(b[3] - y2) <= 6):
                trimmed, full = (_drop_line(t, int(e["index"])) for t in (trimmed, full))
                els.remove(e)
        gap_icons = [e for e in (st.get("gap_icons") or []) if e in els]
        if st["value_el"] is None and img is not None:
            value = read_value(img, (x1, y1, x2, y2))
            if value:
                cx = (x1 + x2) // 2
                if gap_icons:
                    # Replace a digit mis-classified as an icon (e.g. "(one icon)") with plain text.
                    target_icon = gap_icons[0]
                    idx_val = int(target_icon["index"])
                    text = (f'<text data-i="{idx_val}" x="{cx}" y="{(y1 + y2) // 2 + int(8 * unit)}"'
                            f' font-size="{int(16 * unit)}" text-anchor="middle" fill="#000">{escape(value)}</text>')
                    trimmed, full = (_replace_line(t, idx_val, text) for t in (trimmed, full))
                    target_icon.update(kind="text", label=value, state="")
                    target_icon.pop("icon", None)
                    for extra_ic in gap_icons[1:]:
                        trimmed, full = (_drop_line(t, int(extra_ic["index"])) for t in (trimmed, full))
                        els.remove(extra_ic)
                else:
                    text = (f'<text data-i="{nxt}" x="{cx}" y="{(y1 + y2) // 2 + int(8 * unit)}"'
                            f' font-size="{int(16 * unit)}" text-anchor="middle" fill="#000">{escape(value)}</text>')
                    trimmed, full = (t.replace("</svg>", text + "</svg>", 1) for t in (trimmed, full))
                    els.append({"index": nxt, "kind": "text", "label": value, "bounds": [x1, y1, x2, y2], "state": ""})
                    nxt += 1
        elif st["value_el"] is not None:
            for extra_ic in gap_icons:
                trimmed, full = (_drop_line(t, int(extra_ic["index"])) for t in (trimmed, full))
                els.remove(extra_ic)
    return trimmed, full
