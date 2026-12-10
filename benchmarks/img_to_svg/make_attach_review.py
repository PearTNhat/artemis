"""Contact sheet for checking icon -> text attachments by eye: one tile per attachment, cut from the real screenshot,
red box = the icon, blue box = the tap box of the text it was attached to (icon + text), caption "icon -> text".
Wrong attachments (the next card's logo, a ⋮ button) stand out at a glance.
    uv run python benchmarks/img_to_svg/make_attach_review.py --suffix 3   # attach_log3.json -> attach_review.png
"""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
AB = HERE / "report" / "icon_ab"

ap = argparse.ArgumentParser()
ap.add_argument("--suffix", default="3")
ap.add_argument("--out", type=Path, default=AB / "attach_review.png")
a = ap.parse_args()

log = json.loads((AB / f"attach_log{a.suffix}.json").read_text(encoding="utf-8"))
TW, TH, CAP, COLS = 300, 150, 34, 5
try:
    font = ImageFont.truetype("DejaVuSans.ttf", 13)
except OSError:
    font = ImageFont.load_default()
tiles = []
for scr, entries in sorted(log.items()):
    if not entries:
        continue
    im = Image.open(HERE / "report" / "output" / scr / "screen.jpg").convert("RGB")
    tap_p = AB / f"attach{a.suffix}" / scr / "tap_boxes.json"
    tap = json.loads(tap_p.read_text()) if tap_p.exists() else {}
    for e in entries:
        ib = e["box"]
        tb = tap.get(str(e["text_i"]), ib)
        x1, y1 = min(ib[0], tb[0]), min(ib[1], tb[1])
        x2, y2 = max(ib[2], tb[2]), max(ib[3], tb[3])
        pad = 0.25 * max(x2 - x1, y2 - y1, 40)
        box = (max(0, int(x1 - pad)), max(0, int(y1 - pad)), min(im.width, int(x2 + pad)), min(im.height, int(y2 + pad)))
        crop = im.crop(box)
        d = ImageDraw.Draw(crop)
        off = lambda b: [b[0] - box[0], b[1] - box[1], b[2] - box[0], b[3] - box[1]]
        d.rectangle(off(tb), outline=(30, 90, 220), width=3)
        d.rectangle(off(ib), outline=(220, 30, 30), width=3)
        crop.thumbnail((TW, TH))
        t = Image.new("RGB", (TW, TH + CAP), "white")
        t.paste(crop, ((TW - crop.width) // 2, 0))
        dt = ImageDraw.Draw(t)
        dt.text((4, TH + 2), f"{scr.split('_', 1)[1]} · {e['how']}", fill=(90, 90, 90), font=font)
        dt.text((4, TH + 17), f"{e['icon']} → {e['text']}"[:44], fill=(0, 0, 0), font=font)
        tiles.append(t)
rows = (len(tiles) + COLS - 1) // COLS
sheet = Image.new("RGB", (COLS * (TW + 6), rows * (TH + CAP + 6)), (230, 230, 230))
for k, t in enumerate(tiles):
    sheet.paste(t, ((k % COLS) * (TW + 6), (k // COLS) * (TH + CAP + 6)))
sheet.save(a.out)
print(f"{a.out}: {len(tiles)} attachments")
