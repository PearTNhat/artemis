"""Real-screen regression cases for screenshot -> SVG observation (docs/LOI_DA_GAP.md, L-114..L-120).

Runs every case through ``artemis.vision.svg_observation.build_svg_observation`` (the adapter the agent
uses), so a new converter (e.g. a ~1 s one) is checked by wiring it into ``svg_observation._converter``
and running:

    uv run python benchmarks/img_to_svg/svg_regression_cases.py

Prints PASS/FAIL per check and the conversion time per screen; exit code 1 if any check fails.
Checks are geometry-only (boxes on the 720x1280 screenshots in tests/fixtures/svg_regression/).
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
FIX = ROOT / "tests" / "fixtures" / "svg_regression"

# Top edge of the open system keyboard per screen (what dumpsys reported on the device); folded out.
KB_TOP = {"contacts_phone_caret_handle_e2eb8a81.jpg": 683, "clock_minute_caret_f3e43cfc.jpg": 683, "contacts_phone_notch_keyboard_a9510ec9.jpg": 683, "clock_time_picker_keyboard_091abac1.jpg": 683}

# name -> list of (check id, kind, args)
CASES: dict[str, list[tuple[str, str, dict]]] = {
    "contacts_detail_edit_icon_gia_0b9ef75b.jpg": [
        ("L-133 the picture card stays an image (one object, not split by the loose-cluster rule)", "image_at",
         {"box": (64, 976, 176, 1136)}),
        ("same icons read as 'gia' next frame: still icons", "icon_at", {"box": (550, 85, 600, 140), "icon": "edit"}),
        ("no OCR text over the top-bar icons ('gia')", "no_text_in", {"box": (530, 77, 710, 143)}),
    ],
    "contacts_detail_edit_icon_f6af3753.jpg": [
        ("edit pencil is an icon, not OCR text '01'", "icon_at", {"box": (550, 85, 600, 140), "icon": "edit"}),
        ("no OCR text over the top-bar icons", "no_text_in", {"box": (541, 77, 704, 143)}),
    ],
    "contacts_phone_caret_handle_e2eb8a81.jpg": [
        ("focused field + caret handle is not a slider", "no_slider", {}),
        ("focused Phone field (handle below its border) is a field", "field", {"box": (95, 461, 626, 575)}),
    ],
    "clock_minute_caret_f3e43cfc.jpg": [
        ("caret next to '00' (focused border too): Minute focused, reads '00' not 'loo'", "focused_label",
         {"text": "00"}),
    ],
    "clock_alarm_toast_over_card.jpg": [
        ("L-130 'Alarm set for ...' toast is its own block (not merged into the card), found as a message pill",
         "message_pill", {"box": (17, 776, 705, 873), "text": "Alarm set for"}),
    ],
    "settings_headsup_timer_banner.jpg": [
        ("L-131 heads-up card over the Settings title is found as a banner (shape alone, no previous frame)",
         "banner", {"box": (32, 64, 688, 324)}),
    ],
    "clock_alarm_switch_on_dark_4f5f3bff.jpg": [
        ("big knob on a dark theme: 7:30 switch reads ON", "switch_state", {"box": (544, 360, 649, 425), "on": True}),
        ("8:30 switch reads OFF", "switch_state", {"box": (544, 674, 649, 740), "on": False}),
    ],
    "settings_screen_timeout_radios.png": [
        ("L-137 thin empty radios on a 720 px screen are radios, not circle icons", "radios",
         {"labels": ["15 seconds", "30 seconds", "1 minute", "2 minutes", "5 minutes", "10 minutes", "30 minutes"]}),
    ],
    "chrome_form_short_label_it.png": [
        ("L-139 'Ít' (2 letters) beside a Chrome radio stays the radio's label, not a letter icon", "controls",
         {"want": [("radio", "Size S", False), ("radio", "Size M", False), ("radio", "Size L", False),
                   ("radio", "Bình thường", False), ("radio", "ít", False), ("radio", "Không", False)]}),
    ],
    "chrome_form_checked_radio_focus.png": [
        ("L-139 Chrome radios (thin ring at the box edge) incl. the checked one with a focus ring", "controls",
         {"want": [("radio", "Bình thường", False), ("radio", "ít", False), ("radio", "Không", False),
                   ("radio", "Sữa tươi", False), ("radio", "Sữa yến mạch", True), ("radio", "Sữa hạnh nhân", False),
                   ("radio", "Không sữa", False)]}),  # cut by the screen edge; found since L-159
    ],
    "chrome_form_checkboxes.png": [
        ("L-139 Chrome checkboxes (thin rounded border), one checked", "controls",
         {"want": [("radio", "Không", False), ("checkbox", "Ống hút giấy", True), ("checkbox", "Không lấy túi", False),
                   ("checkbox", "Thêm ly đá riêng", False)]}),
    ],
    "chrome_radio_under_header.jpg": [
        ("L-159 radio right under a pinned header bar, checkbox with a rounder contour", "controls",
         {"want": [("radio", "Không", False), ("radio", "Sữa tươi", False), ("radio", "Sữa yến mạch", False),
                   ("radio", "Sữa hạnh nhân", False), ("radio", "Không sữa", False),
                   ("checkbox", "Trân châu đen", False)]}),
    ],
    "chrome_checkbox_circ069.jpg": [
        ("L-159 Chrome checkbox whose outer contour reads circularity 0.69", "controls",
         {"want": [("radio", "Không", False), ("checkbox", "Ống hút giấy", False),
                   ("checkbox", "Không lấy túi", False), ("checkbox", "Thêm ly đá riêng", False)]}),
    ],
    "chrome_inputs_form.png": [
        ("L-145 empty boxed fields and underline fields under a form label are inputs; skeleton / toast are not",
         "inputs", {"want": ["Email", "Mật khẩu", "Nhập họ tên", "Thành phố"]}),
    ],
    "chrome_inputs_form_dark.png": [
        ("L-145 a dark boxed field with a hint under a form label is an input", "inputs",
         {"want": ["Nhập họ tên", "Không bắt buộc", "Ghi chú", "Thành phố"]}),
    ],
    "chrome_list_fab_plain_bg.jpg": [
        ("L-144 a flat round floating button + its shadow on a plain page is not an image", "no_image_in",
         {"box": (583, 968, 691, 1077)}),
    ],
    "play_update_sheet_close_x.jpg": [
        ("L-138 the sheet's close X is kept (dim backdrop box reaching it through the sheet's rounded corner)",
         "icon_at", {"box": (650, 328, 677, 353), "icon": "close"}),
    ],
    "settings_screen_timeout_checked.jpg": [
        ("L-137 the checked radio (filled dot) is a checked radio, not a '(speaker icon)'", "radios",
         {"labels": ["15 seconds", "30 seconds", "1 minute", "2 minutes", "5 minutes", "10 minutes", "30 minutes"],
          "checked": ["2 minutes"]}),
    ],
    "contacts_create_form_8f8cbf02.jpg": [
        ("L-114 Name field is tappable", "field", {"box": (95, 917, 626, 1035)}),
        ("L-130 no message pill on a plain form", "message_pill", {"none": True}),
        ("L-131 no banner on a plain form", "banner", {"none": True}),
        ("L-114 Company field is tappable", "field", {"box": (95, 1081, 626, 1195)}),
        ("L-133 star next to Save is a star icon, not merged with Save's edge into an image", "icon_at",
         {"box": (384, 85, 432, 135), "icon": "star"}),
        ("L-133 no image over the top bar (star + Save)", "no_image_in", {"box": (370, 55, 520, 170)}),
    ],
    "contacts_phone_notch_8429154b.jpg": [
        ("L-117 Phone field (floating label) is a field", "field", {"box": (95, 574, 625, 688)}),
        ("L-117 Name field (floating label, focused) is a field", "field", {"box": (95, 249, 626, 369)}),
        ("L-118 tapping the 'Phone' label taps the Phone field", "label_taps_field",
         {"label": "Phone (Mobile)", "box": (95, 574, 625, 688)}),
        ("open: '+1' read as text, not an icon", "text_present", {"text": "+1", "open": True}),
    ],
    "clock_time_picker_keyboard_091abac1.jpg": [
        ("AM is a tappable element", "label_inside", {"label": "AM", "box": (537, 246, 640, 324)}),
        ("PM is a tappable element", "label_inside", {"label": "PM", "box": (537, 330, 640, 408)}),
        ("L-133 AM / PM buttons are not merged into one image", "no_image_in", {"box": (520, 235, 650, 420)}),
        ("OK is a tappable element", "label_inside", {"label": "OK", "box": (570, 515, 650, 570)}),
        ("keyboard folded: no key is an element", "max_elements", {"n": 16}),
        ("caret marks the Hour box focused", "focused", {"box": (85, 250, 269, 402)}),
    ],
    "contacts_phone_notch_keyboard_a9510ec9.jpg": [
        ("L-117 Phone field is a field with the keyboard open", "field", {"box": (95, 452, 626, 565)}),
        ("L-118 tapping the 'Phone' label taps the Phone field", "label_taps_field",
         {"label": "Phone (Mobile)", "box": (95, 452, 626, 565)}),
        ("keyboard folded: no key is an element", "max_elements", {"n": 16}),
    ],
}


def _inside(pt, box, pad=4) -> bool:
    return box[0] - pad <= pt[0] <= box[2] + pad and box[1] - pad <= pt[1] <= box[3] + pad


def _iou(a, b) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union else 0.0


def _check(kind: str, args: dict, obs: dict) -> tuple[bool, str]:
    els = obs["elements"]
    if kind == "field":
        hits = [e for e in els if _iou(e["bounds"], args["box"]) > 0.8]
        if not hits:
            return False, "no numbered element covers the field"
        e = hits[0]
        return _inside(e["center"], args["box"]), f"[{e['index']}] {e.get('data_kind')} {e['text'][:20]!r}"
    if kind == "label_taps_field":
        labels = [e for e in els if e["text"].strip().lower() == args["label"].lower()]
        if not labels:
            return False, "label not found"
        bad = [e for e in labels if not _inside(e["center"], args["box"], pad=0)
               or e["center"][1] <= args["box"][1] + 6]
        return not bad, ", ".join(f"[{e['index']}] center {e['center']}" for e in labels)
    if kind == "switch_state":
        hits = [e for e in els if e.get("data_kind") == "switch" and _inside(e["center"], args["box"], pad=0)]
        want = args["on"]
        got = [bool(e.get("checked")) for e in hits]
        return got == [want], f"{len(hits)} switch(es), checked={got}"
    if kind == "focused_label":
        hits = [e for e in els if e.get("focused")]
        return [e["text"] for e in hits] == [args["text"]], str([(e["index"], e["text"]) for e in hits])
    if kind == "no_slider":
        hits = [e for e in els if e.get("data_kind") == "slider"]
        return not hits, str([(e["index"], e["text"]) for e in hits])
    if kind == "no_text_in":
        hits = [e for e in els if e.get("data_kind") == "text" and _inside(e["center"], args["box"], pad=0)]
        return not hits, str([e["text"] for e in hits])
    if kind == "icon_at":
        hits = [e for e in els if e.get("data_kind") == "icon" and _inside(e["center"], args["box"], pad=0)]
        return any(args["icon"] in str(e.get("text")) for e in hits), str([e["text"] for e in hits])
    if kind == "no_image_in":
        hits = [e for e in els if e.get("data_kind") == "image" and _inside(e["center"], args["box"], pad=0)]
        return not hits, str([e["bounds"] for e in hits])
    if kind == "image_at":
        hits = [e for e in els if e.get("data_kind") == "image" and _inside(e["center"], args["box"], pad=0)]
        return bool(hits), str([e["bounds"] for e in hits])
    if kind == "label_inside":
        hits = [e for e in els if e["text"].strip() == args["label"]]
        return any(_inside(e["center"], args["box"], pad=0) for e in hits), str([e["center"] for e in hits])
    if kind == "focused":
        hits = [e for e in els if e.get("focused")]
        return len(hits) == 1 and _inside(hits[0]["center"], args["box"], pad=0), str([e["index"] for e in hits])
    if kind == "text_present":
        return args["text"] in obs["svg"], ""
    if kind == "message_pill":
        import cv2
        import numpy as np

        from artemis.vision.transient_message import find_message_pill

        img = cv2.imdecode(np.frombuffer(obs["_img"], np.uint8), cv2.IMREAD_COLOR)
        pill = find_message_pill(els, obs["w"], obs["h"], img)
        if args.get("none"):
            return pill is None, str(pill and pill["text"])
        ok = pill is not None and args["text"] in pill["text"] and _iou(pill["bounds"], args["box"]) > 0.8
        return ok, str(pill and (pill["bounds"], pill["text"]))
    if kind == "banner":
        import cv2
        import numpy as np

        from artemis.vision.overlay_banner import banner_by_shape

        box = banner_by_shape(cv2.imdecode(np.frombuffer(obs["_img"], np.uint8), cv2.IMREAD_COLOR))
        if args.get("none"):
            return box is None, str(box)
        return box is not None and _iou(box, args["box"]) > 0.8, str(box)
    if kind == "radios":  # every row's radio is a radio with its row label (not a "(circle icon)")
        got = [e["text"] for e in els if e.get("data_kind") == "radio"]
        checked = [e["text"] for e in els if e.get("data_kind") == "radio" and e.get("checked")]
        return got == args["labels"] and checked == args.get("checked", []), f"{got} checked={checked}"
    if kind == "controls":  # radios + checkboxes with their labels and checked flag, top to bottom
        got = [(e["data_kind"], e["text"], bool(e.get("checked"))) for e in els if e.get("data_kind") in ("radio", "checkbox")]
        want = [tuple(x) for x in args["want"]]
        return got == want, str(got)
    if kind == "inputs":  # exactly these input fields (by label), nothing else marked as input
        got = sorted(str(e.get("text") or "") for e in obs["elements"] if e.get("editable"))
        return got == sorted(args["want"]), str(got)
    if kind == "max_elements":
        return len(els) <= args["n"], f"{len(els)} numbered elements"
    raise ValueError(kind)


def _dense_one_based(obs: dict) -> tuple[bool, str]:
    """L-114: data-i in the SVG == element indices == 1..n."""
    in_svg = sorted({int(m) for m in re.findall(r'data-i="(\d+)"', obs["svg"])})
    idx = [e["index"] for e in obs["elements"]]
    ok = idx == list(range(1, len(idx) + 1)) and set(in_svg) <= set(idx) and all(
        obs["elements"][i - 1]["index"] == i for i in idx
    )
    return ok, f"{len(idx)} elements, svg data-i {in_svg[:3]}..{in_svg[-2:]}"


def main() -> int:
    from artemis.vision.svg_observation import build_svg_observation

    failed = 0
    for name, checks in CASES.items():
        img = (FIX / name).read_bytes()
        t0 = time.perf_counter()
        obs = build_svg_observation(img, KB_TOP.get(name))
        dt = time.perf_counter() - t0
        print(f"\n== {name}  ({dt:.2f} s, svg {len(obs['svg'])} chars)")
        ok, info = _dense_one_based(obs)
        print(f"  {'PASS' if ok else 'FAIL'}  L-114 data-i dense 1..n, matches elements  {info}")
        failed += not ok
        for cid, kind, args in checks:
            ok, info = _check(kind, args, dict(obs, _img=img))
            tag = "PASS" if ok else ("OPEN" if args.get("open") else "FAIL")
            print(f"  {tag}  {cid}  {info}")
            failed += not ok and not args.get("open")
    print(f"\n{'ALL REQUIRED CHECKS PASS' if not failed else f'{failed} REQUIRED CHECK(S) FAILED'}"
          " (OPEN = known open issue, not counted)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
