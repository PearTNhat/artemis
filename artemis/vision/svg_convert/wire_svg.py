"""Trim the wireframe SVG for the model and read its numbered elements back."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET


def trim_wire_svg(svg: str) -> str:
    """Rút gọn chuỗi wireframe SVG để gửi LLM mà KHÔNG làm mất góc cạnh hay ngữ nghĩa:
    - Bỏ textLength / lengthAdjust (chỉ dùng ép chữ khi render trình duyệt)
    - Bỏ phần tử thanh trạng thái (data-state="status-bar")
    - Bỏ xmlns, font-family, và nền trắng toàn màn hình
    """
    lines = []
    for ln in svg.splitlines():
        if 'data-state="status-bar"' in ln:
            continue
        if re.fullmatch(r'<rect width="\d+" height="\d+" fill="#fff"/>', ln.strip()):
            continue
        ln = re.sub(r' xmlns="[^"]*"', "", ln)
        ln = re.sub(r' font-family="[^"]*"', "", ln)
        ln = re.sub(r' textLength="[^"]*"', "", ln)
        ln = re.sub(r' lengthAdjust="spacingAndGlyphs"', "", ln)
        if ln.strip():
            lines.append(ln)
    return "\n".join(lines)


def _path_bbox(d: str) -> list[int] | None:
    """Tính bounding box [x1, y1, x2, y2] của một thuộc tính SVG path d (hỗ trợ M/m/L/l/H/h/V/v/Z/z)."""
    xs: list[float] = []
    ys: list[float] = []
    x = y = sx = sy = 0.0
    for cmd, args in re.findall(r"([MmLlHhVvZz])([^MmLlHhVvZz]*)", d):
        if cmd in "Zz":
            x, y = sx, sy
            continue
        nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", args)]
        if cmd in "Hh":
            for v in nums:
                x = v if cmd == "H" else x + v
                xs.append(x)
                ys.append(y)
        elif cmd in "Vv":
            for v in nums:
                y = v if cmd == "V" else y + v
                xs.append(x)
                ys.append(y)
        else:
            for i in range(0, len(nums) - 1, 2):
                if cmd in "ML" or (cmd == "m" and i == 0 and not xs):
                    x, y = nums[i], nums[i + 1]
                else:
                    x, y = x + nums[i], y + nums[i + 1]
                if cmd in "Mm" and i == 0:
                    sx, sy = x, y
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return [int(round(min(xs))), int(round(min(ys))), int(round(max(xs))), int(round(max(ys)))]


def _merge_boxes(boxes: list[list[int] | None]) -> list[int] | None:
    valid = [b for b in boxes if b]
    if not valid:
        return None
    return [
        min(b[0] for b in valid),
        min(b[1] for b in valid),
        max(b[2] for b in valid),
        max(b[3] for b in valid),
    ]


def _text_node_bbox(el: ET.Element, text_val: str) -> list[int] | None:
    if "x" not in el.attrib or "y" not in el.attrib:
        return None
    x = float(el.attrib["x"])
    y = float(el.attrib["y"])  # baseline = ly2 - lh * 0.2
    fs = float(el.attrib.get("font-size", "24"))
    lh = max(12.0, fs / 0.78)
    y2 = y + lh * 0.2
    y1 = y2 - lh
    tl = el.attrib.get("textLength")
    w = float(tl) if tl else max(lh * 0.7, len(text_val.strip()) * fs * 0.65)
    if el.attrib.get("text-anchor") == "middle":
        x1, x2 = x - w / 2.0, x + w / 2.0
    else:
        x1, x2 = x, x + w
    return [int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))]


def _element_bbox(el: ET.Element) -> list[int] | None:
    tag = el.tag.split("}")[-1]
    if tag == "rect":
        x = float(el.attrib.get("x", 0))
        y = float(el.attrib.get("y", 0))
        w = float(el.attrib.get("width", 0))
        h = float(el.attrib.get("height", 0))
        return [int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h))]
    if tag == "circle":
        cx = float(el.attrib.get("cx", 0))
        cy = float(el.attrib.get("cy", 0))
        r = float(el.attrib.get("r", 0))
        return [int(round(cx - r)), int(round(cy - r)), int(round(cx + r)), int(round(cy + r))]
    if tag == "line":
        x1, y1 = float(el.attrib.get("x1", 0)), float(el.attrib.get("y1", 0))
        x2, y2 = float(el.attrib.get("x2", 0)), float(el.attrib.get("y2", 0))
        return [int(round(min(x1, x2))), int(round(min(y1, y2))), int(round(max(x1, x2))), int(round(max(y1, y2)))]
    if tag == "polyline":
        pts = [(float(a), float(b)) for a, b in re.findall(r"(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", el.attrib.get("points", ""))]
        if not pts:
            return None
        return [int(round(min(p[0] for p in pts))), int(round(min(p[1] for p in pts))),
                int(round(max(p[0] for p in pts))), int(round(max(p[1] for p in pts)))]
    if tag == "path":
        return _path_bbox(el.attrib.get("d", ""))
    if tag == "text":
        children = list(el)
        if children:
            return _merge_boxes([_text_node_bbox(c, c.text or "") for c in children])
        return _text_node_bbox(el, el.text or "")
    if tag == "g":
        return _merge_boxes([_element_bbox(c) for c in el])
    return None


def parse_wire_svg(svg: str) -> tuple[tuple[int, int], list[dict]]:
    """Parse screen_wire.svg -> ((W, H), danh sách phần tử mang data-i kèm bounds và center)."""
    root = ET.fromstring(svg)
    w = int(float(root.attrib.get("width", 0)))
    h = int(float(root.attrib.get("height", 0)))
    if (not w or not h) and "viewBox" in root.attrib:
        vb = [int(float(v)) for v in root.attrib["viewBox"].split()]
        w, h = vb[2], vb[3]
    els: list[dict] = []
    for el in root.iter():
        if "data-i" not in el.attrib:
            continue
        idx = int(el.attrib["data-i"])
        tag = el.tag.split("}")[-1]
        kind = el.attrib.get("data-kind", tag)
        state = el.attrib.get("data-state", "")
        pos = el.attrib.get("data-pos", "")
        txt = " ".join(s.strip() for s in el.itertext() if s and s.strip()) if tag == "text" else ""
        label = el.attrib.get("data-label", "") or txt
        box = _element_bbox(el)
        if not box:
            continue
        cx = (box[0] + box[2]) // 2
        cy = (box[1] + box[3]) // 2
        entry = dict(
            index=idx,
            kind=kind,
            label=label,
            state=state,
            bounds=box,
            center=[cx, cy],
        )
        if pos:
            entry["pos"] = pos
        els.append(entry)
    els.sort(key=lambda e: e["index"])
    return (w, h), els
