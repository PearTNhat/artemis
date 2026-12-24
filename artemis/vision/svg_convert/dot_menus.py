"""Nút menu ⋮ / ⋯ mà OCR không đọc ra ký tự nào (3 chấm nhỏ ~2.5 dp, bị bộ dò icon bỏ vì quá nhỏ).

Bước nhận ⋮ chính dựa trên hộp chữ OCR ("8", ":"). Ở đây dò thẳng trên ảnh: 3 chấm tròn đặc bằng nhau, thẳng
hàng (dọc hoặc ngang), cách đều 1.2-3.5 lần cỡ chấm, tương phản rõ với nền cục bộ, quanh cụm không có mực khác
(không phải dấu chấm trong chữ, không phải hoa văn ảnh), không nằm trên chữ/icon/ảnh đã có."""
from __future__ import annotations

import cv2
import numpy as np


def _hit(box, els) -> bool:
    for e in els:
        if e.kind in ("text", "icon", "image", "badge", "radio", "checkbox", "switch", "slider"):
            if box[0] < e.box[2] and e.box[0] < box[2] and box[1] < e.box[3] and e.box[1] < box[3]:
                return True
    return False


def free_dot_menus(img, els: list, unit: float) -> list:
    """Trả về danh sách (box, nhãn) của các nút ⋮/⋯ tìm được."""
    H, W = img.shape[:2]
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.int16)
    k = int(12 * unit) | 1
    loc = cv2.medianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), k).astype(np.int16)
    ink = (np.abs(g - loc) > 60).astype(np.uint8)
    ink[:int(26 * unit)] = 0  # thanh trạng thái
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    lo, hi = 1.5 * unit, 5 * unit
    dots = [st[i] for i in range(1, n) if lo <= st[i][2] <= hi and lo <= st[i][3] <= hi
            and 0.75 <= st[i][2] / st[i][3] <= 1.33 and st[i][4] >= 0.55 * st[i][2] * st[i][3]]
    if len(dots) < 3:
        return []
    c = np.array([[d[0] + d[2] / 2, d[1] + d[3] / 2, (d[2] + d[3]) / 2, d[4]] for d in dots])
    out, used = [], set()
    order = np.argsort(c[:, 1])
    for a in order:
        if a in used:
            continue
        s = c[a, 2]
        for vertical in (True, False):
            ax, cr = (1, 0) if vertical else (0, 1)
            near = [b for b in range(len(c)) if b != a and b not in used and abs(c[b, cr] - c[a, cr]) <= 0.3 * s
                    and 0 < c[b, ax] - c[a, ax] <= 8 * s and abs(c[b, 2] - s) <= 0.3 * s
                    and 0.67 <= c[b, 3] / c[a, 3] <= 1.5]
            near.sort(key=lambda b: c[b, ax])
            if len(near) < 2:
                continue
            b1, b2 = near[0], near[1]
            g1, g2 = c[b1, ax] - c[a, ax], c[b2, ax] - c[b1, ax]
            if not (1.2 * s <= g1 <= 3.5 * s and 0.8 * g1 <= g2 <= 1.25 * g1):
                continue
            if len(near) > 2 and c[near[2], ax] - c[b2, ax] <= 1.25 * g1:
                continue  # 4 chấm trở lên: đường chấm, không phải nút menu
            idx = [a, b1, b2]
            x1 = int(min(dots[i][0] for i in idx))
            y1 = int(min(dots[i][1] for i in idx))
            x2 = int(max(dots[i][0] + dots[i][2] for i in idx))
            y2 = int(max(dots[i][1] + dots[i][3] for i in idx))
            box = (x1, y1, x2, y2)
            if y2 >= H - 2 * unit or x2 >= W - 2 * unit or x1 <= 2 * unit:
                continue  # chạm mép màn: mảnh bị cắt
            if _hit(box, els):
                continue
            # vòng quanh cụm (rộng ~ khoảng cách chấm) sạch mực: nút đứng riêng
            p = int(g1)
            r1, r2, q1, q2 = max(0, y1 - p), min(H, y2 + p), max(0, x1 - p), min(W, x2 + p)
            ring = ink[r1:r2, q1:q2].copy()
            ring[y1 - r1:y2 - r1, x1 - q1:x2 - q1] = 0
            if ring.sum() > 0.02 * ring.size:
                continue
            used.update(idx)
            out.append((box, "⋮" if vertical else "⋯"))
            break
    return out
