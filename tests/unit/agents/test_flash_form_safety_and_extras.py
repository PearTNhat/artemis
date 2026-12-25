# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Form card safety and extras, one test per behaviour (L-184..L-186; Grab runs f94b1dc0, 0f43110f, device pages).

Wrong-cup tap, swipe budget, early stop, note / quantity / text boxes on the card, made-up text, page stitching.
"""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import cv2
import numpy as np
import pytest

from artemis.agents.flash import form_extras as fx
from artemis.agents.flash import form_stitcher as fs
from artemis.agents.flash import stop_point_guard as sp
from artemis.agents.flash.form_extras import clean_extras_answer, fields_instruction, verify_text_fields
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.typed_source_guard import TypedSourceGuardMixin, user_requests
from artemis.agents.flash.user_choice import (
    build_pending_choice_payload,
    user_answer_summary,
    validate_ask_user_choice_args,
    validate_choice_selection,
)
from artemis.mcp.tap_safety_judge import TapSafetyVerdict
from artemis.vision.stepper import glyph_sign

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SHOT = (FIXTURES / "form_extras" / "note_and_stepper.jpg").read_bytes()
ELS = json.loads((FIXTURES / "form_extras" / "note_and_stepper.json").read_text(encoding="utf-8"))


def _fixture(name):
    return json.loads((FIXTURES / "form_probe" / name).read_text(encoding="utf-8"))


def _runner(w=1280, h=2772):
    r = object.__new__(FlashRunner)
    r._reset_user_choice_state()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"), data_engine=None)
    r.user_choice_enabled = True
    r._user_choice_trace_dir = lambda: "/tmp"
    return r


# --- a tap that would replace the user's pick in another single-choice group ---


def _cup2_screen():
    rows = ["Hồng Trà Sủi Bọt XL", "Lục Trà Sủi Bọt XL"]
    els = [{"index": 15, "text": "Chọn Ly 2", "bounds": [49, 1500, 330, 1560]}]
    for i, t in enumerate(rows):
        els.append({"index": 16 + i, "text": t, "bounds": [86, 1628 + 142 * i, 150, 1692 + 142 * i]})
    return els


def _answered(multi=False):
    r = _runner()
    args = {
        "options": [
            {"label": lb, "group": g}
            for g in ("Chọn Ly 1", "Chọn Ly 2")
            for lb in ("Hồng Trà Sủi Bọt XL", "Lục Trà Sủi Bọt XL", "Trà Mía XL")
        ],
        "groups": [{"title": g, "multi_select": multi} for g in ("Chọn Ly 1", "Chọn Ly 2")],
    }
    r.user_rules = SimpleNamespace(notes=[])
    r._remember_form_answer(args, {"group_selections": [
        {"title": "Chọn Ly 1", "labels": ["Hồng Trà Sủi Bọt XL"]}, {"title": "Chọn Ly 2", "labels": ["Trà Mía XL"]}]})
    r._pending_form_selections = [
        {"group": "Chọn Ly 1", "label": "Hồng Trà Sủi Bọt XL", "verified": False, "seen": True},
        {"group": "Chọn Ly 2", "label": "Trà Mía XL", "verified": True, "seen": True},
    ]
    return r


def test_tap_that_replaces_a_users_pick_is_refused_until_the_user_writes():
    """Run f94b1dc0: the same wrong-cup tap was refused once and let through the second time."""
    r, els = _answered(), _cup2_screen()
    st = SimpleNamespace(indexed_elements=els)
    text = r._form_choice_reminder(els)
    assert "NOT on this screen" in text and "[16] is in 'Chọn Ly 2'" in text and "direction='up'" in text
    for _ in range(3):
        note = r._wrong_group_pick_tap("click", {"target": 16}, els, st)
        assert note and "would replace" in note and "direction='up'" in note
    r.user_rules.notes.append("đổi ly 2")
    # the user wrote since the card: no longer a protected pick, only a guess guard_policy pauses once (L-227)
    r._guard_advice = {}

    def tap():
        r._last_guard_event = None
        note = r._wrong_group_pick_tap("click", {"target": 16}, els, st)
        return r._guard_response(note, "click", {"target": 16}, els)

    note = tap()
    assert note and "would replace" not in note
    assert tap() is None


# --- the applier ---


def _page(n):
    """One long page: single-choice group 'A' at the top, then filler rows, then group 'Z'."""
    rows = [("text", "Nhóm A", 300)] + [("radio", f"Món A{i}", 420 + 140 * i) for i in range(3)]
    rows += [("text", "Nhóm Z", 1000)] + [("radio", f"Món Z{i}", 1120 + 140 * i) for i in range(n)]
    return rows


def _view(rows, off, checked=()):
    out, idx = [], 0
    for kind, text, y in rows:
        top = y - off
        if not 120 <= top <= 2300:
            continue
        idx += 1
        box = [86, top, 150, top + 64] if kind == "radio" else [51, top, 400, top + 70]
        out.append({"index": idx, "data_kind": kind, "text": text, "bounds": box, "bold": kind == "text",
                    **({"checked": True} if text in checked else {})})
    return out


def _applier_runner(rows, offs, pick, step_px, checked=()):
    from artemis.agents.flash.form_applier import extract_probe_screen_rows

    screens = []
    for i, off in enumerate(offs):
        els = _view(rows, off, checked)
        batch = []
        for title, pre in (("Nhóm A", "Món A"), ("Nhóm Z", "Món Z")):
            opts = [{"label": e["text"]} for e in els if e["text"].startswith(pre)]
            head = next((e for e in els if e["text"] == title), None)
            if opts:
                batch.append((0 if pre == "Món A" else 1, {"title": title, "y": head["bounds"][1] if head else 0,
                                                          "options": opts}))
        screens.append({"screen_idx": i, "els": els, "rows": extract_probe_screen_rows(
            els, [b for _, b in batch], [g for g, _ in batch], width=1280, height=2772)})

    class _Exec:
        pos, swipes, clicks = offs[-1], 0, []

        async def execute(self, name, args, tc_id, state, **kw):
            if name == "swipe":
                self.swipes += 1
                self.pos = max(0, self.pos - step_px) if args["direction"] == "up" else min(offs[-1], self.pos + step_px)
                state.indexed_elements = _view(rows, self.pos)
            else:
                self.clicks.append(args["target_description"])
            return SimpleNamespace(status="success", text_summary="ok", metadata={})

    r = _runner()
    r.executor, r.controller = _Exec(), MagicMock()
    r._capture_live_shot_bytes = AsyncMock(return_value=b"img")
    r._form_probe_map = {"screens": screens, "group_titles": ["Nhóm A", "Nhóm Z"], "at_bottom": True,
                         "scrolled": len(offs) - 1, "span": 400, "start_els": screens[0]["els"]}
    r._pending_form_selections = [{"group": "Nhóm A", "label": pick, "verified": False, "seen": False}]
    return r, SimpleNamespace(indexed_elements=_view(rows, offs[-1]), latest_screenshot=b"img")


async def _apply(r, st):
    with (
        patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0),
    ):
        return await r._apply_form_selections(st, "tc", skip_final_observe=True)


@pytest.mark.asyncio
async def test_applier_goes_on_past_the_swipe_budget_while_it_gets_nearer():
    offs = list(range(0, 4001, 800))
    r, st = _applier_runner(_page(40), offs, "Món A1", step_px=190)
    out = await _apply(r, st)
    assert r.executor.swipes > 14 and out["applied_count"] == 1 and r.executor.clicks == ["Món A1"]


@pytest.mark.asyncio
async def test_pick_already_selected_on_the_probe_needs_no_trip():
    r, st = _applier_runner(_page(40), list(range(0, 4001, 800)), "Món A0", step_px=800, checked=("Món A0",))
    out = await _apply(r, st)
    assert out["applied_count"] == 1 and not r.executor.swipes and not r.executor.clicks
    assert r._pending_form_selections[0]["verified"]


@pytest.mark.asyncio
async def test_applier_reads_the_screen_again_when_a_tick_shifts_the_rows_and_ticks_every_pick():
    """Run 06fb4b07: each topping tick grew a price line and moved the rows below by 40 px; the applier stopped
    after the first tick ('dynamic_layout') and the model never ticked the other 9."""
    rows = _page(12)
    offs = list(range(0, 1601, 800))
    picks = ["Món A0", "Món A2", "Món Z1", "Món Z4", "Món Z8", "Món Z11"]
    r, st = _applier_runner(rows, offs, picks[0], step_px=600)
    r._pending_form_selections = [
        {"group": "Nhóm A" if p.startswith("Món A") else "Nhóm Z", "label": p, "verified": False, "seen": False}
        for p in picks]
    clicks, execute = r.executor.clicks, r.executor.execute

    async def tap_grows_the_page(name, args, tc_id, state, **kw):
        if name != "swipe":  # the tapped row grows a 40 px line: everything below it moves down
            tapped = next(i for i, row in enumerate(rows) if row[1] == args["target_description"])
            rows[tapped + 1:] = [(k, t, y + 40) for k, t, y in rows[tapped + 1:]]
        return await execute(name, args, tc_id, state, **kw)

    async def refresh(state):
        state.indexed_elements = _view(rows, r.executor.pos)

    r.executor.execute, r._refresh_live_state = tap_grows_the_page, refresh
    with (
        patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=40.0),
    ):
        out = await r._apply_form_selections(st, "tc", skip_final_observe=True)
    assert sorted(clicks) == sorted(picks) and out["applied_count"] == len(picks)


@pytest.mark.asyncio
async def test_unticked_picks_are_ticked_by_the_system_before_the_model_is_told_to():
    """Run 06fb4b07: with 9 picks left, the model asked the card again and reported done 4 times."""
    r = _runner()
    r._form_probe_map = {"screens": [{"screen_idx": 0}]}
    r._pending_form_selections = [
        {"group": "G", "label": "A", "verified": True, "seen": True, "tapped": True},
        {"group": "G", "label": "B", "verified": False, "seen": True, "tapped": True},  # no tick seen: not again
        {"group": "G", "label": "C", "verified": False, "seen": False},
    ]
    tried = []

    async def apply(state, tc_id, **kw):
        tried.append([s["label"] for s in r._pending_form_selections])
        for sel in r._pending_form_selections:
            sel.update(seen=True, tapped=True, verified=True)
        return {"applied_count": len(r._pending_form_selections)}

    r._apply_form_selections = apply
    st = SimpleNamespace(indexed_elements=_SUMMARY)
    done = await r._pending_picks_refusal("report_task_status", {"status": "completed"}, st, context="complete")
    assert tried == [["C"]] and len(r._pending_form_selections) == 3 and r._pending_form_selections[2]["verified"]
    assert "ticked 1 of the 1" in done and "'B'" in done  # B was tapped with no tick seen: the model checks it
    # a bottom-button tap: the screen moved under it, so it is never sent
    r._pending_form_selections.append({"group": "G", "label": "D", "verified": False, "seen": False})
    note = await r._pending_picks_refusal("click", {"target": 32}, st, index_elements=_SUMMARY, context="cta")
    assert note and "look at the new screen" in note and tried[-1] == ["D"]
    # at most twice per card
    r._pending_form_selections.append({"group": "G", "label": "E", "verified": False, "seen": False})
    assert await r._pending_picks_refusal("click", {"target": 32}, st, index_elements=_SUMMARY, context="cta")
    assert len(tried) == 2


# --- reporting done one screen too early ---

_SUMMARY = [
    {"index": 27, "text": "Tổng cộng", "bounds": [74, 2280, 300, 2340], "data_kind": "text"},
    {"index": 32, "text": "Kiểm tra địa chỉ", "bounds": [82, 2468, 1202, 2642], "data_kind": "block"},
]


def _stop_runner(reply, answer, verdict="safe"):
    r = _runner()
    r.goal = "đi tới trang đặt hàng thì dừng"
    r.user_rules = SimpleNamespace(must_not=["Không đặt hàng"], stop_when=["Thấy nút đặt hàng"], no_commitment=True)
    r._resolve_safety_judge_llm = lambda: SimpleNamespace(ainvoke=AsyncMock(return_value=reply))
    r._refresh_live_state = AsyncMock(return_value=True)
    wait = AsyncMock(return_value=(answer, 0.0))
    judge = AsyncMock(return_value=TapSafetyVerdict(verdict, "r"))
    return r, wait, judge


async def _report(r, wait, judge, status="completed"):
    with (
        patch("artemis.agents.flash.commitment_gate._wait_for_user_choice_fn", lambda: wait),
        patch.object(sp.TapSafetyJudge, "evaluate", judge),
    ):
        return await r._stopped_short_refusal({"status": status}, SimpleNamespace(indexed_elements=_SUMMARY))


_NOT_THERE = '{"final_control_visible": false, "next_control": 32, "reason": "x"}'

@pytest.mark.asyncio
async def test_early_stop_asks_the_user_never_offers_the_forbidden_button_and_never_blocks():
    """Runs 8a6439a9 / f94b1dc0: done reported on the summary screen, before the final button."""
    r, wait, judge = _stop_runner(_NOT_THERE, {"type": "option", "option_id": "1"})
    text = await _report(r, wait, judge)
    assert "[32] 'Kiểm tra địa chỉ'" in text and "tap [32] 'Kiểm tra địa chỉ' now" in text and "never tap that one" in text
    r, wait, judge = _stop_runner(_NOT_THERE, {"type": "option", "option_id": "2"})
    assert await _report(r, wait, judge) is None
    assert await _report(r, wait, judge) is None and wait.await_count == 1  # not asked twice
    r, wait, judge = _stop_runner(_NOT_THERE, {"type": "option", "option_id": "1"}, verdict="forbid")
    assert await _report(r, wait, judge) is None
    for reply in ("", "not json", '{"final_control_visible": true, "next_control": 32}',
                  '{"final_control_visible": false, "next_control": 99}'):  # nobody checked the screen: the user decides (L-245)
        r, wait, judge = _stop_runner(reply, {"type": "option", "option_id": "1"})
        assert "Not finished yet" in await _report(r, wait, judge) and wait.await_count == 1
    for reply in ('{"final_control_visible": true, "final_control": 32}', '{"request_has_final_step": false, "stop_evidence": 27}'):
        r, wait, judge = _stop_runner(reply, {"type": "option", "option_id": "1"})
        assert await _report(r, wait, judge) is None and wait.await_count == 0
    r, wait, judge = _stop_runner(_NOT_THERE, {"type": "option", "option_id": "1"})
    assert await _report(r, wait, judge, status="failed") is None and wait.await_count == 0


@pytest.mark.asyncio
async def test_go_on_is_asked_once_per_screen():
    """Run 06fb4b07: the user answered "go on" twice and was asked a third time on the same screen."""
    r, wait, judge = _stop_runner(_NOT_THERE, {"type": "option", "option_id": "1"})
    assert "Kiểm tra địa chỉ" in await _report(r, wait, judge)
    assert "[32] 'Kiểm tra địa chỉ'" in await _report(r, wait, judge)  # reminded, no new card
    assert await _report(r, wait, judge)
    assert await _report(r, wait, judge) is None and wait.await_count == 1  # then the report is accepted


@pytest.mark.asyncio
async def test_go_on_is_pinned_and_a_run_that_never_goes_on_ends_failed():
    """Run a97e3859 (L-205): the user chose "go on", the model reported done 4 times on the screen before the
    stop point and the 4th report was accepted as completed."""
    from artemis.agents.flash.user_rules import UserRules

    r, wait, judge = _stop_runner(_NOT_THERE, {"type": "option", "option_id": "1"})
    real = UserRules(must_not=["Không đặt hàng"], stop_when=["Thấy nút đặt hàng"], no_commitment=True)
    r.user_rules = real
    r._configure_commitment_gate = lambda: None
    with (
        patch("artemis.agents.flash.commitment_gate._wait_for_user_choice_fn", lambda: wait),
        patch.object(sp.TapSafetyJudge, "evaluate", judge),
    ):
        reports = [{"status": "completed", "explanation": "Đã tới trang thanh toán."} for _ in range(4)]
        st = SimpleNamespace(indexed_elements=_SUMMARY)
        results = [await r._stopped_short_refusal(a, st) for a in reports]
    assert all(results[:3]) and results[3] is None
    assert any("Kiểm tra địa chỉ" in str(n) for n in real.notes)  # in USER INSTRUCTIONS on every later turn
    assert reports[3]["status"] == "failed"
    assert reports[3]["explanation"].startswith("Chưa tới điểm dừng") and "'Kiểm tra địa chỉ'" in reports[3]["explanation"]
    # another check refused that report: the next one is still not done (L-207)
    later = {"status": "completed", "explanation": "x"}
    assert await r._stopped_short_refusal(later, st) is None and later["status"] == "failed"
    # one go-on line at a time, marked as the system's
    assert sum("Go on:" in str(n) for n in real.notes) == 1 and r._system_note_texts
    # the user chose to stop here: that report stays completed
    r, wait, judge = _stop_runner(_NOT_THERE, {"type": "option", "option_id": "2"})
    args = {"status": "completed"}
    with (
        patch("artemis.agents.flash.commitment_gate._wait_for_user_choice_fn", lambda: wait),
        patch.object(sp.TapSafetyJudge, "evaluate", judge),
    ):
        assert await r._stopped_short_refusal(args, SimpleNamespace(indexed_elements=_SUMMARY)) is None
    assert args["status"] == "completed"


# --- note box and quantity ---


def _ring_buttons():
    """Two round buttons whose element box (96 px) is larger than the drawn ring (78 px), as on device page
    qty_note: the ring hid the sign and "−" / "+" came out as plain images."""
    img = np.full((200, 400, 3), 255, np.uint8)
    for cx, plus in ((100, False), (300, True)):
        cv2.circle(img, (cx, 100), 39, (90, 143, 63), 2)
        cv2.line(img, (cx - 12, 100), (cx + 12, 100), (90, 143, 63), 3)
        if plus:
            cv2.line(img, (cx, 88), (cx, 112), (90, 143, 63), 3)
    return img


def test_stepper_and_note_box_are_read_from_pixels():
    img = fx.decode_shot(SHOT)
    with patch.object(fx, "_read_number", return_value=1):
        out = fx.detect_form_extras([(ELS, SHOT)])
        assert out["quantity"] == {"value": 1} and out["note"]["title"] == "Thêm lưu ý cho quán"
        # several steppers (one per item): no quantity on the card
        twice_img = img.copy()
        twice_img[1000:1120] = img[1710:1830]
        twice = [dict(e) for e in ELS if 1700 < e["bounds"][1] < 1830]
        for e in twice:
            e["bounds"] = [e["bounds"][0], e["bounds"][1] - 710, e["bounds"][2], e["bounds"][3] - 710]
        assert fx.find_stepper(ELS + twice, twice_img) is None
    assert (fx.sign_in_box(img, (366, 1728, 449, 1810)), fx.sign_in_box(img, (828, 1726, 916, 1814))) == ("-", "+")
    assert fx.sign_in_box(img, (600, 1754, 675, 1787)) == ""
    ring = _ring_buttons()
    assert (fx.sign_in_box(ring, (52, 52, 148, 148)), fx.sign_in_box(ring, (252, 52, 348, 148))) == ("-", "+")
    # the observation tags them too, so the model sees "− 1 +", not two images
    assert (glyph_sign(ring, (52, 52, 148, 148), 720), glyph_sign(ring, (252, 52, 348, 148), 720)) == ("−", "+")


def _pending(extras):
    return build_pending_choice_payload(
        choice_id="c", session_id=None, kind="form_options", question="?",
        options=[{"id": "1", "label": "A", "group": "G"}], multi_select=True, extras=extras)


def test_card_answer_keeps_only_what_the_card_offered():
    ans = {"choice_id": "c", "type": "options", "option_ids": ["1"], "note": " ít  đá ", "quantity": 3}
    out, err = validate_choice_selection(ans, _pending({"note": {}, "quantity": {"value": 1}}))
    assert err is None and out["note"] == "ít đá" and out["quantity"] == 3
    assert user_answer_summary(out).endswith('Số lượng -> 3; Ghi chú -> "ít đá"')
    out, _ = validate_choice_selection(ans, _pending(None))
    assert "note" not in out and "quantity" not in out
    offered = _pending({"note": {}, "quantity": {"value": 3}})
    assert "quantity" not in validate_choice_selection(ans, offered)[0]  # unchanged
    for bad in ({"quantity": 0}, {"quantity": 100}, {"note": "x" * 201}):
        assert validate_choice_selection({**ans, **bad}, offered)[0] is None
    # text boxes (L-186): typed text kept; any box may stay empty, even a required one (L-189)
    ok, err, norm = validate_ask_user_choice_args({
        "kind": "form_options", "question": "Điền giúp mình",
        "options": [{"label": "Gặp mặt ở sảnh", "group": "Hướng dẫn giao đơn *"},
                    {"label": "Khác", "group": "Hướng dẫn giao đơn *"},
                    {"label": "Không áp dụng cho địa chỉ này"}],
        "text_fields": [{"label": "Thông tin khác", "required": True, "skip_label": "Không áp dụng cho địa chỉ này"},
                        {"label": "Thêm hướng dẫn cho tài xế"}],
    })
    assert ok, err
    fields, pending = norm["extras"]["fields"], {**norm, "choice_id": "c1"}
    assert [(f["id"], f["required"]) for f in fields] == [("f1", True), ("f2", False)]
    assert "skip_label" not in fields[0] and len(norm["options"]) == 3  # the switch stays an option
    empty, why = validate_choice_selection({"choice_id": "c1", "type": "options", "option_ids": ["1", "3"]}, pending)
    assert empty and "fields" not in empty, why
    text = fields_instruction([], fields)
    assert "'Thông tin khác' -> leave it empty" in text and "'Thêm hướng dẫn cho tài xế' -> leave it empty" in text
    # pinned as a user instruction, so a MUST DO "fill the empty boxes" no longer pushes typing (L-198)
    from artemis.agents.flash.form_extras import left_empty_note
    from artemis.agents.flash.user_rules import UserRules, render_rules_block
    rules = UserRules(must_do=["Điền thông tin vào các ô trống"])
    rules.add_note(left_empty_note(["Thông tin khác"]), "card", kind="instruction")
    block = render_rules_block(rules)
    assert block.index("MUST DO") < block.index("Leave 'Thông tin khác' empty")
    typed, err = clean_extras_answer({"field_values": [{"id": "f1", "text": "  Toa B   tang 5 "}]}, pending)
    assert not err and typed["fields"] == [{"id": "f1", "label": "Thông tin khác", "text": "Toa B tang 5"}]
    assert "type exactly 'Toa B tang 5'" in fields_instruction(typed["fields"], fields)
    ok, err, _ = validate_ask_user_choice_args({"kind": "form_options", "question": "Số tầng?", "options": [],
                                               "text_fields": [{"label": "Thông tin khác", "required": True}]})
    assert ok, err  # a card of text boxes only


def _extras_runner(numbers):
    r = _runner()
    r.controller = MagicMock()
    r._frame_bytes = AsyncMock(return_value=SHOT)
    r._capture_live_shot_bytes = AsyncMock(return_value=SHOT)
    r._refresh_live_state = AsyncMock()
    r._raise_if_device_offline = lambda **k: None
    r.executor = SimpleNamespace(
        pre_screenshot_bytes=None, execute=AsyncMock(return_value=SimpleNamespace(status="success")))
    return r, patch.object(fx, "_read_number", side_effect=numbers)


@pytest.mark.asyncio
async def test_quantity_is_tapped_and_read_back_and_a_stuck_counter_goes_to_the_model():
    r, reads = _extras_runner([1, 2, 3])
    with reads:
        text = await r._apply_form_extras({"quantity": 3}, SimpleNamespace(indexed_elements=ELS, latest_screenshot=SHOT), "t")
    assert r.executor.execute.await_count == 2 and "quantity 3" in text and not r._pending_form_extras
    assert r.ctx._form_applier_trusted_tap is False
    r, reads = _extras_runner([1, 1, 1, 1])
    with reads:
        text = await r._apply_form_extras({"quantity": 3}, SimpleNamespace(indexed_elements=ELS, latest_screenshot=SHOT), "t")
    assert r.executor.execute.await_count == 1 and "set the quantity to 3" in text
    r._form_memory = None
    main = max((e for e in ELS if e["bounds"][1] > 2400), key=lambda e: e["bounds"][2] - e["bounds"][0])
    tap = {"target": main["index"]}
    assert "quantity to 3" in r._pending_extras_tap("click", tap, ELS)
    assert r._pending_extras_tap("click", tap, ELS)
    assert r._pending_extras_tap("click", tap, ELS) is None  # never traps the run


@pytest.mark.asyncio
async def test_note_is_typed_and_back_closes_only_an_open_keyboard():
    for shown, calls in ((True, ["input_text", "press_key"]), (None, ["input_text"]), (False, ["input_text"])):
        r, reads = _extras_runner([1])
        st = SimpleNamespace(indexed_elements=ELS, latest_screenshot=SHOT)

        async def refresh(state):
            state.indexed_elements = [*ELS, {"index": 90, "text": "Ít đá nhé", "bounds": [60, 1340, 500, 1400]}]
            return True

        r._refresh_live_state = refresh
        with reads, patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=shown)):
            text = await r._apply_form_extras({"note": "ít đá nhé"}, st, "t")
        assert [c.args[0] for c in r.executor.execute.await_args_list] == calls
        assert "note 'ít đá nhé'" in text and not r._pending_form_extras


@pytest.mark.asyncio
@pytest.mark.parametrize("extra,swipes", [({"note": "xx"}, 2), ({"quantity": 1}, 2), ({}, 0)])
async def test_extras_out_of_sight_are_scrolled_to(extra, swipes):
    """Run 8e3f3281: the user scrolled up while the card was open, the note was given up and the form went without."""
    r, reads = _extras_runner([1])
    top = [{"index": 1, "text": "Size", "data_kind": "text", "bounds": [40, 900, 300, 960]}]
    st, way = SimpleNamespace(indexed_elements=top, latest_screenshot=None), []

    async def swipe(direction, state, *_, **_k):
        way.append(direction)
        if len(way) == 2:
            state.indexed_elements, state.latest_screenshot = ELS, SHOT
        return "moved"

    r._plain_swipe = swipe
    with reads, patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=False)):
        await r._apply_form_extras(extra, st, "t")
    assert way == ["down"] * swipes
    assert [c.args[0] for c in r.executor.execute.await_args_list] == (["input_text"] if "note" in extra else [])


@pytest.mark.asyncio
async def test_a_form_without_a_note_box_ends_the_search_at_its_end():
    r, reads = _extras_runner([1])
    r._plain_swipe = AsyncMock(side_effect=["moved", "end"])
    top = [{"index": 1, "text": "Size", "data_kind": "text", "bounds": [40, 900, 300, 960]}]
    with reads:
        out = await r._apply_form_extras({"note": "xx"}, SimpleNamespace(indexed_elements=top, latest_screenshot=None), "t")
    assert r._plain_swipe.await_count == 2 and not r.executor.execute.await_count and "type the user's note 'xx'" in out


@pytest.mark.asyncio
async def test_note_is_not_confirmed_from_the_screen_read_before_typing():
    """L-243: the look after typing failed; the old screen already showed a text close to the note."""
    r, reads = _extras_runner([1])
    r._refresh_live_state = AsyncMock(return_value=False)
    st = SimpleNamespace(
        indexed_elements=[*ELS, {"index": 90, "text": "Ít đá nhé", "bounds": [60, 1340, 500, 1400]}],
        latest_screenshot=SHOT)
    with reads, patch("artemis.mcp.actuators.adb._keyboard_shown", AsyncMock(return_value=False)):
        await r._apply_form_extras({"note": "ít đá nhé"}, st, "t")
    assert r._pending_form_extras == {"note": "ít đá nhé"}


# --- L-186: no text the user never gave ---


class _Guard(TypedSourceGuardMixin):
    def __init__(self, goal, verdict=None):
        self.goal = goal
        self.user_rules = None
        self.user_choice_enabled = True
        self.calls = 0
        self._verdict = verdict

    def _resolve_safety_judge_llm(self):
        if self._verdict is None:
            return None
        guard = self

        class _Llm:
            async def ainvoke(self, _msgs):
                guard.calls += 1
                return SimpleNamespace(content=json.dumps({"from_user": guard._verdict, "reason": "x"}))

        return _Llm()


def _st(*texts):
    return SimpleNamespace(indexed_elements=[{"index": i, "text": t} for i, t in enumerate(texts)])


@pytest.mark.asyncio
async def test_made_up_text_and_the_box_example_are_refused():
    """Grab run 0f43110f typed a driver note nobody wrote; device run 96cf7bf6 typed the box's example hint."""
    g = _Guard("hãy điền thông tin cần thiết rồi xác nhận địa chỉ", verdict=False)
    made_up = "Giao đến sảnh chung cư, gọi điện khi đến nơi."
    msg = await g._unsourced_text("input_text", {"text": made_up}, _st("Thông tin khác *"))
    assert msg and "text_fields" in msg and "as an option" in msg and g._last_guard_event["guard"] == "unsourced_text"
    assert await g._unsourced_text("input_text", {"text": made_up}, _st()) and g.calls == 1  # asked once
    hint = SimpleNamespace(indexed_elements=[
        {"index": 13, "text": "Tòa nhà, số tầng, số phòng", "data_kind": "text", "bounds": [30, 496, 340, 526]},
        {"index": 14, "text": "VD: Tòa A, tầng 3, phòng 302", "data_kind": "block", "editable": True,
         "bounds": [33, 537, 689, 624]},
        {"text": "VD: Tòa A, tầng 3, phòng 302", "bounds": [58, 565, 500, 600]},
    ])
    assert await g._unsourced_text("input_text", {"text": "Tòa A, tầng 3, phòng 302", "target": 14}, hint)
    # the user already left that box empty on the card: no new question, go on (device run 5e9c05a2, L-198)
    g._fields_left_empty = ["Tòa nhà, số tầng, số phòng"]
    msg = await g._unsourced_text("input_text", {"text": "Tòa A, tầng 3, phòng 302", "target": 14}, hint)
    assert "left 'Tòa nhà, số tầng, số phòng' empty: do not type" in msg and "ask_user_choice" not in msg
    assert "Go on with the next step" in msg
    # a box the card's empty answer cannot be tied to: no claim about it, no question (L-237)
    other = SimpleNamespace(indexed_elements=[{"index": 30, "text": "Mã giảm giá", "data_kind": "input",
                                               "bounds": [33, 900, 689, 980]}])
    msg = await g._unsourced_text("input_text", {"text": "Tòa A, tầng 3, phòng 302", "target": 30}, other)
    assert "Tòa nhà, số tầng" not in msg and "empty" not in msg
    # an option the user picked on that card is on screen, but it is not text for another box (device run ffacd29d)
    picked = _st("Gặp mặt ở sảnh")
    g._fields_left_empty, g._typed_source_verdicts = [], {}
    assert await g._unsourced_text("input_text", {"text": "Gặp mặt ở sảnh"}, picked) is None
    g._form_fields_answered = True
    assert await g._unsourced_text("input_text", {"text": "Gặp mặt ở sảnh"}, picked)
    # what the agent typed in an earlier task is not the user's
    goal = "điền thông tin\n[Chat context]\nPrevious request: tìm phở\nOutcome: typed 'Giao đến sảnh' into the note"
    assert user_requests(goal) == ["điền thông tin\n", " tìm phở"]


@pytest.mark.asyncio
async def test_user_given_text_passes_and_only_a_reworded_value_asks_the_model():
    g = _Guard("tìm trà sữa maycha, email test@example.com", verdict=False)
    for text, screen in (("Trà sữa MayCha", ()), ("test@example.com", ()), ("MÃ123", ("Mã: MÃ123",))):
        assert await g._unsourced_text("input_text", {"text": text}, _st(*screen)) is None
    g._remember_user_text("Toa B tang 5")  # a card answer
    assert await g._unsourced_text("input_text", {"text": "Toa B tang 5"}, _st()) is None and g.calls == 0
    g = _Guard("đặt hai ly", verdict=True)
    assert await g._unsourced_text("input_text", {"text": "2"}, _st()) is None and g.calls == 1
    assert await _Guard("đặt hai ly", verdict=None)._unsourced_text("input_text", {"text": "2"}, _st())  # no model: ask


# address form of device run 43c57a29 (720x1280); a text box is a block marked editable in the live list
ADDRESS_ELS = [
    {"index": 11, "text": "Thông tin khác *", "data_kind": "text", "bounds": [30, 440, 260, 478]},
    {"index": 12, "text": "Tòa nhà, số tầng, số phòng", "data_kind": "text", "bounds": [30, 486, 340, 516]},
    {"index": 13, "text": "VD: Tòa A, tầng 3, phòng 302", "data_kind": "block", "editable": True,
     "bounds": [33, 537, 689, 624]},
    {"index": 14, "text": "Không áp dụng cho địa chỉ này", "data_kind": "text", "bounds": [31, 660, 420, 693]},
    {"index": 15, "text": "Không áp dụng cho địa chỉ này", "data_kind": "switch", "bounds": [599, 646, 689, 700]},
    {"index": 16, "text": "Hướng dẫn giao đơn *", "data_kind": "text", "bounds": [30, 745, 320, 782]},
    {"index": 17, "text": "Bình thường", "data_kind": "radio", "bounds": [30, 820, 400, 860]},
]


def test_card_keeps_only_real_text_boxes():
    """Device runs ba513660 / 7f6fc0f6: 'Số lượng' (a − 1 + stepper), 'Mức đá (ví dụ…)' (a radio group) and the
    note box again were put on the card as text boxes. A switch under a box is left alone (L-189)."""
    note = {"note": {"title": "Lưu ý cho quán", "hint": "x"}}
    made_up = [{"id": "f1", "label": "Số lượng", "required": True}, {"id": "f2", "label": "Lưu ý cho quán"},
               {"id": "f3", "label": "Hướng dẫn giao đơn (ví dụ: gặp ở sảnh)"},
               {"id": "f4", "label": "Tòa nhà, số tầng, số phòng", "required": True}]
    assert [f["id"] for f in verify_text_fields(made_up, [ADDRESS_ELS], note)] == ["f4"]


# --- page stitching on short pages and near-threshold headings ---


def test_each_group_comes_once_with_its_own_heading():
    """Device runs: 7f6fc0f6 (the half swipe back went above the previous screen and every option came twice),
    e4c5b0d4 ('Lưu' + 'ý cho quán' read as one line on the next screen: the 169 px scroll was refused),
    cd13fd68 (bold "Ghi chú thêm" read 32 px high, under the fragment bar: its options joined "Lớp kem phủ")."""
    s = _fixture("short_page_gap_above.json")
    assert fs.gap_screen_is_above([s["initial"], s["down_1"]], s["down_2"], s["down_3"], s["gap_3"])

    def rows(*labels):
        return [{"text": t, "bounds": [40, 300 + 90 * i, 400, 340 + 90 * i]} for i, t in enumerate(labels)]

    assert not fs.gap_screen_is_above([rows("Kích cỡ", "Size M")], rows("Mức đá", "Bình thường"),
                                      rows("Topping", "Thạch"), rows("Bình thường", "Ít", "Topping"))
    s = _fixture("split_line_short_scroll.json")
    shift = fs.pair_scroll_shift(s["down_1"], s["down_2"], 1280)
    assert shift is not None and abs(shift[0] - 169) < 6
    groups = fs.stitch_and_group(_fixture("seven_groups_cd13fd68.json"), width=720, height=1280)["groups"]
    assert [(g["title"], len(g["options"])) for g in groups] == [
        ("Kích cỡ", 3), ("Lượng đá", 3), ("Lượng đường", 3), ("Loại sữa", 4), ("Topping", 7), ("Lớp kem phủ", 3),
        ("Ghi chú thêm", 3)]


# --- run 900accb5 (L-221): "go on" means go on ---


@pytest.mark.asyncio
async def test_go_on_is_tapped_by_the_system_and_not_asked_again_by_the_safety_check():
    """Run 900accb5: the user chose "go on", the model reported done twice more and then the safety check showed
    a second card for the same 'Kiểm tra địa chỉ'."""
    r, wait, judge = _stop_runner(_NOT_THERE, {"type": "option", "option_id": "1"})
    taps = []

    async def click(idx, what, frame, tc_id, state, **_):
        taps.append((idx, what))
        return True

    r._system_click = click
    text = await _report(r, wait, judge)
    assert taps == [(32, "Kiểm tra địa chỉ")]
    assert r._stop_point_tapped  # the runner captures the new screen before the next turn
    assert "the system tapped [32] 'Kiểm tra địa chỉ'" in text and "never tap that one" in text
    # the model taps it itself (tap failed): the "unsure" safety card is not shown a second time
    st = SimpleNamespace(indexed_elements=_SUMMARY, latest_screenshot=None)
    with patch("artemis.agents.flash.commitment_gate._wait_for_user_choice_fn", lambda: wait):
        allowed, note = await r._confirm_flagged_tap(
            action_name="click", target_label="Kiểm tra địa chỉ", verdict="unsure", reason="r", state=st)
        assert allowed and note is None and wait.await_count == 1
        # a forbidden verdict, or another control, is still asked
        await r._confirm_flagged_tap(
            action_name="click", target_label="Đặt đơn", verdict="unsure", reason="r", state=st)
    assert wait.await_count == 2


@pytest.mark.asyncio
async def test_go_on_tap_failure_falls_back_to_telling_the_model():
    r, wait, judge = _stop_runner(_NOT_THERE, {"type": "option", "option_id": "1"})

    async def click(*a, **_):
        raise RuntimeError("no executor")

    r._system_click = click
    assert "tap [32] 'Kiểm tra địa chỉ' now" in await _report(r, wait, judge)


def test_completion_refusals_are_counted_per_screen():
    """Run 900accb5: refusals on the cart screen ended the run "failed" at the first report on the address
    screen."""
    r = _runner()
    r.user_rules = SimpleNamespace(must_do=['User pick: "Shop A"'])
    r._completion_checks_armed = lambda: True
    r._completion_evidence = lambda: None
    cart = SimpleNamespace(indexed_elements=_SUMMARY)
    address = SimpleNamespace(indexed_elements=[
        {"index": 1, "text": "Chi tiết địa chỉ"}, {"index": 2, "text": "Xác nhận địa chỉ"},
        {"index": 3, "text": "Hướng dẫn giao đơn"}])
    with patch("artemis.agents.flash.runner.verify_completion_checks", return_value=("ungrounded", "omitted")):
        for _ in range(2):
            assert r._check_completion_verification({"status": "completed"}, cart, None)
        args = {"status": "completed"}
        assert r._check_completion_verification(args, address, None) and args["status"] == "completed"


@pytest.mark.asyncio
async def test_runner_reads_the_new_screen_after_the_system_go_on_tap(tmp_path):
    """L-221 review: the runner returned the screenshot and SVG from before the system tap, so the next turn
    would have aimed at the old screen."""
    from artemis.agents.flash.runner import FlashRunner, _TurnRecord
    from artemis.graph.state import State
    from test_flash_user_choice import _make_context

    ctx = _make_context(tmp_path=tmp_path, user_choice_enabled=True)
    ctx.device = SimpleNamespace(device_width=1280, device_height=2772)
    with patch("artemis.controllers.unified_controller.get_driver"):
        r = FlashRunner(ctx, goal="đi tới trang đặt hàng thì dừng")

    async def refusal(args, state):
        r._stop_point_tapped = True
        return "Not finished yet: the user chose to go on, so the system tapped [32] 'Kiểm tra địa chỉ' for you."

    r._stopped_short_refusal = refusal
    r._reobserve_after_resume = AsyncMock(return_value=(b"NEW", "<svg new/>"))
    state = State.initial("x")
    state.indexed_elements = list(_SUMMARY)
    call = {"id": "tc1", "name": "report_task_status", "args": {"status": "completed", "explanation": "x"}}
    msgs: list = []
    out = await r._process_tool_calls([call], state, msgs, "t", {}, b"OLD", "<svg old/>", 0, _TurnRecord())
    assert out[0] is None and out[1] == b"NEW" and out[2] == "<svg new/>"
    assert "system tapped" in msgs[-1].content and not r._stop_point_tapped


def test_a_note_box_that_holds_text_is_offered_with_it():
    """L-306: a note left from an earlier visit hid the box from the card."""
    from artemis.vision.svg_observation import build_svg_observation

    shot = (Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression" / "note_box_holding_text.jpg").read_bytes()
    note = fx.detect_form_extras([(build_svg_observation(shot)["elements"], shot)])["note"]
    assert note["title"] == "Thêm lưu ý cho quán" and note["value"].lower() == "xx" and not note["hint"]


def _outlined(text_y):
    img = np.full((2772, 1280, 3), 255, np.uint8)
    cv2.rectangle(img, (48, 1760), (1236, 2071), (120, 120, 120), 3)
    cv2.putText(img, "Save this place", (100, text_y), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (20, 20, 20), 4)
    return img


@pytest.mark.parametrize("text_y,found", [(1840, True), (1935, False)])
def test_an_outlined_card_with_its_text_in_the_middle_is_no_note_box(text_y, found):
    el = {"index": 1, "text": "Save this place", "data_kind": "outline", "bounds": [48, 1760, 1236, 2071]}
    assert bool(fx.find_note_box([el], _outlined(text_y))) is found
