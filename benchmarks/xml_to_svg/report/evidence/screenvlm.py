import sys, time, json, torch
from PIL import Image
from transformers import AutoProcessor, AutoModelForVision2Seq
M = "docling-project/ScreenVLM"
proc = AutoProcessor.from_pretrained(M)
model = AutoModelForVision2Seq.from_pretrained(M, torch_dtype=torch.bfloat16).to("cuda").eval()
for path in sys.argv[1:]:
    img = Image.open(path).convert("RGB"); img.thumbnail((1024, 1024))
    msgs = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": "Generate the screen representation for this UI:"}]}]
    inp = proc(text=proc.apply_chat_template(msgs, add_generation_prompt=True), images=[img], return_tensors="pt").to("cuda")
    inp["pixel_values"] = inp["pixel_values"].to(torch.bfloat16)
    torch.cuda.reset_peak_memory_stats(); t = time.perf_counter()
    with torch.inference_mode():
        ids = model.generate(**inp, max_new_tokens=900, do_sample=False, repetition_penalty=1.15)
    torch.cuda.synchronize()
    out = proc.batch_decode(ids[:, inp["input_ids"].shape[1]:], skip_special_tokens=False)[0]
    print(json.dumps({"img": path, "gen_s": round(time.perf_counter() - t, 2), "tokens": int(ids.shape[1] - inp["input_ids"].shape[1]), "vram_mb": round(torch.cuda.max_memory_allocated() / 2**20)}))
    print(out[:4000]); print("=" * 40)
