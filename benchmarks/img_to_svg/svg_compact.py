"""Gọn SVG để gửi dạng văn bản cho LLM: bớt byte/token mà hình vẽ ra không đổi, và bỏ nét vẽ trùng lặp.

Hai nhóm việc, tách rõ vì khác bản chất:
  - prune_dividers: DỌN NÉT (có đổi hình): đường kẻ trùng đôi, đường kẻ nằm đúng trên cạnh một khung đã vẽ.
  - compact_svg: RÚT GỌN (hình giữ nguyên): gom thuộc tính trình bày lặp lại vào <style> dùng class, gộp các <line>
    cùng kiểu nét thành một <path>, bỏ font-family lặp lại thẻ gốc. expand_classes() làm ngược lại để test so khớp.

Không phụ thuộc app nào: chỉ dựa trên hình học và chuỗi SVG.
"""
from __future__ import annotations

import re
from collections import Counter

# thuộc tính trình bày được gom vào class (font-size đổi theo từng dòng chữ nên để nguyên tại chỗ).
# text-anchor KHÔNG gom: nó đặt vị trí chữ, và mọi bộ đọc khung chữ (gắn icon, lớp phủ, data-pos, bài chấm) chỉ đọc
# thuộc tính trên thẻ; khi nằm trong class, chữ căn giữa bị đọc là căn trái, khung lệch nửa bề rộng chữ.
_STYLE_ATTRS = ("fill", "stroke", "stroke-width", "fill-rule", "stroke-dasharray", "font-weight",
                "text-decoration", "opacity", "fill-opacity", "stroke-linecap", "stroke-linejoin")
_ATTR_RE = re.compile(r' (' + "|".join(re.escape(a) for a in _STYLE_ATTRS) + r')="([^"]*)"')
_TAG_RE = re.compile(r"<(path|rect|circle|ellipse|line|polyline|polygon|text|tspan|g)\b([^>]*?)(/?)>")
_PX = {"stroke-width"}  # giá trị độ dài: thêm px trong CSS (đơn vị người dùng của SVG = px)


# --------------------------------------------------------------------------- dọn nét
def prune_dividers(dividers: list, els: list, unit: float) -> list:
    """Bỏ đường kẻ thừa:
    - hai đường kẻ song song cách nhau <= 1.5 dp, chồng nhau >= 80% chiều dài đường ngắn (viền trên/dưới của một nét
      dày, hoặc nét bóng đổ) -> giữ đường dài hơn;
    - đường kẻ nằm trên cạnh trên/dưới (hoặc trái/phải) của một khung/khối đã vẽ, phủ >= 80% chiều dài của nó
      (đường phân cách hàng trùng viền ô bảng) -> bỏ, viền khung đã thể hiện."""
    tol = 1.5 * unit

    def horiz(d):
        return (d.box[2] - d.box[0]) >= (d.box[3] - d.box[1])

    def span(d):
        return (d.box[0], d.box[2]) if horiz(d) else (d.box[1], d.box[3])

    def pos(d):
        return (d.box[1] + d.box[3]) / 2 if horiz(d) else (d.box[0] + d.box[2]) / 2

    def cover(a, b):  # phần của đoạn a nằm trong đoạn b
        return max(0, min(a[1], b[1]) - max(a[0], b[0])) / max(1, a[1] - a[0])

    keep = []
    for d in sorted(dividers, key=lambda d: -(span(d)[1] - span(d)[0])):
        if any(horiz(k) == horiz(d) and abs(pos(k) - pos(d)) <= tol and cover(span(d), span(k)) >= 0.8 for k in keep):
            continue
        keep.append(d)
    frames = [e for e in els if e.kind in ("outline", "block") and e.w > 0 and e.h > 0]
    out = []
    for d in keep:
        on_edge = False
        for f in frames:
            x1, y1, x2, y2 = f.box
            if horiz(d):
                edges, fspan = (y1, y2), (x1 - tol, x2 + tol)
            else:
                edges, fspan = (x1, x2), (y1 - tol, y2 + tol)
            if any(abs(pos(d) - ed) <= tol for ed in edges) and cover(span(d), fspan) >= 0.8:
                on_edge = True
                break
        if not on_edge:
            out.append(d)
    out.sort(key=lambda d: (d.box[1], d.box[0]))
    return out


# --------------------------------------------------------------------------- rút gọn chuỗi
def _merge_lines(svg: str) -> str:
    """Các <line> liền nhau, không mang data-* (đường kẻ trang trí), cùng stroke/stroke-width -> một <path>
    "M x y H x2 ...". Chỉ gộp cụm liền nhau nên thứ tự vẽ giữ nguyên."""
    out: list[str] = []
    run_attrs, run = None, []

    def flush():
        if run:
            out.append(f'<path d="{"".join(run)}"{run_attrs} fill="none"/>' if len(run) > 1 else run_line[0])

    run_line: list[str] = []
    for ln in svg.split("\n"):
        m = re.fullmatch(r'<line x1="(-?[\d.]+)" y1="(-?[\d.]+)" x2="(-?[\d.]+)" y2="(-?[\d.]+)"((?: [a-z-]+="[^"]*")*)/>', ln)
        if not m or " data-" in m.group(5):
            flush()
            run_attrs, run, run_line = None, [], []
            out.append(ln)
            continue
        x1, y1, x2, y2, attrs = m.groups()
        if attrs != run_attrs:
            flush()
            run_attrs, run, run_line = attrs, [], [ln]
        seg = f"M{x1} {y1}H{x2}" if y1 == y2 else f"M{x1} {y1}V{y2}" if x1 == x2 else f"M{x1} {y1}L{x2} {y2}"
        run.append(seg)
    flush()
    return "\n".join(out)


def _classify(svg: str, prefix: str) -> str:
    """Bộ thuộc tính trình bày lặp lại >= 3 lần (và đủ dài để có lời) -> class "<prefix>N" trong một khối <style>."""
    def attrs_of(body):
        return tuple(sorted(_ATTR_RE.findall(body)))

    counts = Counter()
    for m in _TAG_RE.finditer(svg):
        a = attrs_of(m.group(2))
        if a:
            counts[a] += 1
    names: dict[tuple, str] = {}
    for a, n in counts.most_common():
        inline = sum(len(k) + len(v) + 4 for k, v in a)
        cname = f"{prefix}{len(names)}"
        cost_css = len(cname) + 3 + sum(len(k) + len(v) + 4 for k, v in a)
        if n >= 3 and n * (inline - len(cname) - 9) > cost_css:
            names[a] = cname
    if not names:
        return svg

    def repl(m):
        tag, body, close = m.groups()
        a = attrs_of(body)
        if a not in names:
            return m.group(0)
        body = _ATTR_RE.sub("", body)
        return f'<{tag} class="{names[a]}"{body}{close}>'

    svg = _TAG_RE.sub(repl, svg)
    css = "".join("." + c + "{" + ";".join(f"{k}:{v}{'px' if k in _PX and re.fullmatch(r'[\d.]+', v) else ''}"
                                           for k, v in a) + "}" for a, c in names.items())
    return re.sub(r"(<svg\b[^>]*>)", lambda m: m.group(1) + f"\n<style>{css}</style>", svg, count=1)


def compact_svg(svg: str, prefix: str = "s") -> str:
    """Rút gọn chuỗi SVG, hình vẽ ra không đổi (kiểm bằng expand_classes trong test)."""
    root = re.search(r"<svg\b[^>]*>", svg)
    if root and 'font-family="sans-serif"' in root.group(0):  # thẻ gốc đã khai báo: con kế thừa
        head, tail = svg[:root.end()], svg[root.end():]
        svg = head + tail.replace(' font-family="sans-serif"', "")
    svg = _merge_lines(svg)
    svg = re.sub(r'(<rect\b[^>]*?) rx="0"', r"\1", svg)  # rx="0" là mặc định
    # dòng chữ một <tspan>: gộp thuộc tính vào <text>; thẻ <text> đã nói là chữ nên bỏ data-kind="text"
    svg = re.sub(r'<text((?: data-[a-z]+="[^"]*")*)><tspan([^>]*)>([^<]*)</tspan></text>', r"<text\1\2>\3</text>", svg)
    svg = svg.replace('<text data-kind="text"', "<text")
    svg = re.sub(r'="#([0-9a-fA-F])\1([0-9a-fA-F])\2([0-9a-fA-F])\3"', r'="#\1\2\3"', svg)  # #222222 -> #222
    return _classify(svg, prefix)


def scope_classes(svg: str, prefix: str) -> str:
    """Đổi tên class của một SVG (thêm tiền tố) để nhúng nhiều SVG trong cùng một trang HTML mà <style> của SVG
    này không áp sang SVG kia."""
    m = re.search(r"<style>(.*?)</style>", svg, re.S)
    if not m:
        return svg
    names = re.findall(r"\.([\w-]+)\{", m.group(1))
    if not names:
        return svg
    pat = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b")
    css = pat.sub(lambda x: prefix + x.group(1), m.group(1))
    svg = svg[:m.start(1)] + css + svg[m.end(1):]
    return re.sub(r'class="([\w-]+)"', lambda x: f'class="{prefix}{x.group(1)}"' if x.group(1) in names else x.group(0), svg)


def expand_classes(svg: str) -> str:
    """Ngược của _classify (dùng cho test): thay class bằng các thuộc tính trình bày tương ứng."""
    m = re.search(r"\n?<style>(.*?)</style>", svg, re.S)
    if not m:
        return svg
    rules = {}
    for cname, body in re.findall(r"\.([\w-]+)\{([^}]*)\}", m.group(1)):
        attrs = []
        for decl in body.split(";"):
            k, v = decl.split(":", 1)
            if k in _PX and v.endswith("px"):
                v = v[:-2]
            attrs.append(f' {k}="{v}"')
        rules[cname] = "".join(attrs)
    svg = svg[:m.start()] + svg[m.end():]
    return re.sub(r' class="([\w-]+)"', lambda x: rules.get(x.group(1), x.group(0)), svg)
