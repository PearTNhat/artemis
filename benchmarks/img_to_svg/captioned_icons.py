"""Icon nằm trên hình nền/ảnh (màn hình chính, lưới ứng dụng, bảng chia sẻ).

Mẫu giao diện chung: icon vuông bo góc đứng ngay trên một nhãn chữ ngắn, căn giữa theo nhãn. Trên hình nền,
bộ dò icon thường không tách được icon khỏi ảnh. Ở đây: với mỗi nhãn ngắn nằm trong vùng ảnh lớn, thử các ô
vuông phía trên nhãn (cỡ 36–64 dp) và chọn ô có viền "mạnh" nhất (độ lớn gradient dọc chu vi so với bên ngoài).
Không phụ thuộc app: chỉ dựa vào hình học nhãn–icon và cạnh ảnh.
"""
from __future__ import annotations

import cv2
import numpy as np


def _grad(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.magnitude(gx, gy)


def _ring_energy(ii, x1, y1, s, t):
    """Trung bình gradient trên dải chu vi dày t của ô vuông (x1, y1, s); ii = ảnh tích phân của gradient."""
    H, W = ii.shape[0] - 1, ii.shape[1] - 1
    if x1 < 0 or y1 < 0 or x1 + s > W or y1 + s > H:
        return -1.0

    def box(a, b, c, d):  # tổng trên [a:c) x [b:d)
        return ii[d, c] - ii[b, c] - ii[d, a] + ii[b, a]
    tot = box(x1, y1, x1 + s, y1 + s)
    n = s * s
    if s > 2 * t:
        tot -= box(x1 + t, y1 + t, x1 + s - t, y1 + s - t)
        n -= (s - 2 * t) ** 2
    return float(tot) / max(1, n)


def find_captioned_icons(img, labels: list[tuple[int, int, int, int]], regions: list[tuple[int, int, int, int]],
                         unit: float) -> list[tuple[int, int, int, int]]:
    """labels: hộp nhãn chữ; regions: vùng ảnh lớn. Trả các hộp icon tìm được (toạ độ ảnh gốc)."""
    mag = cv2.integral(_grad(img).astype(np.float64))
    out = []
    for lx1, ly1, lx2, ly2 in labels:
        lw, lh = lx2 - lx1, ly2 - ly1
        if lw > 90 * unit or lh > 22 * unit or lh < 4 * unit:
            continue
        cx = (lx1 + lx2) / 2
        if not any(r[0] <= cx <= r[2] and r[1] <= ly1 <= r[3] for r in regions):
            continue
        best, best_box = 0.0, None
        t = max(2, int(1.5 * unit))
        for sdp in range(36, 66, 2):
            s = int(sdp * unit)
            for gap_dp in (2, 4, 6, 8, 10, 12):
                y1 = int(ly1 - gap_dp * unit - s)
                x1 = int(cx - s / 2)
                e_in = _ring_energy(mag, x1, y1, s, t)
                if e_in < 0:
                    continue
                # so với dải ngay bên ngoài (hình nền): viền icon phải nổi hơn hẳn
                o = max(2, int(3 * unit))
                e_out = _ring_energy(mag, x1 - o, y1 - o, s + 2 * o, t)
                score = e_in - 0.6 * max(0.0, e_out)
                if score > best:
                    best, best_box = score, (x1, y1, x1 + s, y1 + s)
        if best_box is not None and best > 25:
            out.append(best_box)
    return out


def detect_pictorial(img, unit: float, min_frac: float = 0.15) -> list[tuple[int, int, int, int]]:
    """Vùng tranh/bản đồ lớn mà bộ dò ảnh (dựa trên ô 'bận') bỏ sót vì phần lớn mịn: lưới ô 24 dp, ô 'nhiều màu'
    = >= 4 nhóm màu chiếm > 2% và có cạnh. Giữ thành phần liền khối, lớn (>= min_frac màn hình), đặc (>= 60%)."""
    H, W = img.shape[:2]
    cell = max(8, int(24 * unit))
    top = int(30 * unit)
    q = (img // 24).astype(np.int32)
    code = q[..., 0] * 121 + q[..., 1] * 11 + q[..., 2]
    ed = cv2.Canny(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 40, 120) > 0
    gh, gw = (H - top) // cell, W // cell
    m = np.zeros((gh, gw), np.uint8)
    for r in range(gh):
        y = top + r * cell
        for c in range(gw):
            x = c * cell
            blk = code[y:y + cell, x:x + cell].ravel()
            _, n = np.unique(blk, return_counts=True)
            if (n > 0.02 * blk.size).sum() >= 4 and ed[y:y + cell, x:x + cell].mean() > 0.02:
                m[r, c] = 1
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    num, _, st, _ = cv2.connectedComponentsWithStats(m, 4)
    out = []
    for x, y, w, h, a in st[1:]:
        if w * h >= min_frac * gh * gw and a / (w * h) >= 0.6 and w >= 0.5 * gw:
            out.append((x * cell, top + y * cell, min(W, (x + w) * cell), min(H, top + (y + h) * cell)))
    return out
