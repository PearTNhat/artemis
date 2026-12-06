"""Đánh giá Qwen 8B (text-only, không gửi ảnh) trên wireframe SVG (screen_wire.svg)
và xuất báo cáo HTML hiển thị chính xác payload gửi lên cho AI.

Quy trình:
  1. Đọc screen_wire.svg từ report/output/<screen>/screen_wire.svg (hoặc --regen từ ảnh gốc).
  2. Parse tọa độ mọi phần tử mang data-i="N" trực tiếp từ code SVG.
  3. Tạo prompt + SVG (wire_full hoặc bản rút gọn nhẹ wire_trim), gửi dạng text-only tới Ollama.
  4. Chấm điểm theo accept / accept_box của benchmarks/payload_grounding/cases.jsonl.
  5. Xuất báo cáo HTML tự chứa (kèm Inspector xem nguyên văn data gửi lên AI).

Ví dụ chạy:
  # 1) Chuẩn bị trước (không cần Ollama): kiểm tra tọa độ SVG + xuất báo cáo xem trước data gửi AI
  uv run python benchmarks/img_to_svg/test_wire_llm.py --dry-run

  # 2) Chạy test thật với Qwen 8B qua Colab tunnel (scripts/8b-colab-start.sh ở cổng 11435)
  uv run python benchmarks/img_to_svg/test_wire_llm.py --modes wire_full,wire_trim

  # 3) Xuất lại HTML từ file kết quả đã chạy
  uv run python benchmarks/img_to_svg/test_wire_llm.py --report-only
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PG_DIR = ROOT / "benchmarks" / "payload_grounding"

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PG_DIR))
sys.path.insert(0, str(HERE))

import bench  # noqa: E402
from svg_compact import scope_classes  # noqa: E402

DEFAULT_SVG_DIR = HERE / "report" / "output"
DEFAULT_OUT = HERE / "report" / "wire_llm_results.jsonl"
DEFAULT_REPORT = HERE / "report" / "bao_cao_wire_llm.html"

SYSTEM_PROMPT = (
    "You are an Android UI automation agent. You do NOT receive a screenshot image — "
    "you receive ONLY a black-and-white SVG wireframe of the screen."
)

WIRE_LEGEND = (
    "SVG Wireframe conventions (viewBox matches screen pixels):\n"
    "- Selectable/numbered elements carry data-i=\"N\". Always pick a valid data-i number.\n"
    "- If a text label or icon sits inside a surrounding button/card that has data-i=\"N\", pick that parent's data-i.\n"
    "- Black stroke (w1/w2) = interactive button/control; faint gray stroke (w3, #d0d0d0) = passive container/card.\n"
    "- Fill #e6e6e6 or data-state=\"selected\" = currently selected option/chip.\n"
    "- Dashed stroke or #9e9e9e (low-contrast) = disabled/muted; strikethrough = crossed-out text.\n"
    "- Controls: data-kind=\"switch\" (on/off), \"radio\" (checked), \"checkbox\" (checked), \"slider\", \"image\" (IMG / X-box)."
)


# --------------------------------------------------------------------------- #
# 1. Rút gọn nhẹ SVG & trích xuất tọa độ từ SVG
# --------------------------------------------------------------------------- #

def trim_wire_svg(svg: str) -> str:
    """Rút gọn chuỗi wireframe SVG để gửi LLM mà KHÔNG làm mất góc cạnh hay ngữ nghĩa:
    - Bỏ textLength / lengthAdjust (chỉ dùng ép chữ khi render trình duyệt)
    - Bỏ phần tử thanh trạng thái (data-state="status-bar")
    - Bỏ xmlns, font-family, và nền trắng toàn màn hình
    """
    lines = []
    for ln in svg.splitlines():
        if 'data-state="status-bar"' in ln:
            continue
        if re.fullmatch(r'<rect width="\d+" height="\d+" fill="#fff"/>', ln.strip()):
            continue
        ln = re.sub(r' xmlns="[^"]*"', "", ln)
        ln = re.sub(r' font-family="[^"]*"', "", ln)
        ln = re.sub(r' textLength="[^"]*"', "", ln)
        ln = re.sub(r' lengthAdjust="spacingAndGlyphs"', "", ln)
        if ln.strip():
            lines.append(ln)
    return "\n".join(lines)


def _path_bbox(d: str) -> list[int] | None:
    """Tính bounding box [x1, y1, x2, y2] của một thuộc tính SVG path d (hỗ trợ M/m/L/l/H/h/V/v/Z/z)."""
    xs: list[float] = []
    ys: list[float] = []
    x = y = sx = sy = 0.0
    for cmd, args in re.findall(r"([MmLlHhVvZz])([^MmLlHhVvZz]*)", d):
        if cmd in "Zz":
            x, y = sx, sy
            continue
        nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", args)]
        if cmd in "Hh":
            for v in nums:
                x = v if cmd == "H" else x + v
                xs.append(x)
                ys.append(y)
        elif cmd in "Vv":
            for v in nums:
                y = v if cmd == "V" else y + v
                xs.append(x)
                ys.append(y)
        else:
            for i in range(0, len(nums) - 1, 2):
                if cmd in "ML" or (cmd == "m" and i == 0 and not xs):
                    x, y = nums[i], nums[i + 1]
                else:
                    x, y = x + nums[i], y + nums[i + 1]
                if cmd in "Mm" and i == 0:
                    sx, sy = x, y
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return [int(round(min(xs))), int(round(min(ys))), int(round(max(xs))), int(round(max(ys)))]


def _merge_boxes(boxes: list[list[int] | None]) -> list[int] | None:
    valid = [b for b in boxes if b]
    if not valid:
        return None
    return [
        min(b[0] for b in valid),
        min(b[1] for b in valid),
        max(b[2] for b in valid),
        max(b[3] for b in valid),
    ]


def _text_node_bbox(el: ET.Element, text_val: str) -> list[int] | None:
    if "x" not in el.attrib or "y" not in el.attrib:
        return None
    x = float(el.attrib["x"])
    y = float(el.attrib["y"])  # baseline = ly2 - lh * 0.2
    fs = float(el.attrib.get("font-size", "24"))
    lh = max(12.0, fs / 0.78)
    y2 = y + lh * 0.2
    y1 = y2 - lh
    tl = el.attrib.get("textLength")
    w = float(tl) if tl else max(lh * 0.7, len(text_val.strip()) * fs * 0.65)
    if el.attrib.get("text-anchor") == "middle":
        x1, x2 = x - w / 2.0, x + w / 2.0
    else:
        x1, x2 = x, x + w
    return [int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))]


def _element_bbox(el: ET.Element) -> list[int] | None:
    tag = el.tag.split("}")[-1]
    if tag == "rect":
        x = float(el.attrib.get("x", 0))
        y = float(el.attrib.get("y", 0))
        w = float(el.attrib.get("width", 0))
        h = float(el.attrib.get("height", 0))
        return [int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h))]
    if tag == "circle":
        cx = float(el.attrib.get("cx", 0))
        cy = float(el.attrib.get("cy", 0))
        r = float(el.attrib.get("r", 0))
        return [int(round(cx - r)), int(round(cy - r)), int(round(cx + r)), int(round(cy + r))]
    if tag == "line":
        x1, y1 = float(el.attrib.get("x1", 0)), float(el.attrib.get("y1", 0))
        x2, y2 = float(el.attrib.get("x2", 0)), float(el.attrib.get("y2", 0))
        return [int(round(min(x1, x2))), int(round(min(y1, y2))), int(round(max(x1, x2))), int(round(max(y1, y2)))]
    if tag == "polyline":
        pts = [(float(a), float(b)) for a, b in re.findall(r"(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", el.attrib.get("points", ""))]
        if not pts:
            return None
        return [int(round(min(p[0] for p in pts))), int(round(min(p[1] for p in pts))),
                int(round(max(p[0] for p in pts))), int(round(max(p[1] for p in pts)))]
    if tag == "path":
        return _path_bbox(el.attrib.get("d", ""))
    if tag == "text":
        children = list(el)
        if children:
            return _merge_boxes([_text_node_bbox(c, c.text or "") for c in children])
        return _text_node_bbox(el, el.text or "")
    if tag == "g":
        return _merge_boxes([_element_bbox(c) for c in el])
    return None


def parse_wire_svg(svg: str) -> tuple[tuple[int, int], list[dict]]:
    """Parse screen_wire.svg -> ((W, H), danh sách phần tử mang data-i kèm bounds và center)."""
    root = ET.fromstring(svg)
    w = int(float(root.attrib.get("width", 0)))
    h = int(float(root.attrib.get("height", 0)))
    if (not w or not h) and "viewBox" in root.attrib:
        vb = [int(float(v)) for v in root.attrib["viewBox"].split()]
        w, h = vb[2], vb[3]
    els: list[dict] = []
    for el in root.iter():
        if "data-i" not in el.attrib:
            continue
        idx = int(el.attrib["data-i"])
        tag = el.tag.split("}")[-1]
        kind = el.attrib.get("data-kind", tag)
        state = el.attrib.get("data-state", "")
        txt = "".join(el.itertext()).strip() if tag == "text" else ""
        label = el.attrib.get("data-label", "") or txt
        box = _element_bbox(el)
        if not box:
            continue
        cx = (box[0] + box[2]) // 2
        cy = (box[1] + box[3]) // 2
        els.append(dict(
            index=idx,
            kind=kind,
            label=label,
            state=state,
            bounds=box,
            center=[cx, cy],
        ))
    els.sort(key=lambda e: e["index"])
    return (w, h), els


# --------------------------------------------------------------------------- #
# 2. Prompt & Chấm điểm
# --------------------------------------------------------------------------- #

def build_prompt(svg_payload: str, instr: str) -> str:
    return (
        f"{WIRE_LEGEND}\n\n"
        f"Screen SVG wireframe:\n```svg\n{svg_payload}\n```\n\n"
        f"You are operating this Android phone. Your intent for this step:\n{instr}\n\n"
        'Which element (data-i="N") should be tapped? Reply ONLY JSON: {"index": N}'
    )


def build_ollama_body(model: str, prompt: str, num_ctx: int, no_think: bool, max_out: int = 32) -> dict:
    return {
        "model": model,
        "stream": True,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "keep_alive": -1,
        **({"think": False} if no_think else {}),
        "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": max_out},
    }


def call_ollama_wire(ollama_url: str, body: dict, retries: int = 4) -> tuple[dict, float]:
    url = f"{ollama_url.rstrip('/')}/api/chat"
    for attempt in range(retries):
        t0 = time.time()
        try:
            req = urllib.request.Request(
                url,
                json.dumps(body).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            content_parts: list[str] = []
            thinking_parts: list[str] = []
            final_chunk: dict = {}
            with urllib.request.urlopen(req, timeout=300) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    chunk = json.loads(line)
                    msg = chunk.get("message", {})
                    if msg.get("content"):
                        content_parts.append(msg["content"])
                    if msg.get("thinking"):
                        thinking_parts.append(msg["thinking"])
                    if chunk.get("done"):
                        final_chunk = chunk
            wall = time.time() - t0
            out = dict(
                reply="".join(content_parts),
                thinking="".join(thinking_parts),
                wall=wall,
                in_tok=final_chunk.get("prompt_eval_count", 0),
                out_tok=final_chunk.get("eval_count", 0),
                prefill=final_chunk.get("prompt_eval_duration", 0) / 1e9,
                gen=final_chunk.get("eval_duration", 0) / 1e9,
                load=final_chunk.get("load_duration", 0) / 1e9,
                server=final_chunk.get("total_duration", 0) / 1e9,
            )
            num_ctx = body["options"]["num_ctx"]
            if out["in_tok"] >= num_ctx - 32:
                out["truncated"] = True
            return out, wall
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 503) and attempt < retries - 1:
                time.sleep(10 * (attempt + 1))
                continue
            raise RuntimeError(f"HTTP {e.code}: {e.read().decode(errors='ignore')[:300]}")
        except (urllib.error.URLError, ConnectionError) as e:
            if attempt < retries - 1:
                time.sleep(10)
                continue
            raise RuntimeError(f"Không kết nối được tới Ollama ({url}): {e!r}")
    raise RuntimeError("Ollama call failed after retries")


def target_boxes_for_case(case: dict, xml_els: list[dict]) -> list[list[int]]:
    """Trả danh sách bounding box đáp án [x1, y1, x2, y2] để vẽ đối chiếu và chấm điểm."""
    if case.get("accept_box"):
        return [list(map(int, b)) for b in case["accept_box"]]
    targets = [t for t in xml_els if bench.label_match(t.get("text"), case.get("accept", []))]
    if case.get("near_y") is not None and targets:
        best = min(abs(t["center"][1] - case["near_y"]) for t in targets)
        targets = [t for t in targets if abs(t["center"][1] - case["near_y"]) == best]
    return [list(map(int, t["bounds"])) for t in targets]


def parse_reply_index(reply: str) -> int | None:
    if not reply:
        return None
    m = re.search(r'"?index"?\s*:\s*\[?\s*(-?\d+)', reply)
    if m:
        return int(m.group(1))
    m = re.search(r'data-i\s*=\s*"?(\d+)"?', reply)
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"\s*(\d+)\s*", reply)
    return int(m.group(1)) if m else None


def grade_wire_reply(reply: str, svg_els: list[dict], case: dict, targets: list[list[int]]) -> dict:
    idx = parse_reply_index(reply)
    if idx is None:
        return dict(ok=False, idx=None, picked="", picked_box=None, picked_center=None)
    e = next((x for x in svg_els if x["index"] == idx), None)
    if not e:
        return dict(ok=False, idx=idx, picked="", picked_box=None, picked_center=None)
    cx, cy = e["center"]
    eb = e["bounds"]
    lab = bench.norm(e.get("label", ""))
    if case.get("accept_box"):
        ok = any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in targets)
        return dict(ok=ok, idx=idx, picked=lab, picked_box=eb, picked_center=[cx, cy])

    inside = any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in targets)
    row = bool(case.get("accept")) and bench.label_match(e.get("label", ""), case["accept"]) and any(
        b[1] <= cy <= b[3] for b in targets
    )
    screen_area = max(1, case["w"] * case["h"])
    encloses = (
        (eb[2] - eb[0]) * (eb[3] - eb[1]) < 0.25 * screen_area
        and any(eb[0] <= (b[0] + b[2]) / 2 <= eb[2] and eb[1] <= (b[1] + b[3]) / 2 <= eb[3] for b in targets)
    )
    return dict(ok=(inside or row or encloses), idx=idx, picked=lab, picked_box=eb, picked_center=[cx, cy])


# --------------------------------------------------------------------------- #
# 3. Chuẩn bị SVG & Load cases
# --------------------------------------------------------------------------- #

def _find_screen_dir(svg_dir: Path, sid: str) -> Path | None:
    """Tìm thư mục màn hình trong report/output: hỗ trợ cả <sid> và <NN>_<sid>."""
    direct = svg_dir / sid
    if direct.is_dir():
        return direct
    if svg_dir.exists():
        pat = re.compile(rf"^\d+_{re.escape(sid)}$")
        for cand in sorted(svg_dir.iterdir()):
            if cand.is_dir() and pat.fullmatch(cand.name):
                return cand
    return None


def load_wire_svgs(screens: list[str], svg_dir: Path, regen: bool) -> dict[str, dict]:
    """Đọc (hoặc tái tạo) screen_wire.svg cho từng màn hình và parse sẵn các phần tử data-i."""
    store: dict[str, dict] = {}
    convert_fn = None
    if regen:
        from img_to_svg import convert as convert_fn  # noqa: E402
    for sid in screens:
        scr_dir = _find_screen_dir(svg_dir, sid)
        wire_path = (scr_dir / "screen_wire.svg") if scr_dir else (svg_dir / sid / "screen_wire.svg")
        jpg_path = (scr_dir / "screen.jpg") if scr_dir else (svg_dir / sid / "screen.jpg")
        if not jpg_path.exists():
            jpg_path = PG_DIR / "data" / sid / "screen.jpg"
        if regen or not wire_path.exists():
            if not jpg_path.exists():
                continue
            if convert_fn is None:
                # Chỉ giữ các màn đã có sẵn screen_wire.svg khi không bật --regen
                continue
            res = convert_fn(jpg_path.read_bytes(), output="wire")
            svg_full = res["svg_wire"]
        else:
            svg_full = wire_path.read_text(encoding="utf-8")
        (w, h), els = parse_wire_svg(svg_full)
        svg_trim = trim_wire_svg(svg_full)
        store[sid] = dict(
            screen=sid,
            w=w,
            h=h,
            jpg_path=str(jpg_path),
            wire_path=str(wire_path),
            wire_full=svg_full,
            wire_trim=svg_trim,
            els=els,
        )
    return store


def jpg_thumb_b64(path: str, max_w: int = 360) -> str:
    from PIL import Image
    im = Image.open(path).convert("RGB")
    if im.width > max_w:
        im = im.resize((max_w, round(im.height * max_w / im.width)))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


# --------------------------------------------------------------------------- #
# 4. Báo cáo HTML (tự chứa + Payload Inspector)
# --------------------------------------------------------------------------- #

REPORT_CSS = """
:root {
  --bg: #f5f6f8; --surface: #ffffff; --ink: #15191f; --muted: #5a6371; --line: #dde1e7;
  --accent: #1f56c9; --accent-soft: #e6edfb; --ok: #18794e; --ok-soft: #dcf2e6;
  --bad: #b8322a; --bad-soft: #fbe3e1; --warn: #9a5b00; --warn-soft: #fff3d6;
  --mark: #e5484d; --pick: #1f56c9;
  --mono: ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace;
  --sans: "Inter", "Segoe UI", system-ui, -apple-system, sans-serif;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 14px/1.55 var(--sans); }
.wrap { max-width: 1320px; margin: 0 auto; padding: 24px 20px 64px; display: grid; gap: 28px; }
header.hero { background: linear-gradient(135deg, #1b43a8, #4c33b8); color: #fff; padding: 28px 20px; }
header.hero .inner { max-width: 1320px; margin: 0 auto; display: grid; gap: 8px; }
header.hero h1 { margin: 0; font-size: 1.65rem; }
header.hero p { margin: 0; opacity: 0.92; font-size: 0.92rem; }
header.hero code { background: rgba(255,255,255,0.18); color: #fff; padding: 1px 6px; border-radius: 4px; font-family: var(--mono); }
.banner { padding: 12px 16px; border-radius: 10px; border: 1px solid var(--line); background: var(--warn-soft); color: var(--warn); font-weight: 500; }
.banner.live { background: var(--ok-soft); color: var(--ok); }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; }
.kpi { background: var(--surface); border: 1px solid var(--line); border-top: 4px solid var(--accent); border-radius: 10px; padding: 12px 14px; }
.kpi .lbl { font-size: 0.78rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
.kpi .val { font-size: 1.5rem; font-weight: 700; margin: 2px 0; font-variant-numeric: tabular-nums; }
.kpi .sub { font-size: 0.8rem; color: var(--muted); }
.panel { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 16px 18px; display: grid; gap: 14px; }
h2 { margin: 0; font-size: 1.2rem; border-left: 4px solid var(--accent); padding-left: 10px; }
h3 { margin: 0; font-size: 1rem; }
table { border-collapse: collapse; width: 100%; font-size: 0.85rem; font-variant-numeric: tabular-nums; }
th, td { padding: 7px 10px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }
th { background: #f0f3f8; color: #364152; font-size: 0.76rem; text-transform: uppercase; letter-spacing: 0.04em; }
tr:last-child td { border-bottom: 0; }
.num { text-align: right; }
.badge { display: inline-block; font-size: 0.72rem; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: #eef1f7; color: #3d4859; }
.badge.ok { background: var(--ok-soft); color: var(--ok); }
.badge.bad { background: var(--bad-soft); color: var(--bad); }
.badge.pend { background: var(--warn-soft); color: var(--warn); }
.badge.accent { background: var(--accent-soft); color: var(--accent); }
pre { margin: 0; font-family: var(--mono); font-size: 0.76rem; line-height: 1.45; background: #0f172a; color: #e2e8f0;
  border-radius: 8px; padding: 12px; max-height: 420px; overflow: auto; white-space: pre-wrap; word-break: break-word; }
.controls { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
select, input[type="search"], button { font: inherit; font-size: 0.85rem; padding: 6px 10px; border-radius: 8px;
  border: 1px solid var(--line); background: var(--surface); color: var(--ink); }
button { cursor: pointer; font-weight: 600; }
button.primary { background: var(--accent); color: #fff; border-color: var(--accent); }
.insp-grid { display: grid; grid-template-columns: 1.15fr 1fr; gap: 16px; align-items: start; }
.screens-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.frame-box { position: relative; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; background: #fff; }
.frame-box img, .frame-box svg { width: 100%; height: auto; display: block; }
.overlay-box { position: absolute; pointer-events: none; }
.overlay-box.tgt { border: 2px solid var(--mark); background: rgba(229, 72, 77, 0.10); }
.overlay-box.pick { border: 2px dashed var(--pick); background: rgba(31, 86, 201, 0.10); }
.overlay-box.hover { border: 2px solid #f59f00; background: rgba(245, 159, 0, 0.18); }
.els-table-wrap { max-height: 360px; overflow: auto; border: 1px solid var(--line); border-radius: 8px; }
.els-table-wrap tr.clickable-row:hover { background: var(--accent-soft); cursor: pointer; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: 14px; }
.card { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 12px; display: grid; gap: 10px; }
.card-top { display: grid; grid-template-columns: 145px minmax(0, 1fr); gap: 12px; align-items: start; }
.card-meta { display: grid; gap: 6px; min-width: 0; }
.legend { display: flex; gap: 14px; flex-wrap: wrap; font-size: 0.8rem; color: var(--muted); }
.legend i { display: inline-block; width: 14px; height: 10px; vertical-align: middle; margin-right: 4px; }
.legend i.tgt { border: 2px solid var(--mark); }
.legend i.pick { border: 2px dashed var(--pick); }
details summary { cursor: pointer; color: var(--accent); font-weight: 600; font-size: 0.83rem; }
.chip-btn { font-size: 0.8rem; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--line); background: var(--surface); color: var(--ink); cursor: pointer; font-weight: 500; }
.chip-btn.active, .chip-btn[aria-pressed="true"] { background: var(--accent); color: #fff; border-color: var(--accent); }
.picker-wrap { position: relative; display: inline-flex; flex: 1 1 380px; min-width: 260px; max-width: 680px; }
.picker-btn { width: 100%; text-align: left; display: flex; justify-content: space-between; align-items: center; gap: 8px;
  background: var(--surface); border: 1px solid var(--line); border-radius: 8px; padding: 7px 12px; cursor: pointer; font-weight: 500; }
.picker-btn span.txt { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.picker-menu { position: absolute; top: calc(100% + 4px); left: 0; right: 0; z-index: 50; background: var(--surface);
  border: 1px solid var(--line); border-radius: 10px; box-shadow: 0 10px 28px rgba(15, 23, 42, 0.16); padding: 8px; display: none; gap: 6px; }
.picker-menu.open { display: grid; }
.picker-list { max-height: 320px; overflow: auto; display: grid; gap: 2px; }
.picker-item { text-align: left; border: 0; background: transparent; padding: 6px 8px; border-radius: 6px; cursor: pointer;
  font-size: 0.82rem; display: flex; gap: 8px; align-items: center; color: var(--ink); font-weight: 400; }
.picker-item:hover { background: var(--accent-soft); }
.picker-item.active { background: var(--accent); color: #fff; }
.picker-item.active .badge { background: rgba(255,255,255,0.22); color: #fff; }
.pill-group { display: inline-flex; flex-wrap: wrap; gap: 6px; align-items: center; }
@media (max-width: 960px) { .insp-grid, .screens-2 { grid-template-columns: 1fr; } .grid { grid-template-columns: 1fr; } }
"""


def build_html_report(
    cases: list[dict],
    screen_store: dict[str, dict],
    results: list[dict],
    modes: list[str],
    model_name: str,
    ollama_url: str,
    dry_run: bool,
    out_html: Path,
) -> None:
    """Tạo báo cáo HTML tự chứa hiển thị kết quả test + Inspector payload gửi lên AI."""
    # Chuẩn bị dữ liệu cho từng màn hình (chỉ nhúng ảnh + SVG 1 lần cho mỗi screen)
    used_screens = sorted({c["screen"] for c in cases if c["screen"] in screen_store})
    screens_js: dict[str, dict] = {}
    for sid in used_screens:
        s = screen_store[sid]
        key = re.sub(r"\W", "_", sid) + "_"
        screens_js[sid] = dict(
            w=s["w"],
            h=s["h"],
            img=jpg_thumb_b64(s["jpg_path"]) if os.path.exists(s["jpg_path"]) else "",
            wire_svg_html=scope_classes(s["wire_full"], key + "w"),
            wire_full=s["wire_full"],
            wire_trim=s["wire_trim"],
            els=s["els"],
        )

    # Index kết quả theo (step, mode)
    res_map = {(r["step"], r["mode"]): r for r in results}
    rows_js: list[dict] = []
    seq = 0
    for c in cases:
        if c["screen"] not in screen_store:
            continue
        seq += 1
        s = screen_store[c["screen"]]
        xml_els = bench.listing("list_compact", c)[1]
        tboxes = target_boxes_for_case(c, xml_els)
        for m in modes:
            svg_txt = s[m]
            prompt_txt = build_prompt(svg_txt, c["instr"])
            r = res_map.get((c["id"], m), {})
            rows_js.append(dict(
                seq=seq,
                id=c["id"],
                screen=c["screen"],
                mode=m,
                tags=c["tags"],
                instr=c["instr"],
                accept=c["accept"],
                target_boxes=tboxes,
                svg_bytes=len(svg_txt.encode("utf-8")),
                prompt_chars=len(prompt_txt),
                est_tokens=max(1, len(prompt_txt) // 3),
                prompt=prompt_txt,
                status=("ok" if r.get("ok") else "bad") if "ok" in r else "pending",
                idx=r.get("idx"),
                picked=r.get("picked", ""),
                picked_box=r.get("picked_box"),
                picked_center=r.get("picked_center"),
                reply=r.get("reply", ""),
                wall=r.get("wall"),
                prefill=r.get("prefill"),
                gen=r.get("gen"),
                in_tok=r.get("in_tok"),
                out_tok=r.get("out_tok"),
            ))

    # Tổng hợp bảng thống kê theo mode & tag
    summary_rows = []
    all_tags = sorted({t for c in cases if c["screen"] in screen_store for t in c["tags"]})
    for m in modes:
        mr = [x for x in rows_js if x["mode"] == m]
        ran = [x for x in mr if x["status"] in ("ok", "bad")]
        ok_cnt = sum(1 for x in ran if x["status"] == "ok")
        walls = sorted(x["wall"] for x in ran if x["wall"] is not None)
        prefills = [x["prefill"] for x in ran if x.get("prefill") is not None]
        gens = [x["gen"] for x in ran if x.get("gen") is not None]
        toks = [x["in_tok"] for x in ran if x["in_tok"]]
        summary_rows.append(dict(
            mode=m,
            total=len(mr),
            ran=len(ran),
            ok=ok_cnt,
            acc=(ok_cnt * 100.0 / len(ran)) if ran else None,
            kb_med=round(statistics.median(x["svg_bytes"] for x in mr) / 1024, 2) if mr else 0,
            kb_max=round(max(x["svg_bytes"] for x in mr) / 1024, 2) if mr else 0,
            est_tok_med=int(statistics.median(x["est_tokens"] for x in mr)) if mr else 0,
            in_tok_med=int(statistics.median(toks)) if toks else None,
            wall_med=round(statistics.median(walls), 2) if walls else None,
            wall_avg=round(sum(walls) / len(walls), 2) if walls else None,
            wall_p90=round(walls[int(0.9 * (len(walls) - 1))], 2) if walls else None,
            wall_total=round(sum(walls), 1) if walls else None,
            prefill_med=round(statistics.median(prefills), 2) if prefills else None,
            gen_med=round(statistics.median(gens), 2) if gens else None,
        ))

    any_ran = any(x["status"] in ("ok", "bad") for x in rows_js)
    total_cases = len({x["id"] for x in rows_js})
    mode0 = summary_rows[0] if summary_rows else {}

    banner_cls = "banner live" if any_ran and not dry_run else "banner"
    banner_msg = (
        f"Đã chạy đánh giá AI (text-only SVG wireframe, KHÔNG gửi ảnh) · Model: {html.escape(model_name)} · Endpoint: {html.escape(ollama_url)}"
        if any_ran
        else f"CHẾ ĐỘ CHUẨN BỊ (DRY-RUN — chưa gọi AI) · Đã tạo sẵn payload & tọa độ cho {total_cases} test cases trên {len(used_screens)} màn hình."
    )

    def _fmt_row(s: dict) -> str:
        acc_str = f"{s['ok']}/{s['ran']} ({s['acc']:.1f}%)" if s["acc"] is not None else "<i>Chưa chạy</i>"
        in_tok_str = str(s["in_tok_med"]) if s["in_tok_med"] is not None else f"~{s['est_tok_med']}"
        wall_med = f"{s['wall_med']:.2f} s" if s["wall_med"] is not None else "—"
        wall_p90 = f"{s['wall_p90']:.2f} s" if s["wall_p90"] is not None else "—"
        prefill_s = f"{s['prefill_med']:.2f} s" if s["prefill_med"] is not None else "—"
        gen_s = f"{s['gen_med']:.2f} s" if s["gen_med"] is not None else "—"
        tot_s = f"{s['wall_total']:.1f} s" if s["wall_total"] is not None else "—"
        return (
            f"<tr>"
            f"<td><b>{html.escape(s['mode'])}</b></td>"
            f"<td class='num'>{s['ran']}/{s['total']}</td>"
            f"<td class='num'>{acc_str}</td>"
            f"<td class='num'>{s['kb_med']:.2f} KB</td>"
            f"<td class='num'>{s['kb_max']:.2f} KB</td>"
            f"<td class='num'>{in_tok_str}</td>"
            f"<td class='num'>{wall_med}</td>"
            f"<td class='num'>{wall_p90}</td>"
            f"<td class='num'>{prefill_s}</td>"
            f"<td class='num'>{gen_s}</td>"
            f"<td class='num'>{tot_s}</td>"
            f"</tr>"
        )

    summary_table_html = "".join(_fmt_row(s) for s in summary_rows)

    tag_table_html = ""
    if any_ran:
        hdr = "<tr><th>Mode</th>" + "".join(f"<th class='num'>{html.escape(t)}</th>" for t in all_tags) + "</tr>"
        bdy = []
        for m in modes:
            cells = []
            for t in all_tags:
                sub = [x for x in rows_js if x["mode"] == m and t in x["tags"] and x["status"] in ("ok", "bad")]
                if not sub:
                    cells.append("<td class='num'>—</td>")
                else:
                    okc = sum(1 for x in sub if x["status"] == "ok")
                    cells.append(f"<td class='num'>{okc}/{len(sub)} ({okc * 100 // len(sub)}%)</td>")
            bdy.append(f"<tr><td><b>{html.escape(m)}</b></td>{''.join(cells)}</tr>")
        tag_table_html = f"<div class='panel'><h2>3. Độ chính xác theo nhóm Tag</h2><div style='overflow:auto'><table>{hdr}{''.join(bdy)}</table></div></div>"

    payload_json_str = json.dumps(dict(
        system_prompt=SYSTEM_PROMPT,
        wire_legend=WIRE_LEGEND,
        screens=screens_js,
        rows=rows_js,
        tags=all_tags,
        modes=modes,
    ), ensure_ascii=False).replace("</", "<\\/")

    acc_kpi = (
        f"{mode0['ok']}/{mode0['ran']} ({mode0['acc']:.1f}%)"
        if mode0.get("acc") is not None else "Chờ chạy Qwen 8B"
    )
    wall_kpi = f"{mode0['wall_med']:.2f} s" if mode0.get("wall_med") is not None else "Chưa đo"
    wall_sub = (
        f"Prefill {mode0['prefill_med']:.2f}s · Gen {mode0['gen_med']:.2f}s · Tổng {mode0['wall_total']:.1f}s"
        if mode0.get("wall_med") is not None
        else f"Sẽ đo wall / prefill / gen khi chạy Qwen 8B (~{mode0.get('est_tok_med', 0)} tok)"
    )

    page = f"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Báo cáo Test Qwen 8B trên Wireframe SVG (Text-only)</title>
<style>{REPORT_CSS}</style>
</head>
<body>
<header class="hero">
  <div class="inner">
    <h1>Đánh giá Qwen 8B đọc Wireframe SVG (chỉ gửi code, không gửi ảnh)</h1>
    <p>Script: <code>benchmarks/img_to_svg/test_wire_llm.py</code> · Bộ test: <code>benchmarks/payload_grounding/cases.jsonl</code> · Model: <code>{html.escape(model_name)}</code></p>
  </div>
</header>

<main class="wrap">
  <div class="{banner_cls}">{banner_msg}</div>

  <section class="kpis">
    <div class="kpi"><div class="lbl">Test cases / Màn hình</div><div class="val">{total_cases} / {len(used_screens)}</div><div class="sub">Khớp trực tiếp với screen_wire.svg</div></div>
    <div class="kpi"><div class="lbl">Độ chính xác ({html.escape(modes[0])})</div><div class="val">{acc_kpi}</div><div class="sub">Chấm theo accept / accept_box</div></div>
    <div class="kpi"><div class="lbl">Dung lượng SVG trung vị</div><div class="val">{mode0.get('kb_med', 0):.2f} KB</div><div class="sub">Lớn nhất: {mode0.get('kb_max', 0):.2f} KB</div></div>
    <div class="kpi"><div class="lbl">Thời gian hỏi AI (trung vị)</div><div class="val">{wall_kpi}</div><div class="sub">{wall_sub}</div></div>
  </section>

  <section class="panel">
    <h2>1. Tóm tắt theo biến thể Payload &amp; Thời gian hỏi AI</h2>
    <div style="overflow:auto">
      <table>
        <thead><tr><th>Mode</th><th class="num">Đã chạy</th><th class="num">Đúng (OK)</th><th class="num">SVG med</th><th class="num">SVG max</th><th class="num">Token vào</th><th class="num">Wall med</th><th class="num">Wall p90</th><th class="num">Prefill med</th><th class="num">Gen med</th><th class="num">Tổng TG</th></tr></thead>
        <tbody>{summary_table_html}</tbody>
      </table>
    </div>
  </section>

  <section class="panel" id="inspectorSection">
    <h2>2. Inspector: Dữ liệu chính xác gửi lên cho AI</h2>
    <p style="margin:0;color:var(--muted)">Chọn một test case và biến thể payload để xem nguyên văn gói tin <code>messages</code> gửi lên Ollama (<code>system</code> + <code>user</code> gồm Wireframe SVG + Instruction), đối chiếu với ảnh gốc và bảng phần tử <code>data-i</code> đã trích xuất tọa độ.</p>
    <div class="controls">
      <button type="button" id="btnPrevCase">◀ Trước</button>
      <div class="picker-wrap" id="inspPickerWrap">
        <button type="button" class="picker-btn" id="inspPickerBtn"><span class="txt" id="inspPickerTxt">Chọn case...</span><span>▼</span></button>
        <div class="picker-menu" id="inspPickerMenu">
          <input type="search" id="inspPickerSearch" placeholder="Tìm nhanh case_00, hard_02, emu_..., grab_...">
          <div class="picker-list" id="inspPickerList"></div>
        </div>
      </div>
      <button type="button" id="btnNextCase">Tiếp ▶</button>
      <div class="pill-group" id="inspModeBtns"></div>
      <button type="button" class="primary" id="btnCopyPrompt">Copy User Prompt</button>
      <span id="inspStats" class="badge accent"></span>
    </div>
    <div class="insp-grid">
      <div style="display:grid;gap:10px;min-width:0">
        <h3>System + User Prompt gửi lên Qwen 8B (text-only)</h3>
        <pre id="inspPrompt"></pre>
        <h3>Danh sách phần tử <code>data-i</code> &amp; tọa độ đọc từ SVG (rê chuột để highlight trên wireframe)</h3>
        <div class="els-table-wrap">
          <table>
            <thead><tr><th>data-i</th><th>Kind</th><th>Label / State</th><th>Box [x1,y1,x2,y2]</th><th>Tâm (cx,cy)</th></tr></thead>
            <tbody id="inspElsBody"></tbody>
          </table>
        </div>
      </div>
      <div style="display:grid;gap:10px;min-width:0">
        <div class="legend"><span><i class="tgt"></i>Đáp án đúng (Ground truth)</span><span><i class="pick"></i>AI chọn</span></div>
        <div class="screens-2">
          <div>
            <div style="font-size:0.8rem;font-weight:600;color:var(--muted);margin-bottom:4px">Ảnh thật (AI KHÔNG được xem)</div>
            <div class="frame-box" id="inspRealBox"><img id="inspRealImg" alt="screen"><div id="inspRealOverlays"></div></div>
          </div>
          <div>
            <div style="font-size:0.8rem;font-weight:600;color:var(--muted);margin-bottom:4px">Wireframe SVG (Render từ code đã gửi)</div>
            <div class="frame-box" id="inspWireBox"><div id="inspWireSvg"></div><div id="inspWireOverlays"></div></div>
          </div>
        </div>
      </div>
    </div>
  </section>

  {tag_table_html}

  <section class="panel">
    <h2>{'4' if any_ran else '3'}. Chi tiết từng Test Case</h2>
    <div class="controls">
      <span style="font-size:0.82rem;color:var(--muted)">Payload:</span>
      <div class="pill-group" id="fltModeBtns"></div>
      <span style="font-size:0.82rem;color:var(--muted)">Trạng thái:</span>
      <div class="pill-group" id="fltStatusBtns">
        <button type="button" class="chip-btn active" data-st="all">Tất cả</button>
        <button type="button" class="chip-btn" data-st="ok">Đúng (OK)</button>
        <button type="button" class="chip-btn" data-st="bad">Sai (BAD)</button>
        <button type="button" class="chip-btn" data-st="pending">Chưa chạy</button>
      </div>
      <input type="search" id="fltSearch" placeholder="Tìm case, màn hình, câu lệnh...">
      <span id="fltCount" class="badge"></span>
    </div>
    <div class="controls">
      <span style="font-size:0.82rem;color:var(--muted)">Tag:</span>
      <div class="pill-group" id="fltTagBtns"></div>
    </div>
    <div class="grid" id="casesGrid"></div>
  </section>
</main>

<script>
const DATA = {payload_json_str};

function esc(s) {{
  return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}}

function boxStyle(b, w, h) {{
  if (!b) return "";
  return `left:${{(b[0]/w*100).toFixed(2)}}%;top:${{(b[1]/h*100).toFixed(2)}}%;width:${{((b[2]-b[0])/w*100).toFixed(2)}}%;height:${{((b[3]-b[1])/h*100).toFixed(2)}}%;`;
}}

function renderOverlays(boxes, pickBox, w, h, hoverBox=null) {{
  let out = (boxes || []).map(b => `<div class="overlay-box tgt" style="${{boxStyle(b,w,h)}}"></div>`).join("");
  if (pickBox) out += `<div class="overlay-box pick" style="${{boxStyle(pickBox,w,h)}}"></div>`;
  if (hoverBox) out += `<div class="overlay-box hover" style="${{boxStyle(hoverBox,w,h)}}"></div>`;
  return out;
}}

const uniqueCases = [];
const seenIds = new Set();
for (const r of DATA.rows) {{
  if (!seenIds.has(r.id)) {{ seenIds.add(r.id); uniqueCases.push(r); }}
}}

let curCaseId = uniqueCases[0] ? uniqueCases[0].id : "";
let curInspMode = DATA.modes[0] || "wire_full";
let curFltMode = DATA.modes[0] || "wire_full";
let curFltStatus = "all";
let curFltTag = "all";

const inspPickerWrap = document.getElementById("inspPickerWrap");
const inspPickerMenu = document.getElementById("inspPickerMenu");
const inspPickerSearch = document.getElementById("inspPickerSearch");
const inspPickerList = document.getElementById("inspPickerList");

function matchesQuery(c, q) {{
  if (!q) return true;
  const label = `${{c.seq}}. ${{c.id}}`.toLowerCase();
  return label.includes(q) || String(c.seq) === q.replace(/[.]$/, "") || c.screen.toLowerCase().includes(q) || c.instr.toLowerCase().includes(q);
}}

function renderPickerList() {{
  const q = inspPickerSearch.value.trim().toLowerCase();
  const filtered = uniqueCases.filter(c => matchesQuery(c, q));
  inspPickerList.innerHTML = filtered.map(c => {{
    const row = DATA.rows.find(r => r.id === c.id && r.mode === curInspMode) || c;
    const st = row.status === "ok" ? '<span class="badge ok">OK</span>'
             : row.status === "bad" ? '<span class="badge bad">BAD</span>'
             : '<span class="badge pend">Chờ</span>';
    return `<button type="button" class="picker-item ${{c.id === curCaseId ? "active" : ""}}" data-cid="${{esc(c.id)}}">
      ${{st}} <b>${{c.seq}}.</b> <b>${{esc(c.id)}}</b> <span class="badge">${{esc(c.screen)}}</span>
      <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${{esc(c.instr)}}</span>
    </button>`;
  }}).join("");
  for (const btn of inspPickerList.querySelectorAll(".picker-item")) {{
    btn.addEventListener("click", () => {{
      curCaseId = btn.dataset.cid;
      inspPickerMenu.classList.remove("open");
      updateInspector();
    }});
  }}
}}

document.getElementById("inspPickerBtn").addEventListener("click", (e) => {{
  e.stopPropagation();
  const open = inspPickerMenu.classList.toggle("open");
  if (open) {{
    renderPickerList();
    inspPickerSearch.focus();
  }}
}});
inspPickerSearch.addEventListener("input", renderPickerList);
inspPickerMenu.addEventListener("click", (e) => e.stopPropagation());
document.addEventListener("click", () => inspPickerMenu.classList.remove("open"));

document.getElementById("btnPrevCase").addEventListener("click", () => {{
  const i = uniqueCases.findIndex(c => c.id === curCaseId);
  curCaseId = uniqueCases[(i - 1 + uniqueCases.length) % uniqueCases.length].id;
  updateInspector();
}});
document.getElementById("btnNextCase").addEventListener("click", () => {{
  const i = uniqueCases.findIndex(c => c.id === curCaseId);
  curCaseId = uniqueCases[(i + 1) % uniqueCases.length].id;
  updateInspector();
}});

function renderModePills(containerId, current, onPick) {{
  const el = document.getElementById(containerId);
  el.innerHTML = DATA.modes.map(m =>
    `<button type="button" class="chip-btn ${{m === current ? "active" : ""}}" data-m="${{esc(m)}}">${{esc(m)}}</button>`
  ).join("");
  for (const b of el.querySelectorAll("button")) {{
    b.addEventListener("click", () => onPick(b.dataset.m));
  }}
}}

function renderTagPills() {{
  const el = document.getElementById("fltTagBtns");
  const all = ["all", ...DATA.tags];
  el.innerHTML = all.map(t =>
    `<button type="button" class="chip-btn ${{t === curFltTag ? "active" : ""}}" data-t="${{esc(t)}}">${{t === "all" ? "Tất cả" : esc(t)}}</button>`
  ).join("");
  for (const b of el.querySelectorAll("button")) {{
    b.addEventListener("click", () => {{
      curFltTag = b.dataset.t;
      renderTagPills();
      renderCards();
    }});
  }}
}}

for (const b of document.getElementById("fltStatusBtns").querySelectorAll("button")) {{
  b.addEventListener("click", () => {{
    curFltStatus = b.dataset.st;
    for (const x of document.getElementById("fltStatusBtns").querySelectorAll("button")) {{
      x.classList.toggle("active", x.dataset.st === curFltStatus);
    }}
    renderCards();
  }});
}}

function updateInspector(hoverBox=null) {{
  const idxInList = uniqueCases.findIndex(c => c.id === curCaseId);
  const row = DATA.rows.find(r => r.id === curCaseId && r.mode === curInspMode) || DATA.rows[0];
  if (!row) return;
  const scr = DATA.screens[row.screen];
  document.getElementById("inspPickerTxt").textContent =
    `${{row.seq}}. ${{row.id}} (${{row.screen}}) [${{idxInList + 1}}/${{uniqueCases.length}}] — ${{row.instr}}`;
  renderModePills("inspModeBtns", curInspMode, (m) => {{
    curInspMode = m;
    updateInspector();
  }});
  const timingTxt = row.wall != null
    ? ` · ⏱ ${{row.wall.toFixed(2)}}s (prefill ${{row.prefill?.toFixed(2) ?? "?"}}s, gen ${{row.gen?.toFixed(2) ?? "?"}}s)`
    : "";
  document.getElementById("inspStats").textContent =
    `${{(row.svg_bytes/1024).toFixed(2)}} KB SVG · ${{row.prompt_chars}} ký tự · ~${{row.est_tokens}} tokens · ${{scr.els.length}} nút data-i${{timingTxt}}`;
  document.getElementById("inspPrompt").textContent =
    `[SYSTEM]\n${{DATA.system_prompt}}\n\n[USER]\n${{row.prompt}}`;
  document.getElementById("inspRealImg").src = scr.img;
  document.getElementById("inspWireSvg").innerHTML = scr.wire_svg_html;
  const ov = renderOverlays(row.target_boxes, row.picked_box, scr.w, scr.h, hoverBox);
  document.getElementById("inspRealOverlays").innerHTML = ov;
  document.getElementById("inspWireOverlays").innerHTML = ov;

  const tbody = document.getElementById("inspElsBody");
  tbody.innerHTML = scr.els.map(e => `
    <tr class="clickable-row" data-box="${{esc(JSON.stringify(e.bounds))}}">
      <td><b>${{e.index}}</b></td>
      <td>${{esc(e.kind)}}</td>
      <td>${{esc(e.label)}} ${{e.state ? `<span class="badge">${{esc(e.state)}}</span>` : ""}}</td>
      <td><code>[${{e.bounds.join(", ")}}]</code></td>
      <td><code>(${{e.center.join(", ")}})</code></td>
    </tr>
  `).join("");
  for (const tr of tbody.querySelectorAll("tr")) {{
    tr.addEventListener("mouseenter", () => {{
      const b = JSON.parse(tr.dataset.box);
      const hov = renderOverlays(row.target_boxes, row.picked_box, scr.w, scr.h, b);
      document.getElementById("inspRealOverlays").innerHTML = hov;
      document.getElementById("inspWireOverlays").innerHTML = hov;
    }});
    tr.addEventListener("mouseleave", () => {{
      const hov = renderOverlays(row.target_boxes, row.picked_box, scr.w, scr.h, null);
      document.getElementById("inspRealOverlays").innerHTML = hov;
      document.getElementById("inspWireOverlays").innerHTML = hov;
    }});
  }}
}}

document.getElementById("btnCopyPrompt").addEventListener("click", async () => {{
  const row = DATA.rows.find(r => r.id === curCaseId && r.mode === curInspMode);
  if (!row) return;
  const btn = document.getElementById("btnCopyPrompt");
  try {{
    await navigator.clipboard.writeText(row.prompt);
    btn.textContent = "Đã copy!";
    setTimeout(() => {{ btn.textContent = "Copy User Prompt"; }}, 1400);
  }} catch {{
    btn.textContent = "Copy thủ công trong khung đen";
    setTimeout(() => {{ btn.textContent = "Copy User Prompt"; }}, 1800);
  }}
}});

function renderCards() {{
  renderModePills("fltModeBtns", curFltMode, (m) => {{
    curFltMode = m;
    renderCards();
  }});
  const q = document.getElementById("fltSearch").value.trim().toLowerCase();
  const list = DATA.rows.filter(r =>
    r.mode === curFltMode &&
    (curFltStatus === "all" || r.status === curFltStatus) &&
    (curFltTag === "all" || r.tags.includes(curFltTag)) &&
    matchesQuery(r, q)
  );
  document.getElementById("fltCount").textContent = `${{list.length}} cases`;
  const grid = document.getElementById("casesGrid");
  grid.innerHTML = list.map(r => {{
    const scr = DATA.screens[r.screen];
    const stBadge = r.status === "ok" ? '<span class="badge ok">OK</span>'
                  : r.status === "bad" ? '<span class="badge bad">BAD</span>'
                  : '<span class="badge pend">Chưa chạy</span>';
    const tags = r.tags.map(t => `<span class="badge">${{esc(t)}}</span>`).join(" ");
    const ov = renderOverlays(r.target_boxes, r.picked_box, scr.w, scr.h);
    const timingLine = r.wall != null
      ? `⏱ <b>${{r.wall.toFixed(2)}}s</b> (prefill ${{r.prefill?.toFixed(2) ?? "?"}}s · gen ${{r.gen?.toFixed(2) ?? "?"}}s · in=${{r.in_tok ?? "?"}})`
      : "⏱ Chờ đo khi chạy AI";
    const aiInfo = r.status === "pending"
      ? `<div style="color:var(--muted);font-size:0.8rem">Sẵn sàng gửi: ${{(r.svg_bytes/1024).toFixed(2)}} KB (~${{r.est_tokens}} tok) · ${{scr.els.length}} nút <code>data-i</code> · ${{timingLine}}</div>`
      : `<div style="font-size:0.8rem">AI chọn: <b>data-i=${{r.idx}}</b> ${{r.picked_center ? `@(${{r.picked_center.join(",")}})` : ""}} · <code>${{esc(r.reply)}}</code><br>${{timingLine}}</div>`;
    return `<article class="card">
      <div class="card-top">
        <div class="frame-box">${{scr.wire_svg_html}}${{ov}}</div>
        <div class="card-meta">
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
            <b>${{r.seq}}. ${{esc(r.id)}}</b> <span class="badge accent">${{esc(r.screen)}}</span> ${{stBadge}}
            <button type="button" class="chip-btn btn-inspect-jump" data-cid="${{esc(r.id)}}" data-mode="${{esc(r.mode)}}">Xem ở Inspector ↑</button>
          </div>
          <div style="display:flex;gap:4px;flex-wrap:wrap">${{tags}}</div>
          <div style="font-size:0.86rem">${{esc(r.instr)}}</div>
          <div style="font-size:0.78rem;color:var(--muted)">Đáp án: ${{r.accept && r.accept.length ? esc(r.accept.join(" / ")) : "accept_box ("+r.target_boxes.length+")"}}</div>
          ${{aiInfo}}
        </div>
      </div>
      <details>
        <summary>Xem nguyên văn payload gửi AI (${{(r.svg_bytes/1024).toFixed(2)}} KB)</summary>
        <pre style="margin-top:8px">${{esc(r.prompt)}}</pre>
      </details>
    </article>`;
  }}).join("");
  for (const btn of grid.querySelectorAll(".btn-inspect-jump")) {{
    btn.addEventListener("click", () => {{
      curCaseId = btn.dataset.cid;
      curInspMode = btn.dataset.mode;
      updateInspector();
      document.getElementById("inspectorSection").scrollIntoView({{ behavior: "smooth" }});
    }});
  }}
}}

document.getElementById("fltSearch").addEventListener("input", renderCards);

renderTagPills();
updateInspector();
renderCards();
</script>
</body>
</html>
"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(page, encoding="utf-8")
    print(f"Report written: {out_html} ({len(page) // 1024} KB)", flush=True)


# --------------------------------------------------------------------------- #
# 5. Main
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Test Qwen 8B đọc wireframe SVG (text-only) và xuất báo cáo HTML.")
    ap.add_argument("--modes", default="wire_full,wire_trim",
                    help="Biến thể payload gửi AI: wire_full, wire_trim (mặc định: wire_full,wire_trim)")
    ap.add_argument("--svg-dir", type=Path, default=DEFAULT_SVG_DIR,
                    help="Thư mục chứa <screen>/screen_wire.svg")
    ap.add_argument("--regen", action="store_true",
                    help="Chạy lại img_to_svg.convert() từ screen.jpg thay vì đọc file screen_wire.svg có sẵn")
    ap.add_argument("--ollama-url", default="http://127.0.0.1:11435",
                    help="URL Ollama (mặc định khớp scripts/8b-colab-start.sh: http://127.0.0.1:11435)")
    ap.add_argument("--model", default="qwen3-vl:8b-32k")
    ap.add_argument("--num-ctx", type=int, default=32768)
    ap.add_argument("--think", action="store_true", help="Bật thinking (mặc định tắt: think=false)")
    ap.add_argument("--cases", default=None, help="Lọc theo số thứ tự (1,2,3 hoặc 1-20) hay prefix/ID (case_00,hard_)")
    ap.add_argument("--steps", type=int, default=None, help="Chỉ chạy N case đầu")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    ap.add_argument("--dry-run", action="store_true",
                    help="Không gọi Ollama; chỉ kiểm tra parse tọa độ SVG và xuất báo cáo xem trước data gửi AI")
    ap.add_argument("--report-only", action="store_true",
                    help="Chỉ dựng lại báo cáo HTML từ file --out hiện có")
    args = ap.parse_args(argv)

    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    for m in modes:
        if m not in ("wire_full", "wire_trim"):
            raise SystemExit(f"Mode không hợp lệ: {m} (chọn wire_full hoặc wire_trim)")

    cases = bench.load_cases(args.steps)
    screens = sorted({c["screen"] for c in cases})
    screen_store = load_wire_svgs(screens, args.svg_dir, regen=args.regen)
    active_cases = [c for c in cases if c["screen"] in screen_store]

    if args.cases:
        tokens = [p.strip() for p in args.cases.split(",") if p.strip()]
        wanted_idx: set[int] = set()
        prefixes: list[str] = []
        for tok in tokens:
            m_rng = re.fullmatch(r"(\d+)-(\d+)", tok)
            if m_rng:
                a, b = int(m_rng.group(1)), int(m_rng.group(2))
                wanted_idx.update(range(min(a, b), max(a, b) + 1))
            elif tok.isdigit():
                wanted_idx.add(int(tok))
            else:
                prefixes.append(tok)
        active_cases = [
            c for seq_i, c in enumerate(active_cases, 1)
            if seq_i in wanted_idx or any(c["id"] == p or c["id"].startswith(p) for p in prefixes)
        ]
    print(f"Loaded {len(active_cases)}/{len(cases)} cases across {len({c['screen'] for c in active_cases})} screens with screen_wire.svg", flush=True)

    results: list[dict] = []
    if args.out.exists():
        results = [json.loads(ln) for ln in args.out.read_text(encoding="utf-8").splitlines() if ln.strip()]

    if not args.dry_run and not args.report_only:
        done = {(r["step"], r["mode"]) for r in results}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        total_active = len(active_cases)
        for seq_i, c in enumerate(active_cases, 1):
            s = screen_store[c["screen"]]
            xml_els = bench.listing("list_compact", c)[1]
            tboxes = target_boxes_for_case(c, xml_els)
            for m in modes:
                if (c["id"], m) in done:
                    continue
                prompt = build_prompt(s[m], c["instr"])
                body = build_ollama_body(args.model, prompt, args.num_ctx, no_think=not args.think)
                r, _ = call_ollama_wire(args.ollama_url, body)
                g = grade_wire_reply(r["reply"], s["els"], c, tboxes)
                row = dict(
                    step=c["id"],
                    screen=c["screen"],
                    mode=m,
                    model=args.model,
                    svg_bytes=len(s[m].encode("utf-8")),
                    **g,
                    **r,
                )
                with args.out.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                results.append(row)
                print(
                    f"  [{seq_i:>3d}/{total_active} {c['id']:7s}] {m:9s} {'OK ' if g['ok'] else 'BAD'} "
                    f"{r['wall']:.2f}s in={r['in_tok']} idx={g['idx']} center={g['picked_center']}",
                    flush=True,
                )

    build_html_report(
        cases=active_cases,
        screen_store=screen_store,
        results=results,
        modes=modes,
        model_name=args.model,
        ollama_url=args.ollama_url,
        dry_run=args.dry_run,
        out_html=args.report,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
