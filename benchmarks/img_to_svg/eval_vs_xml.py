"""Đo SVG-từ-ảnh so với cây XML cùng thời điểm (XML làm đáp án).

  text_recall      : % nút XML có chữ (text/content-desc) được OCR đọc lại đúng (giống >= 0.8) ở gần đúng chỗ
  clickable_recall : % nút XML bấm được (không phải khung lớn) có một phần tử được đánh số nằm trên nó
  text_precision   : % dòng chữ mình đọc ra có trong XML (phần còn lại = nhiễu, thường là chữ in trên ảnh sản phẩm)
  target_found     : phần tử đáp án của bài benchmark (accept / accept_box) có phần tử đánh số trên nó không

  python benchmarks/img_to_svg/eval_vs_xml.py --cases case_00 case_02 ... [--all]
"""
from __future__ import annotations

import argparse
import difflib
import json
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(ROOT / "benchmarks/xml_to_svg"))
from artemis.vision.svg_convert.img_to_svg import convert  # noqa: E402
from xml_to_svg import _parse_bounds, _truthy, flatten  # noqa: E402

DATA = ROOT / "benchmarks/payload_grounding"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s or "").lower()
    s = "".join(ch if ch.isalnum() else " " for ch in s)
    return " ".join(s.split())


def sim(a, b) -> float:
    a, b = norm(a).replace(" ", ""), norm(b).replace(" ", "")
    return difflib.SequenceMatcher(None, a, b).ratio()


def evaluate(case: dict, keep: bool = False, **kw) -> dict:
    cid = case.get("screen") or case["id"]
    d = DATA / "data" / cid
    img_bytes = (d / "screen.jpg").read_bytes()
    nodes = flatten(json.loads((d / "ui_tree.json").read_text(encoding="utf-8")))
    res = convert(img_bytes, **kw)
    W, H = res["size"]
    bs = [_parse_bounds(n) for n in nodes if _parse_bounds(n)]
    dw = case.get("width") or max(b[2] for b in bs)   # cây XML có thể chỉ phủ một hộp thoại
    dh = case.get("height") or max(b[3] for b in bs)
    sx, sy = W / dw, H / dh
    els = res["elements"]
    texts = [e for e in els if e["kind"] in ("text", "glyph") or e["label"]]
    numbered = [e for e in els if e["i"] >= 0]
    status_h = 30 * W / 360

    def scale(b):
        return b[0] * sx, b[1] * sy, b[2] * sx, b[3] * sy

    def hit(e, b, pad=6):
        cx, cy = (e["box"][0] + e["box"][2]) / 2, (e["box"][1] + e["box"][3]) / 2
        nx, ny = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        inside = b[0] - pad <= cx <= b[2] + pad and b[1] - pad <= cy <= b[3] + pad
        rev = e["box"][0] - pad <= nx <= e["box"][2] + pad and e["box"][1] - pad <= ny <= e["box"][3] + pad
        return inside or rev

    def joined_match(lab, b):  # chữ XML một nút = nhiều dòng OCR nằm trong nút đó (vd "8:30" + "AM")
        inside = sorted((e for e in texts if b[0] - 8 <= (e["box"][0] + e["box"][2]) / 2 <= b[2] + 8
                         and b[1] - 8 <= (e["box"][1] + e["box"][3]) / 2 <= b[3] + 8), key=lambda e: (e["box"][1], e["box"][0]))
        return len(inside) > 1 and sim(lab, " ".join(e["label"] for e in inside)) >= 0.8

    t_tot = t_ok = c_tot = c_ok = 0
    missed_t, missed_c = [], []
    for n in nodes:
        b = _parse_bounds(n)
        if not b or b[2] <= b[0] or b[3] <= b[1]:
            continue
        b = scale(b)
        if (b[1] + b[3]) / 2 < status_h:
            continue
        if not (0 <= (b[0] + b[2]) / 2 <= W and 0 <= (b[1] + b[3]) / 2 <= H):
            continue  # nằm ngoài màn hình (danh sách cuộn), ảnh không thể có
        lab = (n.get("text") or n.get("content-desc") or "").strip()
        if (n.get("text") or "").strip():
            t_tot += 1
            if any(sim(lab, e["label"]) >= 0.8 and hit(e, b, 40) for e in texts) or \
                    any(norm(lab) and f" {norm(lab)} " in f" {norm(e['label'])} " and hit(e, b, 40) for e in texts) or \
                    joined_match(lab, b):
                t_ok += 1
            else:
                missed_t.append(lab)
        area = (b[2] - b[0]) * (b[3] - b[1])
        if (_truthy(n.get("clickable")) or _truthy(n.get("checkable"))) and area < 0.35 * W * H:
            c_tot += 1
            if any(hit(e, b) for e in numbered):
                c_ok += 1
            else:
                missed_c.append(lab or n.get("resource-id", "").split("/")[-1] or n.get("class", "").split(".")[-1])
    # độ sạch: dòng chữ của mình có khớp chữ nào trong XML không
    xml_labels = [norm(n.get("text") or n.get("content-desc") or "") for n in nodes]
    xml_labels = [x for x in xml_labels if x]
    xml_all = " " + " ".join(xml_labels) + " "
    p_tot = p_ok = 0
    noise = []
    for e in els:
        if e["kind"] not in ("text", "glyph") or e["state"] == "status-bar" or not norm(e["label"]):
            continue
        p_tot += 1
        lab = norm(e["label"])
        if f" {lab} " in xml_all or any(sim(lab, x) >= 0.75 or (len(x) > 3 and f" {x} " in f" {lab} ") for x in xml_labels):
            p_ok += 1
        else:
            noise.append(e["label"])
    # trạng thái: nút XML checkable -> phần tử radio/checkbox/switch của mình nằm trên nó, so checked
    st_tot = st_ok = 0
    controls = [e for e in els if e["kind"] in ("radio", "checkbox", "switch")
                or e["state"] in ("selected", "unselected")]
    for n in nodes:
        b = _parse_bounds(n)
        if not b or not _truthy(n.get("checkable")):
            continue
        b = scale(b)
        cands = [e for e in controls if hit(e, b)]
        st_tot += 1
        if cands and (cands[0]["state"] in ("checked", "on", "selected")) == _truthy(n.get("checked")):
            st_ok += 1
    # target của bài benchmark
    target = None
    acc = [norm(a) for a in case.get("accept", [])]
    boxes = [n for n in nodes if norm(n.get("text") or n.get("content-desc") or "") in acc] if acc else []
    if case.get("accept_box"):
        boxes = [{"parsed_bounds": dict(zip(("left", "top", "right", "bottom"), [v / sx if i % 2 == 0 else v / sy for i, v in enumerate(bx)]))} for bx in case["accept_box"]]
    if boxes:
        target = any(any(hit(e, scale(_parse_bounds(b))) for e in numbered) for b in boxes if _parse_bounds(b))
    if acc and not target:  # phần tử đánh số mang đúng nhãn đáp án (vd radio "Size M" nằm cạnh chữ)
        target = any(e["label"] and max(sim(e["label"], a) for a in acc) >= 0.8 for e in numbered)
    out = {"case": case["id"], "screen": cid, "text_recall": (t_ok, t_tot), "text_precision": (p_ok, p_tot), "noise_text": noise[:10], "clickable_recall": (c_ok, c_tot),
            "target_found": target, "svg_kb": round(len(res["svg"]) / 1024, 1), "s": res["timing_s"]["total"],
            "ocr_s": res["timing_s"]["ocr"], "shapes_s": res["timing_s"]["shapes"],
            "state_acc": (st_ok, st_tot), "counts": res["counts"], "missed_text": missed_t[:8], "missed_click": missed_c[:8]}
    if keep:
        out["_res"] = res
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", nargs="*")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--shape-width", type=int, default=720, help="0 = ảnh gốc")
    ap.add_argument("--det-width", type=int, default=0, help="0 = ảnh gốc")
    ap.add_argument("--recognizer", default=None, help="paddle | vietocr")
    ap.add_argument("--keep-image-text", action="store_true", help="không bỏ chữ in trên ảnh")
    args = ap.parse_args(argv)
    kw = {"shape_width": args.shape_width or None, "det_width": args.det_width or None, "recognizer": args.recognizer,
          "skip_on_images": not args.keep_image_text}
    cases = [json.loads(l) for l in (DATA / "cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.cases:
        cases = [c for c in cases if c["id"] in args.cases]
    rows = []
    for c in cases:
        r = evaluate(c, **kw)
        rows.append(r)
        print(json.dumps(r, ensure_ascii=False), flush=True)
    T = [sum(r["text_recall"][i] for r in rows) for i in (0, 1)]
    C = [sum(r["clickable_recall"][i] for r in rows) for i in (0, 1)]
    tg = [r["target_found"] for r in rows if r["target_found"] is not None]
    S = [sum(r["state_acc"][i] for r in rows) for i in (0, 1)]
    P = [sum(r["text_precision"][i] for r in rows) for i in (0, 1)]
    summary = {"cases": len(rows), "text_recall": f"{T[0]}/{T[1]} = {T[0] / max(1, T[1]):.0%}",
               "text_precision": f"{P[0]}/{P[1]} = {P[0] / max(1, P[1]):.0%}",
               "clickable_recall": f"{C[0]}/{C[1]} = {C[0] / max(1, C[1]):.0%}",
               "target_found": f"{sum(tg)}/{len(tg)} = {sum(tg) / max(1, len(tg)):.0%}",
               "state_acc": f"{S[0]}/{S[1]} = {S[0] / max(1, S[1]):.0%}",
               "avg_s": round(sum(r["s"] for r in rows) / len(rows), 2),
               "avg_ocr_s": round(sum(r["ocr_s"] for r in rows) / len(rows), 2),
               "avg_shapes_s": round(sum(r["shapes_s"] for r in rows) / len(rows), 2),
               "config": kw,
               "avg_svg_kb": round(sum(r["svg_kb"] for r in rows) / len(rows), 1)}
    print("SUMMARY", json.dumps(summary, ensure_ascii=False))
    if args.out:
        args.out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n" +
                            json.dumps({"summary": summary}, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
