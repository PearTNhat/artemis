import sys, time, torch, json
from PIL import Image
from transformers import AutoModelForVision2Seq, AutoProcessor
mid = sys.argv[2] if len(sys.argv) > 2 else "HuggingFaceTB/SmolVLM-256M-Instruct"
proc = AutoProcessor.from_pretrained(mid)
model = AutoModelForVision2Seq.from_pretrained(mid, torch_dtype=torch.bfloat16).to("cuda").eval()
img = Image.open(sys.argv[1]).convert("RGB"); img.thumbnail((1024, 1024))
q = ("Describe this mobile app screen as a markdown list. For every button, option and icon write its label "
     "and its state: selected or not selected, enabled or disabled (greyed out).")
msgs = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": q}]}]
inp = proc(text=proc.apply_chat_template(msgs, add_generation_prompt=True), images=[img], return_tensors="pt").to("cuda")
t = time.perf_counter()
with torch.inference_mode():
    ids = model.generate(**inp, max_new_tokens=400, do_sample=False, repetition_penalty=1.1)
torch.cuda.synchronize()
print(json.dumps({"model": mid, "gen_s": round(time.perf_counter() - t, 2), "vram_mb": round(torch.cuda.max_memory_allocated() / 2**20)}))
print(proc.batch_decode(ids[:, inp["input_ids"].shape[1]:], skip_special_tokens=True)[0])
