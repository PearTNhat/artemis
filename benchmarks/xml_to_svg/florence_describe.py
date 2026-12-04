"""Thử Florence-2-base mô tả ảnh màn hình thật thành text.

Hai kiểu:
  1. Cả màn hình: <MORE_DETAILED_CAPTION> và <OCR>.
  2. Từng vùng XML thiếu nhãn (bấm được nhưng không có text/content-desc): cắt vùng đó
     rồi hỏi <CAPTION>. Đây là chỗ XML hụt mà ảnh thật có (icon, ảnh, nút không nhãn).

Chạy trong môi trường riêng (torch + transformers==4.49):
  python florence_describe.py --case-dir .../data/case_02 --out out/case_02.florence.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

import torch
from PIL import Image
from transformers import AutoModelForCausalLM, AutoProcessor
from transformers.dynamic_module_utils import get_imports

sys.path.insert(0, str(Path(__file__).parent))
from xml_to_svg import _parse_bounds, _truthy, flatten, label_of, load_xml  # noqa: E402

MODEL_ID = "microsoft/Florence-2-base"
PROCESSOR_ID = "microsoft/Florence-2-base"


def _no_flash_attn(filename):
    imports = get_imports(filename)
    return [i for i in imports if i != "flash_attn"]


def load_model(device: str, model_id: str = MODEL_ID):
    with patch("transformers.dynamic_module_utils.get_imports", _no_flash_attn):
        model = AutoModelForCausalLM.from_pretrained(
            model_id, trust_remote_code=True, attn_implementation="eager",
            torch_dtype=torch.float16 if device == "cuda" else torch.float32,
        ).to(device).eval()
    proc = AutoProcessor.from_pretrained(PROCESSOR_ID, trust_remote_code=True)
    return model, proc


def run(model, proc, image: Image.Image, task: str, device: str) -> tuple[str, float]:
    dtype = next(model.parameters()).dtype
    inputs = proc(text=task, images=image, return_tensors="pt").to(device)
    inputs["pixel_values"] = inputs["pixel_values"].to(dtype)
    t0 = time.perf_counter()
    with torch.inference_mode():
        ids = model.generate(input_ids=inputs["input_ids"], pixel_values=inputs["pixel_values"],
                             max_new_tokens=256, num_beams=3, do_sample=False)
    if device == "cuda":
        torch.cuda.synchronize()
    dt = time.perf_counter() - t0
    raw = proc.batch_decode(ids, skip_special_tokens=False)[0]
    parsed = proc.post_process_generation(raw, task=task, image_size=image.size)
    return str(parsed.get(task, parsed)).strip(), dt


def unlabeled_regions(nodes, sx: float, sy: float, min_side=24):
    out = []
    for i, n in enumerate(nodes):
        b = _parse_bounds(n)
        lab = label_of(n)
        if not b or (lab and not lab.startswith("#")):  # có nhãn thật -> XML đã đủ
            continue
        if not (_truthy(n.get("clickable")) or _truthy(n.get("checkable"))):
            continue
        x1, y1, x2, y2 = b
        if x2 - x1 < min_side or y2 - y1 < min_side:
            continue
        out.append((i, (round(x1 * sx), round(y1 * sy), round(x2 * sx), round(y2 * sy))))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case-dir", type=Path, help="thư mục có screen.jpg + ui_tree.json")
    ap.add_argument("--image", type=Path)
    ap.add_argument("--xml", type=Path, help="uiautomator XML (dùng với --image)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--max-regions", type=int, default=12)
    ap.add_argument("--model", default=MODEL_ID,
                    help="vd. thư mục icon_caption của microsoft/OmniParser-v2.0 (Florence-2-base tinh chỉnh cho icon)")
    args = ap.parse_args(argv)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    if args.case_dir:
        image_path = args.case_dir / "screen.jpg"
        nodes = flatten(json.loads((args.case_dir / "ui_tree.json").read_text(encoding="utf-8")))
    else:
        image_path = args.image
        nodes = load_xml(args.xml.read_text(encoding="utf-8")) if args.xml else []
    image = Image.open(image_path).convert("RGB")

    t0 = time.perf_counter()
    model, proc = load_model(device, args.model)
    load_s = time.perf_counter() - t0

    result = {"image": str(image_path), "device": device, "load_s": round(load_s, 2)}
    for task in ("<MORE_DETAILED_CAPTION>", "<OCR>"):
        text, dt = run(model, proc, image, task, device)
        result[task] = {"text": text, "s": round(dt, 3)}

    # toạ độ XML là toạ độ thiết bị; ảnh có thể đã thu nhỏ
    bs = [_parse_bounds(n) for n in nodes if _parse_bounds(n)]
    regions = []
    if bs:
        dev_w, dev_h = max(b[2] for b in bs), max(b[3] for b in bs)
        sx, sy = image.width / dev_w, image.height / dev_h
        for i, box in unlabeled_regions(nodes, sx, sy)[: args.max_regions]:
            crop = image.crop(box)
            text, dt = run(model, proc, crop, "<CAPTION>", device)
            regions.append({"node": i, "box_img": box, "caption": text, "s": round(dt, 3)})
    result["unlabeled_regions"] = regions
    if device == "cuda":
        result["vram_peak_mb"] = round(torch.cuda.max_memory_allocated() / 2**20)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
