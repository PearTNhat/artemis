"""Thanh tab đáy (bottom navigation): >= 4 nhãn ngắn thẳng hàng ở đáy màn, trải gần hết bề ngang, mỗi nhãn có một
icon ngay phía trên. Mẫu chuẩn Android, không phụ thuộc app.

Lỗi thường gặp khi thanh tab nằm ngay dưới lưới ảnh: vùng ảnh bị dò lấn xuống tận đáy màn, nuốt mất các icon tab
(bộ dò icon bỏ mọi thứ trong ảnh), và icon tab bị OCR đọc thành chữ ("2" cho icon người). Ở đây:
  - tìm hàng nhãn tab và icon phía trên từng nhãn (cụm mực tương phản với nền thanh, cỡ icon);
  - mép trên thanh = trên icon cao nhất một chút (hoặc vạch phân cách ngay trên đó nếu có);
  - ảnh/khối lấn xuống thanh bị cắt về mép trên thanh; chữ ngắn nằm trong ô icon là icon đọc nhầm: bỏ;
  - thêm icon tab (vẽ lại từ ảnh) và một vạch phân cách ở mép trên thanh."""
from __future__ import annotations

import cv2
import numpy as np


def _row_labels(els, W, H, unit):
    cand = [t for t in els if t.kind == "text" and t.state != "status-bar" and t.cy > H - 90 * unit
            and len(t.label.split()) <= 3 and t.w < 0.3 * W]
    if len(cand) < 4:
        return []
    h = float(np.median([t.h for t in cand]))
    cy = float(np.median([t.cy for t in cand]))
    row = sorted((t for t in cand if abs(t.cy - cy) < 0.5 * h), key=lambda t: t.cx)
    if len(row) < 4 or row[-1].cx - row[0].cx < 0.6 * W:
        return []
    gaps = np.diff([t.cx for t in row])
    if gaps.max() > 1.6 * gaps.min():
        return []  # không cách đều: không phải thanh tab
    return row


def _icon_above(img, t, unit, half):
    """Cụm mực cỡ icon trong ô ngay trên nhãn (cao <= 40 dp), so với màu nền thanh (trung vị quanh nhãn)."""
    H, W = img.shape[:2]
    x1, x2 = int(max(0, t.cx - half)), int(min(W, t.cx + half))
    y2 = int(t.box[1] - 1 * unit)
    y1 = int(max(0, y2 - 40 * unit))
    crop = img[y1:y2, x1:x2].astype(np.int16)
    if crop.size == 0:
        return None
    ring = np.concatenate([crop[:, 0], crop[:, -1], crop[-1]])
    ink = (np.linalg.norm(crop - np.median(ring, axis=0), axis=2) > 50).astype(np.uint8)
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((max(3, int(2 * unit)),) * 2, np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    best = None
    for k in range(1, n):
        bx, by, bw, bh, ar = st[k]
        if not (10 * unit <= max(bw, bh) <= 36 * unit and min(bw, bh) >= 6 * unit):
            continue
        if by == 0 or bx == 0 or bx + bw >= x2 - x1:
            continue  # chạm mép ô: phần của ảnh/nội dung phía trên
        if abs(x1 + bx + bw / 2 - t.cx) > 8 * unit:
            continue
        if best is None or by + bh > best[1] + best[3]:  # icon sát nhãn nhất
            best = st[k]
    if best is None:
        return None
    bx, by, bw, bh, _ = best
    return (x1 + int(bx), y1 + int(by), x1 + int(bx + bw), y1 + int(by + bh))


def _separator(img, y_from, y_to):
    """Hàng điểm ảnh đều màu chạy suốt bề ngang, khác hàng phía trên/dưới: vạch phân cách."""
    H = img.shape[0]
    for y in range(int(y_to), int(y_from), -1):
        row = img[y].astype(np.int16)
        med = np.median(row, axis=0)
        if (np.abs(row - med).max(axis=1) < 12).mean() < 0.7:
            continue
        dn = np.median(img[min(H - 1, y + 3)].astype(np.int16), axis=0)
        if np.linalg.norm(med - dn) > 6:
            return y
    return None


def bottom_tab_bar(img, els: list, dividers: list, unit: float, make_icon, make_divider):
    H, W = img.shape[:2]
    row = _row_labels(els, W, H, unit)
    if not row:
        return els, dividers
    half = 0.45 * float(np.min(np.diff([t.cx for t in row])))
    icons = [(t, _icon_above(img, t, unit, half)) for t in row]
    found = [b for _, b in icons if b is not None]
    if len(found) < 0.5 * len(row):
        return els, dividers
    top = min(b[1] for b in found) - 6 * unit
    sep = _separator(img, top - 16 * unit, top + 4 * unit)
    if sep is not None:
        top = sep
    top = int(top)
    out, clipped = [], False
    for e in els:
        if e.kind in ("image", "block", "outline") and e.state != "pictorial" and e.box[1] < top - 8 * unit < e.box[3] \
                and e.box[3] > top:
            e.box = (e.box[0], e.box[1], e.box[2], top)  # nội dung cuộn phía sau thanh: cắt ở mép trên thanh
            clipped = True
        if e.kind == "text" and e not in row and e.box[1] >= top and len(e.label.strip()) <= 2 and any(
                b is not None and b[0] - 4 * unit <= e.cx <= b[2] + 4 * unit and b[1] - 4 * unit <= e.cy <= b[3] + 4 * unit
                for _, b in icons):
            continue  # icon tab đọc nhầm thành chữ ("2")
        out.append(e)
    for t, b in icons:
        if b is None or any(e.kind in ("icon", "image", "block", "outline") and b[0] <= e.cx <= b[2]
                            and b[1] <= e.cy <= b[3] and e.w < 3 * (b[2] - b[0]) for e in out):
            continue  # ô tab đã có icon (dò được từ trước): giữ nguyên
        ic = make_icon(b)
        if ic is not None:
            out.append(ic)
    if (sep is not None or clipped) and not any(abs(d.box[1] - top) <= 4 * unit and d.box[2] - d.box[0] >= 0.9 * W for d in dividers):
        dividers.append(make_divider((0, top, W, top + max(1, int(0.5 * unit)))))
    return out, dividers
