"""Thanh trượt rãnh dày (kiểu Material 3 / ROM Android mới: độ sáng, âm lượng): một viên thuốc dài, phần bên trái
tô màu nhấn tới mức hiện tại, có thể có núm tròn sáng ở ranh giới.

Bộ dò khối/công tắc thấy nó thành nhiều mảnh (khối trái + khối phải, hoặc "công tắc" + khối, hoặc một khối liền mất
núm). Ở đây gom các mảnh liền nhau cùng hàng, cùng chiều cao, không có chữ, dài >= 6 lần cao; đo màu dọc đường
giữa để tìm núm. Bắt buộc có núm: thanh tiến trình (bộ nhớ, pin) trông giống hệt nhưng không có tay kéo, để
nguyên là khối tô màu; nút dài như "Mua ngay" không núm và có chữ bên trong.
"""
from __future__ import annotations

import numpy as np

_PARTS = ("block", "switch", "icon", "outline", "slider")


def _hex(c) -> str:
    b, g, r = (int(round(float(v))) for v in c)
    return f"#{r:02x}{g:02x}{b:02x}"


def _d(a, b) -> float:
    return float(np.linalg.norm(np.asarray(a, float) - np.asarray(b, float)))


def _profile(img, x1, x2, cy, h):
    """Màu theo cột dọc đường giữa rãnh (trung vị một dải mỏng quanh tâm)."""
    t = max(1, h // 6)
    band = img[max(0, cy - t):cy + t + 1, x1:x2].astype(np.float32)
    return np.median(band, axis=0)


def _scan(img, box, h0):
    """(tx, % , màu trái, màu phải, (tâm núm, bán kính, màu núm) | None) hoặc None nếu không phải thanh trượt."""
    x1, y1, x2, y2 = box
    cy = (y1 + y2) // 2
    prof = _profile(img, x1, x2, cy, h0)
    n = len(prof)
    if n < 6 * h0:
        return None
    a, b = int(0.5 * h0), int(1.0 * h0)
    left = np.median(prof[a:b], axis=0)
    lum = prof @ np.array([0.114, 0.587, 0.299], np.float32)  # ảnh BGR
    # núm: đoạn liền sáng gần nhất rãnh (trong 25 mức của điểm sáng nhất), khác màu phần đã tô, dài 0.4-1.3 lần cao
    bright = (lum >= lum.max() - 25) & np.array([_d(c, left) > 60 for c in prof])
    knob = None
    i = 0
    while i < n:
        if bright[i]:
            j = i
            while j < n and bright[j]:
                j += 1
            if 0.4 * h0 <= j - i <= 1.3 * h0 and (knob is None or j - i > 2 * knob[1]):
                knob = ((x1 + i + x1 + j) // 2, (j - i) // 2, np.median(prof[i:j], axis=0), j)
            i = j
        else:
            i += 1
    if knob is not None:
        end = knob[3]
        tail = prof[end + 2:n - 1]
        right = np.median(tail, axis=0) if len(tail) >= 3 else np.median(prof[n - b:n - a], axis=0)
        if len(tail) < 3 and _d(right, knob[2]) < 40:
            right = left * 0.6 + knob[2] * 0.4  # núm sát mép phải (gần 100%): không còn rãnh trống để đo
        knob = knob[:3]
    else:
        right = np.median(prof[n - b:n - a], axis=0)
    if knob is None:
        return None  # không núm: thanh tiến trình (bộ nhớ, pin) hoặc nút dài, không kéo được
    tx = knob[0]
    pct = round(100 * (tx - x1) / max(1, x2 - x1))
    if not 0 <= pct <= 100:
        return None
    return tx, pct, left, right, knob


def thick_sliders(img, els: list, unit: float, make_el) -> list:
    """Thay các cụm mảnh của thanh trượt rãnh dày bằng một phần tử slider (state "NN%", nhãn = dòng chữ ngay trên).
    make_el(kind, box) tạo phần tử cùng kiểu El của img_to_svg."""
    texts = [e for e in els if e.kind == "text"]

    def has_text(box):
        return any(box[0] <= t.cx <= box[2] and box[1] <= t.cy <= box[3] for t in texts)

    cands = [e for e in els if e.kind in _PARTS and 12 * unit <= e.h <= 32 * unit and not has_text(e.box)]  # < 12 dp: thanh tiến trình
    used: set[int] = set()
    out_new = []
    for seed in sorted(cands, key=lambda e: -e.w):
        if id(seed) in used or seed.kind == "icon":
            continue
        row = [e for e in cands if id(e) not in used and abs(e.cy - seed.cy) <= 0.35 * seed.h and e.h <= 1.6 * seed.h]
        row.sort(key=lambda e: e.box[0])
        # chuỗi liền nhau chứa seed
        chain = [seed]
        lo, hi = seed.box[0], seed.box[2]
        changed = True
        while changed:
            changed = False
            for e in row:
                if any(e is c for c in chain):
                    continue
                gap = max(e.box[0] - hi, lo - e.box[2])
                if gap <= max(seed.h, 6 * unit):
                    chain.append(e)
                    lo, hi = min(lo, e.box[0]), max(hi, e.box[2])
                    changed = True
        h0 = int(np.median([c.h for c in chain if c.kind != "icon"] or [seed.h]))
        cy = int(np.median([c.cy for c in chain if c.kind != "icon"] or [seed.cy]))
        box = (lo, cy - h0 // 2, hi, cy + h0 - h0 // 2)
        if box[2] - box[0] < 6 * h0 or has_text(box):
            continue
        if sum(c.w for c in chain if c.kind != "icon") < 0.6 * (box[2] - box[0]):
            continue  # phần lớn là icon rời (hàng sao đánh giá, hàng icon): không phải rãnh liền
        res = _scan(img, box, h0)
        if res is None:
            continue
        tx, pct, left, right, knob = res
        sl = make_el("slider", box)
        sl.state = f"{pct}%"
        sl.path = f"{tx}"
        sl.children = [_hex(left)]
        sl.track = _hex(right)
        sl.color = _hex(knob[2]) if knob is not None else _hex(left)
        sl.radius = int(knob[1]) if knob is not None else 0
        sl.thick = True
        sl.i = -2  # cần đánh số lại (bấm được)
        above = [t for t in texts if 0 <= box[1] - t.box[3] <= 40 * unit and t.box[0] < box[2] and t.box[2] > box[0]]
        if above:
            sl.label = max(above, key=lambda t: t.box[3]).label
        for c in chain:
            used.add(id(c))
        # mảnh nằm trong rãnh (núm nhận thành icon/radio...) cũng bỏ
        for e in els:
            if e.kind in _PARTS + ("radio", "checkbox", "badge") and box[0] - 2 <= e.cx <= box[2] + 2 \
                    and box[1] - h0 // 2 <= e.cy <= box[3] + h0 // 2 and e.h <= 1.8 * h0:
                used.add(id(e))
        out_new.append(sl)
    if not out_new:
        return els
    return [e for e in els if id(e) not in used] + out_new
