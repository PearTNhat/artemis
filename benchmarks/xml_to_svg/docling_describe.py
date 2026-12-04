"""Thử model ảnh -> markdown cỡ nhỏ (Granite-Docling-258M / SmolDocling-256M) trên ảnh màn hình.

  python docling_describe.py --image screen.jpg --out out/x.md [--model ibm-granite/granite-docling-258M]
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import torch
from docling_core.types.doc import DoclingDocument
from docling_core.types.doc.document import DocTagsDocument
from PIL import Image
from transformers import AutoModelForVision2Seq, AutoProcessor


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", default="ibm-granite/granite-docling-258M")
    ap.add_argument("--max-side", type=int, default=1024, help="thu nhỏ ảnh dài hơn số này")
    args = ap.parse_args(argv)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    t0 = time.perf_counter()
    proc = AutoProcessor.from_pretrained(args.model)
    model = AutoModelForVision2Seq.from_pretrained(
        args.model, torch_dtype=torch.bfloat16 if device == "cuda" else torch.float32
    ).to(device).eval()
    load_s = time.perf_counter() - t0

    image = Image.open(args.image).convert("RGB")
    image.thumbnail((args.max_side, args.max_side))
    messages = [{"role": "user", "content": [{"type": "image"},
                                             {"type": "text", "text": "Convert this page to docling."}]}]
    prompt = proc.apply_chat_template(messages, add_generation_prompt=True)
    inputs = proc(text=prompt, images=[image], return_tensors="pt").to(device)

    t0 = time.perf_counter()
    with torch.inference_mode():
        ids = model.generate(**inputs, max_new_tokens=1024, do_sample=False)
    if device == "cuda":
        torch.cuda.synchronize()
    gen_s = time.perf_counter() - t0

    doctags = proc.batch_decode(ids[:, inputs["input_ids"].shape[1]:], skip_special_tokens=False)[0]
    doctags = doctags.replace("<end_of_utterance>", "").strip()
    try:
        dt = DocTagsDocument.from_doctags_and_image_pairs([doctags], [image])
        md = DoclingDocument.load_from_doctags(dt, document_name="screen").export_to_markdown()
    except Exception as e:  # noqa: BLE001
        md = f"(không chuyển được DocTags -> markdown: {e})"

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(md, encoding="utf-8")
    args.out.with_suffix(".doctags.txt").write_text(doctags, encoding="utf-8")
    stats = {"model": args.model, "device": device, "load_s": round(load_s, 1), "gen_s": round(gen_s, 2),
             "new_tokens": int(ids.shape[1] - inputs["input_ids"].shape[1])}
    if device == "cuda":
        stats["vram_peak_mb"] = round(torch.cuda.max_memory_allocated() / 2**20)
    print(json.dumps(stats))
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
