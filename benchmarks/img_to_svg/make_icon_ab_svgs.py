"""Build SVG variants from the same conversion of each screen in report/output, for the 35B A/B test:
  noicon : wireframe without data-icon / data-fill (as before icon naming)
  icon   : wireframe with data-icon (names from the real crop: Dekho S >= 0.95 -> SigLIP 2)
  compact: icon + every named icon drawn as its box only (wireframe.compact_named_icons)
  sep    : the attach pipeline without attach_icons_to_text (icons stay separate elements)
  attach : icon folded into the text it labels (wireframe.attach_icons_to_text), then screen overlays
           (overlays.py: gesture nav bar, dimmed backdrop of a sheet), squares with a number (number_box.py),
           text printed on thumbnails loses its data-i (image_text.py),
           bar positions (bar_pos.py), then compact;
           tap_boxes.json next to the SVG maps data-i -> where to tap (icon + text union, cut above the nav bar)
Output: report/icon_ab/<variant>/<screen>/screen_wire.svg, attach_log.json, overlay_log.json, timing.json.
    uv run python benchmarks/img_to_svg/make_icon_ab_svgs.py [--variants attach --suffix 2]
"""
import argparse, json, re, sys, time
from pathlib import Path

import cv2

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from artemis.vision.svg_convert.img_to_svg import convert  # noqa: E402
from artemis.vision.svg_convert.bar_pos import add_bar_positions  # noqa: E402
from artemis.vision.svg_convert.card_group import group_cards  # noqa: E402
from artemis.vision.svg_convert.image_text import unnumber_image_text  # noqa: E402
from artemis.vision.svg_convert.number_box import mark_number_boxes  # noqa: E402
from artemis.vision.svg_convert.overlays import apply_overlays  # noqa: E402
from artemis.vision.svg_convert.wireframe import attach_icons_to_text, compact_named_icons  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--variants", default="noicon,icon,compact,attach")
ap.add_argument("--suffix", default="", help="written to <variant><suffix>/ so earlier runs stay untouched")
a = ap.parse_args()
want = a.variants.split(",")
OUT = HERE / "report" / "icon_ab"
timing, alog, olog = {}, {}, {}
for d in sorted((HERE / "report" / "output").iterdir()):
    jpg = d / "screen.jpg"
    if not jpg.exists():
        continue
    r = convert(jpg.read_bytes(), output="wire", icon_names=True)
    full = r["svg_wire"]
    noicon = re.sub(r' data-(?:icon|fill)="[^"]*"', "", full)
    att, log, tap = attach_icons_to_text(full)
    img = cv2.imread(str(jpg))
    t = time.perf_counter()
    att, tap, ov = apply_overlays(att, tap, img)
    att, ov["number_boxes"] = mark_number_boxes(att, img)
    att, tap, ov["image_text"] = unnumber_image_text(att, tap, img.shape[1], img.shape[0])
    att = add_bar_positions(att, img.shape[1], img.shape[0], ov["nav_top"])
    r["timing_s"]["overlays"] = round(time.perf_counter() - t, 3)
    r["timing_s"]["total"] = round(r["timing_s"].get("total", 0) + r["timing_s"]["overlays"], 3)
    olog[d.name] = ov
    variants = {"noicon": noicon, "icon": re.sub(r' data-fill="[^"]*"', "", full),
                "compact": compact_named_icons(full), "attach": compact_named_icons(att)}
    variants["attach"], ov["cards"] = group_cards(variants["attach"], img.shape[1], img.shape[0])
    if "sep" in want:  # same steps as attach, but icons stay separate elements (no attach_icons_to_text)
        sep, tap_sep, _ = apply_overlays(full, {}, img)
        sep, _ = mark_number_boxes(sep, img)
        sep, tap_sep, _ = unnumber_image_text(sep, tap_sep, img.shape[1], img.shape[0])
        sep = add_bar_positions(sep, img.shape[1], img.shape[0], ov["nav_top"])
        variants["sep"] = group_cards(compact_named_icons(sep), img.shape[1], img.shape[0])[0]
    for v in want:
        p = OUT / f"{v}{a.suffix}" / d.name
        p.mkdir(parents=True, exist_ok=True)
        (p / "screen_wire.svg").write_text(variants[v], encoding="utf-8")
        if v == "sep":
            (p / "tap_boxes.json").write_text(json.dumps(tap_sep))
        if v == "attach":
            (p / "tap_boxes.json").write_text(json.dumps(tap))
            # same SVG before compact: icon drawings kept, for the report's "full drawing" panel (not sent to the AI)
            (p / "screen_full.svg").write_text(
                group_cards(re.sub(r' data-fill="[^"]*"', "", att), img.shape[1], img.shape[0])[0], encoding="utf-8")
    alog[d.name] = log
    timing[d.name] = r["timing_s"]
    print(d.name, len(log), "attached", flush=True)
(OUT / f"attach_log{a.suffix}.json").write_text(json.dumps(alog, ensure_ascii=False, indent=0))
(OUT / f"overlay_log{a.suffix}.json").write_text(json.dumps(olog, indent=0))
(OUT / f"timing{a.suffix}.json").write_text(json.dumps(timing, indent=1))
