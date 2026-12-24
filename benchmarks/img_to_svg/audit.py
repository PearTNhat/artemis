"""Đo lỗi tự động của img_to_svg trên toàn bộ màn (không cần đáp án): mỗi chỉ số là một kiểu lỗi đã gặp.

  uv run python benchmarks/img_to_svg/audit.py              # bảng theo màn + tổng
  uv run python benchmarks/img_to_svg/audit.py --save base   # lưu kết quả làm mốc
  uv run python benchmarks/img_to_svg/audit.py --cmp base    # so với mốc: màn nào tăng lỗi (hỏng thêm)

Chỉ số (đều là "càng thấp càng tốt"):
  txt_txt   hai dòng chữ chồng nhau (> 30% dòng nhỏ)            -> chữ dính / vẽ chồng
  shp_txt   hình được vẽ lại (icon có path) phủ > 25% một dòng chữ -> chữ nhoè
  img_img   hai khung ảnh chồng nhau (> 30% khung nhỏ)           -> ảnh vỡ mảnh
  img_frag  khung ảnh nhỏ chạm sát khung ảnh khác (< 2 dp)        -> một ảnh bị dò thành nhiều mảnh
  ico_img   icon thường (không phải nút nổi) nằm trong ảnh        -> vẽ lại hình của ảnh
  big_ico   icon có path to cả hai chiều (> 56 x 40 dp): thường là ảnh/logo bị coi là icon
  out       phần tử tràn ra ngoài màn > 2 dp
  sel_many  hàng chip có > nửa số chip "đang chọn"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from artemis.vision.svg_convert.img_to_svg import _overlap_frac, convert  # noqa: E402

DATA = [HERE / "data", HERE.parent / "payload_grounding" / "data"]
METRICS = ["txt_txt", "shp_txt", "img_img", "img_frag", "ico_img", "big_ico", "out", "sel_many"]


def _screens() -> list[tuple[str, Path]]:
    seen, out = set(), []
    for d in DATA:
        for p in sorted(d.glob("*/screen.jpg")):
            if p.parent.name not in seen:
                seen.add(p.parent.name)
                out.append((p.parent.name, p))
    return out


def _box(e) -> tuple[int, int, int, int]:
    return tuple(int(v) for v in e["box"])


def _area(b) -> int:
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def measure(els: list[dict], W: int, H: int) -> dict:
    unit = W / 360.0
    texts = [e for e in els if e["kind"] == "text"]
    imgs = [e for e in els if e["kind"] == "image" and e.get("state") != "pictorial"]
    m = {k: 0 for k in METRICS}
    for i, a in enumerate(texts):
        for b in texts[i + 1:]:
            A, B = _box(a), _box(b)
            small, big = (A, B) if _area(A) <= _area(B) else (B, A)
            if _overlap_frac(small, big) > 0.3:
                m["txt_txt"] += 1
    for e in els:
        if e.get("paths") or (e["kind"] in ("icon", "tile") and e.get("path")):
            if any(_overlap_frac(_box(t), _box(e)) > 0.25 for t in texts):
                m["shp_txt"] += 1
            bw, bh = _box(e)[2] - _box(e)[0], _box(e)[3] - _box(e)[1]
            if e["kind"] == "icon" and not e.get("track") and max(bw, bh) > 56 * unit and min(bw, bh) > 40 * unit:
                m["big_ico"] += 1
    for i, a in enumerate(imgs):
        for b in imgs[i + 1:]:
            A, B = _box(a), _box(b)
            small, big = (A, B) if _area(A) <= _area(B) else (B, A)
            if _overlap_frac(small, big) > 0.3:
                m["img_img"] += 1
            else:
                gx = max(A[0], B[0]) - min(A[2], B[2])
                gy = max(A[1], B[1]) - min(A[3], B[3])
                if max(gx, gy) < 2 * unit and min(gx, gy) < 0:  # chạm sát, chồng theo một trục
                    m["img_frag"] += 1
    btns = [_box(e) for e in els if e["kind"] in ("block", "outline")]
    for e in els:
        if e["kind"] == "icon" and not e.get("track"):
            b = _box(e)
            on_btn = any(_overlap_frac(b, bb) > 0.8 and any(_overlap_frac(bb, _box(im)) > 0.8
                                                            and _area(bb) < 0.25 * _area(_box(im)) for im in imgs)
                         for bb in btns)  # icon trong nút nhỏ đặt trên ảnh: hợp lệ
            if not on_btn and any(_overlap_frac(b, _box(im)) > 0.6 and _area(_box(im)) > 1.5 * _area(b) for im in imgs):
                m["ico_img"] += 1
        b = _box(e)
        if b[0] < -2 * unit or b[1] < -2 * unit or b[2] > W + 2 * unit or b[3] > H + 2 * unit:
            m["out"] += 1
    rows: dict[int, list[dict]] = {}
    for e in els:
        if e["kind"] in ("block", "outline") and e.get("state") in ("selected", "unselected"):
            rows.setdefault(int((e["box"][1] + e["box"][3]) / 2 / (8 * unit)), []).append(e)
    for row in rows.values():
        if len(row) >= 3 and sum(e["state"] == "selected" for e in row) > len(row) / 2:
            m["sel_many"] += 1
    return m


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--save")
    ap.add_argument("--cmp")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args(argv)
    res = {}
    for sid, p in _screens():
        if a.only and sid not in a.only:
            continue
        r = convert(p.read_bytes(), output="wire")
        W, H = r["size"]
        res[sid] = measure(r["elements"], W, H)
    print(f"{'màn':28s}" + "".join(f"{k:>9s}" for k in METRICS))
    for sid, m in res.items():
        if any(m.values()):
            print(f"{sid:28s}" + "".join(f"{m[k]:9d}" for k in METRICS))
    tot = {k: sum(m[k] for m in res.values()) for k in METRICS}
    print(f"{'TỔNG (' + str(len(res)) + ' màn)':28s}" + "".join(f"{tot[k]:9d}" for k in METRICS))
    if a.save:
        (HERE / f"audit_{a.save}.json").write_text(json.dumps(res, indent=1))
    if a.cmp:
        base = json.loads((HERE / f"audit_{a.cmp}.json").read_text())
        worse = [(sid, k, base[sid][k], m[k]) for sid, m in res.items() if sid in base for k in METRICS
                 if m[k] > base[sid][k]]
        btot = {k: sum(m[k] for sid, m in base.items() if sid in res) for k in METRICS}
        print(f"{'MỐC ' + a.cmp:28s}" + "".join(f"{btot[k]:9d}" for k in METRICS))
        print("HỎNG THÊM:" if worse else "Không màn nào tăng lỗi.")
        for sid, k, x, y in worse:
            print(f"  {sid}: {k} {x} -> {y}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
