"""Review sheet for icon_clean.py: every icon cleaned before naming on the report screens, with its time cost.

For each screen the converter runs as usual; clean_crop is wrapped to time it and to keep what it returned.
Written to report/icon_ab/icon_clean_review.json (crops as base64 PNG) for make_report_v3.py:
  per icon: screen, box, crop before (what the namer saw before), crop after, name before -> name after
  per screen: icons checked, icons cleaned, ms spent in icon_clean
Run:
    uv run python benchmarks/img_to_svg/make_clean_review.py
"""
from __future__ import annotations

import base64
import io
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from artemis.vision.svg_convert import icon_clean  # noqa: E402
from artemis.vision.svg_convert import icon_names  # noqa: E402
from artemis.vision.svg_convert import img_to_svg as its  # noqa: E402


def _png(im: Image.Image, side: int = 96) -> str:
    im = im.copy()
    im.thumbnail((side, side))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def main() -> None:
    orig_clean, orig_busy = icon_clean.clean_crop, icon_clean.is_busy
    stat = {"checked": 0, "busy": 0, "ms": 0.0, "hits": []}

    def busy(img, box, pad=0.25):
        stat["busy"] += 1
        return orig_busy(img, box, pad)

    def clean(img, box):
        stat["checked"] += 1
        t = time.perf_counter()
        out = orig_clean(img, box)
        stat["ms"] += (time.perf_counter() - t) * 1000
        if out is not None:
            stat["hits"].append((tuple(int(v) for v in box), out))
        return out

    icon_clean.clean_crop, icon_clean.is_busy = clean, busy
    icons, screens = [], []
    for d in sorted((HERE / "report" / "output").iterdir()):
        jpg = d / "screen.jpg"
        if not jpg.exists():
            continue
        stat.update(checked=0, busy=0, ms=0.0, hits=[])
        r = its.convert(jpg.read_bytes(), output="wire", icon_names=True)
        screens.append(dict(screen=d.name, checked=stat["checked"], cleaned=len(stat["hits"]),
                            ms=round(stat["ms"], 1), icons_s=r["timing_s"].get("icons", 0)))
        if not stat["hits"]:
            continue
        img = cv2.imread(str(jpg))
        H, W = img.shape[:2]
        for box, out in stat["hits"]:
            x1, y1, x2, y2 = box
            p = int(0.25 * max(x2 - x1, y2 - y1))  # the crop the namer got before (icon_names: 25% margin)
            raw = Image.fromarray(np.ascontiguousarray(img[max(0, y1 - p):min(H, y2 + p), max(0, x1 - p):min(W, x2 + p), ::-1]))
            (before, src_b), (after, src_a) = icon_names.name_crops([raw, out])
            icons.append(dict(screen=d.name, box=list(box), before=before, before_src=src_b, after=after,
                              after_src=src_a, raw=_png(raw), clean=_png(out)))
        print(d.name, len(stat["hits"]), "cleaned", flush=True)
    out = HERE / "report" / "icon_ab" / "icon_clean_review.json"
    out.write_text(json.dumps(dict(icons=icons, screens=screens), ensure_ascii=False))
    ms = [s["ms"] for s in screens]
    print(f"{len(icons)} icons cleaned on {sum(s['cleaned'] > 0 for s in screens)}/{len(screens)} screens; "
          f"icon_clean per screen: median {np.median(ms):.1f} ms, max {max(ms):.1f} ms; wrote {out}")


if __name__ == "__main__":
    main()
