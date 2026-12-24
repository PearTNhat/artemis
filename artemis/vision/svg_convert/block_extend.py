"""Khối nền dò hụt vì nền chuyển sắc (banner vàng -> hồng): chữ bên trong tràn qua mép khối là dấu hiệu khối bị
cắt. Nới khối theo hướng chữ tràn, chừng nào cột ảnh ngay trong mép trên/dưới khối còn khác nền trang.
Ảnh/icon nằm vắt qua mép mới thì bị cắt theo mép (logo bị banner bo góc che một phần)."""
from __future__ import annotations

import numpy as np


def _far(a, b, thr=25.0) -> bool:
    return float(np.linalg.norm(np.asarray(a, float) - np.asarray(b, float))) > thr


def extend_cut_blocks(img, els: list, page_bg, unit: float) -> list:
    H, W = img.shape[:2]
    texts = [e for e in els if e.kind == "text"]
    for b in els:
        if b.kind != "block" or b.h < 24 * unit or b.w >= 0.95 * W:
            continue
        x1, y1, x2, y2 = b.box
        over_r = [t for t in texts if y1 <= t.cy <= y2 and t.box[0] < x2 and t.box[2] > x2 + 8 * unit
                  and x1 <= t.box[0]]
        over_l = [t for t in texts if y1 <= t.cy <= y2 and t.box[2] > x1 and t.box[0] < x1 - 8 * unit
                  and t.box[2] <= x2]
        rows = [min(H - 1, y1 + max(2, int(2 * unit))), max(0, y2 - max(2, int(2 * unit)) - 1)]

        bc = np.array([int(b.color[5:7], 16), int(b.color[3:5], 16), int(b.color[1:3], 16)]) if b.color else None

        loose = [False]

        def inside_col(x):
            # khác nền trang (banner nhạt chỉ cách nền trắng ~20) và còn gần màu khối (nền chuyển sắc dần,
            # không phải ảnh/khối khác nằm cạnh); sau khi đã chạm logo in trong banner thì chỉ cần khác nền trang
            return all(_far(img[r, x], page_bg, 12.0) and (loose[0] or bc is None or not _far(img[r, x], bc, 70.0))
                       for r in rows)

        imgs = [e for e in els if e.kind == "image" and e.box[1] >= y1 - 4 * unit and e.box[3] <= y2 + 4 * unit]
        nx1, nx2 = x1, x2
        if over_r:
            x = x2
            miss = 0
            while x < W - 1 and miss < 3:
                miss = 0 if inside_col(x) else miss + 1
                x += 1
                if miss and not loose[0] and any(abs(im.box[0] - (x - miss)) <= 4 * unit for im in imgs):
                    loose[0], miss = True, 0  # chạm mép logo/ảnh trong banner: đi tiếp qua ảnh
            nx2 = x - miss
            if nx2 < max(t.box[2] for t in over_r):
                nx2 = x2  # không phủ hết chữ tràn: không phải nền liền của khối
        if over_l:
            x = x1
            miss = 0
            while x > 0 and miss < 3:
                miss = 0 if inside_col(x) else miss + 1
                x -= 1
            nx1 = x + miss
            if nx1 > min(t.box[0] for t in over_l):
                nx1 = x1
        if (nx1, nx2) == (x1, x2):
            continue
        b.box = (nx1, y1, nx2, y2)
        for e in els:  # ảnh/icon vắt qua mép mới của khối: phần ngoài khối bị khối che (nằm dưới), cắt bỏ
            if e is b or e.kind not in ("image", "icon"):
                continue
            ex1, ey1, ex2, ey2 = e.box
            if ey1 >= y1 - 4 * unit and ey2 <= y2 + 4 * unit and ex1 < nx2 < ex2 and ex1 >= x2:
                e.box = (ex1, max(ey1, y1), nx2, min(ey2, y2))
    return els


def drop_split_fills(els: list, unit: float) -> list:
    """Chip nền trong suốt đặt trên nền đổi màu (tranh minh hoạ bắt đầu giữa chip): bộ dò khối thấy 2 dải màu xếp
    chồng + một khung viền có nhãn bao ngoài. Các dải không nhãn, cùng bề ngang với khung, nằm trong khung -> bỏ,
    chỉ giữ khung (một chip)."""
    frames = [e for e in els if e.kind in ("outline", "block") and e.label]
    drop = set()
    t = 4 * unit
    for f in frames:
        strips = [b for b in els if b.kind == "block" and not b.label and b is not f and id(b) not in drop
                  and abs(b.box[0] - f.box[0]) <= t and abs(b.box[2] - f.box[2]) <= t
                  and b.box[1] >= f.box[1] - 2 and b.box[3] <= f.box[3] + 2 and b.h < f.h]
        if not strips:
            continue
        if f.kind == "outline":  # khung viền chỉ có nét: lấy dải lớn nhất làm nền chip (giữ màu nền), bỏ khung
            keep = max(strips, key=lambda b: b.h)
            keep.box, keep.label, keep.state, keep.radius = f.box, f.label, f.state, max(keep.radius, f.radius)
            keep.i = f.i
            drop.add(id(f))
            strips = [b for b in strips if b is not keep]
        drop.update(id(b) for b in strips)
    return [e for e in els if id(e) not in drop]
