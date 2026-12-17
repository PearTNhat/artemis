"""Khung viền vuông vức mà bên trong là ảnh nhạt màu (áp phích hồng, ảnh phủ mờ của quán đóng cửa).

``_photo_inside`` (độ lệch chuẩn > 30) bỏ sót ảnh ít tương phản: ảnh quán thành khung ``outline``, chữ trên logo thành
tên quán hoặc khung không có số và biến mất khỏi danh sách (run bb54c25d, L-179). Dấu hiệu bền hơn là vân: ảnh chụp/áp
phích hầu như không có ô 8 px nào phẳng, còn nút, thẻ, ô số thì phần lớn là phẳng.
Đo trên 600 ảnh trace: ảnh thật có tỉ lệ ô phẳng <= 0.11; nút/thẻ/ô số >= 0.64."""
from __future__ import annotations

import cv2
import numpy as np

FLAT_STD = 1.5  # ô 8 px có độ lệch chuẩn nhỏ hơn mức này là phẳng
MAX_FLAT = 0.3
MAX_TOP_COLOUR = 0.4  # một màu chiếm hơn mức này: thẻ / nút có nền
MIN_W, MAX_W = 0.1, 0.6  # theo chiều rộng màn: cỡ ảnh thu nhỏ của một mục


def textured_frame(img, box) -> bool:
    W = img.shape[1]
    x1, y1, x2, y2 = (max(0, int(v)) for v in box)
    w, h = x2 - x1, y2 - y1
    if w <= 0 or not (MIN_W * W <= w <= MAX_W * W and 0.6 <= h / w <= 1.6):
        return False
    m = max(2, int(0.1 * min(w, h)))
    reg = img[y1 + m:y2 - m, x1 + m:x2 - m]
    rows, cols = reg.shape[0] // 8, reg.shape[1] // 8
    if rows < 4 or cols < 4:
        return False
    q = (reg // 16).reshape(-1, 3).astype(np.int32)
    top = np.bincount(q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]).max() / len(q)
    g = cv2.cvtColor(reg, cv2.COLOR_BGR2GRAY)[:rows * 8, :cols * 8].astype(np.float32)
    flat = (g.reshape(rows, 8, cols, 8).std(axis=(1, 3)) < FLAT_STD).mean()
    return top <= MAX_TOP_COLOUR and flat <= MAX_FLAT
