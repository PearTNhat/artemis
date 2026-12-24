"""Hai ảnh dòng chữ có đúng là MỘT dòng không, so từng đoạn cỡ một ký tự (L-183).

Tương quan cả dòng (>= 0.95) không thấy một con số đổi: "Chọn Ly 2" / "Chọn Ly 3" giống nhau 0.956,
"Thêm vào giỏ hàng - 42.000" / "- 60.000" giống nhau 0.967, nên bộ đệm trả chữ của màn trước cho màn sau.
Cùng một dòng thì cỡ chữ không đổi giữa hai màn: cắt sát nét mực, so ở kích thước gốc, lấy đoạn lệch nhiều nhất.
Đo trên 847 lần lấy lại chữ của 78 màn thật: cùng dòng <= 0.022 (99.8%), khác một con số >= 0.038.
"""

from __future__ import annotations

import cv2
import numpy as np

SAME_MAX = 0.03
_PAD = 3


def ink_of(crop) -> np.ndarray | None:
    """Độ đậm nét mực 0..255 (không phụ thuộc màu chữ/nền), cắt sát chữ."""
    if crop is None or not crop.size:
        return None
    g = crop.astype(np.int16)
    edge = np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]])
    d = np.abs(g - np.median(edge, axis=0)).max(axis=2).astype(np.float32)
    top = float(np.percentile(d, 99))
    if top < 12:
        return None
    d = np.clip(d / top, 0, 1)
    m = d > 0.35
    ys, xs = np.where(m.sum(axis=1) >= 2)[0], np.where(m.sum(axis=0) >= 2)[0]
    if len(ys) < 4 or len(xs) < 2:
        return None
    return (d[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1] * 255).astype(np.uint8)


def _placed(a, h: int, w: int, dy: int = 0, dx: int = 0):
    out = np.zeros((h + 2 * _PAD, w + 2 * _PAD), np.float32)
    out[_PAD + dy:_PAD + dy + a.shape[0], _PAD + dx:_PAD + dx + a.shape[1]] = a / 255.0
    return cv2.blur(out, (3, 3))


def same_line(a, b) -> bool:
    if a is None or b is None:
        return False
    if abs(a.shape[0] - b.shape[0]) > _PAD or abs(a.shape[1] - b.shape[1]) > max(4, 0.01 * a.shape[1]):
        return False
    h, w = max(a.shape[0], b.shape[0]), max(a.shape[1], b.shape[1])
    ref = _placed(a, h, w)
    k = max(6, h // 2)
    steps = sorted(((dy, dx) for dy in range(-_PAD, _PAD + 1) for dx in range(-_PAD, _PAD + 1)),
                   key=lambda s: abs(s[0]) + abs(s[1]))
    for dy, dx in steps:  # dòng giống hệt khớp ngay ở vị trí đầu
        diff = np.abs(ref - _placed(b, h, w, dy, dx)).sum(axis=0)
        if np.convolve(diff, np.ones(k), "same").max() / (k * h) < SAME_MAX:
            return True
    return False
