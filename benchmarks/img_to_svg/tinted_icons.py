"""Icon trên nền tô màu lớn không phải khối (header chuyển sắc, vùng màu đầu trang).

Bộ dò icon chính so từng điểm với màu nền trang: cả vùng nền màu thành một mảng "mực" khổng lồ nên icon bên trong
(nút back, trái tim) bị bỏ cùng mảng đó. Ở đây so với nền CỤC BỘ (trung vị cửa sổ ~40 dp, icon 24 dp bị lọc mất),
chỉ trong các mảng lớn đó, và chỉ nhận mảnh cỡ icon (8-48 dp) mà vòng quanh nó sạch (nền mịn, không phải tranh)."""
from __future__ import annotations

import cv2
import numpy as np


def _inside(a, b, frac=0.6) -> bool:
    ov = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ov >= frac * max(1, (a[2] - a[0]) * (a[3] - a[1]))


def tinted_icons(img, taken: list, page_bg, unit: float, make_icon) -> list:
    H, W = img.shape[:2]
    diff = np.linalg.norm(img.astype(np.int16) - np.asarray(page_bg, np.int16), axis=2) > 40
    n, lab, st, _ = cv2.connectedComponentsWithStats(diff.astype(np.uint8), 8)
    regions = [st[k] for k in range(1, n) if st[k][2] >= 0.6 * W and st[k][3] >= 48 * unit
               and st[k][4] >= 0.5 * st[k][2] * st[k][3]]
    if not regions:
        return []
    k = int(40 * unit) | 1
    small = cv2.resize(img, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    local = cv2.resize(cv2.medianBlur(small, max(3, (k // 4) | 1)), (W, H), interpolation=cv2.INTER_LINEAR)
    out = []
    for x, y, w, h, _ in regions:
        sub = img[y:y + h, x:x + w].astype(np.int16)
        loc = local[y:y + h, x:x + w].astype(np.int16)
        ink = (np.linalg.norm(sub - loc, axis=2) > 50).astype(np.uint8)
        for e in taken:  # chữ, khối, ảnh đã có
            if e.kind in ("text", "block", "image", "outline", "icon"):
                a1, b1, a2, b2 = (int(v) for v in e.box)
                ink[max(0, b1 - y - 2):max(0, b2 - y + 2), max(0, a1 - x - 2):max(0, a2 - x + 2)] = 0
        ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((max(3, int(2 * unit)),) * 2, np.uint8))
        m, lb, s2, _ = cv2.connectedComponentsWithStats(ink, 8)
        for j in range(1, m):
            bx, by, bw, bh, ar = s2[j]
            if not (8 * unit <= max(bw, bh) <= 48 * unit and min(bw, bh) >= 4 * unit and 0.4 <= bw / bh <= 2.5):
                continue
            box = (x + bx, y + by, x + bx + bw, y + by + bh)
            if box[1] < 26 * unit:
                continue  # thanh trạng thái
            # vòng quanh (rộng 0.5 cạnh) gần như không có mực khác: icon đứng riêng trên nền mịn, không phải tranh
            p = max(bw, bh) // 2
            r1, r2 = max(0, by - p), min(h, by + bh + p)
            c1, c2 = max(0, bx - p), min(w, bx + bw + p)
            ring = ink[r1:r2, c1:c2].copy()
            ring[by - r1:by - r1 + bh, bx - c1:bx - c1 + bw] = 0
            if ring.mean() > 0.03:
                continue
            g = cv2.cvtColor(img[y + r1:y + r2, x + c1:x + c2], cv2.COLOR_BGR2GRAY).astype(np.float32)
            keep = np.ones(g.shape, bool)
            keep[by - r1:by - r1 + bh, bx - c1:bx - c1 + bw] = False
            if g[keep].std() > 8:
                continue  # nền quanh có vân (ảnh chụp, tranh): không phải nền tô màu mịn
            if any(_inside(box, e.box, 0.5) for e in taken if e.kind in ("image", "icon")):
                continue
            ic = make_icon(box)
            if ic is not None:
                out.append(ic)
    return out
