"""Build SVG variants from the same conversion of each screen in report/output, for the 35B A/B test:
  noicon : wireframe without data-icon / data-fill (as before icon naming)
  icon   : wireframe with data-icon (names from the real crop: Dekho S >= 0.95 -> SigLIP 2)
  compact: icon + every named icon drawn as its box only (wireframe.compact_named_icons)
  attach : icon folded into the text it labels (wireframe.attach_icons_to_text), then compact;
           tap_boxes.json next to the SVG maps text data-i -> union box of icon + text (where to tap)
Output: report/icon_ab/<variant>/<screen>/screen_wire.svg, attach_log.json, timing.json.
    uv run python benchmarks/img_to_svg/make_icon_ab_svgs.py [--variants attach --suffix 2]
"""
import argparse, json, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from img_to_svg import convert  # noqa: E402
from wireframe import attach_icons_to_text, compact_named_icons  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--variants", default="noicon,icon,compact,attach")
ap.add_argument("--suffix", default="", help="written to <variant><suffix>/ so earlier runs stay untouched")
a = ap.parse_args()
want = a.variants.split(",")
OUT = HERE / "report" / "icon_ab"
timing, alog = {}, {}
for d in sorted((HERE / "report" / "output").iterdir()):
    jpg = d / "screen.jpg"
    if not jpg.exists():
        continue
    r = convert(jpg.read_bytes(), output="wire", icon_names=True)
    full = r["svg_wire"]
    noicon = re.sub(r' data-(?:icon|fill)="[^"]*"', "", full)
    att, log, tap = attach_icons_to_text(full)
    variants = {"noicon": noicon, "icon": re.sub(r' data-fill="[^"]*"', "", full),
                "compact": compact_named_icons(full), "attach": compact_named_icons(att)}
    for v in want:
        p = OUT / f"{v}{a.suffix}" / d.name
        p.mkdir(parents=True, exist_ok=True)
        (p / "screen_wire.svg").write_text(variants[v], encoding="utf-8")
        if v == "attach":
            (p / "tap_boxes.json").write_text(json.dumps(tap))
    alog[d.name] = log
    timing[d.name] = r["timing_s"]
    print(d.name, len(log), "attached", flush=True)
(OUT / f"attach_log{a.suffix}.json").write_text(json.dumps(alog, ensure_ascii=False, indent=0))
(OUT / f"timing{a.suffix}.json").write_text(json.dumps(timing, indent=1))
