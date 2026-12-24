"""Test svg_compact: rút gọn không đổi hình (so từng thuộc tính sau khi bung class), dọn nét trùng.

  uv run pytest benchmarks/img_to_svg/test_svg_compact.py -q

Không cần OCR. Kiểm bằng pixel trên toàn bộ màn (Chrome) đã làm tay khi viết: 124/124 cặp giống hệt.
"""
from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from artemis.vision.svg_convert.img_to_svg import El  # noqa: E402
from artemis.vision.svg_convert.svg_compact import _classify, compact_svg, expand_classes, prune_dividers, scope_classes  # noqa: E402

SAMPLE = """<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300" viewBox="0 0 400 300" font-family="sans-serif">
<rect width="400" height="300" fill="#fff"/>
<line x1="0" y1="50" x2="400" y2="50" stroke="#d0d0d0" stroke-width="2"/>
<line x1="0" y1="90" x2="400" y2="90" stroke="#d0d0d0" stroke-width="2"/>
<line x1="20" y1="100" x2="20" y2="200" stroke="#d0d0d0" stroke-width="2"/>
<rect data-kind="outline" x="10" y="10" width="100" height="30" rx="8" fill="none" stroke="#9e9e9e" stroke-width="2"/>
<rect data-kind="outline" x="10" y="60" width="100" height="30" rx="8" fill="none" stroke="#9e9e9e" stroke-width="2"/>
<rect data-kind="block" x="10" y="110" width="100" height="30" rx="0" fill="none" stroke="#9e9e9e" stroke-width="2"/>
<path data-kind="icon" d="M1 2l3 4z" fill="#000000" fill-rule="evenodd"/>
<path data-kind="icon" d="M5 2l3 4z" fill="#000000" fill-rule="evenodd"/>
<path data-kind="icon" d="M9 2l3 4z" fill="#000000" fill-rule="evenodd"/>
<text data-kind="text" data-i="3"><tspan x="12" y="30" font-size="14" fill="#222222" font-family="sans-serif">Xin chào</tspan></text>
<text data-kind="text" data-i="4"><tspan x="12" y="80" font-size="14" fill="#222222">Hai</tspan><tspan x="12" y="95" font-size="12" fill="#222222">dòng</tspan></text>
</svg>"""


def _flat(svg: str) -> list[tuple]:
    """(thẻ, thuộc tính, chữ) của mọi phần tử theo thứ tự: so hai SVG theo nghĩa, bỏ qua thứ tự thuộc tính."""
    root = ET.fromstring(svg)
    return [(e.tag, dict(e.attrib), (e.text or "").strip()) for e in root.iter()]


def test_59_classify_roundtrip_same_attributes():
    """Gom class rồi bung ra: mọi phần tử giữ đúng bộ thuộc tính như cũ."""
    out = _classify(SAMPLE, "s")
    assert "<style>" in out and 'class="s' in out
    assert _flat(expand_classes(out)) == _flat(SAMPLE)


def test_60_compact_smaller_and_valid():
    out = compact_svg(SAMPLE, "s")
    ET.fromstring(out)  # XML hợp lệ
    assert len(out) < len(SAMPLE)
    assert "<line" not in out  # hai đường kẻ ngang liền nhau gộp thành một path
    assert "M0 50H400M0 90H400M20 100V200" in out
    assert 'rx="0"' not in out
    assert out.count('font-family="sans-serif"') == 1  # chỉ còn ở thẻ gốc
    assert "<tspan" in out  # dòng hai tspan giữ nguyên
    assert ">Xin chào</text>" in out and 'data-kind="text"' not in out
    assert "#222222" not in out and "#222" in out


def test_61_compact_keeps_text_and_labels():
    """Không mất chữ nào và không mất data-i (chỉ số để AI bấm)."""
    out = compact_svg(SAMPLE, "s")
    for word in ("Xin chào", "Hai", "dòng"):
        assert word in out
    assert 'data-i="3"' in out and 'data-i="4"' in out


def test_62_scope_classes_renames_style_and_uses():
    out = scope_classes(compact_svg(SAMPLE, "s"), "abc_")
    assert ".abc_s0{" in out and 'class="abc_s0"' in out
    assert 'class="s0"' not in out


def test_63_prune_dividers_double_and_on_edge():
    unit = 2.0
    frame = El("outline", (10, 100, 300, 200))
    divs = [El("divider", (0, 50, 400, 52)), El("divider", (2, 53, 398, 55)),  # trùng đôi
            El("divider", (12, 199, 298, 201)),  # nằm trên cạnh dưới khung
            El("divider", (0, 250, 400, 252))]
    kept = prune_dividers(divs, [frame], unit)
    assert [d.box for d in kept] == [(0, 50, 400, 52), (0, 250, 400, 252)]
