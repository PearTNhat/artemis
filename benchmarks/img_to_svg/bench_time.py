"""Đo riêng thời gian: ảnh -> SVG màu và ảnh -> wireframe đen trắng, trên toàn bộ màn của báo cáo.

Mỗi chế độ chạy một lượt riêng (xoá cache dòng chữ OCR trước mỗi lượt), model OCR đã nạp sẵn.
  uv run python benchmarks/img_to_svg/bench_time.py [--out report/evidence/timing.json]
"""
from __future__ import annotations

import argparse
import json
import statistics as st
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from artemis.vision.svg_convert import img_to_svg as m  # noqa: E402
import make_report as R  # noqa: E402


def screens() -> list[str]:
    seen, out = set(), []
    for line in (R.ROOT / "benchmarks/payload_grounding/cases.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        c = json.loads(line)
        s = c.get("screen") or c["id"]
        if s not in seen and s not in R.EXCLUDE:
            seen.add(s)
            out.append(s)
    return out + sorted(p.name for p in R.NEW.iterdir() if p.is_dir())


def stats(v):
    return {"mean": round(st.mean(v), 3), "median": round(st.median(v), 3), "max": round(max(v), 3)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=HERE / "report/evidence/timing.json")
    args = ap.parse_args(argv)
    sids = screens()
    data = {s: R.image_path(s).read_bytes() for s in sids}
    m.convert(data[sids[0]])  # nạp model
    result = {"screens": len(sids), "per_screen": {}}
    for mode, key in (("color", "svg"), ("wire", "wire")):
        m._LINE_CACHE.clear()
        rows = {}
        for s in sids:
            r = m.convert(data[s], output=mode)
            out = r["svg"] if mode == "color" else r["svg_wire"]
            rows[s] = {**r["timing_s"], "kb": round(len(out.encode()) / 1024, 1), "w": r["size"][0]}
        tot = [x["total"] for x in rows.values()]
        result[mode] = {
            "total": stats(tot),
            "ocr": stats([x["ocr"] for x in rows.values()]),
            "shapes": stats([x["shapes"] for x in rows.values()]),
            "render_ms": stats([x[key] * 1000 for x in rows.values()]),
            "total_720px": round(st.mean(x["total"] for x in rows.values() if x["w"] < 1080), 3),
            "total_1280px": round(st.mean(x["total"] for x in rows.values() if x["w"] >= 1080), 3),
            "kb": round(st.mean(x["kb"] for x in rows.values()), 1),
        }
        for s, x in rows.items():
            result["per_screen"].setdefault(s, {})[mode] = x
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "per_screen"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
