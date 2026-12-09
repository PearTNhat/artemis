"""Bản wireframe đen trắng của màn hình: chỉ khung, chữ đen, icon đen, điều khiển theo ký hiệu chuẩn.

Mục đích: cho AI (và người) thấy bố cục + cái gì bấm được + trạng thái, bỏ hết màu sắc/ảnh/trang trí.
Quy ước:
  - nền trắng; nút/khung có nhãn: viền đen; thẻ/khung chứa không nhãn: viền xám nhạt
  - đang chọn (selected/checked/on): tô xám nhạt hoặc ký hiệu đặc; disabled (low-contrast): viền và chữ đứt/xám
  - ô lỗi (error): viền đen dày nét đứt
  - ảnh lớn: khung có dấu X (quy ước wireframe); icon / icon app / avatar: vẫn vẽ hình, màu đen
  - radio ○/◉, checkbox ☐/☑, công tắc (núm trái = tắt, núm phải đặc = bật), thanh trượt có núm
Dùng chung dữ liệu phần tử với img_to_svg (El), không phát hiện lại gì.
"""
from __future__ import annotations

import numpy as np

import html
import re

from icon_vector import compact_path

INK = "#000"
SOFT = "#9e9e9e"
FAINT = "#d0d0d0"
SEL = "#e6e6e6"


def _meta(e) -> str:
    m = f' data-kind="{e.kind}"' + (f' data-i="{e.i}"' if e.i >= 0 else "")
    if e.state:
        m += f' data-state="{e.state}"'
    if e.label and e.kind not in ("text", "glyph"):
        m += f' data-label="{html.escape(e.label, quote=True)}"'
    if getattr(e, "icon", ""):
        m += f' data-icon="{html.escape(e.icon, quote=True)}"'
    return m


def _path_extent(d: str) -> float:
    """Cạnh lớn nhất của hộp bao một path (M tuyệt đối, l/L, h/v tương đối/tuyệt đối thường gặp ở đây)."""
    import re
    xs, ys = [], []
    x = y = 0.0
    for cmd, args in re.findall(r"([MmLlHhVv])([^MmLlHhVvZz]*)", d):
        nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", args)]
        if cmd in "Hh":
            for v in nums:
                x = v if cmd == "H" else x + v
                xs.append(x); ys.append(y)
            continue
        if cmd in "Vv":
            for v in nums:
                y = v if cmd == "V" else y + v
                xs.append(x); ys.append(y)
            continue
        for i in range(0, len(nums) - 1, 2):
            if cmd in "ML" or (cmd == "m" and i == 0 and not xs):
                x, y = nums[i], nums[i + 1]
            else:
                x, y = x + nums[i], y + nums[i + 1]
            xs.append(x); ys.append(y)
    return max(max(xs) - min(xs), max(ys) - min(ys)) if xs else 0.0


def _icon_paths(paths, meta: str, ink: str = INK, unit: float = 2.0) -> str:
    """Hình nhiều lớp -> lớp nền (lớp đầu, bao cả hình) chỉ vẽ viền, các lớp chi tiết tô đen; một lớp -> tô đen.
    Lớp vụn (< 2 dp: điểm khử răng cưa ở viền) không tính là lớp: icon nét đen một màu (chuông) vẫn tô đặc."""
    if not paths:
        return ""
    if len(paths) > 1:
        paths = [paths[0]] + [p for p in paths[1:] if _path_extent(p[1]) >= 2 * unit]
    if len(paths) == 1:
        return f'<path{meta} d="{paths[0][1]}" fill="{ink}" fill-rule="evenodd"/>'
    body = f'<path d="{paths[0][1]}" fill="#fff" stroke="{ink}" stroke-width="2"/>'
    # chỉ giữ 2 lớp chi tiết lớn nhất (đã xếp theo diện tích): đủ nhận ra icon, bỏ vụn của ảnh chụp/avatar
    body += "".join(f'<path d="{d}" fill="{ink}" fill-rule="evenodd"/>' for _, d in paths[1:3])
    return f"<g{meta}>{body}</g>"


def _text_x(x1, x2, label: str) -> str:
    """Nhãn 1-2 ký tự (phím): đặt giữa hộp, không kéo giãn; nhãn dài: bắt đầu ở mép trái hộp."""
    return f'x="{(x1 + x2) / 2:.0f}" text-anchor="middle"' if len(label.strip()) <= 2 else f'x="{x1}"'


def _text_fit(x1, x2, label: str) -> str:
    """Ép chữ dài vừa đúng bề rộng hộp (font máy vẽ khác font app); 1-2 ký tự thì ép sẽ méo chữ, bỏ."""
    return "" if len(label.strip()) <= 2 else f' textLength="{x2 - x1}" lengthAdjust="spacingAndGlyphs"'


PICT = "#f3f3f3"  # nền vùng hình nền lớn trong wireframe
WIRE_EPS_DP = 1.0  # giản lược đường viền icon (Douglas–Peucker), dp; 1.3 trở lên làm icon nhỏ thành khối
WIRE_MIN_SIDE_DP = 1.5  # bỏ mảnh path nhỏ hơn cỡ này (dp) cả hai chiều: hạt JPEG, chấm nhiễu


def to_wireframe(W: int, H: int, els, dividers) -> str:
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="sans-serif">', f'<rect width="{W}" height="{H}" fill="#fff"/>']
    for d in dividers:
        y = (d.box[1] + d.box[3]) // 2
        out.append(f'<line x1="{d.box[0]}" y1="{y}" x2="{d.box[2]}" y2="{y}" stroke="{FAINT}" stroke-width="2"/>')
    right_limit = _right_limits([e for e in els if e.kind in ("text", "glyph") and not e.lines])
    order = {"image": 0, "block": 1, "outline": 2, "shape": 2, "badge": 3, "tile": 3, "radio": 3, "checkbox": 3,
             "switch": 3, "slider": 3, "icon": 4, "text": 5, "glyph": 5}
    # vẽ như giấy dán chồng: khung/khối/ảnh tô nền trắng đặc, cái lớn vẽ trước, cái nhỏ (nằm trên) vẽ sau che cái
    # dưới; rồi icon, badge (đè góc icon), chữ. Không còn nét của lớp dưới lộ xuyên qua lớp trên.
    layer = {"icon": 1, "badge": 2, "text": 3, "glyph": 3}
    # khung mờ (lựa chọn hết hàng / không khả dụng): chữ, icon, ảnh nhỏ bên trong cũng vẽ xám
    dim = [b.box for b in els if b.kind in ("block", "outline") and b.state == "low-contrast"]

    def dimmed(e):
        return any(b[0] <= e.cx <= b[2] and b[1] <= e.cy <= b[3] for b in dim)
    for e in sorted((e for e in els if e.kind in order), key=lambda e: (layer.get(e.kind, 0), -(e.w * e.h))):
        x1, y1, x2, y2 = e.box
        meta = _meta(e)
        if e.kind == "image":
            if e.paths:  # icon app / avatar
                out.append(_icon_paths(e.paths, meta, SOFT if dimmed(e) else INK, W / 360))
            else:
                u = W / 360
                tag = ""
                if min(e.w, e.h) >= 40 * u:  # nhãn "IMG"/"MAP" nhỏ ở góc: AI biết đây là ảnh/tranh, không phải ô trống
                    word = "BACKGROUND IMG" if e.state == "pictorial" else "IMG"  # tranh/bản đồ/hình nền lớn
                    fs = int(9 * u)
                    tw, th = fs * 0.68 * len(word) + 2 * u, fs * 1.3
                    spots = [(x1 + 2 * u, y1 + 2 * u), (x2 - 2 * u - tw, y1 + 2 * u)]  # góc trên trái, trên phải
                    if e.state == "pictorial":  # tranh lớn: thử thêm hai góc dưới
                        spots += [(x1 + 2 * u, y2 - 2 * u - th), (x2 - 2 * u - tw, y2 - 2 * u - th)]
                        # bốn góc bị thanh tìm kiếm / sheet che (bản đồ): dò dọc hai mép trái, phải
                        spots += [(sx, sy) for sy in np.arange(y1 + 24 * u, y2 - th, 24 * u)
                                  for sx in (x1 + 2 * u, x2 - 2 * u - tw)]
                    for tx, ty in spots:  # tránh chữ/icon đã có
                        tb = (tx, ty, tx + tw, ty + th)
                        if not any(o is not e and (o.kind != "image" or e.state == "pictorial") and o.box[0] < tb[2] and tb[0] < o.box[2]
                                   and o.box[1] < tb[3] and tb[1] < o.box[3] and o.w * o.h < 0.5 * e.w * e.h for o in els):
                            tag = (f'<text x="{tb[0] + u:.0f}" y="{tb[1] + fs * 1.05:.0f}" font-size="{fs}" '
                                   f'textLength="{tw - 2 * u:.0f}" lengthAdjust="spacingAndGlyphs" '
                                   f'font-family="sans-serif" fill="{SOFT}">{word}</text>')
                            break
                # có nhãn IMG thì không vẽ dấu X (hai đường chéo cắt ngang nội dung, thừa byte); ảnh nhỏ không có nhãn
                # thì giữ X để không lẫn với ô trống
                cross = "" if tag or e.state == "pictorial" else (f'<path d="M{x1},{y1}L{x2},{y2}M{x2},{y1}L{x1},{y2}" stroke="{FAINT}" '
                                        f'stroke-width="2"/>')
                fill = PICT if e.state == "pictorial" else "#fff"  # hình nền lớn (bản đồ, tranh): tô xám rất nhạt
                out.append(f'<g{meta}><rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" fill="{fill}" stroke="{SOFT}" '
                           f'stroke-width="2"/>{cross}{tag}</g>')
        elif e.kind == "block":
            r = min(e.radius, e.h // 2)
            if e.state == "selected":  # đang chọn: nền xám nhạt + viền dày, khác hẳn lựa chọn thường (viền mảnh)
                style = f'fill="{SEL}" stroke="{INK}" stroke-width="5"'
            elif e.state == "low-contrast":
                style = f'fill="#fff" stroke="{SOFT}" stroke-width="2" stroke-dasharray="10,6"'
            elif not e.label and min(e.w, e.h) <= 18 * W / 360 and max(e.w, e.h) >= 5 * min(e.w, e.h) and e.color:
                # khối dẹt dài = thanh tiến trình / track (pin, bộ nhớ, tải xuống), vạch dọc đánh dấu mục đang chọn:
                # tô theo độ đậm thật để thấy mức đầy
                lum = _lum(e.color)
                fill = INK if lum < 0.35 else SOFT if lum < 0.8 else "#fff"
                style = f'fill="{fill}" stroke="{SOFT}" stroke-width="1.5"'
            elif e.label or e.i >= 0:
                style = f'fill="#fff" stroke="{INK}" stroke-width="2"'
            else:  # thẻ/khung chứa
                style = f'fill="#fff" stroke="{FAINT}" stroke-width="2"'
            out.append(f'<rect{meta} x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{r}" {style}/>')
        elif e.kind == "outline":
            if e.state == "error":
                style = f'stroke="{INK}" stroke-width="6" stroke-dasharray="14,8"'
            elif e.state == "selected":
                style = f'stroke="{INK}" stroke-width="5"'
            elif e.state == "low-contrast":
                style = f'stroke="{SOFT}" stroke-width="2" stroke-dasharray="10,6"'
            else:
                style = f'stroke="{INK if e.label else SOFT}" stroke-width="2"'
            out.append(f'<rect{meta} x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{max(8, e.radius)}" fill="{SEL if e.state == "selected" else "#fff"}" {style}/>')
        elif e.kind == "shape":
            out.append(f'<path{meta} d="{e.path}" fill="none" stroke="{SOFT}" stroke-width="2"/>')
        elif e.kind == "badge":
            r = min(e.w, e.h) / 2
            shape = (f'<circle cx="{e.cx:.0f}" cy="{e.cy:.0f}" r="{r:.0f}" fill="{INK}"/>' if e.w < 1.3 * e.h else
                     f'<rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{r:.0f}" fill="{INK}"/>')  # "99+": viên thuốc
            out.append(f'<g{meta}>{shape}'
                       f'<text x="{e.cx:.0f}" y="{e.cy + r * 0.38:.0f}" font-size="{r * 1.1:.0f}" text-anchor="middle" '
                       f'font-weight="bold" fill="#fff">{html.escape(e.label)}</text></g>')
        elif e.kind == "tile":
            out.append(f'<g{meta}><rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{e.w // 4}" fill="#fff" '
                       f'stroke="{INK}" stroke-width="2"/><path d="{e.path}" fill="{INK}" fill-rule="evenodd"/></g>')
        elif e.kind == "radio":
            r = min(e.w, e.h) / 2
            dot = f'<circle cx="{e.cx:.0f}" cy="{e.cy:.0f}" r="{r * 0.5:.0f}" fill="{INK}"/>' if e.state == "checked" else ""
            out.append(f'<g{meta}><circle cx="{e.cx:.0f}" cy="{e.cy:.0f}" r="{r - 2:.0f}" fill="#fff" stroke="{INK}" '
                       f'stroke-width="3"/>{dot}</g>')
        elif e.kind == "checkbox":
            on = e.state == "checked"
            tick = (f'<polyline points="{x1 + e.w * 0.22:.0f},{y1 + e.h * 0.52:.0f} {x1 + e.w * 0.42:.0f},{y1 + e.h * 0.72:.0f} '
                    f'{x1 + e.w * 0.78:.0f},{y1 + e.h * 0.3:.0f}" fill="none" stroke="#fff" stroke-width="{max(2, e.w // 8)}" '
                    f'stroke-linecap="round" stroke-linejoin="round"/>') if on else ""
            out.append(f'<g{meta}><rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="4" fill="{INK if on else "#fff"}" '
                       f'stroke="{INK}" stroke-width="3"/>{tick}</g>')
        elif e.kind == "switch":
            r = e.h / 2
            on = e.state == "on"
            kx = x2 - r if on else x1 + r
            out.append(f'<g{meta}><rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{r:.0f}" '
                       f'fill="{SEL if on else "#fff"}" stroke="{INK}" stroke-width="3"/>'
                       f'<circle cx="{kx:.0f}" cy="{e.cy:.0f}" r="{r * 0.62:.0f}" fill="{INK if on else "#fff"}" '
                       f'stroke="{INK}" stroke-width="3"/></g>')
        elif e.kind == "slider" and e.thick:  # rãnh dày: viền viên thuốc, phần đã kéo tô xám đậm, núm tròn trắng
            tx, r = int(e.path), e.h / 2
            knob = (f'<circle cx="{tx}" cy="{e.cy:.0f}" r="{max(e.radius, int(r * 0.8))}" fill="#fff" stroke="{INK}" '
                    f'stroke-width="3"/>')
            out.append(f'<g{meta}><rect x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{r:.0f}" fill="#fff" '
                       f'stroke="{INK}" stroke-width="2"/><rect x="{x1}" y="{y1}" width="{max(0, tx - x1)}" '
                       f'height="{e.h}" rx="{r:.0f}" fill="{SOFT}"/>{knob}</g>')
        elif e.kind == "slider":
            tx, cy = int(e.path), int(e.cy)
            out.append(f'<g{meta}><line x1="{x1}" y1="{cy}" x2="{tx}" y2="{cy}" stroke="{INK}" stroke-width="6"/>'
                       f'<line x1="{tx}" y1="{cy}" x2="{x2}" y2="{cy}" stroke="{SOFT}" stroke-width="3"/>'
                       f'<circle cx="{tx}" cy="{cy}" r="{max(8, e.radius)}" fill="#fff" stroke="{INK}" stroke-width="3"/></g>')
        elif e.kind == "icon":
            if e.paths:
                out.append(_icon_paths(e.paths, meta, SOFT if dimmed(e) else INK, W / 360))
            elif e.path and e.track:  # nút tròn nổi trên ảnh
                out.append(f'<g{meta}><circle cx="{e.cx:.0f}" cy="{e.cy:.0f}" r="{e.radius}" fill="#fff" stroke="{INK}" '
                           f'stroke-width="2"/><path d="{e.path}" fill="{INK}" fill-rule="evenodd"/></g>')
            elif e.path:
                out.append(f'<path{meta} d="{e.path}" fill="{INK}" fill-rule="evenodd"/>')
            else:
                out.append(f'<rect{meta} x="{x1}" y="{y1}" width="{e.w}" height="{e.h}" rx="{e.w // 2}" fill="#fff" '
                           f'stroke="{INK}" stroke-width="2"/>')
        elif e.kind in ("text", "glyph"):
            parts = e.lines or [(e.box, e.label, e.color, e.state)]
            spans = []
            for (lx1, ly1, lx2, ly2), lab, _col, st in parts:
                lh = ly2 - ly1
                if id(e) in right_limit:  # hộp OCR lấn sang dòng kế bên cùng hàng (nhãn "Mall" sát chữ): co lại
                    lx2 = max(lx1 + lh, min(lx2, right_limit[id(e)]))
                # mờ / gạch ngang (giá cũ, không áp dụng): xám, để không lẫn với giá thật
                col = SOFT if {st, e.state} & {"low-contrast", "strikethrough"} or dimmed(e) else INK
                spans.append(f'<tspan {_text_x(lx1, lx2, lab)} y="{ly2 - lh * 0.2:.0f}" font-size="{max(10, int(lh * 0.78))}"'
                             + (' font-weight="bold"' if e.bold else "")
                             + f' fill="{col}"{_text_fit(lx1, lx2, lab)}'
                             + (' text-decoration="line-through"' if st == "strikethrough" else "") + '>'
                             + f'{html.escape(lab)}</tspan>')
            out.append(f'<text{meta}>{"".join(spans)}</text>')
    out.append("</svg>")
    svg = "\n".join(out)
    # wireframe: giản lược nét thêm (~0.7 dp) và viết toạ độ tương đối
    eps = WIRE_EPS_DP * W / 360.0
    ms = WIRE_MIN_SIDE_DP * W / 360.0
    svg = re.sub(r' d="([^"]*)"', lambda m: f' d="{compact_path(_absolute(m.group(1)), eps, ms)}"', svg)
    return svg


def _lum(hx: str) -> float:
    """Độ sáng 0..1 của màu "#rrggbb"."""
    r, g, b = (int(hx[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _right_limits(texts) -> dict:
    """Dòng chữ chồng ngang lên dòng bên phải cùng hàng -> x tối đa để vẽ (chừa khoảng ~0.25 chiều cao dòng),
    để hai nhãn sát nhau trong ảnh không bị vẽ dính thành một chữ."""
    lim = {}
    for a in texts:
        ah = a.box[3] - a.box[1]
        for b in texts:
            if b is a or not (a.box[0] < b.box[0] < a.box[2]):
                continue
            ov = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
            if ov >= 0.5 * min(ah, b.box[3] - b.box[1]):
                lim[id(a)] = min(lim.get(id(a), a.box[2]), b.box[0] - max(2, int(0.25 * ah)))
    return lim


def _absolute(d: str) -> str:
    """Path tương đối "M x y l dx dy ... z" (hoặc đã tuyệt đối "M x,y L ...") -> dạng tuyệt đối "M x,y L x,y Z"."""
    if "L" in d or "," in d:
        return d
    out = []
    for sub in re.findall(r"M[^M]*", d):
        nums = [int(v) for v in re.findall(r"-?\d+", sub)]
        if len(nums) < 4:
            continue
        x, y = nums[0], nums[1]
        pts = [(x, y)]
        for i in range(2, len(nums) - 1, 2):
            x, y = x + nums[i], y + nums[i + 1]
            pts.append((x, y))
        out.append("M" + "L".join(f"{a},{b}" for a, b in pts) + "Z")
    return "".join(out)
