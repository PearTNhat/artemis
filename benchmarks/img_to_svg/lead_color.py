"""Icon đầu nhãn khác màu chữ mà OCR không đọc ra ký tự nào, chỉ nới hộp chữ trùm lên ("📈 Kfc" -> "Kfc").

Nhận khi cụm mực đầu tiên của hộp chữ tách khỏi phần còn lại một khe >= 0.2 chiều cao chữ, có màu khác hẳn màu
phần chữ còn lại (> 80) và có dáng icon (rộng >= cao, hoặc cao hơn hẳn chữ). Chữ thật cùng một màu nên không bị đụng;
chữ nhiều màu (logo) thường không có khe rộng giữa các chữ cái."""
from __future__ import annotations

import numpy as np


def colored_lead_icon(img, t, ink):
    """Trả về (hộp icon, hộp chữ còn lại) hoặc None."""
    if ink is None or not ink.any():
        return None
    h = t.h
    cols = np.flatnonzero(ink.any(axis=0))
    if len(cols) < 2:
        return None
    br = np.flatnonzero(np.diff(cols) > max(2, 0.2 * h))
    if not len(br):
        return None
    a, b, c = cols[0], cols[br[0]] + 1, cols[br[0] + 1]
    if cols[-1] + 1 - c < 1.0 * h:
        return None  # phần sau quá ngắn: không phải "icon + nhãn" ("$$$" mức giá: "$" đậm + "$$" nhạt)
    if b - a > 1.6 * h or a > 0.5 * h:
        return None  # cụm đầu quá rộng (một từ) hoặc không sát mép trái hộp
    x1, y1 = int(t.box[0]), int(t.box[1])
    crop = img[y1:y1 + ink.shape[0], x1:x1 + ink.shape[1]].astype(np.int16)
    head, rest = crop[:, a:b][ink[:, a:b]], crop[:, c:][ink[:, c:]]
    if len(head) < 6 or len(rest) < 20:
        return None
    if np.linalg.norm(np.median(head, axis=0) - np.median(rest, axis=0)) <= 80:
        return None
    rows = np.flatnonzero(ink[:, a:b].any(axis=1))
    rrows = np.flatnonzero(ink[:, c:].any(axis=1))
    ih, rh = rows[-1] - rows[0] + 1, rrows[-1] - rrows[0] + 1
    if not ((b - a) / ih >= 0.95 or ih / rh >= 1.15):
        return None
    return (x1 + int(a), y1, x1 + int(b), int(t.box[3])), (x1 + int(c), y1, int(t.box[2]), int(t.box[3]))
