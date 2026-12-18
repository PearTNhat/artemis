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
    "- Controls: data-kind=\"switch\" (on/off), \"radio\" (checked), \"checkbox\" (checked), \"slider\", \"image\" (IMG / X-box).\n"
    "- data-icon=\"name\" = what the icon looks like, recognised from the screenshot (e.g. \"search\", \"more vert\", \"bell\");"
    " a named icon may be given only as its box (<rect data-kind=\"icon\" ...>) without its drawing."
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
        pos = el.attrib.get("data-pos", "")
        txt = " ".join(s.strip() for s in el.itertext() if s and s.strip()) if tag == "text" else ""
        label = el.attrib.get("data-label", "") or txt
        box = _element_bbox(el)
        if not box:
            continue
        cx = (box[0] + box[2]) // 2
        cy = (box[1] + box[3]) // 2
        entry = dict(
            index=idx,
            kind=kind,
            label=label,
            state=state,
            bounds=box,
            center=[cx, cy],
        )
        if pos:
            entry["pos"] = pos
        els.append(entry)
    els.sort(key=lambda e: e["index"])
    return (w, h), els


# --------------------------------------------------------------------------- #
# 2. Prompt & Chấm điểm
# --------------------------------------------------------------------------- #

# legend lines added only when the SVG uses that attribute (older SVG versions keep their exact prompt)
EXTRA_LEGEND = (
    ('data-kind="card"', '- <g data-kind="card"> = one item of a grid/list: its picture, the buttons on the picture and the'
                         ' price/name under it; a button inside a card acts on that card\'s item.'),
    ('data-pos="', '- data-pos="k/n" = k-th of n items on a navigation bar / tab row, counted left to right.'),
    ('data-state="covered', '- data-state="covered" = behind an open sheet or dialog (dimmed backdrop, data-kind="scrim");'
                            ' it cannot be tapped and has no data-i.'),
    ('data-kind="nav-bar"', '- data-kind="nav-bar" = the system gesture bar, not part of the app; data-state="under-nav-bar"'
                            ' = element partly hidden under it (the tap goes to its visible part).'),
)


def wire_legend(svg_payload: str) -> str:
    return WIRE_LEGEND + "".join("\n" + line for key, line in EXTRA_LEGEND if key in svg_payload)


def build_prompt(svg_payload: str, instr: str) -> str:
    return (
        f"{wire_legend(svg_payload)}\n\n"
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


def build_openai_body(model: str, prompt: str, no_think: bool, max_out: int = 32) -> dict:
    body: dict = {
        "model": model,
        "stream": False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "max_tokens": max_out,
    }
    if no_think and ":no_think" not in model:
        body["enable_thinking"] = False
    return body


def call_openai_wire(base_url: str, body: dict, api_key: str = "", retries: int = 4) -> tuple[dict, float]:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions" if url.endswith("/v1") else f"{url}/v1/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    for attempt in range(retries):
        t0 = time.time()
        try:
            req = urllib.request.Request(url, json.dumps(body).encode("utf-8"), headers)
            with urllib.request.urlopen(req, timeout=180) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            wall = time.time() - t0
            choice = (res.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            usage = res.get("usage") or {}
            timings = res.get("timings") or {}
            cache_n = timings.get("cache_n")
            if cache_n is None:
                cache_n = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
            out = dict(
                reply=msg.get("content") or "",
                thinking=msg.get("reasoning_content") or "",
                wall=wall,
                in_tok=usage.get("prompt_tokens", 0),
                out_tok=usage.get("completion_tokens", 0),
                prefill=(timings.get("prompt_ms", 0) or 0) / 1000.0,
                gen=(timings.get("predicted_ms", 0) or 0) / 1000.0,
                load=0.0,
                server=((timings.get("prompt_ms", 0) or 0) + (timings.get("predicted_ms", 0) or 0)) / 1000.0,
                cache_n=cache_n or 0,
            )
            return out, wall
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                print(f"  [retry {attempt + 1}] HTTP error {e.code} after {time.time() - t0:.1f}s", file=sys.stderr, flush=True)
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"HTTP {e.code}: {e.read().decode(errors='ignore')[:300]}")
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            if attempt < retries - 1:
                print(f"  [retry {attempt + 1}] connection error after {time.time() - t0:.1f}s: {e!r}", file=sys.stderr, flush=True)
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"Không kết nối được tới OpenAI endpoint ({url}): {e!r}")
    raise RuntimeError("OpenAI call failed after retries")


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
    """Trả danh sách bounding box đáp án [x1, y1, x2, y2] để vẽ đối chiếu và chấm điểm.

    Ưu tiên khớp chính xác (exact normalized label) trước để tránh việc chuỗi con như
    "Alarm" khớp nhầm vào đáp án "Add alarm"; chỉ fallback sang bench.label_match khi
    không có phần tử nào khớp chính xác (vd "Mua với voucher" -> "Mua với voucher 63.500₫").
    """
    if case.get("accept_box"):
        return [list(map(int, b)) for b in case["accept_box"]]
    acc_norm = {bench.norm(a) for a in case.get("accept", []) if a}
    targets = [t for t in xml_els if bench.norm(t.get("text")) in acc_norm]
    if not targets:
        targets = [t for t in xml_els if bench.label_match(t.get("text"), case.get("accept", []))]
    if case.get("near_y") is not None and targets:
        best = min(abs(t["center"][1] - case["near_y"]) for t in targets)
        targets = [t for t in targets if abs(t["center"][1] - case["near_y"]) == best]
    return [list(map(int, t["bounds"])) for t in targets]


def parse_reply_index(reply: str) -> int | None:
    if not reply:
        return None
    m = re.search(r'"?(?:index|tapped_?[Ii]ndex|element_?[Ii]ndex|data-i|id)"?\s*:\s*\[?\s*"?\s*(-?\d+)', reply)
    if m:
        return int(m.group(1))
    m = re.search(r'data-i\s*=\s*"?(\d+)"?', reply)
    if m:
        return int(m.group(1))
    m = re.search(r'\{\s*"[^"]+"\s*:\s*"?\s*(-?\d+)', reply)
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
        tap_path = wire_path.parent / "tap_boxes.json"  # data-i -> tap box (icon folded into its text label)
        if tap_path.exists():
            tap = json.loads(tap_path.read_text(encoding="utf-8"))
            for e in els:
                b = tap.get(str(e["index"]))
                if b:
                    e["bounds"] = b
                    e["center"] = [round((b[0] + b[2]) / 2), round((b[1] + b[3]) / 2)]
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
.insp-grid { display: grid; grid-template-columns: 0.85fr 1.6fr; gap: 16px; align-items: start; }
.screens-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.screens-2.three { grid-template-columns: 1fr 1fr 1fr; }
.cap-sub { font-weight: 400; font-size: 0.72rem; }
.frame-box { position: relative; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; background: #fff; cursor: zoom-in; transition: box-shadow 0.15s, border-color 0.15s; }
.frame-box:hover { border-color: var(--accent); box-shadow: 0 2px 10px rgba(31,86,201,0.16); }
.frame-box img, .frame-box svg { width: 100%; height: auto; display: block; }
.zoom-modal { position: fixed; inset: 0; z-index: 9999; background: rgba(15,23,42,0.82); backdrop-filter: blur(3px);
  display: none; flex-direction: column; align-items: center; justify-content: center; padding: 16px; }
.zoom-modal.open { display: flex; }
.zoom-bar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; background: #fff; padding: 8px 14px;
  border-radius: 10px; margin-bottom: 10px; box-shadow: 0 6px 24px rgba(0,0,0,0.28); max-width: 96vw; }
.zoom-bar .z-title { font-weight: 700; margin-right: 8px; color: var(--ink); }
.zoom-stage { max-width: 95vw; max-height: 84vh; overflow: auto; border-radius: 10px; background: #fff;
  box-shadow: 0 12px 36px rgba(0,0,0,0.4); padding: 4px; }
.zoom-inner { position: relative; transform-origin: top left; }
.zoom-inner img, .zoom-inner svg { width: 100%; height: auto; display: block; }
.overlay-box { position: absolute; pointer-events: none; }
.overlay-box.tgt { border: 2px solid var(--mark); background: rgba(229, 72, 77, 0.10); }
.overlay-box.pick { border: 2px dashed var(--pick); background: rgba(31, 86, 201, 0.10); }
.overlay-box.hover { border: 2px solid #f59f00; background: rgba(245, 159, 0, 0.18); }
.els-table-wrap { max-height: 360px; overflow: auto; border: 1px solid var(--line); border-radius: 8px; }
.els-table-wrap tr.clickable-row:hover { background: var(--accent-soft); cursor: pointer; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(560px, 1fr)); gap: 14px; }
.card { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 12px; display: grid; gap: 10px; }
.card-top { display: grid; grid-template-columns: 290px minmax(0, 1fr); gap: 12px; align-items: start; }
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
.goal-box { background: var(--accent-soft); border: 1px solid var(--accent); border-radius: 10px; padding: 12px 14px; display: grid; gap: 6px; }
.goal-box .row { font-size: 0.88rem; }
.goal-box b.lbl { color: var(--accent); }
.notes-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; }
.note-card { background: var(--bg); border: 1px solid var(--line); border-radius: 8px; padding: 12px 14px; display: grid; gap: 6px; align-content: start; font-size: 0.85rem; }
.note-card h3 { font-size: 0.84rem; color: var(--accent); text-transform: uppercase; letter-spacing: 0.03em; }
.note-card ul { margin: 0; padding-left: 1.15rem; display: grid; gap: 4px; }
.acc-wrap { display: inline-flex; align-items: center; gap: 8px; justify-content: flex-end; }
.acc-bar { width: 72px; height: 8px; background: var(--line); border-radius: 4px; overflow: hidden; display: inline-block; }
.acc-bar i { display: block; height: 100%; background: var(--accent); }
.acc-bar i.good { background: var(--ok); }
.acc-bar i.mid { background: #e67700; }
.exec-summary { background: #f8fafc; border: 1px solid var(--line); border-left: 4px solid var(--accent); border-radius: 8px; padding: 12px 14px; display: grid; gap: 6px; font-size: 0.9rem; }
.exec-summary ul { margin: 0; padding-left: 1.2rem; display: grid; gap: 5px; }
tr.highlight-row td { background: #f0fdf4; }
.why { background: #fff5f5; border: 1px solid #ffc9c9; border-radius: 6px; padding: 7px 9px; font-size: 0.82rem; line-height: 1.45; }
.frame-pair { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.frame-pair .frame-cap { font-size: 0.7rem; color: var(--muted); }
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
    artemis_results: list[dict] | None = None,
    mode_stores: dict[str, dict] | None = None,
    mode_titles: dict[str, tuple[str, str]] | None = None,
    extra_html: str = "",
    case_notes: dict[str, str] | None = None,
    mode_prep: dict[str, dict[str, float]] | None = None,
) -> None:
    """Tạo báo cáo HTML tự chứa hiển thị kết quả test + Inspector payload gửi lên AI.

    mode_stores: thêm nhiều bản SVG (mode -> screen_store riêng, mỗi bản có SVG + data-i riêng).
    mode_titles: tên hiển thị của mode; extra_html: chèn sau mục 1; case_notes: ghi chú theo id ca.
    mode_prep: thời gian CPU ảnh → SVG theo từng bản (mode -> {screen: giây}); thiếu thì dùng evidence/timing.json
    (một số chung cho mọi bản).
    """
    mode_stores = mode_stores or {}
    mode_prep = mode_prep or {}
    case_notes = case_notes or {}

    def is_wire(m: str) -> bool:
        return m in ("wire_full", "wire_trim") or m in mode_stores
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
        for m, ms in mode_stores.items():
            if sid in ms:
                screens_js[sid].setdefault("variants", {})[m] = dict(
                    wire_svg_html=scope_classes(ms[sid].get("wire_display", ms[sid]["wire_full"]), key + re.sub(r"\W", "_", m) + "_w"),
                    els=ms[sid]["els"],
                    sent_svg_html=(scope_classes(ms[sid]["sent_display"], key + re.sub(r"\W", "_", m) + "_s")
                                   if ms[sid].get("sent_display") else ""))

    artemis_modes: list[str] = []
    artemis_map: dict[tuple[str, str], dict] = {}
    if artemis_results:
        for r in artemis_results:
            m = r["mode"]
            if m not in artemis_modes:
                artemis_modes.append(m)
            artemis_map[(r["step"], m)] = r
    all_modes = list(modes) + [m for m in artemis_modes if m not in modes]

    # Index kết quả theo (step, mode)
    res_map = {(r["step"], r["mode"]): r for r in results}
    art_img_cache: dict[tuple[str, str], int] = {}
    rows_js: list[dict] = []
    seq = 0
    for c in cases:
        if c["screen"] not in screen_store:
            continue
        seq += 1
        s = screen_store[c["screen"]]
        xml_els = bench.listing("list_compact", c)[1]
        tboxes = target_boxes_for_case(c, xml_els)
        for m in all_modes:
            if is_wire(m):
                s_m = mode_stores[m][c["screen"]] if m in mode_stores else s
                svg_txt = s_m["wire_trim"] if m in mode_stores else s[m]
                prompt_txt = build_prompt(svg_txt, c["instr"])
                payload_bytes = len(svg_txt.encode("utf-8"))
                img_bytes = 0
                r = res_map.get((c["id"], m), {})
                if "ok" in r:
                    g = grade_wire_reply(r.get("reply", ""), s_m["els"], c, tboxes)
                    r = {**r, **g}
                pbox = r.get("picked_box")
                pcenter = r.get("picked_center")
            else:
                list_txt, art_els = bench.listing(m, c)
                prompt_txt = bench.decide_prompt(list_txt, c["instr"], mode=m)
                ckey = (c["screen"], m)
                if ckey not in art_img_cache:
                    kind = bench.IMAGE_MODES.get(m)
                    unlabeled = [e for e in art_els if not e.get("text")]
                    b64_img = (
                        bench.som_image_v2(c["img"], unlabeled) if kind == "somU2"
                        else bench.som_image(c["img"], unlabeled) if kind == "somU"
                        else bench.som_image(c["img"], art_els) if kind == "som"
                        else ""
                    )
                    art_img_cache[ckey] = len(base64.b64decode(b64_img)) if b64_img else 0
                img_bytes = art_img_cache[ckey]
                payload_bytes = len(list_txt.encode("utf-8")) + img_bytes
                r = artemis_map.get((c["id"], m), {})
                picked_el = next((e for e in art_els if e.get("index") == r.get("idx")), None) if "idx" in r else None
                pbox = list(map(int, picked_el["bounds"])) if picked_el else None
                pcenter = list(map(int, picked_el["center"])) if picked_el else None
            rows_js.append(dict(
                seq=seq,
                id=c["id"],
                screen=c["screen"],
                mode=m,
                tags=c["tags"],
                instr=c["instr"],
                accept=c["accept"],
                target_boxes=tboxes,
                svg_bytes=payload_bytes,
                img_bytes=img_bytes,
                prompt_chars=len(prompt_txt),
                est_tokens=max(1, len(prompt_txt) // 3),
                prompt=prompt_txt,
                status=("ok" if r.get("ok") else "bad") if "ok" in r else "pending",
                idx=r.get("idx"),
                picked=r.get("picked", ""),
                picked_box=pbox,
                picked_center=pcenter,
                reply=r.get("reply", ""),
                wall=r.get("wall"),
                prefill=r.get("prefill"),
                gen=r.get("gen"),
                in_tok=r.get("in_tok"),
                out_tok=r.get("out_tok"),
                ocr_s=(r.get("ocr_ms", 0) / 1000.0) if "ocr_ms" in r else None,
                note=case_notes.get(c["id"], "") if (r.get("ok") is False and m == all_modes[0]) else "",
            ))

    # Đọc thời gian tiền xử lý CPU từ report/evidence/timing.json (nếu có)
    timing_path = HERE / "report" / "evidence" / "timing.json"
    wire_prep_by_screen: dict[str, float] = {}
    wire_ocr_by_screen: dict[str, float] = {}
    wire_shape_by_screen: dict[str, float] = {}
    wire_all_58_totals: list[float] = []
    if timing_path.exists():
        try:
            tdata = json.loads(timing_path.read_text(encoding="utf-8"))
            for sid, info in tdata.get("per_screen", {}).items():
                if isinstance(info, dict) and "wire" in info and "total" in info["wire"]:
                    wire_prep_by_screen[sid] = float(info["wire"]["total"])
                    wire_ocr_by_screen[sid] = float(info["wire"].get("ocr", 0.0))
                    wire_shape_by_screen[sid] = float(info["wire"].get("shapes", 0.0))
                    wire_all_58_totals.append(float(info["wire"]["total"]))
        except Exception:
            pass

    def _cpu_stat_row(name: str, vals: list[float], note: str = "") -> str:
        if not vals:
            return ""
        sv = sorted(vals)
        mn = sv[0]
        med = statistics.median(sv)
        avg = sum(sv) / len(sv)
        p90 = sv[int(0.9 * (len(sv) - 1))]
        mx = sv[-1]
        return (
            f"<tr><td><b>{html.escape(name)}</b>"
            + (f"<br><span style='color:var(--muted);font-size:0.78rem'>{html.escape(note)}</span>" if note else "")
            + f"</td><td class='num'>{len(sv)}</td>"
            f"<td class='num'>{mn:.2f} s</td><td class='num'>{med:.2f} s</td>"
            f"<td class='num'>{avg:.2f} s</td><td class='num'>{p90:.2f} s</td><td class='num'>{mx:.2f} s</td></tr>"
        )

    gap_38_ocr: list[float] = []
    seen_gap: set[str] = set()
    for x in rows_js:
        if x["mode"] == "gapfill_somU2" and x["screen"] not in seen_gap and x.get("ocr_s") is not None:
            seen_gap.add(x["screen"])
            gap_38_ocr.append(float(x["ocr_s"]))

    prep_table_rows = "".join([
        _cpu_stat_row(
            "Ảnh → Wireframe SVG (38 màn test)",
            [wire_prep_by_screen[s] for s in used_screens if s in wire_prep_by_screen],
            "Tổng trên CPU (timing.json), dùng cho wire_full & wire_trim",
        ),
        _cpu_stat_row(
            "  ↳ Trong đó: OCR (RapidOCR + VietOCR)",
            [wire_ocr_by_screen[s] for s in used_screens if s in wire_ocr_by_screen],
        ),
        _cpu_stat_row(
            "  ↳ Trong đó: Hình học + Vẽ SVG",
            [wire_shape_by_screen[s] for s in used_screens if s in wire_shape_by_screen],
        ),
        _cpu_stat_row(
            "Ảnh → Wireframe SVG (58 màn đầy đủ)",
            wire_all_58_totals,
            "Bao gồm cả 20 màn lớn n01..n20 trong bao_cao_img_to_svg.html",
        ),
        _cpu_stat_row(
            "gapfill_somU2 (OCR + dò icon OpenCV)",
            gap_38_ocr,
            "Chạy trên CPU để vá các phần tử thiếu trong cây XML",
        ),
        _cpu_stat_row(
            "compact_somU (chỉ đọc XML có sẵn)",
            [0.0] * len(used_screens),
            "Không chạy OCR; chỉ định dạng cây Accessibility XML + vẽ khung đỏ",
        ),
    ])

    for x in rows_js:
        if x["mode"] in mode_prep:
            x["prep_s"] = mode_prep[x["mode"]].get(x["screen"])
        elif is_wire(x["mode"]):
            x["prep_s"] = wire_prep_by_screen.get(x["screen"])
        elif x["mode"] == "compact_somU":
            x["prep_s"] = 0.0
        else:
            x["prep_s"] = x.get("ocr_s")

    # Tổng hợp bảng thống kê theo mode & tag
    summary_rows = []
    all_tags = sorted({t for c in cases if c["screen"] in screen_store for t in c["tags"]})
    for m in all_modes:
        mr = [x for x in rows_js if x["mode"] == m]
        ran = [x for x in mr if x["status"] in ("ok", "bad")]
        ok_cnt = sum(1 for x in ran if x["status"] == "ok")
        walls = sorted(x["wall"] for x in ran if x["wall"] is not None)
        # Lấy lượt đầu tiên gặp mỗi màn hình (không có KV prefix cache)
        seen_scr: set[str] = set()
        cold_walls: list[float] = []
        cold_prefills: list[float] = []
        for x in ran:
            if x["screen"] not in seen_scr and x["wall"] is not None:
                seen_scr.add(x["screen"])
                cold_walls.append(x["wall"])
                if x.get("prefill") is not None:
                    cold_prefills.append(x["prefill"])
        prefills = [x["prefill"] for x in ran if x.get("prefill") is not None]
        gens = [x["gen"] for x in ran if x.get("gen") is not None]
        toks = [x["in_tok"] for x in ran if x["in_tok"]]
        out_toks = [x["out_tok"] for x in ran if x.get("out_tok")]
        if m in mode_prep:
            prep_vals = [mode_prep[m][s] for s in used_screens if s in mode_prep[m]]
        elif is_wire(m):
            prep_vals = [wire_prep_by_screen[s] for s in used_screens if s in wire_prep_by_screen]
        elif m == "compact_somU":
            prep_vals = [0.0]
        else:
            prep_vals = [x["ocr_s"] for x in ran if x.get("ocr_s") is not None]
        prep_med = round(statistics.median(prep_vals), 2) if prep_vals else None
        cold_med = round(statistics.median(cold_walls), 2) if cold_walls else None
        cold_pre_med = round(statistics.median(cold_prefills), 2) if cold_prefills else None
        e2e_med = round(prep_med + cold_med, 2) if (prep_med is not None and cold_med is not None) else None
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
            out_tok_med=int(statistics.median(out_toks)) if out_toks else None,
            prep_med=prep_med,
            cold_wall_med=cold_med,
            cold_prefill_med=cold_pre_med,
            e2e_med=e2e_med,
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

    mode_desc = {
        "wire_full": ("Wireframe SVG gốc (chỉ gửi code)", "Không ảnh, không XML"),
        "wire_trim": ("Wireframe SVG rút gọn (chỉ gửi code)", "Bỏ phần thừa, không ảnh, không XML"),
        "compact_somU": ("XML rút gọn + Ảnh thật", "Ảnh thật 768px khoanh đỏ nút không nhãn"),
        "gapfill_somU2": ("ARTEMIS hiện tại (XML + OCR + Ảnh thật)", "Đầy đủ nhất: XML + vá OCR/icon + ảnh 768px"),
    }

    mode_desc.update(mode_titles or {})
    mode_nums = {m: i + 1 for i, m in enumerate(all_modes)}
    mode_labels = {m: f"[{mode_nums[m]}] {mode_desc.get(m, (m, ''))[0]}" for m in all_modes}
    mode_tips = {m: f"{m} · {mode_desc.get(m, (m, ''))[1]}".strip(" ·") for m in all_modes}

    def _fmt_row(s: dict) -> str:
        acc_str = f"{s['ok']}/{s['ran']} ({s['acc']:.1f}%)" if s["acc"] is not None else "<i>Chưa chạy</i>"
        in_tok_str = str(s["in_tok_med"]) if s["in_tok_med"] is not None else f"~{s['est_tok_med']}"
        out_tok_str = str(s["out_tok_med"]) if s.get("out_tok_med") is not None else "—"
        prep_str = f"{s['prep_med']:.2f} s" if s.get("prep_med") is not None else "—"
        cold_str = f"{s['cold_wall_med']:.2f} s" if s.get("cold_wall_med") is not None else "—"
        cold_pre_str = f"{s['cold_prefill_med']:.2f} s" if s.get("cold_prefill_med") is not None else "—"
        e2e_str = f"<b>{s['e2e_med']:.2f} s</b>" if s.get("e2e_med") is not None else "—"
        wall_med = f"{s['wall_med']:.2f} s" if s["wall_med"] is not None else "—"
        wall_p90 = f"{s['wall_p90']:.2f} s" if s["wall_p90"] is not None else "—"
        prefill_s = f"{s['prefill_med']:.2f} s" if s["prefill_med"] is not None else "—"
        gen_s = f"{s['gen_med']:.2f} s" if s["gen_med"] is not None else "—"
        tot_s = f"{s['wall_total']:.1f} s" if s["wall_total"] is not None else "—"
        lbl = mode_labels.get(s["mode"], s["mode"])
        return (
            f"<tr>"
            f"<td><b>{html.escape(lbl)}</b> <span style='color:var(--muted)'>(<code>{html.escape(s['mode'])}</code>)</span></td>"
            f"<td class='num'>{s['ran']}/{s['total']}</td>"
            f"<td class='num'>{acc_str}</td>"
            f"<td class='num'>{s['kb_med']:.2f} KB</td>"
            f"<td class='num'>{s['kb_max']:.2f} KB</td>"
            f"<td class='num'>{in_tok_str}</td>"
            f"<td class='num'>{out_tok_str}</td>"
            f"<td class='num'>{prep_str}</td>"
            f"<td class='num'>{cold_str}</td>"
            f"<td class='num'>{e2e_str}</td>"
            f"<td class='num'>{cold_pre_str}</td>"
            f"<td class='num'>{wall_med}</td>"
            f"<td class='num'>{wall_p90}</td>"
            f"<td class='num'>{prefill_s}</td>"
            f"<td class='num'>{gen_s}</td>"
            f"<td class='num'>{tot_s}</td>"
            f"</tr>"
        )

    summary_table_html = "".join(_fmt_row(s) for s in summary_rows)

    def _fmt_exec_row(s: dict) -> str:
        title, sub = mode_desc.get(s["mode"], (s["mode"], ""))
        num_prefix = f"[{mode_nums[s['mode']]}] " if s["mode"] in mode_nums else ""
        acc_val = s["acc"] or 0.0
        bar_cls = "good" if acc_val >= 85 else "mid" if acc_val >= 55 else ""
        acc_cell = (
            f"<span class='acc-wrap'><b>{s['ok']}/{s['ran']} ({acc_val:.1f}%)</b>"
            f"<span class='acc-bar'><i class='{bar_cls}' style='width:{acc_val:.0f}%'></i></span></span>"
            if s["acc"] is not None else "<i>Chưa chạy</i>"
        )
        prep_s = f"{s['prep_med']:.2f} s" if s.get("prep_med") is not None else "—"
        ai_s = f"{s['cold_wall_med']:.2f} s" if s.get("cold_wall_med") is not None else "—"
        e2e_s = f"<b>{s['e2e_med']:.2f} s</b>" if s.get("e2e_med") is not None else "—"
        row_cls = " class='highlight-row'" if s["mode"] == "gapfill_somU2" else ""
        return (
            f"<tr{row_cls}>"
            f"<td><b>{html.escape(num_prefix + title)}</b><br><span style='color:var(--muted);font-size:0.78rem'><code>{html.escape(s['mode'])}</code> · {html.escape(sub)}</span></td>"
            f"<td class='num'>{acc_cell}</td>"
            f"<td class='num'>{s['kb_med']:.2f} KB</td>"
            f"<td class='num'>{prep_s}</td>"
            f"<td class='num'>{ai_s}</td>"
            f"<td class='num'>{e2e_s}</td>"
            f"</tr>"
        )

    exec_table_html = "".join(_fmt_exec_row(s) for s in summary_rows)

    by_mode = {s["mode"]: s for s in summary_rows}
    w_best = by_mode.get("wire_trim") or mode0
    g_best = by_mode.get("gapfill_somU2") or by_mode.get("compact_somU")
    kpi2_lbl = f"Độ chính xác ({g_best['mode']})" if g_best and g_best.get("acc") is not None else f"Độ chính xác ({w_best['mode']})"
    kpi2_val = f"{g_best['acc']:.1f}% ({g_best['ok']}/{g_best['ran']})" if g_best and g_best.get("acc") is not None else "Chờ chạy"
    kpi2_sub = f"Tổng TG: {g_best['e2e_med']:.2f}s/bước · {g_best['kb_med']:.1f} KB" if g_best and g_best.get("e2e_med") is not None else ""
    kpi3_val = f"{w_best['acc']:.1f}% ({w_best['ok']}/{w_best['ran']})" if w_best and w_best.get("acc") is not None else "Chờ chạy"
    kpi3_sub = f"Tổng TG: {w_best['e2e_med']:.2f}s/bước · {w_best['kb_med']:.2f} KB" if w_best and w_best.get("e2e_med") is not None else f"{w_best['kb_med']:.2f} KB"

    def _tag_acc(mode_name: str, tag_name: str) -> str:
        sub = [x for x in rows_js if x["mode"] == mode_name and tag_name in x["tags"] and x["status"] in ("ok", "bad")]
        if not sub:
            return "—"
        okc = sum(1 for x in sub if x["status"] == "ok")
        return f"{okc * 100 // len(sub)}% ({okc}/{len(sub)})"

    model_disp = "Qwen 8B" if "8b" in model_name.lower() else re.sub(r"\.gguf(:.*)?$", "", model_name)
    exec_takeaways = ""
    if any_ran and g_best and w_best and g_best.get("acc") is not None and w_best.get("acc") is not None:
        ratio_kb = round(g_best["kb_med"] / max(0.1, w_best["kb_med"]), 1)
        dt_e2e = round((g_best["e2e_med"] or 0) - (w_best["e2e_med"] or 0), 2)
        verdict = (
            f"vượt hoặc ngang <code>{html.escape(g_best['mode'])}</code>"
            if w_best["acc"] >= g_best["acc"]
            else f"thấp hơn {g_best['acc'] - w_best['acc']:.1f} điểm, nhưng <code>{html.escape(g_best['mode'])}</code> cần cây XML của điện thoại nên không dùng được khi chỉ có ảnh"
        )
        speed_cmp = (
            f"nhanh hơn <b>{dt_e2e:.2f} s/bước</b>"
            if dt_e2e >= 0
            else f"chậm hơn <b>{abs(dt_e2e):.2f} s/bước</b>"
        )
        exec_takeaways = f"""<div class="exec-summary">
          <b>Kết luận ngắn để báo cáo sếp:</b>
          <ul>
            <li><b>Độ chính xác ({html.escape(model_disp)}):</b> Gửi mỗi code SVG (<code>{html.escape(w_best['mode'])}</code>) hiện đạt <b>{w_best['acc']:.1f}%</b>, so với cách ARTEMIS đang dùng (<code>{html.escape(g_best['mode'])}</code>, cần XML + ảnh) là <b>{g_best['acc']:.1f}%</b> → {verdict}.</li>
            <li><b>Lợi thế &amp; đánh đổi:</b> Wireframe SVG nhẹ băng thông hơn <b>~{ratio_kb}×</b> (<b>{w_best['kb_med']:.2f} KB</b> vs <b>{g_best['kb_med']:.2f} KB</b>) và {speed_cmp} (<b>{w_best['e2e_med']:.2f} s</b> vs <b>{g_best['e2e_med']:.2f} s</b>), nhưng mất thông tin hình ảnh.</li>
            <li><b>Phân tích theo nhóm:</b> Ở nút có chữ (<code>labeled</code>) SVG đạt <b>{_tag_acc(w_best['mode'], 'labeled')}</b>, còn ở <b>icon không chữ</b> SVG đạt <b>{_tag_acc(w_best['mode'], 'icon')}</b> so với <b>{_tag_acc(g_best['mode'], 'icon')}</b> của ARTEMIS. Ở ca thiếu XML (<code>not_in_tree</code>), SVG đạt <b>{_tag_acc(w_best['mode'], 'not_in_tree')}</b> còn XML thuần (<code>compact_somU</code>) là <b>{_tag_acc('compact_somU', 'not_in_tree')}</b>.</li>
          </ul>
        </div>"""

    tag_table_html = ""
    if any_ran:
        hdr = "<tr><th>Mode</th>" + "".join(f"<th class='num'>{html.escape(t)}</th>" for t in all_tags) + "</tr>"
        bdy = []
        for m in all_modes:
            cells = []
            for t in all_tags:
                sub = [x for x in rows_js if x["mode"] == m and t in x["tags"] and x["status"] in ("ok", "bad")]
                if not sub:
                    cells.append("<td class='num'>—</td>")
                else:
                    okc = sum(1 for x in sub if x["status"] == "ok")
                    cells.append(f"<td class='num'>{okc}/{len(sub)} ({okc * 100 // len(sub)}%)</td>")
            bdy.append(f"<tr><td><b>{html.escape(mode_labels.get(m, m))}</b></td>{''.join(cells)}</tr>")
        tag_table_html = f"<div class='panel'><h2>3. Độ chính xác theo nhóm Tag</h2><div style='overflow:auto'><table>{hdr}{''.join(bdy)}</table></div></div>"

    payload_json_str = json.dumps(dict(
        system_prompt=SYSTEM_PROMPT,
        wire_legend=WIRE_LEGEND,
        screens=screens_js,
        rows=rows_js,
        tags=all_tags,
        modes=all_modes,
        mode_labels=mode_labels,
        mode_tips=mode_tips,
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
<title>Báo cáo Test {html.escape(model_disp)} trên Wireframe SVG (Text-only)</title>
<style>{REPORT_CSS}</style>
</head>
<body>
<header class="hero">
  <div class="inner">
    <h1>Đánh giá {html.escape(model_disp)} đọc Wireframe SVG (chỉ gửi code, không gửi ảnh)</h1>
    <p>Script: <code>benchmarks/img_to_svg/test_wire_llm.py</code> · Bộ test: <code>benchmarks/payload_grounding/cases.jsonl</code> · Model: <code>{html.escape(model_name)}</code></p>
  </div>
</header>

<main class="wrap">
  <div class="{banner_cls}">{banner_msg}</div>

  <section class="kpis">
    <div class="kpi"><div class="lbl">Bộ kiểm thử</div><div class="val">{total_cases} câu / {len(used_screens)} màn</div><div class="sub">Chạy trên model {html.escape(model_name)}</div></div>
    <div class="kpi"><div class="lbl">{html.escape(kpi2_lbl)}</div><div class="val">{kpi2_val}</div><div class="sub">{kpi2_sub}</div></div>
    <div class="kpi"><div class="lbl">Wireframe SVG ({html.escape(w_best['mode'])})</div><div class="val">{kpi3_val}</div><div class="sub">{kpi3_sub}</div></div>
    <div class="kpi"><div class="lbl">So tốc độ thực tế / bước</div><div class="val">{w_best.get('e2e_med', 0):.2f}s vs {g_best.get('e2e_med', 0):.2f}s</div><div class="sub">Đã tính CPU xử lý ảnh + GPU AI</div></div>
  </section>

  <section class="panel">
    <h2>1. Tóm tắt so sánh (Tổng quan cho báo cáo)</h2>
    <div style="overflow:auto">
      <table>
        <thead><tr><th>Phương pháp</th><th class="num">Độ chính xác</th><th class="num">Dung lượng gửi</th><th class="num">Chuẩn bị ảnh (CPU)</th><th class="num">AI trả lời (GPU)</th><th class="num">Tổng TG / bước</th></tr></thead>
        <tbody>{exec_table_html}</tbody>
      </table>
    </div>
    {exec_takeaways}
    <details>
      <summary>Xem thông số kỹ thuật chi tiết cho Dev (Token, Prefill/Gen, Min/Max CPU, KV Cache)</summary>
      <div style="display:grid;gap:14px;margin-top:12px">
        <div style="overflow:auto">
          <table>
            <thead><tr><th>Mode</th><th class="num">Đã chạy</th><th class="num">Đúng (OK)</th><th class="num">Payload med</th><th class="num">Max</th><th class="num">Token vào</th><th class="num">Token ra</th><th class="num">Tiền xử lý CPU</th><th class="num">Wall (no-cache)</th><th class="num">Tổng E2E</th><th class="num">Prefill (no-cache)</th><th class="num">Wall med</th><th class="num">Wall p90</th><th class="num">Prefill med</th><th class="num">Gen med</th><th class="num">Tổng TG AI (batch)</th></tr></thead>
            <tbody>{summary_table_html}</tbody>
          </table>
        </div>
        <h3>Chi tiết thời gian Tiền xử lý CPU (Ảnh → Wireframe SVG vs OCR của gapfill_somU2)</h3>
        <div style="overflow:auto">
          <table>
            <thead><tr><th>Bước tiền xử lý (CPU)</th><th class="num">Số màn</th><th class="num">Min</th><th class="num">Trung vị (Med)</th><th class="num">Trung bình (Avg)</th><th class="num">P90</th><th class="num">Max</th></tr></thead>
            <tbody>{prep_table_rows}</tbody>
          </table>
        </div>
        <div class="notes-grid">
          <div class="note-card">
            <h3>Wireframe SVG (chỉ gửi code, KHÔNG gửi ảnh)</h3>
            <ul>
              <li><b><code>wire_full</code>:</b> Gửi nguyên bản file <code>screen_wire.svg</code> (nền trắng, nét đen/xám, chữ, icon path, <code>data-i</code>).</li>
              <li><b><code>wire_trim</code>:</b> Rút gọn nhẹ chuỗi SVG trước khi gửi (bỏ <code>textLength</code>, <code>lengthAdjust</code>, <code>status-bar</code>, nền trắng gốc) — giảm ~15% token, giữ nguyên 100% góc cạnh &amp; tọa độ.</li>
            </ul>
          </div>
          <div class="note-card">
            <h3>Cách ARTEMIS hiện tại (XML + OCR + Ảnh thật)</h3>
            <ul>
              <li><b><code>compact_somU</code>:</b> Gửi danh sách phần tử rút gọn từ cây Accessibility XML + <b>ảnh thật 768px</b> (chỉ khoanh đỏ &amp; đánh số <code>[index]</code> lên các nút <i>không có chữ</i> = <i>Set-of-Marks Unlabeled</i>).</li>
              <li><b><code>gapfill_somU2</code>:</b> Giữ danh sách XML rút gọn, <b>vá thêm (gap-fill)</b> các dòng chữ từ <b>OCR</b> (<code>ocr "..."</code>) và <b>icon</b> ngoài cây XML (<code>(icon) near "..."</code>), kèm ảnh thật 768px khoanh đỏ tối ưu (<code>som_image_v2</code>).</li>
            </ul>
          </div>
          <div class="note-card">
            <h3>Vì sao cần đoạn chú giải quy ước SVG?</h3>
            <ul>
              <li>Các ký hiệu trong <code>screen_wire.svg</code> là quy ước riêng của <code>wireframe.py</code>: <code>w1/w2</code> đen = nút bấm, <code>w3</code> (<code>#d0d0d0</code>) = khung chứa, <code>#e6e6e6</code> = đang chọn, nét đứt/<code>#9e9e9e</code> = disabled.</li>
              <li>Nhắc AI chọn <code>data-i="N"</code> của thẻ cha khi chữ/icon con không mang <code>data-i</code> (~130 token chú giải).</li>
              <li><b>Chấm điểm &amp; khung đỏ:</b> Ưu tiên khớp nhãn chính xác (<i>exact</i>) trước khi fallback chuỗi con, tránh việc nhãn <code>"Alarm"</code> khớp nhầm vào đáp án <code>"Add alarm"</code>.</li>
            </ul>
          </div>
          <div class="note-card">
            <h3>Giải thích các cột kỹ thuật</h3>
            <ul>
              <li><b>Token vào / Token ra:</b> Số token thật Ollama xử lý (<code>prompt_eval_count</code>, đã gồm vision tokens nếu có ảnh) và sinh ra (<code>eval_count</code>, ~8 token JSON).</li>
              <li><b>Wall (no-cache) &amp; Tổng E2E:</b> Thời gian hỏi AI ở lần đầu gặp mỗi màn hình (38 màn không KV cache) và tổng <code>Tiền xử lý CPU + Wall (no-cache)</code> cho 1 bước thực tế.</li>
              <li><b>Prefill / Gen:</b> <code>Prefill</code> = thời gian GPU đọc dữ liệu đầu vào; <code>Gen</code> = thời gian GPU sinh ~8 token đáp án (~0.21–0.22s).</li>
              <li><b>KV Prefix Cache:</b> <code>Prefill med</code> (<code>0.08 s</code>) &amp; <code>Tổng TG AI (batch)</code> của <code>wire_*</code> thấp là do 72/110 lượt trùng màn hình dùng lại KV cache (còn <code>bench.py</code> phá cache mỗi lượt).</li>
            </ul>
          </div>
        </div>
      </div>
    </details>
  </section>

  {extra_html}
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
        <div class="goal-box" id="inspGoalBox"></div>
        <h3>Toàn bộ System + User Prompt gửi lên AI</h3>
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
        <div class="screens-2" id="inspScreens">
          <div>
            <div id="inspRealCap" style="font-size:0.8rem;font-weight:600;color:var(--muted);margin-bottom:4px">Ảnh thật (AI KHÔNG được xem)</div>
            <div class="frame-box" id="inspRealBox"><img id="inspRealImg" alt="screen"><div id="inspRealOverlays"></div></div>
          </div>
          <div>
            <div style="font-size:0.8rem;font-weight:600;color:var(--muted);margin-bottom:4px">SVG gốc (vẽ đầy đủ nét icon)</div>
            <div class="frame-box" id="inspWireBox"><div id="inspWireSvg"></div><div id="inspWireOverlays"></div></div>
          </div>
          <div id="inspSentCol">
            <div style="font-size:0.8rem;font-weight:600;color:var(--muted);margin-bottom:4px">SVG gửi AI (bản đang chọn) <span class="cap-sub">chữ xanh = tên icon <code>data-icon</code> trong SVG</span></div>
            <div class="frame-box" id="inspSentBox"><div id="inspSentSvg"></div><div id="inspSentOverlays"></div></div>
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

<div class="zoom-modal" id="zoomModal" aria-hidden="true">
  <div class="zoom-bar" id="zoomBar">
    <span class="z-title" id="zoomTitle">Xem phóng to</span>
    <button type="button" id="zOut">−</button>
    <button type="button" class="chip-btn" data-zw="420">100%</button>
    <button type="button" class="chip-btn" data-zw="640">150%</button>
    <button type="button" class="chip-btn" data-zw="900">200%</button>
    <button type="button" id="zIn">+</button>
    <span class="badge accent" id="zPct">150%</span>
    <button type="button" id="zClose" style="margin-left:8px">Đóng (Esc)</button>
  </div>
  <div class="zoom-stage" id="zoomStage">
    <div class="zoom-inner" id="zoomInner"></div>
  </div>
</div>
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
function sv(scr, r) {{ return (scr.variants && scr.variants[r.mode]) || scr; }}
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

function modeLabel(m) {{ return (DATA.mode_labels && DATA.mode_labels[m]) || m; }}
function modeTip(m) {{ return (DATA.mode_tips && DATA.mode_tips[m]) || m; }}

function renderModePills(containerId, current, onPick) {{
  const el = document.getElementById(containerId);
  el.innerHTML = DATA.modes.map(m =>
    `<button type="button" class="chip-btn ${{m === current ? "active" : ""}}" data-m="${{esc(m)}}" title="${{esc(modeTip(m))}}">${{esc(modeLabel(m))}}</button>`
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
  const prepTxt = row.prep_s != null ? ` · CPU tiền xử lý ${{row.prep_s.toFixed(2)}}s` : "";
  const timingTxt = row.wall != null
    ? ` · ⏱ AI ${{row.wall.toFixed(2)}}s (prefill ${{row.prefill?.toFixed(2) ?? "?"}}s, gen ${{row.gen?.toFixed(2) ?? "?"}}s)${{prepTxt}}`
    : prepTxt;
  const sizeTxt = row.img_bytes
    ? `${{(row.svg_bytes/1024).toFixed(2)}} KB (text ${{((row.svg_bytes - row.img_bytes)/1024).toFixed(2)}} + ảnh JPEG ${{(row.img_bytes/1024).toFixed(2)}})`
    : `${{(row.svg_bytes/1024).toFixed(2)}} KB SVG`;
  document.getElementById("inspStats").textContent =
    `${{sizeTxt}} · ${{row.prompt_chars}} ký tự · in=${{row.in_tok ?? ("~" + row.est_tokens)}} out=${{row.out_tok ?? "?"}} tok · ${{sv(scr,row).els.length}} nút data-i${{timingTxt}}`;
  const ansTxt = row.accept && row.accept.length ? esc(row.accept.join(" / ")) : `accept_box (${{(row.target_boxes||[]).length}} vùng)`;
  const stPill = row.status === "ok" ? '<span class="badge ok">OK</span>'
               : row.status === "bad" ? '<span class="badge bad">BAD</span>'
               : '<span class="badge pend">Chưa chạy</span>';
  const aiRes = row.status === "pending"
    ? "Chưa chạy"
    : `${{stPill}} chọn <b>#${{row.idx}}</b> ${{row.picked_center ? `@(${{row.picked_center.join(", ")}})` : ""}} · <code>${{esc(row.reply)}}</code>`;
  document.getElementById("inspGoalBox").innerHTML = `
    <div class="row" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
      <b class="lbl">Mã Test Case:</b>
      <code style="font-size:0.95rem;font-weight:700;padding:2px 8px;background:#fff;border:1px solid var(--accent);border-radius:6px;user-select:all">${{esc(row.id)}}</code>
      <span style="color:var(--muted);font-size:0.82rem">(màn: <code>${{esc(row.screen)}}</code>)</span>
      <button type="button" class="chip-btn" id="btnCopyCaseId" style="margin-left:auto">📋 Copy mã case</button>
    </div>
    <div class="row"><b class="lbl">Yêu cầu AI chọn (Instruction):</b> ${{esc(row.instr)}}</div>
    <div class="row"><b class="lbl">Đáp án đúng (Ground truth):</b> <code>${{ansTxt}}</code></div>
    <div class="row"><b class="lbl">AI trả lời (${{esc(modeLabel(row.mode))}} · <code>${{esc(row.mode)}}</code>):</b> ${{aiRes}}</div>
    ${{row.note ? `<div class="why">${{row.note}}</div>` : ""}}
  `;
  const copyIdBtn = document.getElementById("btnCopyCaseId");
  if (copyIdBtn) copyIdBtn.onclick = async () => {{
    try {{
      await navigator.clipboard.writeText(row.id);
      copyIdBtn.textContent = "✓ Đã copy: " + row.id;
    }} catch {{
      copyIdBtn.textContent = row.id;
    }}
    setTimeout(() => {{ copyIdBtn.textContent = "📋 Copy mã case"; }}, 1400);
  }};
  const sysHdr = row.mode.startsWith("wire_") ? `[SYSTEM]\\n${{DATA.system_prompt}}\\n\\n` : "[CHẾ ĐỘ ARTEMIS: GỬI KÈM ẢNH THẬT + PROMPT BÊN DƯỚI]\\n\\n";
  document.getElementById("inspPrompt").textContent =
    `${{sysHdr}}[USER]\n${{row.prompt}}`;
  document.getElementById("inspRealCap").textContent = row.mode.startsWith("wire_")
    ? "Ảnh thật (AI KHÔNG được xem)"
    : "Ảnh thật (AI ĐƯỢC gửi kèm ảnh này)";
  document.getElementById("inspRealImg").src = scr.img;
  document.getElementById("inspWireSvg").innerHTML = sv(scr,row).wire_svg_html;
  const sentHtml = sv(scr,row).sent_svg_html || "";
  document.getElementById("inspSentCol").style.display = sentHtml ? "" : "none";
  document.getElementById("inspScreens").classList.toggle("three", !!sentHtml);
  document.getElementById("inspSentSvg").innerHTML = sentHtml;
  const ov = renderOverlays(row.target_boxes, row.picked_box, scr.w, scr.h, hoverBox);
  document.getElementById("inspRealOverlays").innerHTML = ov;
  document.getElementById("inspWireOverlays").innerHTML = ov;
  document.getElementById("inspSentOverlays").innerHTML = ov;

  const tbody = document.getElementById("inspElsBody");
  tbody.innerHTML = sv(scr,row).els.map(e => `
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
      document.getElementById("inspSentOverlays").innerHTML = hov;
    }});
    tr.addEventListener("mouseleave", () => {{
      const hov = renderOverlays(row.target_boxes, row.picked_box, scr.w, scr.h, null);
      document.getElementById("inspRealOverlays").innerHTML = hov;
      document.getElementById("inspWireOverlays").innerHTML = hov;
      document.getElementById("inspSentOverlays").innerHTML = hov;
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
    const prepPart = r.prep_s != null ? ` · CPU=${{r.prep_s.toFixed(2)}}s` : "";
    const timingLine = r.wall != null
      ? `⏱ AI <b>${{r.wall.toFixed(2)}}s</b> (prefill ${{r.prefill?.toFixed(2) ?? "?"}}s · gen ${{r.gen?.toFixed(2) ?? "?"}}s · in=${{r.in_tok ?? "?"}} · out=${{r.out_tok ?? "?"}})${{prepPart}}`
      : `⏱ Chờ đo khi chạy AI${{prepPart}}`;
    const aiInfo = r.status === "pending"
      ? `<div style="color:var(--muted);font-size:0.8rem">Sẵn sàng gửi: ${{(r.svg_bytes/1024).toFixed(2)}} KB (~${{r.est_tokens}} tok) · ${{sv(scr,r).els.length}} nút <code>data-i</code> · ${{timingLine}}</div>`
      : `<div style="font-size:0.8rem">AI chọn: <b>data-i=${{r.idx}}</b> ${{r.picked_center ? `@(${{r.picked_center.join(",")}})` : ""}} · <code>${{esc(r.reply)}}</code><br>${{timingLine}}</div>`;
    return `<article class="card">
      <div class="card-top">
        <div class="frame-pair"><div class="frame-box" title="SVG gửi AI">${{sv(scr,r).wire_svg_html}}${{ov}}</div>
        <div class="frame-box" title="Ảnh thật (AI không xem)"><img src="${{scr.img}}" style="width:100%;display:block">${{ov}}</div></div>
        <div class="card-meta">
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
            <b>${{r.seq}}. ${{esc(r.id)}}</b> <span class="badge accent">${{esc(r.screen)}}</span> ${{stBadge}}
            <button type="button" class="chip-btn btn-inspect-jump" data-cid="${{esc(r.id)}}" data-mode="${{esc(r.mode)}}">Xem ở Inspector ↑</button>
          </div>
          <div style="display:flex;gap:4px;flex-wrap:wrap">${{tags}}</div>
          <div style="font-size:0.86rem">${{esc(r.instr)}}</div>
          <div style="font-size:0.78rem;color:var(--muted)">Đáp án: ${{r.accept && r.accept.length ? esc(r.accept.join(" / ")) : "accept_box ("+r.target_boxes.length+")"}}</div>
          ${{aiInfo}}
          ${{r.note ? `<div class="why">${{r.note}}</div>` : ""}}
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

const zoomModal = document.getElementById("zoomModal");
const zoomInner = document.getElementById("zoomInner");
const zoomTitle = document.getElementById("zoomTitle");
const zoomStage = document.getElementById("zoomStage");
const zPct = document.getElementById("zPct");
let zoomWidth = 640;

function setZoomWidth(w) {{
  zoomWidth = Math.max(260, Math.min(1800, Math.round(w)));
  zoomInner.style.width = zoomWidth + "px";
  zPct.textContent = Math.round(zoomWidth * 100 / 420) + "%";
}}

function openZoom(boxEl, title) {{
  zoomInner.innerHTML = boxEl.innerHTML;
  zoomTitle.textContent = title || "Xem phóng to (lăn chuột để zoom)";
  setZoomWidth(Math.min(Math.round(window.innerWidth * 0.55), 680));
  zoomModal.classList.add("open");
  zoomModal.setAttribute("aria-hidden", "false");
  zoomStage.scrollTop = 0;
  zoomStage.scrollLeft = 0;
}}

function closeZoom() {{
  zoomModal.classList.remove("open");
  zoomModal.setAttribute("aria-hidden", "true");
  zoomInner.innerHTML = "";
}}

document.addEventListener("click", (e) => {{
  const box = e.target.closest(".frame-box");
  if (!box || zoomModal.contains(box)) return;
  let title = box.getAttribute("title") || "";
  if (!title && box.parentElement) {{
    const cap = box.parentElement.querySelector("div");
    if (cap && cap !== box) title = cap.textContent.trim();
  }}
  openZoom(box, title);
}});
document.getElementById("zIn").addEventListener("click", () => setZoomWidth(zoomWidth * 1.25));
document.getElementById("zOut").addEventListener("click", () => setZoomWidth(zoomWidth / 1.25));
document.getElementById("zClose").addEventListener("click", closeZoom);
for (const b of document.querySelectorAll("#zoomBar [data-zw]")) {{
  b.addEventListener("click", () => setZoomWidth(Number(b.dataset.zw)));
}}
zoomModal.addEventListener("click", (e) => {{
  if (e.target === zoomModal) closeZoom();
}});
zoomStage.addEventListener("wheel", (e) => {{
  if (e.ctrlKey || e.metaKey || e.shiftKey) {{
    e.preventDefault();
    setZoomWidth(zoomWidth * (e.deltaY < 0 ? 1.15 : 1 / 1.15));
  }}
}}, {{ passive: false }});
document.addEventListener("keydown", (e) => {{
  if (e.key === "Escape" && zoomModal.classList.contains("open")) closeZoom();
}});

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
    ap.add_argument("--ollama-url", "--base-url", dest="ollama_url", default="http://127.0.0.1:11435",
                    help="URL Ollama hoặc OpenAI-compatible /v1 (mặc định: http://127.0.0.1:11435)")
    ap.add_argument("--api-type", choices=("auto", "ollama", "openai"), default="auto",
                    help="Giao thức API: auto (tự nhận /v1 hoặc --api-key), ollama, hoặc openai")
    ap.add_argument("--api-key", default=os.environ.get("OPENAI_API_KEY", ""),
                    help="Bearer API key nếu dùng OpenAI-compatible endpoint")
    ap.add_argument("--model", default="qwen3-vl:8b-32k")
    ap.add_argument("--num-ctx", type=int, default=32768)
    ap.add_argument("--think", action="store_true", help="Bật thinking (mặc định tắt: think=false)")
    ap.add_argument("--cases", default=None, help="Lọc theo số thứ tự (1,2,3 hoặc 1-20) hay prefix/ID (case_00,hard_)")
    ap.add_argument("--steps", type=int, default=None, help="Chỉ chạy N case đầu")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    ap.add_argument("--artemis-results", type=Path,
                    default=ROOT / "benchmarks/payload_grounding/results/qwen3-vl-8b-wire110.jsonl",
                    help="File kết quả bench.py (compact_somU, gapfill_somU2...) để ghép bảng so sánh")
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
        use_openai = (
            args.api_type == "openai"
            or (args.api_type == "auto" and (bool(args.api_key) or args.ollama_url.rstrip("/").endswith("/v1")))
        )
        total_active = len(active_cases)
        for seq_i, c in enumerate(active_cases, 1):
            s = screen_store[c["screen"]]
            xml_els = bench.listing("list_compact", c)[1]
            tboxes = target_boxes_for_case(c, xml_els)
            for m in modes:
                if (c["id"], m) in done:
                    continue
                prompt = build_prompt(s[m], c["instr"])
                if use_openai:
                    body = build_openai_body(args.model, prompt, no_think=not args.think)
                    r, _ = call_openai_wire(args.ollama_url, body, api_key=args.api_key)
                else:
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

    artemis_results: list[dict] = []
    if args.artemis_results and args.artemis_results.exists():
        artemis_results = [json.loads(ln) for ln in args.artemis_results.read_text(encoding="utf-8").splitlines() if ln.strip()]

    build_html_report(
        cases=active_cases,
        screen_store=screen_store,
        results=results,
        modes=modes,
        model_name=args.model,
        ollama_url=args.ollama_url,
        dry_run=args.dry_run,
        out_html=args.report,
        artemis_results=artemis_results,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
