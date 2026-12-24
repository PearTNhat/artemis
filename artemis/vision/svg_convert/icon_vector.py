"""Vẽ lại icon/avatar nhỏ thành vector nhiều màu (không phải một màu đặc).

Cách làm: cắt vùng icon trên ảnh gốc, lấy màu nền cục bộ ở viền, gom các pixel khác nền thành tối đa k
nhóm màu (k-means), mỗi nhóm -> một <path> (đường viền giản lược, giữ lỗ). Nhóm lớn vẽ trước, nhóm nhỏ
(chi tiết) vẽ sau để nằm trên. Không phụ thuộc app: chỉ dựa vào màu và hình.
"""
from __future__ import annotations

import cv2
import numpy as np


def _hex(bgr) -> str:
    b, g, r = (int(max(0, min(255, round(float(v))))) for v in bgr)
    return f"#{r:02x}{g:02x}{b:02x}"


def contour_path(mask: np.ndarray, ox: int, oy: int, eps: float, min_area: float = 4) -> str:
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    parts = []
    for c in contours:
        if cv2.contourArea(c) < min_area:
            continue
        a = cv2.approxPolyDP(c, eps, True).reshape(-1, 2)
        if len(a) < 3:
            continue
        parts.append("M" + "L".join(f"{int(px) + ox},{int(py) + oy}" for px, py in a) + "Z")
    return "".join(parts)


def vectorize(img, box, unit: float, k: int = 4, bg=None, pad_dp: float = 2.0,
              thr: float = 40.0, keep_edge: bool = False, grow: bool = False) -> list[tuple[str, str]]:
    """Trả [(màu, path), ...] theo thứ tự vẽ. Rỗng nếu vùng không có hình rõ.

    bg: màu nền đã biết (BGR); None -> trung vị viền vùng cắt.
    keep_edge: giữ thành phần chạm mép (avatar/ô ảnh chiếm cả hộp).
    """
    H, W = img.shape[:2]
    p = max(1, int(pad_dp * unit))
    x1, y1 = max(0, int(box[0]) - p), max(0, int(box[1]) - p)
    x2, y2 = min(W, int(box[2]) + p), min(H, int(box[3]) + p)
    crop = img[y1:y2, x1:x2]
    if crop.shape[0] < 4 or crop.shape[1] < 4:
        return []
    c = crop.astype(np.float32)
    if bg is None:
        border = np.concatenate([c[0], c[-1], c[:, 0], c[:, -1]])
        bg = np.median(border, axis=0)
    ink = np.linalg.norm(c - np.asarray(bg, np.float32), axis=2) > thr
    if grow and not keep_edge:
        # hộp phát hiện thường cắt mất một phần icon: mở rộng cửa sổ, giữ các thành phần chạm hộp gốc,
        # bỏ thành phần chạm mép cửa sổ (nền/khối lớn bên cạnh)
        g = max(int(6 * unit), int(0.8 * max(box[2] - box[0], box[3] - box[1])))
        X1, Y1 = max(0, int(box[0]) - g), max(0, int(box[1]) - g)
        X2, Y2 = min(W, int(box[2]) + g), min(H, int(box[3]) + g)
        big = img[Y1:Y2, X1:X2].astype(np.float32)
        bb = np.concatenate([big[0], big[-1], big[:, 0], big[:, -1]])
        bgb = np.median(bb, axis=0)
        ink2 = (np.linalg.norm(big - bgb, axis=2) > thr).astype(np.uint8)
        num, lab, stats, _ = cv2.connectedComponentsWithStats(ink2, 8)
        bx1, by1, bx2, by2 = int(box[0]) - X1, int(box[1]) - Y1, int(box[2]) - X1, int(box[3]) - Y1
        keep = np.zeros(ink2.shape, bool)
        for j in range(1, num):
            x, y, w, h, a = stats[j]
            if x == 0 or y == 0 or x + w >= ink2.shape[1] or y + h >= ink2.shape[0]:
                continue
            if x + w < bx1 or x > bx2 or y + h < by1 or y > by2:
                continue
            keep |= lab == j
        if keep.sum() >= 6:
            ys, xs = np.nonzero(keep)
            x1, y1, x2, y2 = X1 + xs.min(), Y1 + ys.min(), X1 + xs.max() + 1, Y1 + ys.max() + 1
            c = big[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            ink = keep[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            keep_edge = True
    if not keep_edge:  # bỏ thành phần chạm mép (nét của khối bên cạnh), trừ khi bỏ thì mất gần hết
        num, lab, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
        inner = np.zeros_like(ink)
        for j in range(1, num):
            x, y, w, h, a = stats[j]
            if not (x == 0 or y == 0 or x + w >= ink.shape[1] or y + h >= ink.shape[0]):
                inner |= lab == j
        if inner.sum() >= 0.3 * ink.sum():
            ink = inner
    n = int(ink.sum())
    if n < max(6, 0.5 * unit * unit):
        return []
    px = c[ink]
    kk = int(min(k, max(1, n // 30)))
    if kk > 1:
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
        cv2.setRNGSeed(0)  # same icon -> same paths, whatever ran before (k-means++ draws from OpenCV's global RNG)
        _, labels, centers = cv2.kmeans(px, kk, None, crit, 2, cv2.KMEANS_PP_CENTERS)
        labels = labels.ravel()
        # gộp tâm gần nhau (khử răng cưa tạo ra nhiều sắc độ của cùng một màu)
        order = np.argsort(-np.bincount(labels, minlength=kk))
        merged = {}
        reps = []
        for j in order:
            tgt = next((r for r in reps if np.linalg.norm(centers[j] - centers[r]) < 38), None)
            if tgt is None:
                reps.append(j)
                merged[j] = j
            else:
                merged[j] = tgt
        labels = np.array([merged[v] for v in labels])
    else:
        labels = np.zeros(n, int)
        centers = px.mean(axis=0, keepdims=True)
        reps = [0]
    full = np.full(ink.shape, -1, int)
    full[ink] = labels
    eps = max(0.6, 0.35 * unit)
    out = []
    groups = []
    for r in reps:
        m = full == r
        if m.sum() < max(4, 0.003 * ink.size):
            continue
        col = c[m].mean(axis=0)
        groups.append((int(m.sum()), col, m))
    # nhóm lớn vẽ trước; mặt nạ của nhóm lớn được lấp lỗ để chi tiết nhỏ nằm trên không bị hở
    groups.sort(key=lambda g: -g[0])
    for i, (_, col, m) in enumerate(groups):
        mm = m.astype(np.uint8)
        if i == 0 and len(groups) > 1:
            later = np.zeros_like(mm)
            for _, _, m2 in groups[1:]:
                later |= m2.astype(np.uint8)
            mm = mm | later  # nền icon = cả hình, chi tiết vẽ đè lên
        mm = cv2.morphologyEx(mm, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
        d = compact_path(contour_path(mm, x1, y1, eps, min_area=max(3, 0.3 * unit * unit)))
        if d:
            out.append((_hex(col), d))
    return out


def paths_svg(paths: list[tuple[str, str]], meta: str = "") -> str:
    return f'<g{meta}>' + "".join(f'<path d="{d}" fill="{col}" fill-rule="evenodd"/>' for col, d in paths) + "</g>"


def compact_path(d: str, eps: float = 0.0, min_side: float = 0.0) -> str:
    """Viết lại path "M x,y L x,y ... Z" bằng toạ độ tương đối (ngắn hơn ~2 lần, không mất thông tin).
    eps > 0: giản lược thêm mỗi đường viền (Douglas–Peucker) trước khi viết."""
    import re as _re
    out = []
    for sub in _re.findall(r"M[^M]*", d):
        pts = [(int(a), int(b)) for a, b in _re.findall(r"(-?\d+),(-?\d+)", sub)]
        if len(pts) < 2:
            continue
        if min_side > 0:  # mảnh vụn (hạt JPEG, chấm nhiễu) nhỏ hơn min_side cả hai chiều: bỏ
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if max(xs) - min(xs) < min_side and max(ys) - min(ys) < min_side:
                continue
        if eps > 0 and len(pts) > 3:
            a = cv2.approxPolyDP(np.array(pts, np.int32).reshape(-1, 1, 2), eps, True).reshape(-1, 2)
            if len(a) < 3:
                continue
            pts = [tuple(map(int, p)) for p in a]
        x0, y0 = pts[0]
        seg = [f"M{x0} {y0}l"]
        px, py = x0, y0
        for x, y in pts[1:]:
            dx, dy = x - px, y - py
            seg.append(f"{dx}" + (f"{dy}" if dy < 0 else f" {dy}") + " ")
            px, py = x, y
        out.append("".join(seg).rstrip() + "z")
    return "".join(out)
