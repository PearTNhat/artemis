"""Icon đứng một mình bị OCR đọc thành 1-2 ký tự ("18" cho icon lưới 4 ô, "8" cho clipboard, "0" cho thùng rác).

Khác lead_icons (icon đứng đầu một nhãn chữ, so được với chữ phía sau): ở đây không có chữ bên cạnh để so,
nên dựa vào hình nét mực: chữ/số là NÉT mảnh (mỗi mảnh liền phủ 30-55% hộp bao của nó, thường 1 mảnh mỗi ký tự),
còn icon dạng khối đặc gồm nhiều mảnh, mỗi mảnh gần như đặc kín (>= 75%). Đo trên 62 màn: chỉ 3 nhãn đạt, cả 3
đều là icon; không chữ/số thật nào đạt.
"""
from __future__ import annotations

import cv2
import numpy as np


def _ink(img, box):
    x1, y1, x2, y2 = (max(0, int(v)) for v in box)
    crop = img[y1:y2, x1:x2].astype(np.int16)
    if crop.size == 0 or crop.shape[0] < 6:
        return None
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    return np.linalg.norm(crop - np.median(border, axis=0), axis=2) > 60


def solid_glyph_icon(img, box, label: str) -> bool:
    """Nhãn 1-2 ký tự mà nét mực là >= 2 mảnh đặc (trung bình >= 75% hộp bao mỗi mảnh) -> là icon."""
    if not 1 <= len(label.strip()) <= 2:
        return False
    ink = _ink(img, box)
    if ink is None or not ink.any():
        return False
    n, _, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
    comps = [s for s in st[1:] if s[4] >= 6]
    if len(comps) < 2:
        return False
    if max(s[4] for s in comps) >= 0.4 * ink.size:
        return False  # một mảnh bao gần hết hộp chữ = nền của badge số ("29" trên đĩa trắng), chữ nằm trong
    return float(np.mean([s[4] / (s[2] * s[3]) for s in comps])) >= 0.75


def ink_box(img, box):
    """Hộp bao sát nét mực trong hộp chữ (để vẽ icon đúng chỗ, không theo hộp OCR rộng)."""
    ink = _ink(img, box)
    if ink is None or not ink.any():
        return tuple(int(v) for v in box)
    ys, xs = np.nonzero(ink)
    x1, y1 = int(box[0]), int(box[1])
    return (x1 + int(xs.min()), y1 + int(ys.min()), x1 + int(xs.max()) + 1, y1 + int(ys.max()) + 1)


def _frac_inside(a, b) -> float:
    ov = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ov / max(1, (a[2] - a[0]) * (a[3] - a[1]))


def fill_empty_buttons(img, els: list, unit: float, k: int, make_icon) -> list:
    """Khối cỡ nút (24-96 dp, gần vuông) không chữ, không icon bên trong (nút nổi FAB đè lên ảnh: bộ dò icon bỏ
    qua vùng ảnh) mà lõi có nét tương phản rõ với màu nút -> dò icon trong lõi. make_icon(box, paths) tạo El icon."""
    from icon_vector import vectorize
    added = []
    for b in els:
        if b.kind != "block" or b.label or not (24 * unit <= b.w <= 96 * unit and 24 * unit <= b.h <= 96 * unit):
            continue
        if not 0.6 <= b.w / max(1, b.h) <= 1.6:
            continue
        x1, y1, x2, y2 = b.box
        if any(o is not b and o.kind in ("icon", "text", "badge", "image") and x1 <= o.cx <= x2 and y1 <= o.cy <= y2
               and o.w < 0.95 * b.w for o in els):
            continue
        if any(o.kind == "image" and _frac_inside(b.box, o.box) >= 0.8 for o in els):
            continue  # khối nằm trong ảnh: là một phần của ảnh, không phải nút
        if any(o.kind == "text" and _frac_inside(o.box, b.box) > 0 for o in els):
            continue  # có chữ chạm vào: khối là thẻ/nhãn, không phải nút icon rỗng
        q = int(0.2 * min(b.w, b.h))
        core = img[y1 + q:y2 - q, x1 + q:x2 - q].astype(np.int16)
        if core.size == 0:
            continue
        fill = np.median(core.reshape(-1, 3), axis=0)
        ink = np.linalg.norm(core - fill, axis=2) > 80
        if not 0.03 <= ink.mean() <= 0.6:
            continue
        ys, xs = np.nonzero(ink)
        box = (x1 + q + int(xs.min()), y1 + q + int(ys.min()), x1 + q + int(xs.max()) + 1, y1 + q + int(ys.max()) + 1)
        if max(box[2] - box[0], box[3] - box[1]) > 0.55 * min(b.w, b.h):
            continue  # icon của nút chiếm <= ~55% cạnh nút (24 dp trong 40-56 dp); hình to hơn là ảnh trong khung
        paths = vectorize(img, box, unit, k=k, grow=True)
        if paths:
            added.append(make_icon(box, paths))
    return els + added


def trail_icon(img, t) -> tuple | None:
    """Icon đứng cuối dòng bị đọc thành 2 ký tự ("455.240đ co": "co" là icon xu). Trả về (hộp icon, hộp chữ còn
    lại, nhãn còn lại) hoặc None. Chỉ nhận khi từ cuối 2 ký tự nhưng nét mực cuối là một khối (các mảnh chồng
    nhau theo chiều ngang, như vé + dấu tích), gần vuông (rộng/cao 0.8-1.3) và cao bằng phần chữ còn lại: chữ thật
    2 ký tự ("cm", "kg", "OK") là hai mảnh nằm cạnh nhau."""
    tok = t.label.split()
    if t.lines or len(tok) < 2 or len(tok[-1]) != 2:
        return None
    ink = _ink(img, t.box)
    if ink is None:
        return None
    h = t.box[3] - t.box[1]
    cols = np.flatnonzero(ink.any(axis=0))
    if len(cols) < 2:
        return None
    br = np.flatnonzero(np.diff(cols) > max(2, 0.2 * h))
    if not len(br):
        return None
    a, b = cols[br[-1] + 1], cols[-1] + 1
    last, rest = ink[:, a:b], ink[:, :cols[br[-1]] + 1]
    n, _, st, _ = cv2.connectedComponentsWithStats(last.astype(np.uint8), 8)
    comps = sorted((s for s in st[1:] if s[4] >= 6), key=lambda s: s[0])
    if not comps:
        return None
    reach = comps[0][0] + comps[0][2]
    for c in comps[1:]:  # các mảnh nằm cạnh nhau theo chiều ngang = từng chữ cái; icon thì các mảnh chồng lên nhau
        if c[0] >= reach:
            return None
        reach = max(reach, c[0] + c[2])
    rys = np.flatnonzero(rest.any(axis=1))
    lys = np.flatnonzero(last.any(axis=1))
    if not len(rys) or not len(lys):
        return None
    rh, ih, iw = rys[-1] - rys[0] + 1, lys[-1] - lys[0] + 1, b - a
    if not (0.8 <= iw / ih <= 1.45 and ih >= 0.9 * rh):
        return None
    if max(c[2] for c in comps) < 0.75 * iw:
        return None  # icon có một thân chính phủ gần hết bề ngang; hai chữ chồng nét ("Lý") thì mỗi chữ chỉ ~một nửa
    x1, y1, x2, y2 = t.box
    icon = (x1 + int(a), y1 + int(lys[0]), x1 + int(b), y1 + int(lys[-1]) + 1)
    keep = (x1, y1, x1 + int(cols[br[-1]]) + 1, y2)
    return icon, keep, " ".join(tok[:-1])
