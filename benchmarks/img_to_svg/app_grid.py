"""Lưới icon ứng dụng (màn hình chính, ngăn kéo ứng dụng, lưới thư mục) trên hình nền ảnh.

Trên hình nền ảnh (pictorial) bộ dò icon chỉ bắt được một phần icon, và tên app bên dưới chỉ được đọc khi đã có icon.
Lưới app luôn đều: các icon cùng cỡ, thẳng cột, thẳng hàng. Từ các icon đã dò được suy ra cột/hàng, rồi kiểm từng
ô giao còn trống: có icon nếu dải ngay trong mép ô khác hẳn dải ngay ngoài mép (icon có nền riêng, nổi trên hình nền).
Sau đó đọc tên app dưới mỗi icon chưa có tên (OCR vùng ngay dưới icon)."""
from __future__ import annotations

import dataclasses

import cv2
import numpy as np


def _clusters(vals, tol):
    vals = sorted(vals)
    out = []
    for v in vals:
        if out and v - np.mean(out[-1]) <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return out


def _edge_contrast(img, box, unit) -> float:
    """Độ khác màu trung vị giữa dải trong mép (3 dp) và dải ngoài mép (3 dp) của ô."""
    H, W = img.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in box)
    p = max(2, int(3 * unit))
    if x1 - p < 0 or y1 - p < 0 or x2 + p > W or y2 + p > H:
        return 0.0
    q = int(0.25 * (x2 - x1))  # chỉ lấy khúc giữa mỗi cạnh (góc bo của icon lộ nền)
    a = img.astype(np.int16)
    inner = np.concatenate([a[y1:y1 + p, x1 + q:x2 - q].reshape(-1, 3), a[y2 - p:y2, x1 + q:x2 - q].reshape(-1, 3),
                            a[y1 + q:y2 - q, x1:x1 + p].reshape(-1, 3), a[y1 + q:y2 - q, x2 - p:x2].reshape(-1, 3)])
    outer = np.concatenate([a[y1 - p:y1, x1 + q:x2 - q].reshape(-1, 3), a[y2:y2 + p, x1 + q:x2 - q].reshape(-1, 3),
                            a[y1 + q:y2 - q, x1 - p:x1].reshape(-1, 3), a[y1 + q:y2 - q, x2:x2 + p].reshape(-1, 3)])
    # so từng cặp điểm trong/ngoài cùng vị trí trên cạnh: icon -> khác nhau ở hầu hết vị trí
    n = min(len(inner), len(outer))
    d = np.linalg.norm(inner[:n] - outer[:n], axis=1)
    return float((d > 40).mean())


def _tight(img, box, x, color: str, ch: float):
    """Thu vùng đọc tên app về dải chữ thật: cột có điểm gần màu chữ tên app, nối liền quanh tâm ô (khe <= 0.6 chiều
    cao chữ). Bỏ lông/vân hình nền hai bên làm OCR dính ký tự rác ở đầu/cuối."""
    x1, y1, x2, y2 = (int(v) for v in box)
    reg = img[y1:y2, x1:x2].astype(np.int16)
    if reg.size == 0 or not color:
        return None
    c = np.array([int(color[5:7], 16), int(color[3:5], 16), int(color[1:3], 16)])
    m = np.linalg.norm(reg - c, axis=2) < 45
    cols = m[int(0.2 * m.shape[0]):int(0.85 * m.shape[0])].sum(axis=0) >= 2
    if not cols.any():
        return None
    mid = int(x - x1)
    gapmax = int(0.6 * ch)
    on = np.flatnonzero(cols)
    near = on[np.argmin(np.abs(on - mid))]
    if abs(near - mid) > 2 * ch:
        return None
    a = b = near
    while True:
        nxt = on[(on > b) & (on <= b + gapmax)]
        if not len(nxt):
            break
        b = nxt[-1]
    while True:
        prv = on[(on < a) & (on >= a - gapmax)]
        if not len(prv):
            break
        a = prv[0]
    pad = int(0.25 * ch)
    return (max(x1, x1 + a - pad), y1, min(x2, x1 + b + pad), y2)


def complete_app_grid(img, els: list, unit: float, make_image, make_text) -> list:
    H, W = img.shape[:2]
    walls = [e for e in els if e.kind == "image" and e.state == "pictorial"]
    if not walls:
        return els
    cand = [e for e in els if e.kind in ("icon", "image", "block", "tile") and e.state != "pictorial"
            and 40 * unit <= e.w <= 72 * unit and 0.8 <= e.w / max(1, e.h) <= 1.25]
    if len(cand) < 6:
        return els
    cols = [c for c in _clusters([e.cx for e in cand], 12 * unit) if len(c) >= 2]
    rows = [r for r in _clusters([e.cy for e in cand], 12 * unit)]
    if len(cols) < 3:
        return els
    cx = [float(np.mean(c)) for c in cols]
    gaps = np.diff(cx)
    if len(gaps) and (gaps.max() > 1.25 * gaps.min()):
        return els  # cột không đều: không phải lưới app
    S = float(np.median([max(e.w, e.h) for e in cand]))
    cy = [float(np.mean(r)) for r in rows]  # cả hàng 1 icon (thanh dock): ô trống bị loại bằng độ tương phản mép
    texts = [e for e in els if e.kind == "text"]
    added = []
    for y in cy:
        for x in cx:
            box = (int(x - S / 2), int(y - S / 2), int(x + S / 2), int(y + S / 2))
            if box[1] < 26 * unit or box[3] > H:
                continue
            if any(abs(e.cx - x) < S / 2 and abs(e.cy - y) < S / 2 for e in els
                   if e.kind in ("icon", "image", "block", "tile", "outline") and e.state != "pictorial"
                   and e.w < 2 * S):
                continue
            if not any(w.box[0] <= x <= w.box[2] and w.box[1] <= y <= w.box[3] for w in walls):
                continue
            named = any(abs(t.cx - x) < 0.6 * S and -4 * unit <= t.box[1] - box[3] <= 20 * unit for t in texts)
            if _edge_contrast(img, box, unit) < (0.3 if named else 0.6):
                continue  # ô trống (chỉ có hình nền); ô có tên app ngay dưới thì chắc chắn có icon
            added.append(make_image(box))
    els = els + added
    # tên app dưới icon: theo ô lưới (icon dò được có thể nhỏ hơn ô). Hàng không có sẵn tên nào (thanh dock) bỏ qua:
    # dock không có tên, đọc vùng dưới chỉ ra chữ rác từ hình nền.
    def occupied(x, y):
        return any(abs(e.cx - x) < S / 2 and abs(e.cy - y) < S / 2 for e in els
                   if e.kind in ("icon", "image", "block", "tile", "outline", "radio") and e.state != "pictorial"
                   and e.w < 2 * S)

    def caption(x, y):
        return [t for t in texts if abs(t.cx - x) < 0.6 * S and -4 * unit <= t.box[1] - (y + S / 2) <= 20 * unit]
    cells = [(x, y) for y in cy for x in cx if occupied(x, y)]
    caps = [c for x, y in cells for c in caption(x, y)]
    if not caps:
        return els
    ch = float(np.median([t.h for t in caps]))
    gap = float(np.median([max(0.0, min(t.box[1] - (y + S / 2) for x, y in cells if abs(t.cx - x) < 0.6 * S
                                        and -4 * unit <= t.box[1] - (y + S / 2) <= 20 * unit)) for t in caps]))
    half = 0.5 * (gaps.min() if len(gaps) else 2 * S) - 2 * unit
    todo = []
    for x, y in cells:
        if caption(x, y):
            continue
        if not any(caption(x2, y) for x2 in cx):
            continue  # hàng không có tên app nào (dock)
        y1 = int(y + S / 2 + gap - 0.15 * ch)
        box = (int(x - half), y1, int(x + half), int(y1 + 1.3 * ch))
        if box[3] > H:
            continue
        box = _tight(img, box, x, caps[0].color, ch) or box
        todo.append((x, box))
    if not todo:
        return els
    from artemis.utils.local_ocr import local_ocr_settings, read_unread
    rs = [{"unread": True, "position": [{"x": b[0], "y": b[1]}, {"x": b[2], "y": b[3]}]} for _, b in todo]
    read_unread(cv2.imencode(".jpg", img)[1].tobytes(), rs, local_ocr_settings())
    ref = caps[0]
    for (x, b), r in zip(todo, rs):
        s = str(r.get("text") or "").strip()
        if len(s) < 2 or not any(c.isalpha() for c in s):
            continue
        tw = min(b[2] - b[0], int(0.55 * ch * len(s)))
        els.append(make_text(dataclasses.replace(ref, box=(int(x - tw / 2), int(b[1] + 0.15 * ch),
                                                           int(x + tw / 2), int(b[1] + 1.15 * ch)), label=s)))
    return els
