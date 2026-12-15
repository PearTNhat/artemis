"""Tests for display-only SVG icon-name annotations served to Showcase UI."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from apps.admin_console.routers import media as media_router
from apps.admin_console.services.svg_annotate import annotate_svg_icons

SAMPLE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="720" height="1280" viewBox="0 0 720 1280">
<rect data-kind="icon" data-i="1" data-icon="garage" x="32" y="86" width="31" height="35"/>
<rect data-kind="icon" data-i="2" data-icon="info square rounded" x="108" y="84" width="39" height="40"/>
<rect data-kind="icon" data-i="3" data-icon="more options" x="668" y="88" width="7" height="31"/>
<g data-kind="tile" data-i="4" data-icon="check square"><rect x="33" y="436" width="59" height="59" rx="14"/></g>
<rect data-kind="block" data-i="5" data-icon="mail dot" x="583" y="968" width="108" height="109" rx="54"/>
<text data-i="6" data-icon="globe code" x="146" y="1210" font-size="27">World</text>
<path data-kind="icon" data-icon="ignored empty" d=""/>
</svg>"""


def test_annotate_adds_overlay_for_all_positioned_data_icons():
    out = annotate_svg_icons(SAMPLE_SVG)
    assert 'data-ui-overlay="icon-labels"' in out
    for expected in ("garage", "info square rounded", "more options", "check square", "mail dot", "globe code"):
        assert f">{expected}</text>" in out
    assert ">ignored empty</text>" not in out
    # Must remain valid XML and stay idempotent
    ET.fromstring(out)
    assert annotate_svg_icons(out) == out


def test_annotate_keeps_labels_inside_canvas_and_non_overlapping():
    tight_svg = """<svg xmlns="http://www.w3.org/2000/svg" width="720" height="1280" viewBox="0 0 720 1280">
<rect data-kind="icon" data-i="1" data-icon="search" x="10" y="80" width="30" height="30"/>
<rect data-kind="icon" data-i="2" data-icon="settings" x="45" y="80" width="30" height="30"/>
<rect data-kind="icon" data-i="3" data-icon="more options" x="680" y="80" width="25" height="30"/>
</svg>"""
    out = annotate_svg_icons(tight_svg)
    root = ET.fromstring(out)
    overlay = next(el for el in root if el.attrib.get("data-ui-overlay") == "icon-labels")
    pills = [
        (float(r.attrib["x"]), float(r.attrib["y"]), float(r.attrib["width"]), float(r.attrib["height"]))
        for r in overlay
        if r.tag.endswith("rect") and r.attrib.get("fill") == "#1d4ed8"
    ]
    assert len(pills) == 3
    for x, y, w, h in pills:
        assert 0 <= x and x + w <= 720
        assert 0 <= y and y + h <= 1280
    # The two adjacent top-left icons must not overlap each other
    a, b = pills[0], pills[1]
    assert a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]


def test_annotate_noop_when_no_icons_or_invalid_xml():
    plain = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 1280"><text x="10" y="40">Hi</text></svg>'
    assert annotate_svg_icons(plain) == plain
    broken = '<svg viewBox="0 0 100 100"><rect data-icon="add"</svg>'
    assert annotate_svg_icons(broken) == broken


def test_media_endpoint_annotates_for_display_but_leaves_file_untouched(tmp_path: Path, monkeypatch):
    raw_svg = '<svg width="720" height="1280" viewBox="0 0 720 1280"><rect data-kind="icon" data-i="1" data-icon="add" x="40" y="80" width="30" height="30"/></svg>'
    svg_file = tmp_path / "abc.svg"
    svg_file.write_text(raw_svg, encoding="utf-8")
    monkeypatch.setattr(media_router, "IMAGES_DIR", tmp_path)

    resp_display = media_router._get_observation_svg("abc.svg", annotate=True)
    body_display = resp_display.body.decode("utf-8")
    assert 'data-ui-overlay="icon-labels"' in body_display
    assert ">add</text>" in body_display
    assert resp_display.headers.get("cache-control") == "no-cache"

    resp_raw = media_router._get_observation_svg("abc.svg", annotate=False)
    body_raw = resp_raw.body.decode("utf-8")
    assert 'data-ui-overlay="icon-labels"' not in body_raw

    # Disk copy (what the model reads) must stay untouched
    assert svg_file.read_text(encoding="utf-8") == raw_svg
