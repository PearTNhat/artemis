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

from .icon_vector import compact_path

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
    if getattr(e, "fill", ""):
        m += f' data-fill="{e.fill}"'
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
                if not lab:
                    continue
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


def compact_named_icons(svg: str) -> str:
    """Replace the drawing of every numbered icon that has a data-icon name by its box only:
    <g data-kind="icon" data-i="7" data-icon="expand more">...paths...</g>
      -> <rect data-kind="icon" data-i="7" data-icon="expand more" x=".." y=".." width=".." height=".."/>
    The path coordinates carry no meaning a text model can read; the name and the box are what it needs.
    A CSS rule draws these boxes as a dashed outline (with no fill an SVG rect renders solid black)."""
    import re

    def box(line: str):
        xs, ys = [], []
        for d in re.findall(r' d="([^"]*)"', line):
            x = y = sx = sy = 0.0
            for cmd, args in re.findall(r"([MmLlHhVvZz])([^MmLlHhVvZz]*)", d):
                if cmd in "Zz":
                    x, y = sx, sy
                    continue
                nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", args)]
                if cmd in "Hh":
                    for v in nums:
                        x = v if cmd == "H" else x + v
                        xs.append(x); ys.append(y)
                elif cmd in "Vv":
                    for v in nums:
                        y = v if cmd == "V" else y + v
                        xs.append(x); ys.append(y)
                else:
                    for k in range(0, len(nums) - 1, 2):
                        if cmd in "ML" or (cmd == "m" and k == 0 and not xs):
                            x, y = nums[k], nums[k + 1]
                        else:
                            x, y = x + nums[k], y + nums[k + 1]
                        if cmd in "Mm" and k == 0:
                            sx, sy = x, y
                        xs.append(x); ys.append(y)
        for m in re.finditer(r'<(?:rect|circle)[^>]*>', line):  # circles / rects inside the icon group
            t = m.group(0)
            g = {k: float(v) for k, v in re.findall(r' (x|y|width|height|cx|cy|r)="(-?[\d.]+)"', t)}
            if "r" in g:
                xs += [g["cx"] - g["r"], g["cx"] + g["r"]]; ys += [g["cy"] - g["r"], g["cy"] + g["r"]]
            elif "width" in g:
                xs += [g.get("x", 0), g.get("x", 0) + g["width"]]; ys += [g.get("y", 0), g.get("y", 0) + g["height"]]
        if not xs:
            return None
        return round(min(xs)), round(min(ys)), round(max(xs) - min(xs)), round(max(ys) - min(ys))

    out = []
    for ln in svg.splitlines():
        ln = re.sub(r' data-fill="[^"]*"', "", ln)  # only used by attach_icons_to_text, not sent to the model
        s = ln.strip()
        if s.startswith("<style>") and "data-kind=icon" not in s:  # a box with no fill would render solid black
            ln = ln.replace("</style>", "rect[data-kind=icon]{fill:none;stroke:#000;stroke-width:2px;stroke-dasharray:5 3}</style>")
        m = re.match(r'<(g|path)\b[^>]*data-kind="icon"[^>]*>', s)
        if m and "data-i=" in m.group(0) and "data-icon=" in m.group(0) and "<text" not in s:  # keep text inside
            b = box(s)
            if b:
                keep = " ".join(re.findall(r'data-(?:i|pos|icon|state|role)="[^"]*"', m.group(0)))
                out.append(ln[: len(ln) - len(ln.lstrip())] + f'<rect data-kind="icon" {keep} x="{b[0]}" y="{b[1]}" width="{b[2]}" height="{b[3]}"/>')
                continue
        out.append(ln)
    return "\n".join(out)


import re as _re

# icons that are a separate action when they sit BEFORE text on the same row: not folded into that text
ACTION_ICON = _re.compile(r"\b(arrow left|left arrow|arrow back|back|chevron left|close|x|more|dots|menu|heart|favorite"
                          r"|like|share|delete|trash|edit|pencil|mic|microphone|send|bookmark|cast"
                          r"|check box|checkbox|square check|radio|toggle|switch)\b")


def attach_icons_to_text(svg: str) -> tuple[str, list[dict]]:
    """Fold a named icon into the text it belongs to, so the model sees one element instead of two:
        <rect data-kind="icon" data-i="13" data-icon="timer" .../> + <text data-i="21" ...>Stopwatch</text>
          -> <text data-i="21" data-icon="timer" ...>Stopwatch</text>
    Attached when the icon sits right ABOVE a short, centred label (tab, app grid) or right BEFORE text on the same
    row (menu row, "car 4 min", rating star). Icons AFTER text are never attached (a like button or the next card's
    logo sits there), and action icons (ACTION_ICON: back, close, more, share, like...) BEFORE text keep their element (above a
    short label they are attached: a tab glyph SigLIP named "clock edit"). Identical icons in a row
    (rating stars) are merged first and attached as "star x3". Unnamed icons are left alone.
    Runs on the full wireframe (data-fill present) before compact_named_icons. Only icons with the same name AND
    the same data-fill (solid / outline) are merged into "name xN", and an icon only joins text in the same container.
    Returns (svg, log [{icon, text, how, box}] for review, tap {text data-i: union box of icon + text}); the tap box
    is where the code should tap that data-i (the centre of the text alone sits at the bottom edge of a tab)."""
    import re

    def num(t, k, default=None):
        m = re.search(rf' {k}="(-?[\d.]+)"', t)
        return float(m.group(1)) if m else default

    lines = svg.splitlines()
    icons, texts = [], []
    for n, ln in enumerate(lines):
        s = ln.strip()
        m = re.match(r'<(rect|g|path)\b[^>]*data-kind="(icon|tile)"[^>]*data-i="(\d+)"[^>]*>', s)
        if m and 'data-icon="' in m.group(0) and "status-bar" not in m.group(0):
            name = re.search(r'data-icon="([^"]*)"', m.group(0)).group(1)
            fm = re.search(r'data-fill="([^"]*)"', m.group(0))
            fill = fm.group(1) if fm else ""
            if m.group(1) == "rect":
                x, y, w, h = num(s, "x"), num(s, "y"), num(s, "width"), num(s, "height")
            else:
                b = _line_box(s)
                if not b:
                    continue
                x, y, w, h = b
            icons.append(dict(n=[n], name=name, fill=fill, i=m.group(3), box=[x, y, x + w, y + h]))
            continue
        m = re.match(r'<text\b[^>]*data-i="(\d+)"[^>]*>(.*?)</text>', s)
        if m and "status-bar" not in s:
            fs = num(s, "font-size", 20)
            label = re.sub(r"<[^>]+>", "", m.group(2))
            w = num(s, "textLength") or 0.55 * fs * max(1, len(label))
            x = num(s, "x", 0)
            if 'text-anchor="middle"' in s:
                x -= w / 2
            y = num(s, "y", 0)
            texts.append(dict(n=n, i=m.group(1), label=label, box=[x, y - 0.8 * fs, x + w, y + 0.2 * fs]))

    # merge runs of identical icons on one row (rating stars)
    blocks = []  # containers: <rect ... data-kind="block" x y width height>
    for ln in lines:
        s = ln.strip()
        if s.startswith("<rect") and 'data-kind="block"' in s:
            bx, by, bw, bh = num(s, "x", 0), num(s, "y", 0), num(s, "width", 0), num(s, "height", 0)
            blocks.append((bx, by, bx + bw, by + bh))

    def container(px, py):
        inside = [b for b in blocks if b[0] <= px <= b[2] and b[1] <= py <= b[3]]
        return min(inside, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])) if inside else None

    def same_container(a, b):
        """Icon centre a and text centre b may join if the smallest container of one also holds the other
        (a selected-tab pill around the icon still sits in the bar that holds the label; two grid cards do not)."""
        ca, cb = container(*a), container(*b)
        return ca == cb or (ca and ca[0] <= b[0] <= ca[2] and ca[1] <= b[1] <= ca[3]) \
            or (cb and cb[0] <= a[0] <= cb[2] and cb[1] <= a[1] <= cb[3])

    icons.sort(key=lambda e: (e["name"], e["fill"], e["box"][1], e["box"][0]))
    merged = []
    for e in icons:
        p = merged[-1] if merged else None
        s = max(e["box"][2] - e["box"][0], e["box"][3] - e["box"][1])
        if (p and p["name"] == e["name"] and p["fill"] == e["fill"] and abs(p["box"][1] - e["box"][1]) < 0.3 * s
                and 0 <= e["box"][0] - p["box"][2] <= 0.8 * s):
            p["n"] += e["n"]; p["count"] += 1
            p["box"] = [p["box"][0], min(p["box"][1], e["box"][1]), e["box"][2], max(p["box"][3], e["box"][3])]
        else:
            merged.append(dict(e, count=1))

    attach: dict[int, list[str]] = {}
    tap: dict[str, list[int]] = {}
    drop: set[int] = set()
    log = []
    for e in merged:
        # an action icon (back, close, like, share...) BEFORE a title is its own button; ABOVE a short label it is
        # the label's own glyph (tab "Clock" named "clock edit", a "Share" tile), so only "above" may attach it
        action = bool(ACTION_ICON.search(e["name"]))
        x1, y1, x2, y2 = e["box"]
        s = max(min(x2 - x1, y2 - y1), 1) if e["count"] > 1 else max(x2 - x1, y2 - y1, 1)
        icx, icy = (x1 + x2) / 2, (y1 + y2) / 2
        best = None
        for t in texts:
            tx1, ty1, tx2, ty2 = t["box"]
            tcy, th = (ty1 + ty2) / 2, ty2 - ty1
            same_row = abs(icy - tcy) <= 0.6 * max(s, th)
            cand = []
            if not same_container((icx, icy), ((tx1 + tx2) / 2, tcy)):
                continue
            short = len(t["label"]) <= 24
            if (short and -0.2 * s <= ty1 - y2 <= 1.3 * s
                    and abs(icx - (tx1 + tx2) / 2) <= 0.5 * max(tx2 - tx1, s)):
                cand.append(("above", ty1 - y2))
            if same_row and not action and -0.2 * s <= tx1 - x2 <= 0.9 * s:
                cand.append(("before", tx1 - x2))
            for how, gap in cand:
                if best is None or gap < best[2]:
                    best = (t, how, gap)
        if best is None:
            continue
        t, how = best[0], best[1]
        label = e["name"] + (f" x{e['count']}" if e["count"] > 1 else "")
        attach.setdefault(t["n"], []).append(label)
        drop.update(e["n"])
        tb = t["box"]
        union = [min(x1, tb[0]), min(y1, tb[1]), max(x2, tb[2]), max(y2, tb[3])]
        tap[t["i"]] = [round(min(a, b)) if k < 2 else round(max(a, b)) for k, (a, b) in enumerate(zip(tap.get(t["i"], union), union))]
        log.append(dict(icon=label, icon_i=e["i"], text=t["label"], text_i=t["i"], how=how, box=[round(v) for v in e["box"]]))

    out = []
    for n, ln in enumerate(lines):
        if n in drop:
            continue
        if n in attach:
            ln = re.sub(r'(<text\b[^>]*?data-i="\d+")', lambda m: m.group(1) + f' data-icon="{", ".join(attach[n])}"', ln, count=1)
        out.append(ln)
    return "\n".join(out), log, tap


def _line_box(line: str):
    """(x, y, w, h) of every path d / rect / circle on one SVG line (same parser as compact_named_icons)."""
    import re
    xs, ys = [], []
    for d in re.findall(r' d="([^"]*)"', line):
        x = y = sx = sy = 0.0
        for cmd, args in re.findall(r"([MmLlHhVvZz])([^MmLlHhVvZz]*)", d):
            if cmd in "Zz":
                x, y = sx, sy
                continue
            nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", args)]
            if cmd in "Hh":
                for v in nums:
                    x = v if cmd == "H" else x + v
                    xs.append(x); ys.append(y)
            elif cmd in "Vv":
                for v in nums:
                    y = v if cmd == "V" else y + v
                    xs.append(x); ys.append(y)
            else:
                for k in range(0, len(nums) - 1, 2):
                    if cmd in "ML" or (cmd == "m" and k == 0 and not xs):
                        x, y = nums[k], nums[k + 1]
                    else:
                        x, y = x + nums[k], y + nums[k + 1]
                    if cmd in "Mm" and k == 0:
                        sx, sy = x, y
                    xs.append(x); ys.append(y)
    for m in re.finditer(r'<(?:rect|circle)[^>]*>', line):
        g = {k: float(v) for k, v in re.findall(r' (x|y|width|height|cx|cy|r)="(-?[\d.]+)"', m.group(0))}
        if "r" in g:
            xs += [g["cx"] - g["r"], g["cx"] + g["r"]]; ys += [g["cy"] - g["r"], g["cy"] + g["r"]]
        elif "width" in g:
            xs += [g.get("x", 0), g.get("x", 0) + g["width"]]; ys += [g.get("y", 0), g.get("y", 0) + g["height"]]
    if not xs:
        return None
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
