"""SVG-only choice detection on real screenshots (KE_HOACH_DANH_SACH_LUA_CHON_SVG §Bước 5).

Runs the runtime SVG observation on each screen, then ``svg_form_groups`` / ``svg_comparable_items``
the way ``choice_handler`` does (option groups first, then a list of items). Prints the card kind and
content per screen. ``--save`` also writes the element lists to tests/fixtures/svg_choice/ (the unit
tests read those, so they run without OCR).

    uv run python benchmarks/img_to_svg/choice_bench.py [--save] [name ...]
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from artemis.agents.flash.svg_choice import svg_comparable_items, svg_form_groups  # noqa: E402
from artemis.vision.svg_observation import build_svg_observation  # noqa: E402

B = ROOT / "benchmarks"
SCREENS = [  # name, screenshot, expected card kind
    ("case_02", B / "payload_grounding/data/case_02/screen.jpg", "form_options"),
    ("case_07", B / "payload_grounding/data/case_07/screen.jpg", "pick_item"),
    ("case_14", B / "payload_grounding/data/case_14/screen.jpg", "form_options"),
    ("n04", B / "img_to_svg/data/n04_grab_results/screen.jpg", "pick_item"),
    ("n12", B / "img_to_svg/data/n12_shopee_search_grid/screen.jpg", "pick_item"),
    ("n05", B / "img_to_svg/data/n05_grab_sort_sheet/screen.jpg", "form_options"),
    ("n06", B / "img_to_svg/data/n06_grab_filter_panel/screen.jpg", "form_options"),
    ("n09", B / "img_to_svg/data/n09_shopee_variant_sheet/screen.jpg", "form_options"),
    ("n13", B / "img_to_svg/data/n13_settings_main/screen.jpg", "none"),
    ("n15", B / "img_to_svg/data/n15_settings_sound_dark/screen.jpg", "none"),
    ("n16", B / "img_to_svg/data/n16_settings_display/screen.jpg", "none"),
    ("n14", B / "img_to_svg/data/n14_launcher_home/screen.jpg", "none"),
    ("n20", B / "img_to_svg/data/n20_calculator_dark/screen.jpg", "none"),
    ("contacts", ROOT / "tests/fixtures/svg_regression/contacts_create_form_8f8cbf02.jpg", "none"),
]
KEEP = ("index", "data_kind", "data_state", "text", "bounds", "checked", "selected", "unavailable", "data_pos")


def detect(els, w, h):
    groups = svg_form_groups(els, width=w, height=h)
    items = [] if groups else svg_comparable_items(els, w, h)
    return ("form_options" if groups else "pick_item" if items else "none"), groups, items


def main() -> int:
    save = "--save" in sys.argv
    only = [a for a in sys.argv[1:] if not a.startswith("--")]
    ok = n = 0
    for name, path, want in SCREENS:
        if only and name not in only:
            continue
        shot = path.read_bytes()
        w, h = Image.open(io.BytesIO(shot)).size
        els = [{k: e[k] for k in KEEP if k in e} for e in build_svg_observation(shot, None)["elements"]]
        if save:
            out = ROOT / "tests/fixtures/svg_choice" / f"{name}.json"
            out.write_text(json.dumps({"width": w, "height": h, "elements": els}, ensure_ascii=False), encoding="utf-8")
        kind, groups, items = detect(els, w, h)
        n += 1
        ok += kind == want
        print(f"{'OK ' if kind == want else 'BAD'} {name:9} want={want:12} got={kind}")
        for g in groups:
            opts = [o["label"] + ("*" if o.get("selected") else "") + ("~" if o.get("unavailable") else "") for o in g["options"]]
            print(f"     group {g['title']!r} multi={g['multi_select']} rule={g['rule']!r} {opts}")
        if items:
            print(f"     items {items}")
    print(f"{ok}/{n} kind correct (* selected, ~ unavailable)")
    return 0 if ok == n else 1


if __name__ == "__main__":
    raise SystemExit(main())
