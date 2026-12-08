"""--input svg for bench_verify: the verifier sees the screen as a wireframe SVG (text only, no image).

The SVG is the one benchmarks/img_to_svg produces from the screenshot alone (OCR + OpenCV, no XML):
every tappable element carries data-i="N". The model is told what the agent wants to tap and only
answers which data-i that is (or null when it is not on this screen). The code then decides, like
the image grounding prompts: the tap is confirmed when the tap point lies inside the picked element,
or the picked element's centre passes bench_verify.judge_q.

SVGs are read from img_to_svg/report/output/<NN>_<screen>/screen_wire.svg; screens missing there are
converted once with img_to_svg.convert and cached in click_verify/svg/<screen>/screen_wire.svg.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMG2SVG = HERE.parent / "img_to_svg"
CACHE = HERE / "svg"
sys.path.insert(0, str(IMG2SVG))

import test_wire_llm as wire  # noqa: E402  (SYSTEM_PROMPT, WIRE_LEGEND, parse/trim helpers, OpenAI caller)

PROMPT = (
    "{legend}\n\nScreen SVG wireframe:\n```svg\n{svg}\n```\n\n"
    "An automation agent is about to tap this element: {desc}\n"
    "Which element (data-i=\"N\") is it? If that element is not on this screen, reply {{\"index\": null}}.\n"
    "Reply ONLY JSON: {{\"index\": N}}"
)

_store: dict[str, dict] = {}


def load_svg(sid: str, jpg_path: str) -> dict:
    """Wireframe SVG of one screen: {'full', 'trim', 'els', 'w', 'h', 'source'}."""
    if sid in _store:
        return _store[sid]
    d = wire._find_screen_dir(wire.DEFAULT_SVG_DIR, sid)
    path = d / "screen_wire.svg" if d else None
    source = "img_to_svg/report/output"
    if not (path and path.exists()):
        path = CACHE / sid / "screen_wire.svg"
        source = "click_verify/svg (generated)"
        if not path.exists():
            from img_to_svg import convert  # heavy: OCR + OpenCV, only for screens not converted yet
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(convert(Path(jpg_path).read_bytes())["svg_wire"], encoding="utf-8")  # same call as img_to_svg/make_report.py
    full = path.read_text(encoding="utf-8")
    (w, h), els = wire.parse_wire_svg(full)
    _store[sid] = dict(full=full, trim=wire.trim_wire_svg(full), els=els, w=w, h=h, source=source, path=str(path))
    return _store[sid]


def build_prompt(svg: str, desc: str) -> str:
    return PROMPT.format(legend=wire.WIRE_LEGEND, svg=svg, desc=desc)


def call(url: str, model: str, prompt: str, num_ctx: int = 8192, max_out: int = 24) -> dict:
    """Text-only chat call. URLs ending in /v1 go to an OpenAI-compatible server (llama-server, vLLM)."""
    if url.rstrip("/").endswith("/v1"):
        out, _ = wire.call_openai_wire(url, wire.build_openai_body(model, prompt, no_think=True, max_out=max_out))
        return dict(reply=out["reply"], wall=out["wall"], in_tok=out.get("in_tok", 0), prefill=out.get("prefill", 0),
                    gen=out.get("gen", 0), load=0.0)
    body = {"model": model, "stream": False, "think": False, "keep_alive": "2m",
            "messages": [{"role": "system", "content": wire.SYSTEM_PROMPT}, {"role": "user", "content": prompt}],
            "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": max_out}}
    t = time.time()
    req = urllib.request.Request(f"{url.rstrip('/')}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req, timeout=600))
    out = dict(reply=r["message"]["content"], wall=time.time() - t, in_tok=r.get("prompt_eval_count", 0),
               prefill=r.get("prompt_eval_duration", 0) / 1e9, gen=r.get("eval_duration", 0) / 1e9,
               load=r.get("load_duration", 0) / 1e9)
    if out["in_tok"] >= num_ctx - 32:
        out["truncated"] = True
    return out


def judge_box(S: dict, pt, box, svg_wh, judge_q, tol_frac: float = 0.05):
    """Confirm the tap from the picked element box (SVG coords): tap point inside the (non-container) box,
    the box mostly overlapping the element / clickable under the tap (SVG boxes come from OpenCV and do not
    match XML bounds: a radio row's label is often boxed as the radio glyph), or the box centre passing
    judge_q. Returns (pred, centre in screen coords, box in screen coords)."""
    import bench_verify as bv  # already loaded by the caller; avoids a circular import at module load
    kx, ky = S["w"] / svg_wh[0], S["h"] / svg_wh[1]
    b = (box[0] * kx, box[1] * ky, box[2] * kx, box[3] * ky)
    q = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    m = 0.01 * S["w"]
    small = (b[2] - b[0]) * (b[3] - b[1]) < 0.25 * S["w"] * S["h"]  # a whole-screen card would confirm anything
    on = small and b[0] - m <= pt[0] <= b[2] + m and b[1] - m <= pt[1] <= b[3] + m
    under = [e["b"] for e in (bv.element_at(S, pt), bv.clickable_at(S, pt)) if e]
    overlaps = small and any(overlap_ratio(b, u) >= 0.5 for u in under)
    return on or overlaps or judge_q(S, pt, q, tol_frac), q, b


def overlap_ratio(a, b) -> float:
    """Intersection area over the smaller box's area."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1.0, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def judge_reply(reply: str, svg: dict, S: dict, pt, judge_q, refused, tol_frac: float = 0.05) -> dict:
    """pred True/False/None (None = unreadable answer or index not in the SVG; counted against the model)."""
    if refused(reply):
        return dict(pred=False, pred_pt=None, picked_idx=None, picked_label="", picked_box=None)
    idx = wire.parse_reply_index(reply)
    e = next((x for x in svg["els"] if x["index"] == idx), None) if idx is not None else None
    if not e:
        return dict(pred=None, pred_pt=None, picked_idx=idx, picked_label="", picked_box=None)
    pred, q, b = judge_box(S, pt, e["bounds"], (svg["w"], svg["h"]), judge_q, tol_frac)
    return dict(pred=pred, pred_pt=q, picked_idx=idx, picked_label=e.get("label", ""), picked_box=b)
