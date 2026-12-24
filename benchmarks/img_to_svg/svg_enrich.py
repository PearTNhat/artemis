"""Làm giàu wireframe SVG chỉ từ chính SVG (sinh từ ảnh, KHÔNG dùng XML), để model nhỏ đọc được icon.

Ba bước, bật riêng từng bước để đo tác dụng:
- group: khối nút (rect data-kind="block" có data-i) bọc icon/chữ nằm gọn bên trong -> một <g data-i data-kind="button">;
         icon ngay trên một nhãn chữ (tab điều hướng) -> một <g data-i data-kind="tab">. Cả nhóm là một đích bấm.
- shape: đặt tên hình của icon bằng luật hình học trên chính đường vẽ: data-shape="plus" / "close" / "arrow-left" /
         "search" / "more-vert" / "menu" / "play" / "chevron-down"... Không chắc thì để trống.
- role:  vai trò theo bố cục: data-role="top-bar" / "bottom-nav" / "floating-button".

Đầu ra giữ đúng quy ước của screen_wire.svg (mỗi phần tử cấp 1 một dòng) để trim_wire_svg vẫn dùng được.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import cv2
import numpy as np

from artemis.vision.svg_convert.wire_svg import _element_bbox

STEPS = ("group", "shape", "role")

LEGEND_EXTRA = {
    "group": '- <g data-i="N" data-kind="button"|"tab"> groups a control with its icon/label: the whole group is ONE tap target.',
    "shape": '- data-shape names an icon\'s glyph (plus, close, arrow-left, arrow-right, search, more-vert, more-horiz, menu, '
             'play, chevron-left/right/up/down), read from its outline; absent = unknown glyph.',
    "role": '- data-role tells where a control sits: top-bar (app bar row), bottom-nav (bottom tab bar), '
            'floating-button (round floating action button, e.g. add/compose).',
}


# --------------------------------------------------------------------------- #
# Đọc / ghi SVG giữ mỗi phần tử cấp 1 trên một dòng
# --------------------------------------------------------------------------- #

def _strip_ns(el: ET.Element) -> None:
    for e in el.iter():
        if isinstance(e.tag, str) and "}" in e.tag:
            e.tag = e.tag.split("}", 1)[1]


def _dump(header: str, children: list[ET.Element]) -> str:
    body = [ET.tostring(c, encoding="unicode").strip() for c in children]
    return "\n".join([header, *body, "</svg>"])


def _is_status(el: ET.Element) -> bool:
    return el.attrib.get("data-state") == "status-bar"


def _box(el: ET.Element):
    return _element_bbox(el)


def _inside(inner, outer, tol: float = 2.0) -> bool:
    return (inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol
            and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol)


def _label_of(el: ET.Element) -> str:
    if el.attrib.get("data-label"):
        return el.attrib["data-label"]
    if el.tag == "text":
        return "".join(el.itertext()).strip()
    return " ".join(t for t in ("".join(c.itertext()).strip() for c in el.iter("text")) if t)


# --------------------------------------------------------------------------- #
# 1. Gộp nhóm
# --------------------------------------------------------------------------- #

def _wrap(members: list[ET.Element], idx: str, kind: str, label: str) -> ET.Element:
    g = ET.Element("g", {"data-i": idx, "data-kind": kind})
    if label:
        g.set("data-label", label)
    for m in members:
        m.attrib.pop("data-i", None)
        g.append(m)
    return g


def group(children: list[ET.Element], W: int, H: int) -> list[ET.Element]:
    out = list(children)
    # a) khối nút bọc nội dung nằm gọn bên trong (nút +, nút Install, chip)
    for blk in [c for c in out if c.tag == "rect" and c.attrib.get("data-kind") == "block" and "data-i" in c.attrib]:
        bb = _box(blk)
        if not bb or (bb[2] - bb[0]) * (bb[3] - bb[1]) > 0.25 * W * H:
            continue
        inner = [c for c in out if c is not blk and not _is_status(c) and c.tag != "style"
                 and (b := _box(c)) and _inside(b, bb) and not (c.tag == "rect" and c.attrib.get("data-kind") == "block")]
        n_num = sum(1 for c in inner if "data-i" in c.attrib)
        n_txt = sum(1 for c in inner if c.tag == "text")
        if not inner or n_num > 2 or n_txt > 1 or len(inner) > 3:
            continue  # một thẻ chứa nhiều điều khiển: không phải một nút
        label = " ".join(t for t in (_label_of(c) for c in inner if c.tag == "text") if t)
        pos = out.index(blk)
        g = _wrap([blk, *inner], blk.attrib["data-i"], "button", label)
        out = [c for c in out if c is not blk and c not in inner]
        out.insert(min(pos, len(out)), g)
    # b) tab: icon có data-i ngay phía trên một nhãn chữ, canh giữa theo chiều ngang
    # (cả khối nút nhỏ vừa gộp: tab đang chọn thường là icon nằm trong một viên thuốc tô nền)
    icons = [c for c in out if "data-i" in c.attrib and not _is_status(c)
             and (c.attrib.get("data-kind") == "icon" or (c.tag == "g" and c.attrib.get("data-kind") == "button"
                                                          and not _label_of(c)))]
    texts = [c for c in out if c.tag == "text" and "data-i" in c.attrib]
    used: set[int] = set()
    for ic in icons:
        ib = _box(ic)
        if not ib or (ib[2] - ib[0]) > 0.15 * W:
            continue
        icx = (ib[0] + ib[2]) / 2
        best = None
        for t in texts:
            if id(t) in used:
                continue
            tb = _box(t)
            if not tb:
                continue
            gap = tb[1] - ib[3]
            if -6 <= gap <= 30 and abs((tb[0] + tb[2]) / 2 - icx) <= max(ib[2] - ib[0], 24) and (tb[2] - tb[0]) < 0.35 * W:
                if best is None or gap < best[0]:
                    best = (gap, t)
        if best:
            t = best[1]
            used.add(id(t))
            pos = out.index(ic)
            g = _wrap([ic, t], t.attrib["data-i"], "tab", _label_of(t))
            out = [c for c in out if c is not ic and c is not t]
            out.insert(min(pos, len(out)), g)
    return out


# --------------------------------------------------------------------------- #
# 2. Tên hình dạng của icon
# --------------------------------------------------------------------------- #

def path_polys(d: str) -> list[list[tuple[float, float]]]:
    """Đường path (M/m/L/l/H/h/V/v/Z) -> danh sách đa giác, mỗi lệnh M mở một đa giác mới."""
    polys: list[list[tuple[float, float]]] = []
    x = y = 0.0
    cur: list[tuple[float, float]] = []
    for cmd, args in re.findall(r"([MmLlHhVvZz])([^MmLlHhVvZz]*)", d):
        nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", args)]
        if cmd in "Zz":
            if cur:
                polys.append(cur)
            cur = []
            continue
        if cmd in "Hh":
            for v in nums:
                x = v if cmd == "H" else x + v
                cur.append((x, y))
            continue
        if cmd in "Vv":
            for v in nums:
                y = v if cmd == "V" else y + v
                cur.append((x, y))
            continue
        for i in range(0, len(nums) - 1, 2):
            if cmd in "Mm" and i == 0:
                if cur:
                    polys.append(cur)
                x, y = (nums[0], nums[1]) if cmd == "M" else (x + nums[0], y + nums[1])
                cur = [(x, y)]
            elif cmd in "ML":
                x, y = nums[i], nums[i + 1]
                cur.append((x, y))
            else:
                x, y = x + nums[i], y + nums[i + 1]
                cur.append((x, y))
    if cur:
        polys.append(cur)
    return [p for p in polys if len(p) >= 2]


def icon_mask(el: ET.Element, size: int = 48, glyph_only: bool = True) -> np.ndarray | None:
    """Vẽ lại icon (fill evenodd cho class w0, nét viền cho w1/w2) lên lưới size x size, giữ tỉ lệ."""
    bb = _box(el)
    if not bb:
        return None
    w, h = max(1, bb[2] - bb[0]), max(1, bb[3] - bb[1])
    k = (size - 4) / max(w, h)
    ox = (size - w * k) / 2 - bb[0] * k
    oy = (size - h * k) / 2 - bb[1] * k
    mask = np.zeros((size, size), np.uint8)
    paths = [el] if el.tag == "path" else list(el.iter("path"))
    if glyph_only:  # viền tròn/vuông bao ngoài (w1) + hình bên trong (w0): chỉ xét hình bên trong
        inner = [p for p in paths if p.attrib.get("class", "w0") == "w0" and p.attrib.get("d")]
        if inner and len(inner) < len(paths):
            paths = inner
            boxes = [b for p in inner if (b := _box(p))]
            bb = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
            w, h = max(1, bb[2] - bb[0]), max(1, bb[3] - bb[1])
            k = (size - 4) / max(w, h)
            ox = (size - w * k) / 2 - bb[0] * k
            oy = (size - h * k) / 2 - bb[1] * k
    has_w0 = any(p.attrib.get("class", "w0") == "w0" for p in paths)
    for p in paths:
        polys = [np.array([[(px * k + ox), (py * k + oy)] for px, py in poly], np.int32) for poly in path_polys(p.attrib.get("d", ""))]
        if not polys:
            continue
        cls = p.attrib.get("class", "w0")
        if cls == "w0":
            layer = np.zeros_like(mask)
            for poly in polys:  # evenodd: các đa giác lồng nhau khoét lỗ
                one = np.zeros_like(mask)
                cv2.fillPoly(one, [poly], 1)
                layer ^= one
            mask |= layer
        elif not has_w0:  # icon chỉ có nét viền (một đường bao kín quanh hình): tô kín như hình đặc
            cv2.fillPoly(mask, polys, 1)
        else:
            cv2.polylines(mask, polys, True, 1, thickness=2)
    for c in ([] if glyph_only and el.tag == "g" and any(p.attrib.get("class") == "w0" for p in el.iter("path")) else el.iter("circle")):
        cx, cy, r = (float(c.attrib.get(a, 0)) for a in ("cx", "cy", "r"))
        cv2.circle(mask, (int(cx * k + ox), int(cy * k + oy)), max(1, int(r * k)), 1, 2)
    return mask if mask.any() else None


def _fill(m: np.ndarray) -> float:
    return float(m.mean()) if m.size else 0.0


def classify_shape(mask: np.ndarray) -> str | None:
    """Luật hình học đơn giản; trả None khi không chắc."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 6:
        return None
    m = mask[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
    H, W = m.shape
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, connectivity=8)
    comps = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= 0.02 * m.sum()]
    # ba chấm / ba gạch
    if len(comps) == 3:
        cw = [st[i, cv2.CC_STAT_WIDTH] for i in comps]
        ch = [st[i, cv2.CC_STAT_HEIGHT] for i in comps]
        cx = [cen[i][0] for i in comps]
        cy = [cen[i][1] for i in comps]
        if all(w > 2.5 * h for w, h in zip(cw, ch)) and np.ptp(cx) < 0.2 * W:
            return "menu"
        dot = max(max(cw), max(ch))
        if all(w < 2 * h and h < 2 * w for w, h in zip(cw, ch)):  # ba chấm gần tròn
            if np.ptp(cx) < max(cw) and np.ptp(cy) > 1.5 * dot:
                return "more-vert"
            if np.ptp(cy) < max(ch) and np.ptp(cx) > 1.5 * dot:
                return "more-horiz"
        return None
    if len(comps) != 1:
        return None
    # lưới 3x3
    gy = [0, H // 3, 2 * H // 3, H]
    gx = [0, W // 3, 2 * W // 3, W]
    cell = [[_fill(m[gy[r]:gy[r + 1], gx[c]:gx[c + 1]]) for c in range(3)] for r in range(3)]
    corners = [cell[0][0], cell[0][2], cell[2][0], cell[2][2]]
    edges = [cell[0][1], cell[1][0], cell[1][2], cell[2][1]]
    aspect = W / H
    # lỗ kín bên trong (vòng tròn của kính lúp)
    inv = (1 - m).astype(np.uint8)
    pad = np.pad(inv, 1, constant_values=1)
    nh, lab_h, st_h, cen_h = cv2.connectedComponentsWithStats(pad, connectivity=4)
    holes = [i for i in range(1, nh) if not (st_h[i, cv2.CC_STAT_LEFT] == 0 or st_h[i, cv2.CC_STAT_TOP] == 0
                                              or st_h[i, cv2.CC_STAT_LEFT] + st_h[i, cv2.CC_STAT_WIDTH] >= W + 2
                                              or st_h[i, cv2.CC_STAT_TOP] + st_h[i, cv2.CC_STAT_HEIGHT] >= H + 2)
             and st_h[i, cv2.CC_STAT_AREA] >= 0.03 * W * H]
    def on(fx, fy):  # điểm (tỉ lệ) có nét không, xét lân cận 1px
        x, y = int(round(fx * (W - 1))), int(round(fy * (H - 1)))
        return bool(m[max(0, y - 1): y + 2, max(0, x - 1): x + 2].any())

    ts = [0.15, 0.25, 0.35, 0.65, 0.75, 0.85]
    diag = sum(on(t, t) for t in ts) + sum(on(t, 1 - t) for t in ts)
    cross = sum(on(t, 0.5) for t in ts) + sum(on(0.5, t) for t in ts)
    if 0.75 <= aspect <= 1.33 and not holes:
        if cross >= 11 and diag <= 2 and on(0.5, 0.5):
            return "plus"
        if diag >= 11 and on(0.5, 0.5) and not any(on(*p) for p in [(0.5, 0.05), (0.5, 0.95), (0.05, 0.5), (0.95, 0.5)]):
            return "close"
    if 0.75 <= aspect <= 1.33:
        if len(holes) == 1:
            hx, hy = cen_h[holes[0]][0] - 1, cen_h[holes[0]][1] - 1
            if hx < 0.5 * W and hy < 0.5 * H and cell[2][2] > 0.15 and cell[0][2] < 0.35 and cell[2][0] < 0.35:
                return "search"
    if holes:
        return None
    col = np.array([(np.ptp(np.nonzero(m[:, x])[0]) + 1) / H if m[:, x].any() else 0 for x in range(W)])
    row = np.array([(np.ptp(np.nonzero(m[y, :])[0]) + 1) / W if m[y, :].any() else 0 for y in range(H)])
    l3, r3 = col[: max(1, W // 3)].mean(), col[-max(1, W // 3):].mean()
    t3, b3 = row[: max(1, H // 3)].mean(), row[-max(1, H // 3):].mean()
    fill = _fill(m)
    if fill > 0.35 and 0.6 <= aspect <= 1.2:
        if l3 > 0.65 and r3 < 0.35:
            return "play"
    if fill <= 0.6:
        # mũi tên có thân ngang: hàng giữa phủ gần hết bề ngang; đầu mũi tên (cột cao nhất) nằm ở một nửa,
        # nửa kia chỉ còn thân mảnh
        mid = m[int(0.4 * H): int(0.6 * H) + 1].any(axis=0).mean()
        half = W // 2
        if 0.75 <= aspect <= 1.33 and mid > 0.85:
            if col[:half].max() > 0.75 and col[-max(1, W // 4):].max() < 0.35:
                return "arrow-left"
            if col[half:].max() > 0.75 and col[: max(1, W // 4)].max() < 0.35:
                return "arrow-right"
            if row[:H // 2].max() > 0.75 and row[-max(1, H // 4):].max() < 0.35 and m[:, int(0.4 * W): int(0.6 * W) + 1].any(axis=1).mean() > 0.85:
                return "arrow-up"
        if aspect < 0.8:
            if r3 > 0.6 and l3 < 0.4 and cell[1][0] > 0.15:
                return "chevron-left"
            if l3 > 0.6 and r3 < 0.4 and cell[1][2] > 0.15:
                return "chevron-right"
        if aspect > 1.25:
            if t3 > 0.6 and b3 < 0.4 and cell[2][1] > 0.15:
                return "chevron-down"
            if b3 > 0.6 and t3 < 0.4 and cell[0][1] > 0.15:
                return "chevron-up"
    return None


def name_shapes(children: list[ET.Element], W: int) -> None:
    for c in children:
        if _is_status(c):
            continue
        targets = [c] if c.attrib.get("data-kind") == "icon" else [e for e in c if e.attrib.get("data-kind") == "icon"]
        for el in targets:
            bb = _box(el)
            if not bb or (bb[2] - bb[0]) > 0.2 * W:
                continue
            mk = icon_mask(el)
            name = classify_shape(mk) if mk is not None else None
            if name:
                (c if c.tag == "g" and c is not el else el).set("data-shape", name)


# --------------------------------------------------------------------------- #
# 3. Vai trò theo bố cục
# --------------------------------------------------------------------------- #

def add_roles(children: list[ET.Element], W: int, H: int) -> None:
    num = [(c, b) for c in children if "data-i" in c.attrib and not _is_status(c) and (b := _box(c))]
    # thanh điều hướng đáy: >= 3 phần tử cùng hàng ở 18% dưới, trải ngang màn hình
    bottom = [(c, b) for c, b in num if (b[1] + b[3]) / 2 > 0.82 * H and (b[2] - b[0]) < 0.4 * W]
    rows: list[list] = []
    for c, b in sorted(bottom, key=lambda t: (t[1][1] + t[1][3]) / 2):
        cy = (b[1] + b[3]) / 2
        if rows and abs(cy - rows[-1][0]) < 0.03 * H:
            rows[-1][1].append((c, b))
        else:
            rows.append([cy, [(c, b)]])
    for _, members in rows:
        xs = [(b[0] + b[2]) / 2 for _, b in members]
        if len(members) >= 3 and max(xs) - min(xs) > 0.5 * W:
            for c, _ in members:
                c.set("data-role", "bottom-nav")
    # thanh trên: hàng ngay dưới thanh trạng thái
    for c, b in num:
        cy = (b[1] + b[3]) / 2
        if 0.035 * H < cy < 0.12 * H and "data-role" not in c.attrib:
            c.set("data-role", "top-bar")
    # nút nổi tròn
    for c, b in num:
        if "data-role" in c.attrib:
            continue
        shape = c if c.tag == "rect" else next((e for e in c if e.tag == "rect" and e.attrib.get("data-kind") == "block"), None)
        if shape is None:
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        rx = float(shape.attrib.get("rx", 0))
        if 0.1 * W <= min(w, h) and max(w, h) <= 0.3 * W and 0.75 <= w / max(h, 1) <= 1.33 and rx >= 0.3 * min(w, h):
            c.set("data-role", "floating-button")


# --------------------------------------------------------------------------- #

def enrich(svg: str, steps=STEPS) -> str:
    steps = set(steps)
    header = svg.split("\n", 1)[0]
    root = ET.fromstring(svg)
    _strip_ns(root)
    W = int(float(root.attrib.get("width", 720)))
    H = int(float(root.attrib.get("height", 1280)))
    children = list(root)
    if "group" in steps:
        children = group(children, W, H)
    if "shape" in steps:
        name_shapes(children, W)
    if "role" in steps:
        add_roles(children, W, H)
    return _dump(header, children)


def legend(steps) -> str:
    return "\n".join(LEGEND_EXTRA[s] for s in STEPS if s in set(steps))
