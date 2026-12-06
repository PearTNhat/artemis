"""Ký tự trong dòng chữ bị bộ dò icon bắt thành icon ("Dec 13 – 19": OCR tách dòng, "– 19" thành icon vẽ đậm).

Nhận khi "icon" nằm ngay sau một dòng chữ cùng hàng (khe < 1 chiều cao chữ) và nét mực của nó:
  - là một vạch ngang mảnh (dấu gạch "–", "-"): ghép thẳng "–" vào giữa hai dòng chữ; hoặc
  - gồm >= 2 mảnh nằm cạnh nhau theo chiều ngang, không mảnh nào cao hơn chữ bên trái: là một chuỗi ký tự,
    đọc lại cả vùng (dòng trái + icon [+ dòng phải]) bằng OCR.
Icon thật (tia sét, ngôi sao, đồng hồ, mũi tên) là một mảnh liền, cao bằng hoặc hơn chữ: không bị đụng."""
from __future__ import annotations

import cv2
import numpy as np


def _ink(img, box):
    x1, y1, x2, y2 = (max(0, int(v)) for v in box)
    crop = img[y1:y2, x1:x2].astype(np.int16)
    if crop.size == 0 or min(crop.shape[:2]) < 4:
        return None
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    return np.linalg.norm(crop - np.median(border, axis=0), axis=2) > 60


def _comps(ink):
    n, _, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
    return sorted((s for s in st[1:] if s[4] >= 4), key=lambda s: s[0])


def _ink_h(img, box):
    ink = _ink(img, box)
    if ink is None or not ink.any():
        return None
    ys = np.flatnonzero(ink.any(axis=1))
    return int(ys[-1] - ys[0] + 1), int(box[1] + ys[-1])


def merge_line_glyphs(img, els: list, unit: float) -> list:
    texts = [e for e in els if e.kind == "text" and e.label.strip()]
    todo = []
    for ic in els:
        short = ic.kind == "text" and len(ic.label.strip()) <= 1  # dấu gạch OCR đọc thành "1" gạch ngang
        if not (short or ic.kind == "icon" and not ic.track and not ic.label):
            continue
        cy = ic.cy
        left = [t for t in texts if t is not ic and abs(t.cy - cy) < 0.4 * t.h and 0 <= ic.box[0] - t.box[2] + 2 <= t.h]
        if not left:
            continue
        lt = max(left, key=lambda t: t.box[2])
        right = [t for t in texts if t is not lt and t is not ic and abs(t.cy - cy) < 0.4 * t.h and 0 <= t.box[0] - ic.box[2] + 2 <= lt.h]
        rt = min(right, key=lambda t: t.box[0]) if right else None
        th = _ink_h(img, lt.box)
        if th is None:
            continue
        # vùng mực của icon chỉ lấy trong dải dọc của dòng chữ (hộp icon có thể đã nới vuông)
        band = (ic.box[0] - 3, lt.box[1], ic.box[2] + 3, lt.box[3])
        ink = _ink(img, band)
        if ink is None or not ink.any():
            continue
        bw = ink.shape[1]
        cs = [c for c in _comps(ink) if c[0] > 0 and c[0] + c[2] < bw]  # mảnh chạm mép = nét chữ bên cạnh
        if not cs:
            continue
        if short and not (len(cs) == 1 and cs[0][3] <= max(3, 0.25 * th[0]) and cs[0][2] >= 2 * cs[0][3]):
            continue  # chữ 1 ký tự thật, không phải dấu gạch
        hmax = max(c[3] for c in cs)
        if len(cs) == 1 and cs[0][3] <= max(3, 0.25 * th[0]) and cs[0][2] >= 2 * cs[0][3]:
            todo.append((lt, ic, rt, "–"))
        elif len(cs) >= 2 and hmax <= 1.05 * th[0] and all(b[0] >= a[0] + 0.5 * a[2] for a, b in zip(cs, cs[1:])):
            todo.append((lt, ic, rt, None))
    if not todo:
        return els
    reread = [(lt, ic, rt) for lt, ic, rt, g in todo if g is None]
    got = {}
    if reread:
        from artemis.utils.local_ocr import local_ocr_settings, read_unread
        rs = []
        for lt, ic, rt in reread:
            x2 = (rt or ic).box[2]
            rs.append({"unread": True, "position": [{"x": lt.box[0], "y": lt.box[1]}, {"x": x2, "y": lt.box[3]}]})
        read_unread(cv2.imencode(".jpg", img)[1].tobytes(), rs, local_ocr_settings())
        for (lt, ic, rt), r in zip(reread, rs):
            got[id(ic)] = str(r.get("text") or "").strip()
    drop = set()
    for lt, ic, rt, g in todo:
        if id(lt) in drop or (rt is not None and id(rt) in drop):
            continue
        if g is not None:
            label = f"{lt.label} {g}" + (f" {rt.label}" if rt is not None else "")
        else:
            label = got.get(id(ic), "")
            want = len(lt.label) + (len(rt.label) if rt is not None else 0) + 1
            if not label.startswith(lt.label[:max(1, min(3, len(lt.label)))]) or len(label) < want:
                continue  # đọc lại không ra chữ nối tiếp: giữ nguyên
        x2 = (rt or ic).box[2]
        lt.box = (lt.box[0], lt.box[1], max(lt.box[2], x2), lt.box[3])
        lt.label = label
        drop.add(id(ic))
        if rt is not None:
            drop.add(id(rt))
    return [e for e in els if id(e) not in drop]


_RANGE_Q = None


def fix_range_dash(els: list) -> list:
    """VietOCR không có ký tự "–": đọc thành "?" ("Dec 27, 2026 ? Jan 2, 2027"). Dấu "?" đứng riêng giữa hai từ,
    ngay sau một chữ số, là dấu gạch khoảng (ngày, giá, giờ)."""
    import re
    global _RANGE_Q
    if _RANGE_Q is None:
        _RANGE_Q = re.compile(r"(?<=\d) \? (?=\w)")
    for e in els:
        if e.kind == "text" and " ? " in e.label:
            e.label = _RANGE_Q.sub(" – ", e.label)
    return els
