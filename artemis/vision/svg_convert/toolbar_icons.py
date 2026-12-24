"""Icon thanh công cụ đặt trên ảnh nền header (nút back trắng mảnh, nút hoá đơn trong đĩa mờ trên ảnh sân cỏ).

Trên ảnh nền lớn (pictorial) bộ dò icon bỏ mọi thứ như hình vẽ của chính ảnh. Nhưng icon thanh công cụ có vị trí cố
định theo chuẩn Android: cùng hàng với tiêu đề, ở khoảng lề TRÁI trước chữ đầu tiên (nút điều hướng) hoặc khoảng lề
PHẢI sau phần tử cuối cùng (nút hành động). Chỉ dò trong hai khoảng đó, trong dải dọc của hàng tiêu đề, ở 120 dp đầu
màn; nhận mảnh cỡ icon (12-40 dp, gần vuông) tương phản rõ với nền quanh nó."""
from __future__ import annotations

import cv2
import numpy as np


def _windows(row, els, W, unit):
    band = (int(min(t.box[1] for t in row) - 16 * unit), int(max(t.box[3] for t in row) + 16 * unit))
    on_row = [e for e in els if e.kind in ("text", "icon", "badge", "block", "outline", "image")
              and e.state != "pictorial" and e.box[1] < band[1] and e.box[3] > band[0] and e.w < 0.8 * W]
    left_end = min(t.box[0] for t in row) - 2
    out = []
    if left_end > 20 * unit and not any(e.box[0] < left_end for e in on_row if e not in row):
        out.append((int(4 * unit), band[0], left_end, band[1], "L"))
    right_start = max(e.box[2] for e in on_row) + 2
    if W - right_start > 20 * unit:
        out.append((right_start, band[0], W - int(4 * unit), band[1], "R"))
    return out


def _glyph_in_disc(img, box):
    """Nút tròn mờ trên ảnh: lấy hộp của ký hiệu ở lõi đĩa (khác màu đĩa), bỏ phần vân ảnh lộ qua đĩa."""
    x1, y1, x2, y2 = box
    q = int(0.18 * min(x2 - x1, y2 - y1))
    core = img[y1 + q:y2 - q, x1 + q:x2 - q].astype(np.int16)
    if core.size == 0:
        return None
    ink = (np.linalg.norm(core - np.median(core.reshape(-1, 3), axis=0), axis=2) > 70).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    if n < 2:
        return None
    k = 1 + int(np.argmax(st[1:, 4]))
    big = [s for s in st[1:] if s[4] >= 0.15 * st[k][4]]
    gx1 = min(s[0] for s in big)
    gy1 = min(s[1] for s in big)
    gx2 = max(s[0] + s[2] for s in big)
    gy2 = max(s[1] + s[3] for s in big)
    return (x1 + q + gx1, y1 + q + gy1, x1 + q + gx2, y1 + q + gy2)


def toolbar_icons(img, els: list, unit: float, make_icon) -> list:
    H, W = img.shape[:2]
    walls = [e for e in els if e.kind == "image" and e.state == "pictorial"]
    if not walls:
        return []
    top = 120 * unit
    texts = sorted((t for t in els if t.kind == "text" and t.state != "status-bar" and t.cy < top
                    and any(w.box[1] <= t.cy <= w.box[3] for w in walls)), key=lambda t: t.cy)
    rows: list[list] = []
    for t in texts:  # gom hàng: tâm dọc lệch < 24 dp (hai dòng "GIAO NGAY" + địa chỉ là một hàng tiêu đề)
        if rows and abs(t.cy - np.mean([r.cy for r in rows[-1]])) < 24 * unit:
            rows[-1].append(t)
        else:
            rows.append([t])
    out = []
    for row in rows:
        for x1, y1, x2, y2, side in _windows(row, els, W, unit):
            y1, y2 = max(0, y1), min(H, y2)
            crop = img[y1:y2, x1:x2].astype(np.int16)
            if crop.size == 0:
                continue
            border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
            ink = (np.linalg.norm(crop - np.median(border, axis=0), axis=2) > 70).astype(np.uint8)
            ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((max(3, int(2 * unit)),) * 2, np.uint8))
            n, _, st, _ = cv2.connectedComponentsWithStats(ink, 8)
            best = None
            for k in range(1, n):
                bx, by, bw, bh, ar = st[k]
                if not (12 * unit <= max(bw, bh) <= 40 * unit and min(bw, bh) >= 8 * unit and 0.5 <= bw / bh <= 2):
                    continue
                if (bx == 0 and side == "L") or (bx + bw >= x2 - x1 and side == "R") or by == 0 or by + bh >= y2 - y1:
                    continue  # chạm mép ngoài cửa sổ: mẩu của hình nền lớn hơn (mép trong giáp phần tử đã có thì được)
                if best is None or ar > best[4]:
                    best = st[k]
            if best is None:
                continue
            bx, by, bw, bh, _ = best
            box = (x1 + int(bx), y1 + int(by), x1 + int(bx + bw), y1 + int(by + bh))
            if min(bw, bh) >= 30 * unit:
                box = _glyph_in_disc(img, box) or box
            ic = make_icon(box)
            if ic is not None:
                out.append(ic)
    return out
