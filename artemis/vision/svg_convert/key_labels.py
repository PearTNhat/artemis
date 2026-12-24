"""Phím bàn phím / bàn số mà OCR dòng bỏ sót ký tự ("8", "9", "0", "d", "j", "k"...): phím thành khối trống, ký tự
bị vẽ lại thành icon theo nét. Kết quả: phím chữ thường, phím vẽ đậm/viền, "9" bé tí, và AI không biết phím đó là gì.

Phím nằm trong hàng >= 5 khối cùng cỡ cùng màu, có >= 3 phím đã có nhãn: đọc lại cả hàng thành một dòng. Khi số ký tự
đúng bằng số phím và khớp các nhãn đã có, gán ký tự cho phím trống theo thứ tự, thay icon bên trong bằng chữ cùng
kiểu (màu, cỡ, đậm) với phím bên cạnh."""
from __future__ import annotations

import dataclasses

import cv2
import numpy as np


def _cd(a: str, b: str) -> float:
    if not (a and b):
        return 999.0
    return float(np.linalg.norm([int(a[i:i + 2], 16) - int(b[i:i + 2], 16) for i in (1, 3, 5)]))


def _ink_color(img, k):
    """Màu trung vị của nét trong lõi phím (điểm khác hẳn màu nền phím), dạng #rrggbb."""
    x1, y1, x2, y2 = (int(v) for v in k.box)
    q = int(0.15 * min(k.w, k.h))
    core = img[y1 + q:y2 - q, x1 + q:x2 - q].reshape(-1, 3).astype(np.int16)
    if not len(core):
        return None
    far = core[np.linalg.norm(core - np.median(core, axis=0), axis=1) > 60]
    if len(far) < 10:
        return None
    b, g, r = (int(v) for v in np.median(far, axis=0))
    return f"#{r:02x}{g:02x}{b:02x}"


def _i_or_l(img, k, ch: str) -> str:
    """VietOCR lẫn "i"/"l"/"I" trên phím: "i" có chấm tách rời (2 mảnh mực), "l" là một nét liền."""
    if ch not in "ilI|":
        return ch
    x1, y1, x2, y2 = (int(v) for v in k.box)
    q = int(0.15 * min(k.w, k.h))
    core = img[y1 + q:y2 - q, x1 + q:x2 - q].astype(np.int16)
    if core.size == 0:
        return ch
    ink = (np.linalg.norm(core - np.median(core.reshape(-1, 3), axis=0), axis=2) > 60).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    parts = [s for s in st[1:] if s[4] >= 6]
    return "i" if len(parts) == 2 else "l" if len(parts) == 1 else ch


def _key_rows(els: list, unit: float, min_keys: int = 5) -> list:
    """Hàng phím: >= min_keys khối 20-100 dp cùng hàng, cùng cỡ, cùng màu (bàn phím, bàn số máy tính)."""
    keys = [e for e in els if e.kind == "block" and 20 * unit <= e.w <= 100 * unit and 20 * unit <= e.h <= 100 * unit]
    rows, done = [], set()
    for k in keys:
        if id(k) in done:
            continue
        row = [o for o in keys if id(o) not in done and abs(o.cy - k.cy) < 0.3 * k.h and abs(o.h - k.h) < 0.12 * k.h
               and abs(o.w - k.w) < 0.12 * k.w and _cd(o.color, k.color) < 16]
        if len(row) >= min_keys:
            rows.append(row)
            done.update(id(o) for o in row)
    return rows


_TO_DIGIT = {"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "|": "1"}


def _even_key_text(row: list, texts: list) -> None:
    """Chữ trong các phím cùng hàng: cùng cỡ, cùng vị trí tương đối trong phím (theo trung vị). Hộp OCR của từng ký
    tự lệch nhau ("9" hộp bé -> vẽ như số mũ, "j" hộp cao -> vẽ to)."""
    pairs = []
    for k in row:
        inner = [t for t in texts if k.box[0] <= t.cx <= k.box[2] and k.box[1] <= t.cy <= k.box[3]]
        if len(inner) == 1:
            pairs.append((k, inner[0]))
    if len(pairs) < 3:
        return
    med = lambda xs: sorted(xs)[len(xs) // 2]  # noqa: E731
    h = med([t.h for _, t in pairs])
    w = med([t.w for _, t in pairs])
    dy = med([t.cy - k.cy for k, t in pairs])
    from collections import Counter
    common = Counter(t.color for _, t in pairs).most_common(1)[0][0]
    for k, t in pairs:
        cx, cy = k.cx, k.cy + dy
        t.box = (int(cx - w / 2), int(cy - h / 2), int(cx + w / 2), int(cy + h / 2))
        if _cd(t.color, common) > 80:  # màu chữ đo lệch hẳn (lấy nhầm nền phím): theo màu số đông của hàng
            t.color = common


def normalize_key_rows(els: list, unit: float) -> None:
    """Theo số đông của hàng phím: hàng số -> "O" thành "0"; hàng chữ thường -> "W", "Z" (OCR đọc hoa) thành thường.
    Sửa cả nhãn phím lẫn dòng chữ vẽ trong phím."""
    texts = [e for e in els if e.kind == "text" and len(e.label.strip()) == 1]
    for row in _key_rows(els, unit):
        _even_key_text(row, texts)
        labs = [k.label.strip() for k in row if len(k.label.strip()) == 1]
        if len(labs) < 3:
            continue
        digit = sum(c.isdigit() for c in labs) * 2 > len(labs)
        lower = sum(c.islower() for c in labs) * 2 > len(labs)
        for k in row:
            c = k.label.strip()
            if len(c) != 1:
                continue
            n = _TO_DIGIT.get(c, c) if digit else c.lower() if lower and c.isalpha() else c
            if n == c:
                continue
            k.label = n
            for t in texts:
                if k.box[0] <= t.cx <= k.box[2] and k.box[1] <= t.cy <= k.box[3]:
                    t.label = n


def read_blank_keys(img, els: list, unit: float) -> list:
    texts = [e for e in els if e.kind == "text"]
    rows = _key_rows(els, unit, 3)
    for row in rows:  # khối phím chưa có nhãn mà có đúng một chữ 1 ký tự bên trong: nhãn là chữ đó
        for k in row:
            inner = [t for t in texts if k.box[0] <= t.cx <= k.box[2] and k.box[1] <= t.cy <= k.box[3]]
            if not k.label.strip() and len(inner) == 1 and len(inner[0].label.strip()) == 1:
                k.label = inner[0].label.strip()
    todo = []
    for row in rows:
        labelled = [k for k in row if len(k.label.strip()) == 1]
        if len(labelled) < max(2, min(3, len(row) - 2)) or len(labelled) == len(row):
            continue  # đủ phím đã có nhãn để kiểm chứng chuỗi đọc lại
        sib = [t for t in texts if any(k.box[0] <= t.cx <= k.box[2] and k.box[1] <= t.cy <= k.box[3] for k in labelled)
               and len(t.label.strip()) == 1]
        if sib:
            todo.append((sorted(row, key=lambda k: k.box[0]), sib))
    if not todo:
        return els
    from artemis.utils.local_ocr import local_ocr_settings, read_unread
    rs, imgs = [], []
    for row, _ in todo:  # ghép lõi các phím sát nhau thành một "từ" rồi đọc: có ngữ cảnh, đọc chuẩn hơn ký tự rời
        h = min(k.h for k in row)
        parts = []
        for k in row:
            cx, cy = int(k.cx), int(k.cy)
            hw, hh = int(0.3 * k.w), int(0.42 * h)
            parts.append(img[cy - hh:cy + hh, cx - hw:cx + hw])
        hh = min(p.shape[0] for p in parts)
        strip = np.hstack([p[:hh] for p in parts])
        pad = cv2.copyMakeBorder(strip, 8, 8, 8, 8, cv2.BORDER_REPLICATE)
        imgs.append(pad)
        rs.append([{"unread": True, "position": [{"x": 4, "y": 4}, {"x": pad.shape[1] - 4, "y": pad.shape[0] - 4}]}])
    for pad, r in zip(imgs, rs):
        read_unread(cv2.imencode(".png", pad)[1].tobytes(), r, local_ocr_settings())
    rs = [r[0] for r in rs]
    drop = set()
    for (row, sib), r in zip(todo, rs):
        line = "".join(str(r.get("text") or "").split())
        if len(line) != len(row):
            continue  # không khớp số phím: không gán bừa
        # các phím đã có nhãn phải khớp chuỗi đọc được (không phân biệt hoa thường) mới tin
        ok = sum(k.label.strip().lower() == c.lower() for k, c in zip(row, line) if k.label.strip())
        if ok < 0.7 * sum(1 for k in row if k.label.strip()):
            continue
        lower = sum(k.label.strip().islower() for k in row) * 2 > sum(1 for k in row if k.label.strip())
        for k, ch in zip(row, line):
            if k.label.strip():
                continue
            ch = _i_or_l(img, k, ch.lower() if lower else ch)
            ink = _ink_color(img, k)
            ref0 = min(sib, key=lambda t: abs(t.cx - k.cx))
            if ink is None or _cd(ink, ref0.color) > 90:
                continue  # nét trong phím khác màu chữ các phím cùng hàng (phím toán tử cam, icon): không phải ký tự
            ref = min(sib, key=lambda t: abs(t.cx - k.cx))
            ref_key = next((o for o in row if o.box[0] <= ref.cx <= o.box[2]), None)
            dx, dy = (k.box[0] - ref_key.box[0], k.box[1] - ref_key.box[1]) if ref_key else (k.cx - ref.cx, k.cy - ref.cy)
            # chữ mới đặt như chữ của phím bên cạnh (cùng vị trí tương đối trong phím, cùng cỡ, màu, đậm)
            own = [t for t in texts if k.box[0] <= t.cx <= k.box[2] and k.box[1] <= t.cy <= k.box[3]]
            if own:  # phím đã có dòng chữ (nhãn phím rỗng): sửa chữ đó, không thêm dòng thứ hai
                for t in own[1:]:
                    drop.add(id(t))
                own[0].label = ch
            else:
                els.append(dataclasses.replace(ref, box=(int(ref.box[0] + dx), int(ref.box[1] + dy),
                                                         int(ref.box[2] + dx), int(ref.box[3] + dy)), label=ch))
            k.label = ch
            for e in els:  # icon vẽ lại nét ký tự trong phím: bỏ
                if e.kind == "icon" and k.box[0] <= e.cx <= k.box[2] and k.box[1] <= e.cy <= k.box[3] and e.w < 0.8 * k.w:
                    drop.add(id(e))
    return [e for e in els if id(e) not in drop]
