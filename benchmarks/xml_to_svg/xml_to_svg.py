"""Chuyển cây giao diện Android (XML accessibility) thành ảnh SVG.

Nguồn vào (chọn một):
  --serial emulator-5554     lấy trực tiếp từ máy qua `adb shell uiautomator dump`
  --xml dump.xml             file XML của uiautomator
  --json ui_tree.json        cây dạng JSON của ARTEMIS (benchmarks/payload_grounding/data/*/ui_tree.json)

Đầu ra: <out>.svg (chỉ vẽ từ XML, không dùng ảnh thật) và <out>.html đặt SVG cạnh ảnh thật
(nếu có ảnh) để so sánh bằng mắt.

Quy ước màu:
  xanh dương  = bấm được (clickable / long-clickable)
  xanh lá     = đang chọn (checked / selected)
  cam         = cuộn được (scrollable)
  xám nét đứt = disabled
  viền mảnh   = phần tử chỉ chứa chữ / khung bố cục
  [n]         = số thứ tự phần tử (index trong danh sách phẳng)
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


def _truthy(v) -> bool:
    return str(v).lower() == "true"


def _parse_bounds(node: dict):
    pb = node.get("parsed_bounds")
    if isinstance(pb, dict):
        return pb["left"], pb["top"], pb["right"], pb["bottom"]
    m = BOUNDS_RE.match(str(node.get("bounds", "")))
    return tuple(int(x) for x in m.groups()) if m else None


def flatten(nodes) -> list[dict]:
    """Cây lồng nhau hoặc danh sách phẳng -> danh sách phẳng (thứ tự duyệt trước)."""
    out: list[dict] = []
    stack = list(reversed(nodes if isinstance(nodes, list) else [nodes]))
    while stack:
        n = stack.pop()
        out.append(n)
        stack.extend(reversed(n.get("children") or []))
    return out


def load_xml(text: str) -> list[dict]:
    root = ET.fromstring(text)
    return [dict(el.attrib) for el in root.iter("node")]


def load_json(path: Path) -> list[dict]:
    return flatten(json.loads(path.read_text(encoding="utf-8")))


def dump_from_device(serial: str, screenshot_out: Path | None) -> list[dict]:
    adb = ["adb", "-s", serial]
    subprocess.run(adb + ["shell", "uiautomator", "dump", "/sdcard/ui.xml"], check=True,
                   capture_output=True)
    xml_text = subprocess.run(adb + ["exec-out", "cat", "/sdcard/ui.xml"], check=True,
                              capture_output=True).stdout.decode("utf-8")
    if screenshot_out:
        png = subprocess.run(adb + ["exec-out", "screencap", "-p"], check=True,
                             capture_output=True).stdout
        screenshot_out.write_bytes(png)
    return load_xml(xml_text)


def label_of(n: dict) -> str:
    for key in ("text", "content-desc", "accessibilityText"):
        v = (n.get(key) or "").strip()
        if v:
            return v
    rid = (n.get("resource-id") or "").split("/")[-1]
    return f"#{rid}" if rid else ""


def keep(n: dict) -> bool:
    """Bỏ khung bố cục rỗng: giữ phần tử có chữ, bấm được, cuộn được hoặc có trạng thái."""
    b = _parse_bounds(n)
    if not b or b[2] <= b[0] or b[3] <= b[1]:
        return False
    if n.get("visible-to-user") and not _truthy(n.get("visible-to-user")):
        return False
    return bool(
        label_of(n)
        or _truthy(n.get("clickable")) or _truthy(n.get("long-clickable"))
        or _truthy(n.get("scrollable")) or _truthy(n.get("checkable"))
        or _truthy(n.get("focusable"))
    )


def style_of(n: dict) -> tuple[str, str, str]:
    """(stroke, fill, dash)"""
    if not _truthy(n.get("enabled", "true")):
        return "#9e9e9e", "rgba(158,158,158,0.10)", "6,4"
    if _truthy(n.get("checked")) or _truthy(n.get("selected")):
        return "#2e7d32", "rgba(46,125,50,0.18)", ""
    if _truthy(n.get("clickable")) or _truthy(n.get("long-clickable")):
        return "#1565c0", "rgba(21,101,192,0.10)", ""
    if _truthy(n.get("scrollable")):
        return "#ef6c00", "none", "10,6"
    return "#616161", "none", ""


def to_svg(nodes: list[dict], width: int | None = None, height: int | None = None) -> tuple[str, list[dict]]:
    elems = [n for n in nodes if keep(n)]
    if width is None or height is None:
        bs = [_parse_bounds(n) for n in nodes if _parse_bounds(n)]
        width = width or max(b[2] for b in bs)
        height = height or max(b[3] for b in bs)
    font = max(14, round(width / 45))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
    ]
    listing = []
    for i, n in enumerate(elems):
        x1, y1, x2, y2 = _parse_bounds(n)
        stroke, fill, dash = style_of(n)
        lab = label_of(n)
        shown_lab = "" if lab.startswith("#") else lab  # resource-id chỉ để trong tooltip
        cls = (n.get("class") or "").split(".")[-1]
        flags = [f for f in ("clickable", "checkable", "checked", "selected", "scrollable", "focused")
                 if _truthy(n.get(f))]
        if not _truthy(n.get("enabled", "true")):
            flags.append("disabled")
        listing.append({"i": i, "label": lab, "class": cls, "bounds": [x1, y1, x2, y2], "flags": flags})
        title = html.escape(f"[{i}] {cls} {lab} {' '.join(flags)}".strip())
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(
            f'<g data-i="{i}"><title>{title}</title>'
            f'<rect x="{x1}" y="{y1}" width="{x2 - x1}" height="{y2 - y1}" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="2"{dash_attr}/>'
        )
        box_h = y2 - y1
        if shown_lab and box_h >= font * 0.9:
            max_chars = max(1, int((x2 - x1 - 8) / (font * 0.55)))
            shown = shown_lab if len(shown_lab) <= max_chars else shown_lab[: max(1, max_chars - 1)] + "…"
            fs = font if box_h >= font * 1.4 else int(box_h * 0.7)
            parts.append(
                f'<text x="{x1 + 4}" y="{(y1 + y2) / 2 + fs * 0.35:.0f}" font-size="{fs}" '
                f'fill="#212121">{html.escape(shown)}</text>'
            )
        parts.append(
            f'<text x="{x2 - 3}" y="{y1 + font * 0.75:.0f}" font-size="{font * 0.6:.0f}" '
            f'text-anchor="end" fill="{stroke}" font-weight="bold">{i}</text></g>'
        )
    parts.append("</svg>")
    return "\n".join(parts), listing


def write_html(svg: str, screenshot: Path | None, out: Path, title: str) -> None:
    img = ""
    if screenshot and screenshot.exists():
        mime = "image/png" if screenshot.suffix.lower() == ".png" else "image/jpeg"
        b64 = base64.b64encode(screenshot.read_bytes()).decode()
        img = f'<figure><figcaption>Ảnh thật</figcaption><img src="data:{mime};base64,{b64}"></figure>'
    out.write_text(
        f"""<!doctype html><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:sans-serif;margin:16px;background:#fafafa}}
.row{{display:flex;gap:16px;align-items:flex-start}}figure{{margin:0;flex:1;max-width:480px}}
figure img,figure svg{{width:100%;height:auto;border:1px solid #ccc;background:#fff}}
figcaption{{font-weight:bold;margin-bottom:6px}}</style>
<h3>{html.escape(title)}</h3><div class="row">{img}
<figure><figcaption>SVG từ XML</figcaption>{svg}</figure></div>""",
        encoding="utf-8",
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--serial")
    src.add_argument("--xml", type=Path)
    src.add_argument("--json", type=Path)
    ap.add_argument("--screenshot", type=Path, help="ảnh thật để đặt cạnh SVG trong file HTML")
    ap.add_argument("--out", type=Path, required=True, help="đường dẫn không đuôi, vd. out/screen1")
    args = ap.parse_args(argv)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    shot = args.screenshot
    if args.serial:
        shot = args.out.with_suffix(".png")
        nodes = dump_from_device(args.serial, shot)
    elif args.xml:
        nodes = load_xml(args.xml.read_text(encoding="utf-8"))
    else:
        nodes = load_json(args.json)

    # Kích thước lấy từ bounds (toạ độ thiết bị), không lấy từ ảnh vì ảnh có thể đã thu nhỏ.
    svg, listing = to_svg(nodes)
    args.out.with_suffix(".svg").write_text(svg, encoding="utf-8")
    args.out.with_suffix(".elements.json").write_text(
        json.dumps(listing, ensure_ascii=False, indent=1), encoding="utf-8")
    write_html(svg, shot, args.out.with_suffix(".html"), args.out.name)
    print(f"{len(nodes)} node -> {len(listing)} phần tử vẽ; "
          f"SVG {len(svg)} ký tự -> {args.out.with_suffix('.svg')}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
