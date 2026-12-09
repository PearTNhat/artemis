"""Ask a small model what an icon is, from the SVG of that icon alone (no image, no CNN).

For every unlabeled icon on the 42 benchmark screens that has an accessibility label in the XML (used only to grade),
send the icon's own SVG <path> to the model, in two forms:
  raw  - the path as it is in the screen SVG (screen coordinates)
  n24  - the same outline rescaled into a 24x24 viewBox, like icon files on the web (Material, Feather...)
and ask for a 1-3 word name. Results: results/icon_ask__<model>.jsonl

    uv run python benchmarks/click_verify/icon_ask.py --model qwen3-vl:2b-instruct
"""

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "img_to_svg"))
import bench_verify as bv  # noqa: E402
import svg_enrich  # noqa: E402
import svg_input as si  # noqa: E402

PROMPT = (
    "This is the SVG of one small icon from an Android app screen.\n```svg\n{svg}\n```\n"
    "What does this icon show? Answer with 1 to 3 words."
)


def icon_svg(el: ET.Element, mode: str) -> str:
    paths = [p for p in el.iter("path") if p.get("d")]
    if mode == "raw":
        body = "".join(f'<path d="{p.get("d")}"/>' for p in paths)
        b = svg_enrich._box(el)
        return f'<svg viewBox="{int(b[0])} {int(b[1])} {int(b[2] - b[0])} {int(b[3] - b[1])}">{body}</svg>'
    polys = [poly for p in paths for poly in svg_enrich.path_polys(p.get("d"))]
    xs = [x for poly in polys for x, _ in poly]
    ys = [y for poly in polys for _, y in poly]
    x0, y0 = min(xs), min(ys)
    k = 22 / max(max(xs) - x0, max(ys) - y0, 1)
    ox = (24 - (max(xs) - x0) * k) / 2
    oy = (24 - (max(ys) - y0) * k) / 2
    d = "".join("M" + " ".join(f"{(x - x0) * k + ox:.1f} {(y - y0) * k + oy:.1f}" for x, y in poly) + "Z" for poly in polys)
    return f'<svg viewBox="0 0 24 24"><path fill-rule="evenodd" d="{d}"/></svg>'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3-vl:2b-instruct")
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    a = ap.parse_args()
    items, screens = bv.build_items()[:2]
    out_path = os.path.join(HERE, "results", f"icon_ask_noex__{a.model.replace('/', '_').replace(':', '_')}.jsonl")
    out = open(out_path, "w", encoding="utf-8")
    n = 0
    for sid in sorted(screens):
        S = screens[sid]
        svg = si.load_svg(sid, S["img"], ("group", "shape", "role", "iconcnnsvg"))
        root = ET.fromstring(re.sub(r'\sxmlns="[^"]+"', "", svg["full"], count=1))
        byi = {el.get("data-i"): el for el in root.iter() if el.get("data-i") is not None}
        ux, uy = S["w"] / svg["w"], S["h"] / svg["h"]
        for e in svg["els"]:
            a_ = si._attrs(si.element_line(svg["full"], e["index"]))
            if a_["label"] or a_["text"] or e.get("label") or a_["kind"] not in ("icon", "button"):
                continue
            b = e["bounds"]
            if min(b[2] - b[0], b[3] - b[1]) < 6 or max(b[2] - b[0], b[3] - b[1]) > 0.2 * svg["w"]:
                continue
            el = byi.get(str(e["index"]))
            if el is None or not any(p.get("d") for p in el.iter("path")):
                continue
            c = ((b[0] + b[2]) / 2 * ux, (b[1] + b[3]) / 2 * uy)
            labs = [x["lab"] for x in S["els"] if bv.inside(c, x["b"]) and x["lab"]]
            if not labs:
                continue
            rec = dict(sid=sid, i=e["index"], gt=min(labs, key=len), shape=a_["shape"],
                       cnn=svg.get("icon_names", {}).get(e["index"], ""))
            for mode in ("raw", "n24"):
                s = icon_svg(el, mode)
                r = si.call(a.url, a.model, PROMPT.format(svg=s), num_ctx=4096, max_out=12, system=False)
                rec[mode] = r["reply"].strip().splitlines()[0][:40] if r["reply"].strip() else ""
                rec[mode + "_tok"] = r["in_tok"]
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
    print(n, "icons ->", out_path)


if __name__ == "__main__":
    main()
