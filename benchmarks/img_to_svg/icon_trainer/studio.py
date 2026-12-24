"""Local Web UI to manage unknown icons, label with Gemini/Claude CLI, approve & train.

Run:
    uv run python benchmarks/img_to_svg/icon_trainer/studio.py --port 8765 --open

No MCP server and no extra web framework needed (uses Python's built-in ``http.server``).
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

TRAINER_DIR = Path(__file__).resolve().parent
IMG_TO_SVG_DIR = TRAINER_DIR.parent
if str(IMG_TO_SVG_DIR) not in sys.path:
    sys.path.insert(0, str(IMG_TO_SVG_DIR))

from artemis.vision.svg_convert.icon_trainer import cli_labeler
from artemis.vision.svg_convert.icon_trainer import library as lib

_job_lock = threading.Lock()
_job: dict[str, Any] = {"running": False, "kind": "", "done": 0, "total": 0, "message": "", "error": ""}


def _set_job(**kwargs: Any) -> None:
    with _job_lock:
        _job.update(kwargs)


def _get_job() -> dict[str, Any]:
    with _job_lock:
        return dict(_job)


def _start_batch_cli_job(icon_ids: list[str], backend: str, model: str, lib_dir: Path) -> bool:
    with _job_lock:
        if _job["running"]:
            return False
        _job.update(running=True, kind="cli_label", done=0, total=len(icon_ids),
                    message=f"Đang gọi {backend} cho {len(icon_ids)} icon...", error="")

    def _run():
        errs = []
        for idx, iid in enumerate(icon_ids, start=1):
            _set_job(done=idx - 1, message=f"Đang hỏi {backend} ({idx}/{len(icon_ids)}): {iid}")
            try:
                cli_labeler.label_icon_by_id(iid, backend=backend, model=model, lib_dir=lib_dir)
            except Exception as exc:
                errs.append(f"{iid}: {exc}")
        _set_job(
            running=False,
            done=len(icon_ids),
            message=f"Hoàn tất hỏi {backend} cho {len(icon_ids)} icon" + (f" ({len(errs)} lỗi)" if errs else "."),
            error=" | ".join(errs[:3]),
        )

    threading.Thread(target=_run, name="icon-studio-cli-batch", daemon=True).start()
    return True


def _start_scan_job(folder: str, limit: int, capture_all: bool, lib_dir: Path) -> bool:
    with _job_lock:
        if _job["running"]:
            return False
        _job.update(running=True, kind="scan", done=0, total=limit,
                    message=f"Đang quét ảnh trong {folder}...", error="")

    def _run():
        try:
            res = lib.scan_directory(folder, limit=limit, capture_all=capture_all, lib_dir=lib_dir)
            _set_job(
                running=False, done=res["scanned_screens"], total=res["scanned_screens"],
                message=f"Quét {res['scanned_screens']} màn hình: thêm {res['added']} icon mới ({res['duplicates']} trùng).",
                error="",
            )
        except Exception as exc:
            _set_job(running=False, message="Quét ảnh thất bại", error=str(exc))

    threading.Thread(target=_run, name="icon-studio-scan", daemon=True).start()
    return True


def _start_train_job(lib_dir: Path, epochs: int = 8) -> dict[str, Any]:
    exp = lib.export_for_cnn(lib_dir=lib_dir)
    if exp["count"] == 0:
        return {"started": False, "export": exp, "error": "Chưa có icon nào ở trạng thái đã duyệt để train."}
    train_script = IMG_TO_SVG_DIR / "train_icon_cnn.py"
    cmd = f"python {train_script} --extra-dir {exp['export_dir']} --epochs {epochs}"
    has_torch = False
    try:
        import torch  # noqa: F401
        has_torch = True
    except Exception:
        has_torch = False
    if not has_torch:
        return {
            "started": False,
            "has_torch": False,
            "export": exp,
            "command": cmd,
            "message": f"Đã xuất {exp['count']} icon ({exp['classes']} lớp) ra {exp['export_dir']}. Môi trường ARTEMIS hiện không cài PyTorch — chạy lệnh bên dưới ở môi trường có torch, xong bấm 'Đánh dấu đã train'.",
        }
    with _job_lock:
        if _job["running"]:
            return {"started": False, "error": "Đang có tác vụ nền khác chạy."}
        _job.update(running=True, kind="train", done=0, total=epochs,
                    message=f"Đang train icon_cnn với {exp['count']} icon app thật...", error="")

    def _run():
        try:
            proc = subprocess.run(
                [sys.executable, str(train_script), "--extra-dir", exp["export_dir"], "--epochs", str(epochs)],
                capture_output=True, text=True, cwd=str(IMG_TO_SVG_DIR),
            )
            if proc.returncode != 0:
                _set_job(running=False, message="Train CNN lỗi", error=(proc.stderr or proc.stdout)[-400:])
                return
            n = lib.mark_trained(exp["ids"], lib_dir=lib_dir)
            _set_job(running=False, done=epochs, total=epochs,
                     message=f"Train xong icon_cnn! Đã chuyển {n} icon sang 'Đã train vào CNN'.", error="")
        except Exception as exc:
            _set_job(running=False, message="Train CNN lỗi", error=str(exc))

    threading.Thread(target=_run, name="icon-studio-train", daemon=True).start()
    return {"started": True, "has_torch": True, "export": exp, "command": cmd}


HTML_PAGE = r"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8"/>
<title>ARTEMIS Icon Studio — Quản lý, Gán nhãn CLI & Train Icon</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --card2:#162033; --border:#334155; --txt:#e2e8f0; --muted:#94a3b8; --blue:#3b82f6; --green:#10b981; --amber:#f59e0b; --red:#ef4444; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:Inter,system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--txt); line-height:1.45; }
  header { background:var(--card2); border-bottom:1px solid var(--border); padding:16px 24px; position:sticky; top:0; z-index:20; }
  .top-row { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; max-width:1440px; margin:0 auto; }
  h1 { margin:0; font-size:19px; display:flex; align-items:center; gap:10px; }
  .pill { font-size:11px; padding:3px 9px; border-radius:999px; background:#1d4ed833; color:#93c5fd; border:1px solid #3b82f655; font-weight:600; }
  .wrap { max-width:1440px; margin:0 auto; padding:20px 24px 60px; }
  .toolbar { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px 16px; margin-bottom:16px; display:flex; flex-wrap:wrap; gap:12px; align-items:center; justify-content:space-between; }
  .group { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
  input[type=text], input[type=number], select { background:#0b1220; color:var(--txt); border:1px solid var(--border); border-radius:8px; padding:7px 10px; font-size:13px; }
  button { border:none; border-radius:8px; padding:8px 13px; font-size:13px; font-weight:600; cursor:pointer; color:#fff; background:#334155; transition:.15s; }
  button:hover { filter:brightness(1.12); }
  button:disabled { opacity:.45; cursor:not-allowed; }
  .btn-blue { background:var(--blue); } .btn-green { background:var(--green); } .btn-amber { background:#d97706; } .btn-red { background:#dc2626; } .btn-ghost { background:#1e293b; border:1px solid var(--border); color:#cbd5e1; }
  .toggle { display:inline-flex; align-items:center; gap:6px; font-size:13px; color:#cbd5e1; background:#0b1220; padding:6px 10px; border-radius:8px; border:1px solid var(--border); cursor:pointer; }
  .tabs { display:flex; gap:8px; margin-bottom:16px; flex-wrap:wrap; }
  .tab { background:var(--card); border:1px solid var(--border); color:#cbd5e1; padding:9px 15px; border-radius:10px; cursor:pointer; font-size:13.5px; font-weight:600; }
  .tab.active { background:var(--blue); border-color:var(--blue); color:#fff; }
  .tab .cnt { margin-left:6px; font-size:11.5px; padding:1px 7px; border-radius:999px; background:#00000033; }
  .status-bar { background:#172554; border:1px solid #1d4ed8; color:#dbeafe; border-radius:10px; padding:10px 14px; margin-bottom:16px; font-size:13px; display:none; align-items:center; justify-content:space-between; gap:12px; }
  .status-bar.show { display:flex; }
  .status-bar.err { background:#450a0a; border-color:#dc2626; color:#fecaca; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(340px, 1fr)); gap:14px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:12px; overflow:hidden; display:flex; flex-direction:column; }
  .card-imgs { display:grid; grid-template-columns:120px 1fr; gap:10px; padding:12px; background:#0b1220; border-bottom:1px solid var(--border); align-items:center; }
  .checker { width:112px; height:112px; border-radius:8px; display:flex; align-items:center; justify-content:center; border:1px solid #334155;
    background-image: linear-gradient(45deg, #2a3441 25%, transparent 25%), linear-gradient(-45deg, #2a3441 25%, transparent 25%), linear-gradient(45deg, transparent 75%, #2a3441 75%), linear-gradient(-45deg, transparent 75%, #2a3441 75%);
    background-size: 16px 16px; background-position: 0 0, 0 8px, 8px -8px, -8px 0px; background-color: #1a222d; }
  .checker img { max-width:96px; max-height:96px; image-rendering:pixelated; }
  .ctx-box { height:112px; border-radius:8px; overflow:hidden; background:#020617; border:1px solid #263248; display:flex; align-items:center; justify-content:center; cursor:zoom-in; }
  .ctx-box img { max-width:100%; max-height:100%; object-fit:contain; }
  .card-body { padding:12px 14px; display:flex; flex-direction:column; gap:8px; flex:1; }
  .meta { font-size:12px; color:var(--muted); display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap; }
  .guess-row { font-size:12.5px; display:flex; flex-direction:column; gap:3px; background:#0b1220; padding:8px 10px; border-radius:8px; border:1px solid #263248; }
  .tag { display:inline-block; font-size:11px; padding:1px 6px; border-radius:5px; font-weight:600; margin-right:4px; }
  .t-cli { background:#10b98133; color:#6ee7b7; } .t-sig { background:#f59e0b33; color:#fcd34d; }
  .edit-row { display:flex; gap:6px; }
  .edit-row input { flex:1; }
  .actions { display:flex; gap:6px; flex-wrap:wrap; margin-top:auto; padding-top:4px; }
  .actions button { flex:1; padding:7px 8px; font-size:12.5px; }
  .empty { text-align:center; padding:48px 20px; color:var(--muted); background:var(--card); border:1px dashed var(--border); border-radius:12px; }
  .cmd-box { background:#020617; border:1px solid #334155; border-radius:10px; padding:12px 14px; margin-bottom:16px; display:none; }
  .cmd-box.show { display:block; }
  .cmd-box pre { margin:8px 0 0; padding:8px 10px; background:#0f172a; border-radius:6px; overflow:auto; color:#93c5fd; font-size:12.5px; }
  .modal { position:fixed; inset:0; background:#000000cc; display:none; align-items:center; justify-content:center; z-index:50; padding:24px; }
  .modal.show { display:flex; }
  .modal img { max-width:92vw; max-height:88vh; border-radius:10px; border:2px solid #475569; }
</style>
</head>
<body>
<header>
  <div class="top-row">
    <h1>ARTEMIS Icon Studio <span class="pill" id="protoBadge">Kho học tức thì: 0 icon đang hoạt động</span></h1>
    <div class="group" id="backendInfo" style="font-size:12.5px;color:#94a3b8;"></div>
  </div>
</header>

<div class="wrap">
  <div class="toolbar">
    <div class="group">
      <label class="toggle"><input type="checkbox" id="chkCapture"/> Tự cắt icon lạ khi chạy ARTEMIS</label>
      <label class="toggle"><input type="checkbox" id="chkAutoCli"/> Tự gọi CLI khi có icon mới</label>
      <select id="selBackend" title="CLI gọi để nhận diện icon">
        <option value="auto">Backend: Tự động (ưu tiên Gemini CLI)</option>
        <option value="gemini">Gemini CLI (gemini)</option>
        <option value="claude">Claude CLI (claude)</option>
        <option value="gemini_api">Gemini REST API</option>
      </select>
      <input type="text" id="txtModel" value="gemini-3.1-flash-lite" style="width:175px" title="Model Gemini"/>
      <button class="btn-ghost" onclick="saveCfg()">Lưu cấu hình</button>
    </div>
    <div class="group">
      <button class="btn-blue" onclick="runBatchCli()">Hỏi CLI tất cả icon chưa đặt tên</button>
      <button class="btn-green" onclick="approveAllCli()">Duyệt nhanh tất cả icon có tên CLI</button>
      <button class="btn-amber" onclick="runTrain()">Xuất dữ liệu & Train lại CNN</button>
    </div>
  </div>

  <div class="toolbar">
    <div class="group" style="flex:1">
      <span style="font-size:13px;color:#94a3b8;">Quét ảnh tìm icon lạ:</span>
      <input type="text" id="scanFolder" value="benchmarks/img_to_svg/data" style="flex:1;min-width:240px"/>
      <input type="number" id="scanLimit" value="12" min="1" max="500" style="width:76px" title="Số ảnh tối đa"/>
      <label class="toggle"><input type="checkbox" id="scanAll"/> Lấy cả icon SigLIP đã đoán</label>
      <button class="btn-blue" onclick="runScan()">Quét thư mục</button>
    </div>
    <div class="group">
      <input type="text" id="searchBox" placeholder="Tìm theo tên / màn hình..." oninput="render()" style="width:210px"/>
      <button class="btn-ghost" onclick="refresh()">Tải lại</button>
    </div>
  </div>

  <div class="status-bar" id="statusBar"><span id="statusMsg"></span><button class="btn-ghost" style="padding:4px 10px" onclick="hideStatus()">Ẩn</button></div>

  <div class="cmd-box" id="trainBox">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
      <b id="trainMsg">Đã xuất dữ liệu train</b>
      <div class="group">
        <button class="btn-green" onclick="markAllTrained()">Đánh dấu đã train xong</button>
        <button class="btn-ghost" onclick="document.getElementById('trainBox').classList.remove('show')">Đóng</button>
      </div>
    </div>
    <pre id="trainCmd"></pre>
  </div>

  <div class="tabs">
    <button class="tab active" data-tab="pending" onclick="setTab('pending')">Cần duyệt / Cần train <span class="cnt" id="c-pending">0</span></button>
    <button class="tab" data-tab="approved" onclick="setTab('approved')">Đã duyệt — Học tức thì <span class="cnt" id="c-approved">0</span></button>
    <button class="tab" data-tab="trained" onclick="setTab('trained')">Đã train vào CNN <span class="cnt" id="c-trained">0</span></button>
    <button class="tab" data-tab="ignored" onclick="setTab('ignored')">Bỏ qua / Nhiễu <span class="cnt" id="c-ignored">0</span></button>
  </div>

  <div id="grid" class="grid"></div>
</div>

<div class="modal" id="imgModal" onclick="this.classList.remove('show')"><img id="modalImg" src=""/></div>

<script>
let STATE = { items: [], config: {}, backends: {}, job: {} };
let TAB = 'pending';
let pollTimer = null;

async function api(path, body) {
  const opt = body !== undefined ? { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body) } : {};
  const r = await fetch(path, opt);
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
  return d;
}

function showStatus(msg, isErr=false) {
  const el = document.getElementById('statusBar');
  el.classList.add('show');
  el.classList.toggle('err', isErr);
  document.getElementById('statusMsg').textContent = msg;
}
function hideStatus() { document.getElementById('statusBar').classList.remove('show'); }

function setTab(t) {
  TAB = t;
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === t));
  render();
}

async function refresh() {
  try {
    STATE = await api('/api/state');
    const c = STATE.config || {};
    document.getElementById('chkCapture').checked = !!c.auto_capture;
    document.getElementById('chkAutoCli').checked = !!c.auto_label_cli;
    document.getElementById('selBackend').value = c.cli_backend || 'auto';
    document.getElementById('txtModel').value = c.cli_model || 'gemini-3.1-flash-lite';

    const b = STATE.backends || {};
    const parts = [];
    for (const k of ['gemini', 'claude', 'gemini_api']) {
      if (b[k]) parts.push(`${k}: ${b[k].available ? '✅' : '❌'}`);
    }
    document.getElementById('backendInfo').textContent = 'CLI sẵn sàng — ' + parts.join(' · ');

    const activeCnt = STATE.items.filter(i => i.status === 'approved' || i.status === 'trained').length;
    document.getElementById('protoBadge').textContent = `Kho học tức thì: ${activeCnt} icon đang hoạt động`;

    for (const st of ['pending', 'approved', 'trained', 'ignored']) {
      document.getElementById('c-' + st).textContent = STATE.items.filter(i => i.status === st).length;
    }
    if (STATE.job && STATE.job.running) {
      showStatus(`⏳ ${STATE.job.message} (${STATE.job.done}/${STATE.job.total})`);
      if (!pollTimer) pollTimer = setInterval(pollJob, 1200);
    }
    render();
  } catch (e) { showStatus('Lỗi tải dữ liệu: ' + e.message, true); }
}

async function pollJob() {
  const j = await api('/api/job');
  if (j.running) {
    showStatus(`⏳ ${j.message} (${j.done}/${j.total})`);
  } else {
    clearInterval(pollTimer); pollTimer = null;
    showStatus((j.error ? '⚠️ ' : '✅ ') + j.message + (j.error ? ' — ' + j.error : ''), !!j.error);
    refresh();
  }
}

function esc(s) { return String(s || '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }

function render() {
  const q = (document.getElementById('searchBox').value || '').trim().toLowerCase();
  const list = STATE.items
    .filter(i => i.status === TAB)
    .filter(i => !q || (i.label + ' ' + i.cli_guess + ' ' + i.model_guess + ' ' + (i.screens||[]).join(' ')).toLowerCase().includes(q))
    .sort((a, b) => (b.seen_count || 0) - (a.seen_count || 0));

  const g = document.getElementById('grid');
  if (!list.length) {
    g.innerHTML = `<div class="empty" style="grid-column:1/-1">Chưa có icon nào trong mục này.<br/>Bạn có thể bấm <b>Quét thư mục</b> ở trên để thu thập thử icon lạ từ ảnh mẫu, hoặc bật <b>Tự cắt icon lạ khi chạy ARTEMIS</b>.</div>`;
    return;
  }
  g.innerHTML = list.map(it => {
    const defVal = it.label || it.cli_guess || it.model_guess || '';
    const ctxHtml = it.context_file
      ? `<div class="ctx-box" onclick="zoomImg('/files/${esc(it.context_file)}')"><img src="/files/${esc(it.context_file)}"/></div>`
      : `<div class="ctx-box" style="color:#64748b;font-size:12px">Không có ngữ cảnh</div>`;
    const cliLine = it.cli_guess
      ? `<div><span class="tag t-cli">${esc(it.cli_backend || 'CLI')}</span><b>${esc(it.cli_guess)}</b> <span style="color:#94a3b8">${esc(it.cli_reason)}</span></div>`
      : (it.cli_reason ? `<div><span class="tag t-cli">CLI</span><span style="color:#fca5a5">${esc(it.cli_reason)}</span></div>` : `<div style="color:#64748b">Chưa gọi CLI gán nhãn</div>`);
    const modLine = it.model_guess
      ? `<div><span class="tag t-sig">${esc(it.model_source || 'model')} ${(it.model_score||0).toFixed(2)}</span>${esc(it.model_guess)}</div>`
      : `<div><span class="tag t-sig">chưa nhận</span>Không nhận ra bằng Dekho/SigLIP</div>`;
    const acts = TAB === 'pending'
      ? `<button class="btn-green" onclick="approveOne('${it.id}')">Duyệt & Học ngay</button>
         <button class="btn-blue" onclick="labelOne('${it.id}', this)">Hỏi CLI</button>
         <button class="btn-ghost" onclick="setStatus('${it.id}','ignored')">Bỏ qua</button>`
      : (TAB === 'ignored'
        ? `<button class="btn-blue" onclick="setStatus('${it.id}','pending')">Khôi phục</button>
           <button class="btn-red" onclick="delOne('${it.id}')">Xóa</button>`
        : `<button class="btn-green" onclick="approveOne('${it.id}')">Cập nhật tên</button>
           <button class="btn-ghost" onclick="setStatus('${it.id}','pending')">Đưa về chờ duyệt</button>
           <button class="btn-red" onclick="delOne('${it.id}')">Xóa</button>`);
    return `
    <div class="card">
      <div class="card-imgs">
        <div class="checker"><img src="/files/${esc(it.crop_file)}"/></div>
        ${ctxHtml}
      </div>
      <div class="card-body">
        <div class="meta">
          <span>ID: <code>${it.id}</code> · gặp <b>${it.seen_count || 1}</b> lần</span>
          <span title="${esc((it.screens||[]).join(', '))}">${esc((it.screens||[])[0] || '')}</span>
        </div>
        <div class="guess-row">${cliLine}${modLine}</div>
        <div class="edit-row">
          <input type="text" id="lbl-${it.id}" value="${esc(defVal)}" placeholder="Nhập tên icon tiếng Anh (vd: shorts, layers...)" onkeydown="if(event.key==='Enter')approveOne('${it.id}')"/>
        </div>
        <div class="actions">${acts}</div>
      </div>
    </div>`;
  }).join('');
}

function zoomImg(src) { document.getElementById('modalImg').src = src; document.getElementById('imgModal').classList.add('show'); }

async function saveCfg() {
  try {
    await api('/api/config', {
      auto_capture: document.getElementById('chkCapture').checked,
      auto_label_cli: document.getElementById('chkAutoCli').checked,
      cli_backend: document.getElementById('selBackend').value,
      cli_model: document.getElementById('txtModel').value.trim(),
    });
    showStatus('✅ Đã lưu cấu hình.');
    refresh();
  } catch (e) { showStatus('Lỗi lưu cấu hình: ' + e.message, true); }
}

async function approveOne(id) {
  const lbl = document.getElementById('lbl-' + id).value.trim();
  if (!lbl) return showStatus('Hãy nhập tên icon trước khi duyệt.', true);
  try {
    await api('/api/update', { id, label: lbl, status: TAB === 'trained' ? 'trained' : 'approved' });
    showStatus(`✅ Đã duyệt "${lbl}" — hệ thống nhận được ngay lập tức!`);
    refresh();
  } catch (e) { showStatus('Lỗi duyệt: ' + e.message, true); }
}

async function setStatus(id, status) {
  try { await api('/api/update', { id, status }); refresh(); }
  catch (e) { showStatus('Lỗi: ' + e.message, true); }
}

async function delOne(id) {
  if (!confirm('Xóa hẳn icon này khỏi kho?')) return;
  try { await api('/api/delete', { id }); refresh(); }
  catch (e) { showStatus('Lỗi xóa: ' + e.message, true); }
}

async function labelOne(id, btn) {
  const orig = btn.textContent; btn.disabled = true; btn.textContent = 'Đang hỏi...';
  try {
    const r = await api('/api/label_one', {
      id,
      backend: document.getElementById('selBackend').value,
      model: document.getElementById('txtModel').value.trim(),
    });
    showStatus(`✅ CLI (${r.result.backend}) gợi ý: "${r.result.label || '(nhiễu)'}" — ${r.result.reason}`);
    refresh();
  } catch (e) {
    showStatus('Lỗi gọi CLI: ' + e.message, true);
    btn.disabled = false; btn.textContent = orig;
  }
}

async function runBatchCli() {
  const ids = STATE.items.filter(i => i.status === 'pending' && !i.cli_guess).map(i => i.id);
  if (!ids.length) return showStatus('Không có icon chờ duyệt nào chưa có tên CLI.');
  try {
    await api('/api/label_batch', {
      ids,
      backend: document.getElementById('selBackend').value,
      model: document.getElementById('txtModel').value.trim(),
    });
    showStatus(`⏳ Đang hỏi CLI cho ${ids.length} icon...`);
    pollTimer = setInterval(pollJob, 1200);
  } catch (e) { showStatus('Lỗi: ' + e.message, true); }
}

async function approveAllCli() {
  const items = STATE.items.filter(i => i.status === 'pending' && i.cli_guess);
  if (!items.length) return showStatus('Chưa có icon chờ duyệt nào có gợi ý từ CLI.');
  if (!confirm(`Duyệt và kích hoạt ngay ${items.length} icon theo tên CLI gợi ý?`)) return;
  try {
    const r = await api('/api/approve_all_cli', {});
    showStatus(`✅ Đã duyệt ${r.approved} icon và cập nhật kho học tức thì!`);
    refresh();
  } catch (e) { showStatus('Lỗi: ' + e.message, true); }
}

async function runScan() {
  try {
    await api('/api/scan', {
      folder: document.getElementById('scanFolder').value.trim(),
      limit: parseInt(document.getElementById('scanLimit').value, 10) || 12,
      capture_all: document.getElementById('scanAll').checked,
    });
    showStatus('⏳ Đang quét ảnh tìm icon lạ...');
    pollTimer = setInterval(pollJob, 1200);
  } catch (e) { showStatus('Lỗi quét: ' + e.message, true); }
}

async function runTrain() {
  try {
    const r = await api('/api/train', { epochs: 8 });
    if (r.started) {
      showStatus('⏳ Đang train lại icon_cnn...');
      pollTimer = setInterval(pollJob, 1500);
    } else if (r.command) {
      document.getElementById('trainMsg').textContent = r.message;
      document.getElementById('trainCmd').textContent = r.command;
      document.getElementById('trainBox').classList.add('show');
    } else {
      showStatus(r.error || 'Không thể train.', true);
    }
  } catch (e) { showStatus('Lỗi: ' + e.message, true); }
}

async function markAllTrained() {
  try {
    const r = await api('/api/mark_trained', {});
    showStatus(`✅ Đã chuyển ${r.marked} icon sang mục 'Đã train vào CNN'.`);
    document.getElementById('trainBox').classList.remove('show');
    refresh();
  } catch (e) { showStatus('Lỗi: ' + e.message, true); }
}

refresh();
</script>
</body>
</html>
"""


def make_handler(lib_dir: Path = lib.LIB_DIR):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, obj: Any, code: int = 200) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                raw = HTML_PAGE.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if parsed.path == "/api/state":
                idx = lib.load_index(lib_dir)
                self._send_json({
                    "items": list(idx.values()),
                    "config": lib.load_config(lib_dir),
                    "backends": cli_labeler.detect_backends(),
                    "job": _get_job(),
                })
                return
            if parsed.path == "/api/job":
                self._send_json(_get_job())
                return
            if parsed.path.startswith("/files/"):
                rel = parsed.path[len("/files/"):].lstrip("/")
                target = (lib_dir / rel).resolve()
                if not str(target).startswith(str(lib_dir.resolve())) or not target.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                raw = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            try:
                body = self._read_json()
                if parsed.path == "/api/config":
                    self._send_json(lib.save_config(body, lib_dir=lib_dir))
                    return
                if parsed.path == "/api/update":
                    item = lib.update_icon(
                        body["id"],
                        label=body.get("label"),
                        status=body.get("status"),
                        lib_dir=lib_dir,
                    )
                    self._send_json(item)
                    return
                if parsed.path == "/api/delete":
                    ok = lib.delete_icon(body["id"], lib_dir=lib_dir)
                    self._send_json({"deleted": ok})
                    return
                if parsed.path == "/api/label_one":
                    res = cli_labeler.label_icon_by_id(
                        body["id"],
                        backend=body.get("backend"),
                        model=body.get("model"),
                        lib_dir=lib_dir,
                    )
                    self._send_json(res)
                    return
                if parsed.path == "/api/label_batch":
                    ok = _start_batch_cli_job(
                        list(body.get("ids") or []),
                        backend=body.get("backend") or "auto",
                        model=body.get("model") or "gemini-3.1-flash-lite",
                        lib_dir=lib_dir,
                    )
                    if not ok:
                        self._send_json({"error": "Đang có tác vụ nền khác chạy."}, 409)
                        return
                    self._send_json({"started": True})
                    return
                if parsed.path == "/api/approve_all_cli":
                    idx = lib.load_index(lib_dir)
                    n = 0
                    for iid, it in list(idx.items()):
                        if it.get("status") == "pending" and it.get("cli_guess"):
                            lib.update_icon(iid, label=it["cli_guess"], status="approved", rebuild=False, lib_dir=lib_dir)
                            n += 1
                    if n:
                        lib.rebuild_prototypes(lib_dir=lib_dir)
                    self._send_json({"approved": n})
                    return
                if parsed.path == "/api/scan":
                    ok = _start_scan_job(
                        body.get("folder") or str(IMG_TO_SVG_DIR / "data"),
                        limit=int(body.get("limit") or 12),
                        capture_all=bool(body.get("capture_all", False)),
                        lib_dir=lib_dir,
                    )
                    if not ok:
                        self._send_json({"error": "Đang có tác vụ nền khác chạy."}, 409)
                        return
                    self._send_json({"started": True})
                    return
                if parsed.path == "/api/train":
                    self._send_json(_start_train_job(lib_dir=lib_dir, epochs=int(body.get("epochs") or 8)))
                    return
                if parsed.path == "/api/mark_trained":
                    n = lib.mark_trained(lib_dir=lib_dir)
                    self._send_json({"marked": n})
                    return
                self.send_error(HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)

    return Handler


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ARTEMIS Icon Studio — quản lý, gọi CLI gán nhãn và duyệt train icon")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--open", action="store_true", help="Tự mở trình duyệt")
    args = ap.parse_args(argv)

    srv = ThreadingHTTPServer((args.host, args.port), make_handler(lib.LIB_DIR))
    url = f"http://{args.host}:{args.port}"
    print(f"ARTEMIS Icon Studio đang chạy tại: {url}")
    print(f"Kho dữ liệu icon: {lib.LIB_DIR}")
    if args.open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã dừng Icon Studio.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

