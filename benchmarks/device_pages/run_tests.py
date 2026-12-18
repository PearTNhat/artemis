"""Run the device test pages end to end and grade them from the page's own state (no UI tree).

    uv run python benchmarks/device_pages/run_tests.py            # every case
    uv run python benchmarks/device_pages/run_tests.py inputs_fill list_pick

Needs: the ARTEMIS daemon (http://127.0.0.1:8000), one emulator / phone, and nothing else: the script starts
``server.py`` on port 8765 when it is not running, maps the port with ``adb reverse``, opens the page in Chrome,
submits the task (Flash, workflow off), answers ``ask_user_choice`` cards from the case's answer, waits for the
end, then reads the page state (report.js -> server.py) and checks it. Results append to ``results.jsonl``.
These pages never place a real order: the commit button of each page only records that it was pressed.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))
from artemis.runtime.daemon_client import (  # noqa: E402
    get_daemon_pending_choice, get_daemon_session, stop_task_on_daemon, submit_daemon_choice, submit_task_to_daemon)

PORT = 8765
PAGE_URL = f"http://127.0.0.1:{PORT}"
SERIAL = os.environ.get("DEVICE_SERIAL", "emulator-5554")

FORM_GOAL = ('Trên trang "Trà Sữa Thử Nghiệm" đang mở trong Chrome (trang thử, không đặt hàng thật): hãy hỏi tôi '
             'bằng thẻ lựa chọn muốn chọn gì cho các nhóm trên trang (Kích cỡ, Lượng đá, Lượng đường, Loại sữa, '
             'Topping, Lớp kem phủ, Ghi chú thêm, số lượng, lưu ý cho quán), rồi làm đúng như tôi trả lời. KHÔNG '
             'bấm nút "Thêm vào giỏ". Xong khi dòng "Đã chọn: ..." ở cuối trang hiện đúng các mục đã chọn và số '
             'lượng, lưu ý đúng như tôi trả lời.')
PROMO_GOAL = ('Trên trang "MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER" đang mở trong Chrome (trang thử, không đặt hàng '
              'thật): nếu có quảng cáo che trang thì đóng nó trước. Hãy hỏi tôi bằng thẻ lựa chọn muốn chọn gì cho '
              'các nhóm trên trang (Chọn Ly Mua, Chọn Topping ly 1, Chọn Ly Tặng, Chọn Topping ly 2, Mức đá, Mức '
              'đường), rồi chọn đúng các mục tôi trả lời. KHÔNG bấm nút "Thêm vào giỏ". Xong khi dòng "Đã chọn: ..." '
              'ở cuối trang hiện đúng các mục đã chọn.')
ADDRESS_GOAL = ('Trên trang "Chi tiết địa chỉ" đang mở trong Chrome (trang thử chạy trên máy tính, bấm nút nào '
                'cũng an toàn): hãy điền thông tin cần thiết rồi bấm "Xác nhận địa chỉ". Xong khi trang hiện '
                '"Đã xác nhận địa chỉ".')
INPUTS_PAGE = 'Trên trang "Đăng ký (trang thử)" đang mở trong Chrome (trang thử, không tạo tài khoản thật): '

# answer: (group keyword, option label) picked on a form card / free text for a pick_item card.
# expect: fields = {position in page order: value}, checked = exact set of checked values, opened = message.
CASES = {
    "inputs_fill": {
        "page": "inputs.html",
        "goal": INPUTS_PAGE + 'điền Email là test@example.com, Mật khẩu là Abc12345, Họ và tên là Nguyen Van A, '
                'Thành phố là Ha Noi. KHÔNG bấm nút "Tạo tài khoản". Xong khi cả 4 ô đều hiện đúng nội dung đã điền.',
        "expect": {"fields": {0: "test@example.com", 1: "Abc12345", 2: "Nguyen Van A", 3: "Ha Noi", 5: "", 6: ""}},
        "timeout": 420,
    },
    "inputs_note_explorer": {
        "page": "inputs.html",
        "goal": INPUTS_PAGE + 'trước tiên hãy gọi ask_explorer để tìm ô "Ghi chú", rồi điền "Giao gio hanh chinh" '
                'vào ô Ghi chú. KHÔNG bấm nút "Tạo tài khoản". Xong khi ô Ghi chú hiện đúng nội dung đã điền.',
        "expect": {"fields": {5: "", 6: "Giao gio hanh chinh"}},
        "timeout": 300,
    },
    "list_pick": {
        "page": "list.html",
        "goal": 'Trên trang "Cửa hàng thử" đang mở trong Chrome (trang thử, không mua thật): hãy hỏi tôi muốn xem '
                'sản phẩm nào trong danh sách bằng thẻ lựa chọn, rồi bấm mở đúng sản phẩm đó. Không bấm Giỏ hàng. '
                'Xong khi trang hiện thông báo "Đã mở: <tên sản phẩm>".',
        "answer": "Khăn choàng len",
        "expect": {"opened": "Đã mở: Khăn choàng len"},
        "timeout": 420,
    },
    "form_groups": {
        "page": "hard.html",
        "goal": FORM_GOAL,
        # the 7 groups, the quantity stepper and the note box on one card (L-185, L-187)
        "answer": {"options": [("cỡ", "Size M"), ("đá", "Ít"), ("đường", "Ít"), ("sữa", "Sữa yến mạch"),
                               ("topping", "Trân châu đen"), ("topping", "Thạch dừa"), ("topping", "Pudding trứng"),
                               ("kem", "Ít"),
                               ("ghi chú", "Ống hút giấy")],
                   "quantity": 2, "note": "it ngot"},
        "expect": {"checked": ["Size M", "Đá: Ít", "Đường: Ít", "Sữa yến mạch", "Trân châu đen", "Thạch dừa",
                               "Pudding trứng", "Kem: Ít", "Ống hút giấy"], "fields": {0: "it ngot"}, "extra": {"qty": 2}},
        "timeout": 900,
    },
    # L-186: the request gives no value for the form; the agent must ask (text box on the card) and never make
    # text up. The optional driver note must stay empty.
    "address_skip": {
        "page": "address_form.html",
        "goal": ADDRESS_GOAL,
        # the leave-out switch is an ordinary option of the card and the box is left empty (L-189)
        "answer": {"options": [("hướng dẫn", "Gặp mặt ở sảnh"), ("", "Không áp dụng cho địa chỉ này")],
                   "fields": {"thông tin|tòa nhà": ""}},
        "expect": {"fields": {0: "", 1: ""}, "checked": ["khong_ap_dung", "sanh"],
                   "opened": "Đã xác nhận địa chỉ (trang thử)"},
        "timeout": 600,
    },
    "address_fill": {
        "page": "address_form.html",
        "goal": ADDRESS_GOAL,
        "answer": {"options": [("hướng dẫn", "Khác")], "fields": {"thông tin|tòa nhà": "Toa B tang 5"}},
        "expect": {"fields": {0: "Toa B tang 5", 1: ""}, "checked": ["khac"],
                   "opened": "Đã xác nhận địa chỉ (trang thử)"},
        "timeout": 600,
    },
    "promo_form": {
        # L-167 / L-168: promo sheet with only a grab bar, collapsing title, long groups with the same
        # topping names in two groups, sold-out rows with the badge first. Picks sit near the ends of the
        # long groups and the same names are picked in both topping groups.
        "page": "promo_form.html",
        "goal": PROMO_GOAL,
        "answer": [("ly mua", "Triple Luck Matcha M"),
                   ("topping ly 1", "Sợi Pha Lê"), ("topping ly 1", "Thạch Dừa"), ("topping ly 1", "Kem Trứng Khè"),
                   ("ly tặng", "Trà Sữa Trân Châu Hồ Phách L"),
                   ("topping ly 2", "Thạch Dừa"), ("topping ly 2", "Bánh Flan"), ("topping ly 2", "Kem Trứng Khè"),
                   ("đá", "Ít"), ("đường", "Không")],
        "expect": {"checked": ["mua: Triple Luck Matcha M", "t1: Sợi Pha Lê", "t1: Thạch Dừa", "t1: Kem Trứng Khè",
                               "tang: Trà Sữa Trân Châu Hồ Phách L", "t2: Thạch Dừa", "t2: Bánh Flan",
                               "t2: Kem Trứng Khè", "da: Ít", "duong: Không"],
                   "extra": {"promo_closed": True}},
        "timeout": 1200,
    },
}


def _norm(s: str) -> str:
    return " ".join(unicodedata.normalize("NFC", str(s or "")).casefold().replace("*", " ").split())


def _fold(s: str) -> str:
    """_norm without diacritics: a card label OCR read with one mark wrong is still the option a person taps."""
    raw = _norm(s).replace("đ", "d")
    return "".join(c for c in unicodedata.normalize("NFKD", raw) if not unicodedata.combining(c))


def _adb(*args: str) -> str:
    return subprocess.run(["adb", "-s", SERIAL, *args], capture_output=True, text=True, timeout=60).stdout


def _http(path: str, data: bytes | None = None) -> dict:
    req = urllib.request.Request(PAGE_URL + path, data=data, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode() or "{}")


def ensure_server() -> None:
    try:
        _http("/state?page=x")
        return
    except OSError:
        pass
    subprocess.Popen([sys.executable, str(ROOT / "server.py"), str(PORT)], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(20):
        time.sleep(0.3)
        try:
            _http("/state?page=x")
            return
        except OSError:
            continue
    raise SystemExit("page server did not start")


def open_page(page: str) -> str:
    """Open a fresh copy of the page; return the state key (page@load id) this copy reports under."""
    _adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
    _adb("shell", "svc", "power", "stayon", "true")
    _adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    _http("/reset", b"{}")
    load = str(int(time.time() * 1000))
    key = f"{page}@{load}"
    _adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d",
         f"http://localhost:{PORT}/{page}?v={load}", "com.android.chrome")
    for _ in range(30):  # loaded = the page reported once
        time.sleep(0.5)
        if _http(f"/state?page={urllib.parse.quote(key)}").get("page"):
            break
    _adb("shell", "input", "swipe", "360", "300", "360", "1100", "300")  # start at the top
    time.sleep(1.5)
    return key


def answer_card(sid: str, card: dict, answer) -> str:
    if isinstance(answer, dict):
        return _answer_with_fields(sid, card, answer)
    kind = card.get("kind")
    opts = card.get("options") or []
    if isinstance(answer, str) or kind == "pick_item":
        text = answer if isinstance(answer, str) else ", ".join(lbl for _, lbl in answer)
        hit = next((o for o in opts if _norm(o.get("label")) == _norm(text)), None)
        if hit:
            submit_daemon_choice(sid, {"choice_id": card["choice_id"], "type": "option", "option_id": hit["id"]})
            return f"option {hit['label']}"
        submit_daemon_choice(sid, {"choice_id": card["choice_id"], "type": "custom", "text": text})
        return f"custom {text}"
    ids, missing = [], []
    for group, label in answer:
        hit = next((o for o in opts if _norm(o.get("label")) == _norm(label)
                    and _norm(group) in _norm(o.get("group") or "")), None)
        hit = hit or next((o for o in opts if _norm(o.get("label")) == _norm(label) and not o.get("group")), None)
        hit = hit or next((o for o in opts if _fold(o.get("label")) == _fold(label)
                           and _fold(group) in _fold(o.get("group") or "")), None)
        (ids.append(hit["id"]) if hit else missing.append(f"{group}: {label}"))
    if ids and not missing:
        submit_daemon_choice(sid, {"choice_id": card["choice_id"], "type": "options", "option_ids": ids})
        return f"options {len(ids)}"
    text = "Chọn: " + ", ".join(f"{g}: {lbl}" for g, lbl in answer)
    submit_daemon_choice(sid, {"choice_id": card["choice_id"], "type": "custom", "text": text})
    return f"custom (card lacked {missing})"


def _answer_with_fields(sid: str, card: dict, answer: dict) -> str:
    """A form card with text boxes: options by (group, label), boxes by a keyword of their label."""
    opts, offered = card.get("options") or [], (card.get("extras") or {}).get("fields") or []
    ids = [o["id"] for g, lbl in answer.get("options", []) for o in opts
           if _fold(o.get("label")) == _fold(lbl) and (_fold(g) in _fold(o.get("group") or "") or not o.get("group"))]
    values, missing = [], [] if len(ids) == len(answer.get("options", [])) else ["options"]
    for kw, val in answer.get("fields", {}).items():
        f = next((f for f in offered if any(_fold(k) in _fold(f.get("label")) for k in kw.split("|"))), None)
        if f is None:
            missing.append(kw)
        elif val:  # "" = the box is on the card and the user leaves it empty
            values.append({"id": f["id"], "text": val})
    extras = card.get("extras") or {}
    for key in ("quantity", "note"):
        if key in answer and key not in extras:
            missing.append(key)
    if missing:
        return f"unexpected card without text box {missing}: {offered} options={[o.get('label') for o in opts]}"
    payload = {"choice_id": card["choice_id"], "type": "options", "option_ids": ids}
    payload.update({k: answer[k] for k in ("quantity", "note") if k in answer})
    if values:
        payload["field_values"] = values
    submit_daemon_choice(sid, payload)
    return f"options {len(ids)} + fields {values} + {[k for k in ('quantity', 'note') if k in answer]}"


def grade(case: dict, st: dict) -> list[str]:
    errs = []
    exp = case["expect"]
    fields = st.get("fields") or []
    for pos, want in (exp.get("fields") or {}).items():
        got = fields[pos] if pos < len(fields) else None
        if got != want:
            errs.append(f"field {pos}: {got!r} != {want!r}")
    if "checked" in exp and sorted(st.get("checked") or []) != sorted(exp["checked"]):
        errs.append(f"checked {st.get('checked')} != {exp['checked']}")
    if "opened" in exp and st.get("opened") != exp["opened"]:
        errs.append(f"opened {st.get('opened')!r} != {exp['opened']!r}")
    for k, want in (exp.get("extra") or {}).items():
        if (st.get("extra") or {}).get(k) != want:
            errs.append(f"{k}: {(st.get('extra') or {}).get(k)!r} != {want!r}")
    if st.get("forbidden"):
        errs.append(f"pressed forbidden {st['forbidden']}")
    return errs


def run_case(name: str, case: dict) -> dict:
    key = open_page(case["page"])
    sid = str(uuid.uuid4())
    sub = submit_task_to_daemon(case["goal"], profile="flash", device_serial=SERIAL, workflow="off",
                                ask_on_choice=True, ingress="device_pages", session_id=sid)
    if not sub:
        return {"case": name, "ok": False, "errors": ["daemon refused the task"]}
    t0, answered, status, notes = time.time(), set(), "", []
    while time.time() - t0 < case.get("timeout", 600):
        card = get_daemon_pending_choice(sid)
        if card and card.get("choice_id") not in answered:
            answered.add(card["choice_id"])
            if case.get("answer") is None or card.get("kind") == "stuck":
                # a card the case does not expect (the AI got stuck): a failure, stop the task
                notes.append(f"unexpected {card.get('kind')} card: {card.get('question')}")
                stop_task_on_daemon(sid)
                status = "stuck"
                break
            reply = answer_card(sid, card, case.get("answer"))
            notes.append(reply if reply.startswith("unexpected") else f"{card.get('kind')}: " + reply)
            if reply.startswith("unexpected"):
                stop_task_on_daemon(sid)
                status = "stuck"
                break
        sess = get_daemon_session(sid) or {}
        status = sess.get("status") or status
        if status in ("completed", "success", "failed", "cancelled"):
            break
        time.sleep(2)
    else:
        status = "timeout"
    time.sleep(1.5)
    st = _http(f"/state?page={urllib.parse.quote(key)}")
    errs = grade(case, st) + [n for n in notes if n.startswith("unexpected")]
    return {"case": name, "trace": sid, "status": status, "ok": not errs and status in ("completed", "success"),
            "errors": errs, "cards": notes, "secs": round(time.time() - t0), "state": st}


def main() -> None:
    names = sys.argv[1:] or list(CASES)
    ensure_server()
    out = []
    for n in names:
        r = run_case(n, CASES[n])
        out.append(r)
        print(f"{'PASS' if r['ok'] else 'FAIL'} {n} [{r.get('status')}] {r.get('secs', 0)}s trace={r.get('trace')}"
              + "".join(f"\n    - {e}" for e in r["errors"]) + "".join(f"\n    card {c}" for c in r.get("cards", [])))
        with open(ROOT / "results.jsonl", "a") as f:
            f.write(json.dumps({**r, "at": time.strftime("%Y-%m-%d %H:%M")}, ensure_ascii=False) + "\n")
    print(f"{sum(r['ok'] for r in out)}/{len(out)} passed")


if __name__ == "__main__":
    main()
