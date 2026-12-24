"""image_text: text inside a numbered thumbnail loses data-i; short glyphs, banners and outside text keep it."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from artemis.vision.svg_convert.image_text import unnumber_image_text  # noqa: E402

IMG = '<g data-kind="image" data-i="5"><rect x="100" y="100" width="150" height="150"/></g>'


def _text(i, x, y, label, fs=20):
    return f'<text data-i="{i}" x="{x}" y="{y}" font-size="{fs}" textLength="{len(label) * 10}">{label}</text>'


def test_caption_on_thumbnail_unnumbered():
    svg = "\n".join([IMG, _text(6, 110, 140, "Phone 11"), _text(7, 110, 400, "Price 99k")])
    out, tap, log = unnumber_image_text(svg, {"6": [1, 2, 3, 4]}, 720, 1280)
    assert [x["text"] for x in log] == ["6"] and "6" not in tap
    assert 'data-i="6"' not in out and ">Phone 11<" in out and 'data-i="7"' in out  # still drawn; outside kept


def test_short_glyph_kept():
    svg = "\n".join([IMG, _text(6, 170, 180, "1", 40)])
    assert unnumber_image_text(svg, {}, 720, 1280)[2] == []


def test_banner_not_thumbnail():
    banner = '<g data-kind="image" data-i="5"><rect x="0" y="100" width="700" height="300"/></g>'
    svg = "\n".join([banner, _text(6, 110, 200, "Big sale today")])
    assert unnumber_image_text(svg, {}, 720, 1280)[2] == []
