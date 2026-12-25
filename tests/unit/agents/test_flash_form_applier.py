"""Unit tests for deterministic FormApplierMixin and its pure helpers (L-172)."""

from __future__ import annotations

import asyncio
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from PIL import Image, ImageDraw
import pytest

from artemis.agents.flash.form_applier import (
    extract_probe_screen_rows,
    locate_on_probe_map,
    match_screen_rows,
    vertical_layout_shift,
)
from artemis.agents.flash.runner import FlashRunner
from artemis.clients.screen_client_factory import DeviceOfflineError
from artemis.mcp.commitment_gate import CommitmentBlockError, CommitmentGateMixin

FIX_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "scroll_anchor"


def _make_striped_image(w: int = 360, h: int = 780, *, shift_below: int = 0, timer_text: str = "05:00") -> Image.Image:
    """Synthetic form image with crisp horizontal rows + a countdown timer badge in top-right."""
    img = Image.new("RGB", (w, h), (250, 250, 250))
    draw = ImageDraw.Draw(img)
    # Countdown badge in the top band (changes without moving the form)
    draw.rectangle([w - 95, 16, w - 12, 46], fill=(220, 40, 40))
    draw.text((w - 86, 22), timer_text, fill=(255, 255, 255))
    # Distinct row stripes across the body
    rows = [120, 185, 255, 330, 400, 475, 550, 620]
    for i, ry in enumerate(rows):
        y = ry + (shift_below if ry > 220 else 0)
        if 0 <= y < h - 30:
            bar_w = 110 + (i % 3) * 65
            shade = 35 + (i % 4) * 28
            draw.rectangle([28, y, 28 + bar_w, y + 18], fill=(shade, shade, shade))
            draw.line([16, y + 36, w - 16, y + 36], fill=(210, 210, 210), width=2)
    return img


def test_vertical_layout_shift_ignores_timer_and_catches_dynamic_expansion():
    pre = _make_striped_image(timer_text="05:00")
    post_timer = _make_striped_image(timer_text="04:59")
    # Small countdown badge change inside top band leaves layout shift at 0.
    assert vertical_layout_shift(pre, post_timer, below_y=210, screen_w=360, screen_h=780) == 0.0

    # Dynamic expansion pushes all rows below y=220 down by 90 px.
    post_shifted = _make_striped_image(shift_below=90, timer_text="04:59")
    dy = vertical_layout_shift(pre, post_shifted, below_y=210, screen_w=360, screen_h=780)
    assert abs(dy - 90.0) <= 6.0


def test_locate_on_probe_map_disambiguates_identical_topping_screens_via_local_window():
    """Topping cup 1 (screen 2) and Topping cup 2 (screen 6) share identical option names;
    local window around curr_idx keeps bottom-up traversal locked to cup 2."""
    def _topping_els(y0: int = 300):
        return [
            {"text": "Sợi Pha Lê", "bounds": [120, y0, 400, y0 + 40], "data_kind": "text"},
            {"text": "Thạch Dừa", "bounds": [120, y0 + 100, 400, y0 + 140], "data_kind": "text"},
            {"text": "Sương Sáo", "bounds": [120, y0 + 200, 400, y0 + 240], "data_kind": "text"},
        ]

    probe_screens = [
        {"screen_idx": 0, "els": [{"text": "Chọn Ly Mua", "bounds": [40, 200, 300, 240]}], "rows": []},
        {"screen_idx": 1, "els": [{"text": "Topping ly 1", "bounds": [40, 200, 300, 240]}], "rows": []},
        {"screen_idx": 2, "els": _topping_els(300), "rows": [{"label": "Thạch Dừa", "label_fold": "thach dua", "y": 420.0, "group_idx": 1}]},
        {"screen_idx": 3, "els": [{"text": "Chọn Ly Tặng", "bounds": [40, 200, 300, 240]}], "rows": []},
        {"screen_idx": 4, "els": [{"text": "Trà Sữa Kem Trứng", "bounds": [40, 200, 300, 240]}], "rows": []},
        {"screen_idx": 5, "els": [{"text": "Topping ly 2", "bounds": [40, 200, 300, 240]}], "rows": []},
        {"screen_idx": 6, "els": _topping_els(300), "rows": [{"label": "Thạch Dừa", "label_fold": "thach dua", "y": 420.0, "group_idx": 3}]},
        {"screen_idx": 7, "els": [{"text": "Mức đá", "bounds": [40, 200, 300, 240]}], "rows": []},
    ]
    curr = _topping_els(320)  # shifted by -20px relative to saved screens
    loc_from_bottom = locate_on_probe_map(curr, probe_screens, curr_idx=7, height=2400)
    assert loc_from_bottom is not None
    assert loc_from_bottom[0] == 6  # stays in Topping ly 2 (screen 6), not Topping ly 1 (screen 2)
    assert abs(loc_from_bottom[1] - (-20.0)) <= 2.0


def test_match_screen_rows_separates_two_same_label_groups_on_one_screen():
    """Mức đá and Mức đường on the same screen both list Bình thường / Ít / Không."""
    els = [
        {"index": 1, "data_kind": "text", "text": "Mức đá", "bounds": [40, 200, 240, 240]},
        {"index": 2, "data_kind": "radio", "text": "", "bounds": [40, 280, 82, 322]},
        {"index": 3, "data_kind": "text", "text": "Bình thường", "bounds": [110, 284, 340, 318]},
        {"index": 4, "data_kind": "radio", "text": "", "bounds": [40, 360, 82, 402]},
        {"index": 5, "data_kind": "text", "text": "Ít", "bounds": [110, 364, 180, 398]},
        {"index": 6, "data_kind": "text", "text": "Mức đường", "bounds": [40, 520, 280, 560]},
        {"index": 7, "data_kind": "radio", "text": "", "bounds": [40, 600, 82, 642]},
        {"index": 8, "data_kind": "text", "text": "Bình thường", "bounds": [110, 604, 340, 638]},
        {"index": 9, "data_kind": "radio", "text": "", "bounds": [40, 680, 82, 722]},
        {"index": 10, "data_kind": "text", "text": "Ít", "bounds": [110, 684, 180, 718]},
    ]
    batch = [
        {"title": "Mức đá", "y": 200, "options": [{"label": "Bình thường"}, {"label": "Ít"}]},
        {"title": "Mức đường", "y": 520, "options": [{"label": "Bình thường"}, {"label": "Ít"}]},
    ]
    rows = extract_probe_screen_rows(els, batch, [4, 5], width=1080, height=2400)
    probe_screens = [{"screen_idx": 0, "els": els, "rows": rows}]
    matched = match_screen_rows(els, probe_screens, 0, 0.0, width=1080, height=2400)
    it_rows = [r for r in matched if r["label"] == "Ít"]
    assert len(it_rows) == 2
    assert {(r["group_idx"], r["index"]) for r in it_rows} == {(4, 4), (5, 9)}


def test_visible_heading_overrides_a_twin_group_screen_match():
    """Cup 1 and Cup 2 list the same drinks, so the screen match can take Cup 2's rows for Cup 1's (run
    21687d99: Cup 1's pick was ticked in Cup 2). The heading seen above the row on the live screen decides."""
    els = [
        {"index": 1, "data_kind": "text", "text": "Chọn Ly 2", "bounds": [40, 200, 300, 250]},
        {"index": 2, "data_kind": "radio", "text": "", "bounds": [40, 300, 82, 342]},
        {"index": 3, "data_kind": "text", "text": "Choco Mint M", "bounds": [110, 304, 400, 338]},
    ]
    # the probe map (wrongly matched to Cup 1's screen) says this row is group 0
    probe_screens = [
        {"screen_idx": 0, "els": els, "rows": [
            {"label": "Choco Mint M", "label_fold": "choco mint m", "y": 321.0, "group_idx": 0, "unavailable": False}
        ]}
    ]
    titles = ["chon ly 1", "chon ly 2"]
    plain = match_screen_rows(els, probe_screens, 0, 0.0, width=1080, height=2400)
    assert [r["group_idx"] for r in plain] == [0]
    fixed = match_screen_rows(els, probe_screens, 0, 0.0, width=1080, height=2400, group_title_folds=titles)
    assert [r["group_idx"] for r in fixed] == [1]
    # no heading above the row on screen: the map is kept
    below = [dict(els[0], bounds=[40, 600, 300, 650]), els[1], els[2]]
    kept = match_screen_rows(below, probe_screens, 0, 0.0, width=1080, height=2400, group_title_folds=titles)
    assert [r["group_idx"] for r in kept] == [0]


@pytest.mark.asyncio
async def test_applier_right_side_radio_and_checkbox_toggle_recovery():
    """Handles right-side controls (like Address details) and recovers when a checkbox toggles off."""
    els = [
        {"index": 1, "data_kind": "text", "text": "Delivery instructions", "bounds": [40, 120, 420, 160]},
        {"index": 2, "data_kind": "text", "text": "Meet at lobby", "bounds": [40, 220, 320, 260]},
        {"index": 3, "data_kind": "radio", "text": "", "bounds": [920, 218, 972, 270]},  # RIGHT side
        {"index": 4, "data_kind": "text", "text": "Extra napkins", "bounds": [40, 340, 340, 380]},
        {"index": 5, "data_kind": "checkbox", "text": "", "bounds": [920, 338, 972, 390]},  # RIGHT side
        {"index": 6, "data_kind": "text", "text": "Sold out sauce", "bounds": [40, 460, 340, 500], "unavailable": True},
        {"index": 7, "data_kind": "checkbox", "text": "", "bounds": [920, 458, 972, 510], "unavailable": True},
    ]
    rows = [
        {"label": "Meet at lobby", "label_fold": "meet at lobby", "y": 244.0, "group_idx": 0, "unavailable": False},
        {"label": "Extra napkins", "label_fold": "extra napkins", "y": 364.0, "group_idx": 0, "unavailable": False},
        {"label": "Sold out sauce", "label_fold": "sold out sauce", "y": 484.0, "group_idx": 0, "unavailable": True},
    ]
    clicks: list[dict] = []

    class _Exec:
        session = None

        async def execute(self, name, args, tc_id, state, *, skip_observe=False, **kw):
            assert skip_observe is True
            clicks.append(dict(args))
            return SimpleNamespace(status="success", text_summary="Tapped.", metadata={})

    runner = object.__new__(FlashRunner)
    runner._capture_live_shot_bytes = AsyncMock(return_value=b"img")
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1080, device_height=2400, device_id="t"))
    runner.executor = _Exec()
    runner.controller = MagicMock()
    runner._form_probe_map = {
        "start_els": els,
        "pinned_keys": set(),
        "scrolled": 0,
        "span": 520,
        "at_bottom": False,
        "group_titles": ["Delivery instructions"],
        "screens": [{"screen_idx": 0, "els": els, "rows": rows}],
    }
    runner._pending_form_selections = [
        {"group": "Delivery instructions", "label": "Meet at lobby", "verified": False, "seen": False},
        {"group": "Delivery instructions", "label": "Extra napkins", "verified": False, "seen": False},
        {"group": "Delivery instructions", "label": "Sold out sauce", "verified": False, "seen": False},
    ]
    state = SimpleNamespace(indexed_elements=els, latest_screenshot=b"fake_pre")

    tick_boxes_seen: list[list[tuple]] = []

    def _fake_tick(pre, post, boxes, sw):
        tick_boxes_seen.append(list(boxes))
        # the radio fills; the tap on "Extra napkins" cleared a box that was on; the second tap fills it
        return ("filled", "cleared", "filled")[len(tick_boxes_seen) - 1]

    async def look(state):
        state.indexed_elements = [{**e, "data_state": "unchecked"} if e["index"] == 5 else e for e in els]

    runner._refresh_live_state = look

    with (
        patch("artemis.agents.flash.form_applier.tick_change", side_effect=_fake_tick),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0),
    ):
        summary = await runner._apply_form_selections(state, "tc_right", skip_final_observe=True)

    assert summary is not None
    assert summary["applied_count"] == 2
    assert len(summary["remaining"]) == 1 and "unavailable" in summary["remaining"][0]
    # App-locked/unavailable pick is released from hard CTA blocking (L-212, run de0134c1)
    sold_out_sel = runner._pending_form_selections[2]
    assert sold_out_sel["verified"] is True and sold_out_sel.get("unavailable_skipped") is True
    # Radio tapped once (idx 3), checkbox again after the look showed it empty (L-276), unavailable never tapped
    assert [c["target"] for c in clicks] == [3, 5, 5]
    # tick_change received the exact RIGHT-side control boxes (x=920..972), not left of label
    assert tick_boxes_seen[0] == [(920, 218, 972, 270)]
    assert tick_boxes_seen[1] == [(920, 338, 972, 390)]


@pytest.mark.asyncio
async def test_applier_replays_real_promo_form_screens_bottom_up():
    """Replays the real 14-screen probe of promo_form_probe_3.json bottom-up and applies all 10 picks."""
    d = json.loads((FIX_DIR / "promo_form_probe_3.json").read_text(encoding="utf-8"))
    screens, w, h = d["screens"], d["width"], d["height"]

    class _Exec:
        session = None

        def __init__(self):
            self.pos = 0
            self.clicks: list[tuple[int, dict]] = []
            self.swipes: list[str] = []

        async def execute(self, name, args, tc_id, state, *, skip_observe=False, **kw):
            if name == "swipe":
                self.swipes.append(args["direction"])
                new = self.pos + (1 if args["direction"] == "down" else -1)
                if 0 <= new < len(screens):
                    self.pos = new
                    state.indexed_elements = screens[new]
                    return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})
                return SimpleNamespace(status="success", text_summary="No visible change.", metadata={})
            if name == "click":
                self.clicks.append((self.pos, dict(args)))
                return SimpleNamespace(status="success", text_summary="Tapped.", metadata={})
            return SimpleNamespace(status="success", text_summary="OK.", metadata={})

    ex = _Exec()
    runner = object.__new__(FlashRunner)
    runner._capture_live_shot_bytes = AsyncMock(return_value=b"img")
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"))
    runner.executor = ex
    runner.controller = MagicMock()
    runner._user_choice_max_form_options = 80
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=screens[0], latest_screenshot=b"img")
    args = {
        "kind": "form_options",
        "question": "?",
        "options": [{"id": "1", "label": "Trà Lựu Đỏ Thạch Dừa L", "group": "Chọn Ly Mua"}],
    }
    await runner._collect_form_groups_across_scrolls(state, args, "tc_promo_bu", keep_at_bottom=True)
    assert runner._form_probe_map is not None
    assert runner._form_probe_map["at_bottom"] is True
    assert ex.swipes.count("up") == 0  # stayed at bottom after probe

    titles = runner._form_probe_map["group_titles"]
    picks = [
        (titles[0], "Trà Lựu Đỏ Thạch Dừa L"),
        (titles[1], "Sợi Pha Lê"),
        (titles[1], "Thạch Dừa"),
        (titles[1], "Kem Trứng Khè"),
        (titles[2], "Trà Sữa Trân Châu Hồ Phách L"),
        (titles[3], "Sợi Pha Lê"),
        (titles[3], "Thạch Dừa"),
        (titles[3], "Kem Trứng Khè"),
        (titles[4], "Ít"),
        (titles[5], "Ít"),
    ]
    runner._pending_form_selections = [
        {"group": g, "label": lb, "verified": False, "seen": False} for g, lb in picks
    ]

    with (
        patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0),
    ):
        summary = await runner._apply_form_selections(state, "tc_promo_bu", skip_final_observe=True)

    assert summary is not None
    assert summary["applied_count"] == 10
    assert summary["remaining"] == []
    assert summary["stop_reason"] == "completed"
    # Verify bottom-up: Mức đường / Mức đá tapped near the end screens, Chọn Ly Mua near screen 0
    assert ex.clicks[0][0] >= len(screens) - 3
    assert ex.clicks[-1][0] <= 2


@pytest.mark.asyncio
async def test_applier_stops_on_timeout_offline_cancel_and_dynamic_layout():
    els = [
        {"index": 1, "data_kind": "text", "text": "Size", "bounds": [40, 120, 200, 160]},
        {"index": 2, "data_kind": "radio", "text": "", "bounds": [40, 220, 82, 262]},
        {"index": 3, "data_kind": "text", "text": "Large", "bounds": [110, 224, 260, 258]},
        {"index": 4, "data_kind": "checkbox", "text": "", "bounds": [40, 320, 82, 362]},
        {"index": 5, "data_kind": "text", "text": "Extra ice", "bounds": [110, 324, 280, 358]},
    ]
    rows = [
        {"label": "Large", "label_fold": "large", "y": 241.0, "group_idx": 0, "unavailable": False},
        {"label": "Extra ice", "label_fold": "extra ice", "y": 341.0, "group_idx": 0, "unavailable": False},
    ]

    def _make_runner(exec_obj):
        r = object.__new__(FlashRunner)
        r._capture_live_shot_bytes = AsyncMock(return_value=b"img")
        r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1080, device_height=2400, device_id="t"))
        r.executor = exec_obj
        r.controller = MagicMock()
        r._form_probe_map = {
            "start_els": els,
            "pinned_keys": set(),
            "scrolled": 0,
            "span": 520,
            "at_bottom": False,
            "group_titles": ["Size"],
            "screens": [{"screen_idx": 0, "els": els, "rows": rows}],
        }
        r._pending_form_selections = [
            {"group": "Size", "label": "Large", "verified": False, "seen": False},
            {"group": "Size", "label": "Extra ice", "verified": False, "seen": False},
        ]
        return r

    # 1. Timeout immediately hands over remaining
    ex_ok = SimpleNamespace(session=None, execute=AsyncMock(return_value=SimpleNamespace(status="success", text_summary="OK")))
    r1 = _make_runner(ex_ok)
    s1 = await r1._apply_form_selections(SimpleNamespace(indexed_elements=els, latest_screenshot=b"img"), "tc_to", timeout_s=0.0, skip_final_observe=True)
    assert s1 is not None and s1["stop_reason"] == "timeout" and len(s1["remaining"]) == 2

    # 2. A tap that moves the rows: the screen is read again before the next tap, never stale coords (run 06fb4b07)
    ex_dyn = SimpleNamespace(session=None, execute=AsyncMock(return_value=SimpleNamespace(status="success", text_summary="OK")))
    r2 = _make_runner(ex_dyn)
    # 40 px, as the price line in run 06fb4b07; a larger jump leaves the row unmatched, so it is never tapped
    moved = [{**e, "bounds": [e["bounds"][0], e["bounds"][1] + 40, e["bounds"][2], e["bounds"][3] + 40]}
             if e["index"] >= 4 else e for e in els]
    reads = []

    async def refresh(state):
        reads.append(ex_dyn.execute.await_count)
        state.indexed_elements = moved

    r2._refresh_live_state = refresh
    with (
        patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=40.0),
    ):
        s2 = await r2._apply_form_selections(SimpleNamespace(indexed_elements=els, latest_screenshot=b"img"), "tc_dyn", skip_final_observe=True)
    assert s2 is not None and s2["applied_count"] == 2 and reads[0] == 1  # re-read after tap 1, before tap 2
    second = ex_dyn.execute.await_args_list[1].args[1]
    assert second["target_description"] == "Extra ice" and second["target"] == 4
    # shifts that never stop end the pass instead of looping
    r3 = _make_runner(ex_ok)
    r3._refresh_live_state = AsyncMock()
    r3._pending_form_selections = [{"group": "Size", "label": "Large", "verified": False, "seen": False}] + [
        {"group": "Size", "label": f"Gone {i}", "verified": False, "seen": False} for i in range(3)]
    with (
        patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=110.0),
    ):
        s3 = await r3._apply_form_selections(SimpleNamespace(indexed_elements=els, latest_screenshot=b"img"), "tc_dyn3", skip_final_observe=True)
    assert s3 is not None and s3["applied_count"] == 1

    # 3. DeviceOfflineError and CancelledError propagate cleanly
    ex_off = SimpleNamespace(session=None, execute=AsyncMock(side_effect=DeviceOfflineError("t", "offline")))
    with pytest.raises(DeviceOfflineError):
        await _make_runner(ex_off)._apply_form_selections(SimpleNamespace(indexed_elements=els, latest_screenshot=b"img"), "tc_off", skip_final_observe=True)

    ex_can = SimpleNamespace(session=None, execute=AsyncMock(side_effect=asyncio.CancelledError()))
    with pytest.raises(asyncio.CancelledError):
        await _make_runner(ex_can)._apply_form_selections(SimpleNamespace(indexed_elements=els, latest_screenshot=b"img"), "tc_can", skip_final_observe=True)


@pytest.mark.asyncio
async def test_commitment_gate_trusted_applier_tap_policy():
    """User-picked FormApplier tap skips Prompt-2 even under custom MUST NOT, while keeping live pixel guard."""
    import base64
    from io import BytesIO
    from PIL import Image

    def _png_bytes(color: tuple[int, int, int]) -> bytes:
        buf = BytesIO()
        Image.new("RGB", (108, 240), color).save(buf, format="PNG")
        return buf.getvalue()

    img_white = _png_bytes((255, 255, 255))
    img_black = _png_bytes((0, 0, 0))
    b64_white = base64.b64encode(img_white).decode("ascii")
    b64_black = base64.b64encode(img_black).decode("ascii")

    class _DummyExec(CommitmentGateMixin):
        def __init__(self, *, trusted: bool, pre_bytes: bytes | None = None):
            self.commitment_mode = "forbid"
            self.ctx = SimpleNamespace(
                device=SimpleNamespace(device_width=1080, device_height=2400),
                _form_applier_trusted_tap=trusted,
            )
            self.safety_judge_llm = object()
            self.pre_screenshot_bytes = pre_bytes
            self.safety_judge_rules = SimpleNamespace(
                must_not=["Do not pick dairy toppings"],
                stop_when=[],
                no_commitment=False,
                notes=[],
            )

        def _screen_size(self):
            return 1080, 2400

        def _index_elements(self, state, index_elements):
            return index_elements if isinstance(index_elements, list) else []

    chip_els = [{"index": 5, "data_kind": "block", "text": "Size M", "bounds": [100, 400, 260, 470]}]
    fake_judge = SimpleNamespace(
        evaluate=AsyncMock(return_value=SimpleNamespace(verdict="forbid", irreversible=True, reason="forbidden dairy"))
    )

    # 1. Custom MUST NOT + user-picked applier tap + unchanged pixels -> pixel check runs, Prompt-2 skipped
    ex_trusted = _DummyExec(trusted=True, pre_bytes=img_white)
    ex_trusted._safety_judge = fake_judge
    session_same = SimpleNamespace(screenshot_b64=AsyncMock(return_value=b64_white))
    await ex_trusted._guard_commitment_action(
        session_same, "click", {"target": 5}, [[166, 181]], SimpleNamespace(), chip_els
    )
    assert session_same.screenshot_b64.await_count == 1
    assert fake_judge.evaluate.await_count == 0

    # 2. Trusted applier tap + live pixels CHANGED (page shifted/morphed) -> still blocked by pixel guard
    ex_shifted = _DummyExec(trusted=True, pre_bytes=img_white)
    ex_shifted._safety_judge = fake_judge
    session_changed = SimpleNamespace(screenshot_b64=AsyncMock(return_value=b64_black))
    with pytest.raises(CommitmentBlockError, match="changed on the live screen"):
        await ex_shifted._guard_commitment_action(
            session_changed, "click", {"target": 5}, [[166, 181]], SimpleNamespace(), chip_els
        )
    assert fake_judge.evaluate.await_count == 0

    # 3. Model-initiated tap (trusted=False, e.g. "Để AI tự chọn") + custom MUST NOT -> Prompt-2 runs & blocks
    ex_model = _DummyExec(trusted=False, pre_bytes=img_white)
    ex_model._safety_judge = fake_judge
    session_same_2 = SimpleNamespace(screenshot_b64=AsyncMock(return_value=b64_white))
    with pytest.raises(CommitmentBlockError):
        await ex_model._guard_commitment_action(
            session_same_2, "click", {"target": 5}, [[166, 181]], SimpleNamespace(), chip_els
        )
    assert fake_judge.evaluate.await_count == 1


@pytest.mark.asyncio
async def test_applier_rearms_prompt2_when_note_arrives_mid_apply():
    """If a new user note arrives while the applier is ticking, remaining taps drop trusted_tap."""
    from artemis.agents.flash.user_rules import UserRules

    seen_trusted_flags: list[bool] = []
    rules = UserRules(confirmed=True, no_commitment=True)
    r = object.__new__(FlashRunner)
    r.user_rules = rules
    r.ctx = SimpleNamespace(
        device=SimpleNamespace(device_width=1080, device_height=2400),
        data_engine=SimpleNamespace(base_dir="/tmp/fake_trace"),
        transcript_ledger=None,
        _form_applier_trusted_tap=False,
    )

    els = [
        {"index": 1, "data_kind": "text", "text": "Đá", "bounds": [40, 320, 300, 370]},
        {"index": 2, "data_kind": "radio", "data_label": "Ít đá", "text": "", "bounds": [40, 400, 100, 460]},
        {"index": 3, "data_kind": "text", "text": "Ít đá", "bounds": [120, 400, 400, 460]},
        {"index": 4, "data_kind": "text", "text": "Topping", "bounds": [40, 480, 300, 530]},
        {"index": 5, "data_kind": "checkbox", "data_label": "Trân châu", "text": "", "bounds": [40, 560, 100, 620]},
        {"index": 6, "data_kind": "text", "text": "Trân châu", "bounds": [120, 560, 400, 620]},
    ]
    r._form_probe_map = {
        "screens": [
            {
                "screen_idx": 0,
                "els": els,
                "rows": [
                    {"label": "Ít đá", "label_fold": "it da", "y": 430.0, "group_idx": 0, "unavailable": False},
                    {"label": "Trân châu", "label_fold": "tran chau", "y": 590.0, "group_idx": 1, "unavailable": False},
                ],
            }
        ],
        "pinned_keys": set(),
        "pinned_boxes": [],
        "group_titles": ["Đá", "Topping"],
        "start_els": els,
        "scrolled": 0,
        "span": 520,
        "at_bottom": False,
    }
    r._pending_form_selections = [
        {"group": "Đá", "label": "Ít đá", "tapped": False, "verified": False, "seen": False},
        {"group": "Topping", "label": "Trân châu", "tapped": False, "verified": False, "seen": False},
    ]

    poll_calls = 0

    async def fake_read_injected(_offset=None):
        nonlocal poll_calls
        poll_calls += 1
        # Second tap sees a brand-new note typed by the user mid-apply
        if poll_calls == 2:
            return "đừng chọn trân châu", None
        return None, None

    r._read_injected_instruction = fake_read_injected
    r._refresh_live_state = AsyncMock(return_value=True)
    r._capture_live_shot_bytes = AsyncMock(return_value=b"img")
    r._frame_bytes = AsyncMock(return_value=None)
    r._raise_if_device_offline = lambda **kw: None
    r._configure_commitment_gate = lambda: None
    r._llm = None  # fail-closed -> prohibition

    async def fake_execute(name, args, tc_id, state, **kw):
        seen_trusted_flags.append(bool(getattr(r.ctx, "_form_applier_trusted_tap", False)))
        return SimpleNamespace(status="success", text_summary="ok")

    r.executor = SimpleNamespace(session=None, execute=fake_execute)
    state = SimpleNamespace(indexed_elements=els, latest_screenshot=None)

    await r._apply_form_selections(state, "tc_mid_note", skip_final_observe=True)
    assert seen_trusted_flags == [True, False]
    assert len(rules.notes) == 1


def test_pending_form_guard_reminds_once_on_top_icon_and_back():
    """Top-band icon (y <= 0.15H) and BACK key are refused once while picks remain, then allowed."""
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1080, device_height=2400))
    r._pending_form_selections = [{"group": "Size", "label": "Large", "verified": False, "seen": False}]
    listed = [
        {"index": 1, "data_kind": "icon", "text": "(close icon)", "bounds": [24, 96, 96, 168]},
        {"index": 2, "data_kind": "icon", "text": "(info icon)", "bounds": [24, 600, 96, 672]},  # mid-screen
    ]
    st = SimpleNamespace(indexed_elements=listed)

    r._guard_advice = {}

    def through_policy(name, args):
        r._last_guard_event = None
        note = r._check_pending_form_selections_guard(name, args, st, index_elements=listed, context="cta")
        return r._guard_response(note, name, args, listed)

    # Top-bar icon at y=96 (4% <= 15%) paused once by guard_policy, then allowed on repeat (L-227)
    note1 = through_policy("click", {"target": 1})
    assert note1 and "Large" in note1
    assert through_policy("click", {"target": 1}) is None

    # Mid-screen icon is NOT refused
    assert r._check_pending_form_selections_guard("click", {"target": 2}, st, index_elements=listed, context="cta") is None

    # BACK key refused once, then allowed on repeat
    note_back = through_policy("press_key", {"key": "back"})
    assert note_back and "Large" in note_back
    assert through_policy("press_key", {"key": "back"}) is None


def test_pending_form_guard_counts_a_tapped_switch_the_screen_shows_on():
    """Device run 260b9219 (L-198): the system turned the switch on but the pixel check missed it (the rows moved),
    so the CTA was paused with "tap again". The screen reports the switch as on: that is the evidence."""
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=720, device_height=1600))
    r._pending_form_selections = [
        {"group": "", "label": "Không áp dụng cho địa chỉ này", "verified": False, "seen": True, "tapped": True}]
    off = {"index": 11, "data_kind": "switch", "text": "Không áp dụng cho địa chỉ này", "bounds": [599, 390, 690, 445]}
    cta = {"index": 19, "data_kind": "block", "text": "Xác nhận địa chỉ", "bounds": [20, 1450, 700, 1540]}
    listed = [off, cta]
    st = SimpleNamespace(indexed_elements=listed)
    assert r._check_pending_form_selections_guard("click", {"target": 19}, st, index_elements=listed, context="cta")
    r._form_selection_refused = set()
    listed = [{**off, "checked": True}, cta]
    st = SimpleNamespace(indexed_elements=listed)
    assert r._check_pending_form_selections_guard("click", {"target": 19}, st, index_elements=listed, context="cta") is None
    assert r._pending_form_selections[0]["verified"] is True


@pytest.mark.asyncio
async def test_restore_probe_top_scrolls_back_when_at_bottom_without_apply():
    """When user gives custom text or cancels while probe kept screen at bottom, scroll back up."""
    r = object.__new__(FlashRunner)
    r._form_probe_map = {"at_bottom": True, "scrolled": 3, "span": 520, "start_els": [{"text": "Top", "bounds": [0, 0, 10, 10]}]}
    r._scroll_form_probe_back = AsyncMock(return_value=[])
    st = SimpleNamespace(indexed_elements=[])
    await r._restore_probe_top_if_at_bottom(st, "tc_custom")
    assert r._scroll_form_probe_back.await_count == 1
    assert r._form_probe_map["at_bottom"] is False


def test_record_internal_step_persists_probe_and_apply_actions_to_data_engine():
    """Form probe/apply swipes and clicks are persisted via data_engine.record_step with normalized coords."""
    from artemis.agents.flash.form_applier import extract_swipe_coords, record_internal_step

    fake_res = SimpleNamespace(metadata={"swipe_debug": {"start": [500, 767], "end": [500, 347]}})
    assert extract_swipe_coords(fake_res) == [500, 767, 500, 347]

    recorded: list[dict] = []

    class _Engine:
        current_session_id = "sess-1"

        def record_step(self, **kwargs):
            recorded.append(kwargs)
            return "step-uuid"

    ctx = SimpleNamespace(data_engine=_Engine())
    sid = record_internal_step(
        ctx,
        action="click",
        args={"target": 5, "target_description": "Auto-tick [Mức đá] Ít"},
        coordinates=[120, 450],
        pre_shot=b"PRE",
        post_shot=b"POST",
        result_text="Auto-ticked",
        phase="form_apply",
    )
    assert sid == "step-uuid"
    assert len(recorded) == 1
    assert recorded[0]["action_taken"]["action"] == "click"
    assert recorded[0]["action_taken"]["coordinates"] == [120, 450]
    assert recorded[0]["pre_screenshot_bytes"] == b"PRE"
    assert recorded[0]["post_screenshot_bytes"] == b"POST"
    assert recorded[0]["extra_metadata"]["internal_phase"] == "form_apply"


@pytest.mark.asyncio
async def test_live_shot_uses_the_executors_private_action_session():
    """Run 89c26acd: McpActionExecutor has no public ``session``; the applier read None, compared the
    stale pre-tap shot with itself, and confirmed none of the 6 checkboxes it ticked."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from artemis.agents.flash.runner import FlashRunner

    session = SimpleNamespace(screenshot_b64=AsyncMock(return_value="aGVsbG8="))

    class _Exec:  # the real executor's shape: private session behind _session_or_start
        async def _session_or_start(self):
            return session

    runner = object.__new__(FlashRunner)
    runner.executor = _Exec()
    assert await runner._capture_live_shot_bytes(SimpleNamespace()) == b"hello"


def test_applied_picks_cover_numbered_must_do_parts():
    """Run 8cafd4d1: the applier ticked 10/10 but its picks were not recorded as evidence, so the MUST DO
    "Hỏi người dùng: Chọn Ly Mua, Chọn Topping ly 1, …" was refused until the run failed."""
    from artemis.agents.flash.runner import FlashRunner
    from artemis.agents.flash.user_rules import _missing_concrete_must_do

    runner = object.__new__(FlashRunner)
    runner._pending_form_selections = [
        {"group": "Chon Topping ly 1", "label": "Sợi Pha Lê", "tapped": True, "verified": True},
        {"group": "Chon Topping ly 2", "label": "Bánh Flan", "tapped": True, "verified": True},
    ]
    runner._record_form_pick_evidence()
    item = "Hỏi người dùng: Chọn Ly Mua, Chọn Topping ly 1, Chọn Ly Tặng, Chọn Topping ly 2, Mức đá, Mức đường"
    checks = [{"wanted": "Sợi Pha Lê", "on_screen": "Sợi Pha Lê", "match": "yes"}]
    assert _missing_concrete_must_do([item], checks, runner._completion_evidence()) is None
    assert _missing_concrete_must_do([item], checks, []) == item


def test_check_naming_an_applied_pick_off_screen_is_accepted():
    """Run 427a712e: 10/10 picks applied, yet "Thạch Dừa" (scrolled off the final screen) was refused as
    ungrounded; the model re-asked the user twice. A recorded pick, named whole, is accepted; a value the
    system never recorded is still refused."""
    from artemis.agents.flash.user_rules import recorded_pick_covered

    evidence = ["Chon Topping ly 1", "Thạch Dừa", "ask_user_choice form_options: Chọn Ly Mua -> Triple"]
    assert recorded_pick_covered("Thạch Dừa", evidence)
    assert recorded_pick_covered("Thach Dua", evidence)  # OCR / model wrote it without marks
    assert not recorded_pick_covered("Thạch", evidence)  # a fragment is not the label
    assert not recorded_pick_covered("Bánh Flan", evidence)  # never recorded
    assert not recorded_pick_covered("Triple", evidence)  # the asked-card note is not a pick


def test_must_do_naming_a_group_shorter_than_recorded_is_covered():
    """Run f932fa37: MUST DO "Hỏi người dùng: Ly Mua, Topping ly 1, …" vs the recorded group "Chon Topping
    ly 1": the item's part sits inside the recorded text. A part with another number is still not covered."""
    from artemis.agents.flash.user_rules import segment_covered_by_evidence

    ev = ["Chon Topping ly 1", "Chọn Topping ly 2", "Sợi Pha Lê"]
    assert segment_covered_by_evidence("Topping ly 1", ev)
    assert segment_covered_by_evidence("Topping ly 2", ev)
    assert not segment_covered_by_evidence("Topping ly 3", ev)
    assert not segment_covered_by_evidence("ly 1", ev)  # too small a share of the recorded text


def test_heading_of_the_asked_screen_is_recorded():
    from types import SimpleNamespace

    from artemis.agents.flash.runner import FlashRunner

    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_height=1280))
    r._record_screen_title_evidence([
        {"text": "MUA 1 MÓN MỚI - TẶNG 1 BESTSELLER TUỲ CH", "bounds": [20, 180, 700, 230]},
        {"text": "Thêm vào giỏ - 42.000đ", "bounds": [34, 1114, 688, 1208]},
    ])
    assert r._acted_screen_titles == ["MUA 1 MÓN MỚI - TẶNG 1 BESTSELLER TUỲ CH"]


def test_joined_picks_and_placeholder_quotes_in_completion():
    """Run 9f01fb19: a check listing three applied picks in one entry was refused, and MUST DO "Dừng khi dòng
    'Đã chọn: ...' hiển thị đúng" needed the literal "..." in the checks."""
    from artemis.agents.flash.user_rules import _missing_concrete_must_do, _quoted_seen, recorded_pick_covered

    ev = ["Thạch Dừa", "Bánh Flan", "Kem Trứng Khè"]
    assert recorded_pick_covered("Thạch Dừa, Bánh Flan, Kem Trứng Khè", ev)
    assert not recorded_pick_covered("Thạch Dừa, Sương Sáo", ev)

    item = "Dừng khi dòng 'Đã chọn: ...' hiển thị đúng"
    ok = [{"wanted": "Đã chọn", "on_screen": "Đã chọn: Triple Luck Matcha M", "match": "yes"}]
    assert _missing_concrete_must_do([item], ok, []) is None
    assert _missing_concrete_must_do([item], [{"wanted": "x", "on_screen": "x", "match": "yes"}], []) == item
    assert _quoted_seen(item, {"dachonchuaco"})  # read "Đã chon: (chưa có)" at the bottom of the form


def test_renamed_reask_over_answered_twin_groups_is_not_shown():
    """Run ee0e3765: after 10/10 applied, the model asked "Topping thêm" listing toppings common to both cups'
    groups; it tied, so the card was shown again. Both candidates were answered: hand back, do not re-tick."""
    from artemis.agents.flash.runner import FlashRunner

    r = object.__new__(FlashRunner)
    tops = ["Sợi Pha Lê", "Thạch Dừa", "Bánh Flan", "Trân Châu Dừa"]
    r._form_memory = {"groups": [
        {"title": "Chọn Topping ly 1", "options": tops, "chosen": ["Thạch Dừa"]},
        {"title": "Chọn Topping ly 2", "options": tops, "chosen": ["Bánh Flan"]},
    ]}
    r._pending_form_selections = [
        {"group": "Chọn Topping ly 1", "label": "Thạch Dừa", "verified": True},
        {"group": "Chọn Topping ly 2", "label": "Bánh Flan", "verified": True},
    ]
    args = {"kind": "form_options", "options": [
        {"group": "Topping thêm (tùy chọn)", "label": "Trân Châu Dừa"},
        {"group": "Topping thêm (tùy chọn)", "label": "Bánh Flan"},
    ]}
    how, msg = r._form_reask_decision(args, [])
    assert how == "auto" and "Do not tap them again" in msg


def test_reask_with_rule_in_title_and_price_in_labels_is_not_shown():
    """Run e39bed2f: after 10/10 applied, the model re-asked with the heading plus its rule
    ("Chọn Topping ly 1 (Không bắt buộc, tối đa 20)"), the price in each name ("Hạt Nổ Củ Năng (+7.000)")
    and the pinned page title as a group name; exact matching took it for a new question and the card
    was shown and applied a second time."""
    from artemis.agents.flash.runner import FlashRunner

    r = object.__new__(FlashRunner)
    tops = ["Sợi Pha Lê", "Hạt Nổ Củ Năng", "Trân Châu Trắng", "Pudding Trứng Sữa", "Sương Sáo"]
    r._form_memory = {"groups": [
        {"title": "Chọn Ly Mua", "options": ["Oreo Mint Đá Đập L", "Triple Luck Matcha M"],
         "chosen": ["Triple Luck Matcha M"]},
        {"title": "Chon Topping ly 1", "options": tops, "chosen": ["Sợi Pha Lê"]},
        {"title": "Chon Topping ly 2", "options": tops, "chosen": ["Sương Sáo"]},
    ]}
    r._pending_form_selections = [
        {"group": "Chọn Ly Mua", "label": "Triple Luck Matcha M", "verified": True},
        {"group": "Chon Topping ly 1", "label": "Sợi Pha Lê", "verified": True},
        {"group": "Chon Topping ly 2", "label": "Sương Sáo", "verified": True},
    ]
    rule_title = "Chọn Topping ly 1 (Không bắt buộc, tối đa 20)"
    args = {"kind": "form_options", "options": [
        {"group": "MUA 1 MÓN MỚI - TẶNG 1 BE.", "label": "Triple Luck Matcha M"},
        {"group": "MUA 1 MÓN MỚI - TẶNG 1 BE.", "label": "Oreo Mint Đá Đập L"},
        {"group": rule_title, "label": "Sợi Pha Lê"},
        {"group": rule_title, "label": "Hạt Nổ Củ Năng (+7.000)"},
        {"group": rule_title, "label": "Trân Châu Trăng (+7.000)"},
    ]}
    how, msg = r._form_reask_decision(args, [])
    assert how == "auto" and "Do not tap them again" in msg
    # a heading that only starts like an answered one is a different group
    other = {"kind": "form_options", "options": [
        {"group": "Chọn Topping ly 10", "label": "Kem"}, {"group": "Chọn Topping ly 10", "label": "Đường"}]}
    assert r._form_reask_decision(other, [])[0] == "new"


@pytest.mark.asyncio
async def test_applier_long_strides_skip_screens_without_picks():
    """Speed-up: one long drag over saved screens holding no pick, relocalized on the whole map."""
    d = json.loads((FIX_DIR / "promo_form_probe_3.json").read_text(encoding="utf-8"))
    screens, w, h = d["screens"], d["width"], d["height"]

    class _Exec:
        session = None

        def __init__(self):
            self.pos = 0
            self.spans: list[int] = []
            self.clicks: list[int] = []

        async def execute(self, name, args, tc_id, state, *, skip_observe=False, **kw):
            if name == "swipe":
                ov = getattr(runner.ctx, "_form_probe_swipe_override", None) or {}
                span = int(ov.get("max_span_norm") or base)
                self.spans.append(span)
                # the replay moves one recorded screen per probe stride: a longer drag moves more
                hops = max(1, round(span / base))
                new = self.pos + (hops if args["direction"] == "down" else -hops)
                new = max(0, min(len(screens) - 1, new))
                if new != self.pos:
                    self.pos = new
                    state.indexed_elements = screens[new]
                    return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})
                return SimpleNamespace(status="success", text_summary="No visible change.", metadata={})
            if name == "click":
                self.clicks.append(self.pos)
            return SimpleNamespace(status="success", text_summary="Tapped.", metadata={})

    base = 10**6  # probe drags: one screen each, whatever their span
    ex = _Exec()
    runner = object.__new__(FlashRunner)
    runner._capture_live_shot_bytes = AsyncMock(return_value=b"img")
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"))
    runner.executor = ex
    runner.controller = MagicMock()
    runner._user_choice_max_form_options = 80
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=screens[0], latest_screenshot=b"img")
    args = {"kind": "form_options", "question": "?",
            "options": [{"id": "1", "label": "Trà Lựu Đỏ Thạch Dừa L", "group": "Chọn Ly Mua"}]}
    await runner._collect_form_groups_across_scrolls(state, args, "tc_stride", keep_at_bottom=True)
    base = int(runner._form_probe_map["span"])
    titles = runner._form_probe_map["group_titles"]
    # only the first group (top) and the last (bottom): everything between holds no pick
    runner._pending_form_selections = [
        {"group": titles[0], "label": "Trà Lựu Đỏ Thạch Dừa L", "verified": False, "seen": False},
        {"group": titles[5], "label": "Ít", "verified": False, "seen": False},
    ]
    ex.spans.clear()
    with (
        patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0),
    ):
        summary = await runner._apply_form_selections(state, "tc_stride", skip_final_observe=True)

    assert summary["applied_count"] == 2 and summary["stop_reason"] == "completed"
    assert any(sp > base for sp in ex.spans)  # at least one long stride
    assert len(ex.spans) < len(screens) - 2  # fewer drags than one per saved screen


def test_stride_span_norm_goes_straight_to_the_target_screen():
    from artemis.agents.flash.form_applier import stride_span_norm

    offs = [0.0, 500.0, 1000.0, 1500.0, 2000.0]
    # height 2400: screen 3 is 1500 px away = 625 per mille, landing on it
    assert stride_span_norm(offs, 0, 3, 520, 2400) == (625, 3)
    assert stride_span_norm(offs, 4, 1, 520, 2400) == (625, 1)
    # screen 4 is 2000 px away = 833: capped at 800, landing nearest saved screen (1920 px -> 4)
    assert stride_span_norm(offs, 0, 4, 520, 2400) == (800, 4)
    # the next screen: the measured gap (500 px = 208), not the probe stride, which would fly past it
    assert stride_span_norm(offs, 0, 1, 520, 2400) == (208, 1)
    assert stride_span_norm([0.0, None, None], 0, 2, 520, 2400) == (520, 1)  # no offsets: one screen


@pytest.mark.asyncio
async def test_probe_merges_a_heading_misread_on_one_screen():
    """Run 6e5b39b7: 'Chọn Ly Mua' read 'Chọn Ly viua' on one screen made a second group repeating 9 options;
    the card's 60-option cap then cut the last group ('Mức đường')."""
    d = json.loads((FIX_DIR / "promo_form_probe_5.json").read_text(encoding="utf-8"))
    screens, w, h = d["screens"], d["width"], d["height"]

    class _Exec:
        session = None
        pos = 0

        async def execute(self, name, args, tc_id, state, *, skip_observe=False, **kw):
            if name == "swipe":
                new = self.pos + (1 if args["direction"] == "down" else -1)
                if 0 <= new < len(screens):
                    self.pos = new
                    state.indexed_elements = screens[new]
                    return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})
                return SimpleNamespace(status="success", text_summary="No visible change.", metadata={})
            return SimpleNamespace(status="success", text_summary="OK.", metadata={})

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"))
    runner.executor = _Exec()
    runner.controller = MagicMock()
    runner._user_choice_max_form_options = 60
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=screens[0], latest_screenshot=b"img")
    args = {"kind": "form_options", "question": "?",
            "options": [{"id": "1", "label": "Trà Lựu Đỏ Thạch Dừa L", "group": "Chọn Ly Mua"}]}
    await runner._collect_form_groups_across_scrolls(state, args, "tc_misread", keep_at_bottom=True)
    titles = runner._form_probe_map["group_titles"]
    assert sum(1 for t in titles if "ly" in t.lower() and ("mua" in t.lower() or "viua" in t.lower())) == 1
    labels = {(o.get("group"), o.get("label")) for o in args["options"]}
    assert any(lb == "Triple Luck Matcha M" for _, lb in labels)
    assert any(g and "đường" in g and lb == "Không" for g, lb in labels)
    # twin groups with the same names stay apart
    assert sum(1 for t in titles if "topping" in t.lower()) == 2


def test_misread_twin_needs_the_moved_heading_position():
    """Lettered twins ('Size cup A' / 'Size cup B', same S/M/L) are close in text: only the heading's page
    position tells a misread of the same heading from the next group."""
    from artemis.agents.flash.form_probe import _misread_twin

    def grp(title):
        return {"title": title, "options": [{"label": x} for x in ("S", "M", "L")]}

    def row(text, y):
        return {"text": text, "bounds": [40, y - 15, 400, y + 15], "data_kind": "text"}

    prev_els = [row("Size cup A", 700), row("S", 780), row("M", 860), row("L", 940)]
    # scrolled 500 px: A's heading is now at y=200, B's heading at 520
    els = [row("Size cup A", 200), row("S", 280), row("M", 360), row("L", 440),
           row("Size cup B", 520), row("S", 600), row("M", 680), row("L", 760)]
    where = {"prev_els": prev_els, "els": els, "shift": 500.0, "height": 1280}
    accum = [grp("Size cup A")]
    assert _misread_twin(grp("Size cup B"), accum, where) is None  # lower on the page: the next group
    misread = [row("Size cup 4", 200)] + els[1:4]  # A's own heading misread where A's heading moved to
    where_m = {**where, "els": misread}
    assert _misread_twin(grp("Size cup 4"), accum, where_m) is None  # a digit appeared: never merged
    where_m["els"] = [row("Size cvp A", 200)] + els[1:4]
    assert _misread_twin(grp("Size cvp A"), accum, where_m) is accum[0]
    assert _misread_twin(grp("Size cvp A"), accum, {**where_m, "shift": None}) is None  # no shift: no merge


@pytest.mark.asyncio
async def test_grab_combo_probe_groups_rows_by_position():
    """Real Grab run fc0fc166: the pinned title read with and without its dash must stay chrome, and the end
    of 'Topping ly 1' above the 'Chọn Ly Tặng' heading must stay in 'Topping ly 1'."""
    d = json.loads((FIX_DIR / "grab_combo_probe.json").read_text(encoding="utf-8"))
    screens, w, h = d["screens"], d["width"], d["height"]

    class _Exec:
        session = None
        pos = 0

        async def execute(self, name, args, tc_id, state, *, skip_observe=False, **kw):
            if name == "swipe":
                new = self.pos + (1 if args["direction"] == "down" else -1)
                if 0 <= new < len(screens):
                    self.pos = new
                    state.indexed_elements = screens[new]
                    return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})
                return SimpleNamespace(status="success", text_summary="No visible change.", metadata={})
            return SimpleNamespace(status="success", text_summary="OK.", metadata={})

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"))
    runner.executor = _Exec()
    runner.controller = MagicMock()
    runner._user_choice_max_form_options = 100
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=screens[0], latest_screenshot=b"img")
    args = {"kind": "form_options", "question": "?",
            "options": [{"id": "1", "label": "Trà Lựu Đỏ Thạch Dừa L", "group": "Chọn Ly Mua"}]}
    await runner._collect_form_groups_across_scrolls(state, args, "tc_grab", keep_at_bottom=True)
    by_group: dict[str, list[str]] = {}
    for o in args["options"]:
        by_group.setdefault(str(o.get("group")), []).append(o["label"])
    assert not any("MUA 1" in g.upper() for g in by_group), list(by_group)
    gift = next(v for g, v in by_group.items() if "tặng" in g.lower())
    for topping in ("Kem Trứng Khè", "Triple Cheese", "Full Topping", "Viên Matcha Tươi"):
        assert topping not in gift, gift
    t1 = next(v for g, v in by_group.items() if "topping" in g.lower() and "1" in g)
    assert {"Triple Cheese", "Viên Matcha Tươi"} <= set(t1)


def test_page_end_stride_uses_measured_gap_not_probe_stride():
    """Run 70babe43 (emulator, promo_form): at the page end the last probe swipe moved only ~190 px. The
    applier dragged a full 520 stride from the bottom toward that screen, flew past it, and "Mức đá -> Ít"
    stayed under the bottom bar (9/10 applied; the model then tapped the twin "Ít" of "Mức đường").
    A lost anchor higher up also erased every later offset."""
    from artemis.agents.flash.form_applier import probe_screen_offsets, probe_screen_segments, stride_span_norm
    from artemis.agents.flash.form_stitcher import stitch_and_group

    d = json.loads((Path(__file__).resolve().parents[2] / "fixtures" / "form_stitcher" / "70babe43.json")
                   .read_text(encoding="utf-8"))
    res = stitch_and_group([s["els"] for s in d["screens"]], width=d["width"], height=d["height"])
    ps, h = res["probe_screens"], d["height"]
    ice = [r["screen_idx"] for r in (dict(r, screen_idx=p["screen_idx"]) for p in ps for r in p["rows"])
           if r.get("group_idx") == 4 and r.get("label") == "ít"]
    assert ice == [11]
    assert probe_screen_offsets(ps, h)[11] is None  # the old chain: lost after the 9 -> 10 gap
    offs, segs = probe_screen_segments(ps, h)
    assert segs[11] == segs[12] == segs[13]  # the bottom screens keep their own offsets
    for curr in (12, 13):
        span, landing = stride_span_norm(offs, curr, 11, 520, h, segments=segs)
        assert span < 200 and landing == 11, (curr, span, landing)
    # across a lost anchor there is no distance: the probe stride, one screen
    assert stride_span_norm(offs, 11, 9, 520, h, segments=segs) == (520, 10)


def test_applier_reads_split_labels_like_the_stitcher():
    """fc0fc166 replay (Grab, real phone): the stitcher names the row "Choco Mint The Mát L" (OCR split it into
    "Choco Mint The" + "Mát L"); the applier read the live row as "Choco Mint The", never matched the map row,
    and swiped until max_swipes. The live controls must join the split the same way."""
    from artemis.agents.flash.form_applier import _all_controls

    d = json.loads((Path(__file__).resolve().parents[2] / "fixtures" / "form_stitcher" / "fc0fc166.json")
                   .read_text(encoding="utf-8"))
    labels = [c["label"] for c in _all_controls(d["screens"][1]["els"], d["width"], d["height"])]
    assert "Choco Mint The Mát L" in labels
    assert "Choco Mint The" not in labels


def test_relocalize_rejects_twin_list_that_contradicts_the_drag():
    """Run 1ad2dd24: two topping lists with the same names. After dragging up ~500 px from the second
    list, the live screen also matches the second list (inside the local window) better than the first,
    so the applier stayed on "Topping ly 2" and never found the "Topping ly 1" picks. The drag says the
    page moved up ~500 px: only the first list fits."""
    from artemis.agents.flash.form_applier import locate_on_probe_map

    h = 1280
    names = ["Sợi Pha Lê", "Hạt Nổ Củ Năng", "Trân Châu Trắng", "Pudding Trứng Sữa", "Sương Sáo"]

    def screen(head, y0):
        els = [{"index": 1, "data_kind": "text", "text": head, "bounds": [30, y0 - 80, 400, y0 - 40]}] if head else []
        els += [{"index": i + 2, "data_kind": "checkbox", "text": n, "bounds": [40, y0 + 100 * i, 80, y0 + 100 * i + 40]}
                for i, n in enumerate(names)]
        return els

    # saved screens: 0 = list 1, 1 = list 2 (600 px lower on the page); same names, same layout
    probe = [{"els": screen(None, 800)}, {"els": screen(None, 800)}]
    offsets, segments = [0.0, 600.0], [0, 0]
    live = screen(None, 300)  # both lists fit with shift 500: list 1 -> page 500, list 2 -> page 1100
    # without the drag the local window keeps the twin it stands on (list 2)
    assert locate_on_probe_map(live, probe, 1, h)[0] == 1
    # the drag went UP from page 900: list 2 would mean the page moved down 200 px
    motion = {"offsets": offsets, "segments": segments, "prev_pos": 900.0, "prev_seg": 0,
              "direction": "up", "max_px": 520.0}
    idx, shift, _agree = locate_on_probe_map(live, probe, 1, h, motion=motion)
    assert idx == 0 and offsets[idx] + shift == 500.0


@pytest.mark.asyncio
async def test_applier_never_drags_up_past_the_first_probe_screen():
    """Run 1ad2dd24: picks not found, the applier kept searching upward from the top screen; in Chrome that
    drag is pull-to-refresh, which reloaded the page and cleared every tick. Above screen 0 nothing was
    mapped, so it stops there instead."""
    els = [
        {"index": 1, "data_kind": "text", "text": "Group A", "bounds": [40, 120, 420, 160]},
        {"index": 2, "data_kind": "radio", "text": "Alpha", "bounds": [40, 220, 80, 260]},
        {"index": 3, "data_kind": "radio", "text": "Beta", "bounds": [40, 320, 80, 360]},
    ]
    rows = [
        {"label": "Alpha", "label_fold": "alpha", "y": 240.0, "group_idx": 0, "unavailable": False},
        {"label": "Beta", "label_fold": "beta", "y": 340.0, "group_idx": 0, "unavailable": False},
    ]
    swipes: list[dict] = []

    class _Exec:
        session = None

        async def execute(self, name, args, tc_id, state, *, skip_observe=False, **kw):
            if name == "swipe":
                swipes.append(dict(args))
            return SimpleNamespace(status="success", text_summary="Tapped.", metadata={})

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1080, device_height=2400, device_id="t"))
    runner.executor = _Exec()
    runner.controller = MagicMock()
    runner._form_probe_map = {
        "start_els": None, "pinned_keys": set(), "scrolled": 0, "span": 520, "at_bottom": True,
        "group_titles": ["Group A"], "screens": [{"screen_idx": 0, "els": els, "rows": rows}],
    }
    runner._pending_form_selections = [{"group": "Group A", "label": "Gamma", "verified": False, "seen": False}]
    state = SimpleNamespace(indexed_elements=els, latest_screenshot=b"pre")
    with (
        patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0),
    ):
        summary = await runner._apply_form_selections(state, "tc_top", skip_final_observe=True)
    assert summary is not None and summary["stop_reason"] == "reached_top"
    assert not [s for s in swipes if s.get("direction") == "up"]


@pytest.mark.asyncio
async def test_applier_hands_the_gate_the_frame_its_rows_come_from():
    """Run acd1d347: with a run note the commitment gate checks each tick against the executor's
    "observed" frame, still the one from before the probe scrolled; every tick was refused as "target
    changed". The applier now sets that frame to the screen it is tapping on."""
    els = [
        {"index": 1, "data_kind": "text", "text": "Group A", "bounds": [40, 120, 420, 160]},
        {"index": 2, "data_kind": "checkbox", "text": "Alpha", "bounds": [40, 220, 80, 260]},
    ]
    rows = [{"label": "Alpha", "label_fold": "alpha", "y": 240.0, "group_idx": 0, "unavailable": False}]
    seen_frames: list = []

    class _Exec:
        session = None
        pre_screenshot_bytes = b"stale-before-probe"

        async def execute(self, name, args, tc_id, state, *, skip_observe=False, **kw):
            if name == "click":
                seen_frames.append(self.pre_screenshot_bytes)
            return SimpleNamespace(status="success", text_summary="Tapped.", metadata={})

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1080, device_height=2400, device_id="t"))
    runner.executor = _Exec()
    runner.controller = MagicMock()
    runner._form_probe_map = {
        "start_els": None, "pinned_keys": set(), "scrolled": 0, "span": 520, "at_bottom": True,
        "group_titles": ["Group A"], "screens": [{"screen_idx": 0, "els": els, "rows": rows}],
    }
    runner._pending_form_selections = [{"group": "Group A", "label": "Alpha", "verified": False, "seen": False}]
    state = SimpleNamespace(indexed_elements=els, latest_screenshot=b"frame-of-these-rows")
    with (
        patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0),
    ):
        await runner._apply_form_selections(state, "tc_frame", skip_final_observe=True)
    assert seen_frames == [b"frame-of-these-rows"]


@pytest.mark.asyncio
async def test_note_read_during_apply_is_kept_for_the_next_turn_and_counts_when_notes_are_full():
    """Reading the injected file consumes it: the applier hands text + guidance to the next turn, and
    a new note counts even when the notes list is already full (trimmed to its maximum)."""
    from artemis.agents.flash.user_rules import MAX_USER_NOTES, UserRules

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(data_engine=SimpleNamespace(base_dir="/tmp/x"), transcript_ledger=None)
    runner.user_rules = UserRules()
    for i in range(MAX_USER_NOTES):
        runner.user_rules.add_note(f"old {i}")

    async def _read(label):
        return "đừng chọn đá", "GUIDANCE"

    async def _classify(text, label):
        runner.user_rules.add_note(text)

    runner._read_injected_instruction = _read
    runner._classify_and_note_user_instruction = _classify
    assert await runner._check_mid_apply_user_note(len(runner.user_rules.notes)) is True
    assert runner._stashed_injection == ("đừng chọn đá", "GUIDANCE")


def test_user_note_survives_copy_and_pickle():
    import copy
    import pickle

    from artemis.agents.flash.user_rules import UserNote

    n = UserNote("T+1:00", "cho phép bật vị trí", kind="instruction")
    for m in (copy.copy(n), copy.deepcopy(n), pickle.loads(pickle.dumps(n))):
        assert tuple(m) == ("T+1:00", "cho phép bật vị trí") and m.kind == "instruction"


def test_tick_is_read_where_the_page_jump_carried_the_row():
    """Run a97e3859 step 28 (L-206): the tap ticked 'Phô Mai Cheddar' (66.000 -> 82.000), then the page jumped
    351 px up to keep the focused note box in view. Read at the old place the tick looked cleared."""
    from pathlib import Path

    from PIL import Image

    from artemis.agents.flash.form_applier import tick_after_layout_shift, vertical_layout_shift
    from artemis.agents.flash.tick_pixels import tick_change

    fx = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"
    pre = Image.open(fx / "grab_tick_page_jump_pre.jpg")
    post = Image.open(fx / "grab_tick_page_jump_post.jpg")
    box = (86, 790, 149, 853)  # the Cheddar checkbox before the tap
    dy = vertical_layout_shift(pre, post, below_y=box[3], screen_w=1280, screen_h=2772, above_y=box[1])
    assert dy == -351.0
    old_reading = tick_change(pre, post, [box], 1280)
    assert old_reading == "cleared"  # the false alarm of the run
    assert tick_after_layout_shift(pre, post, box, dy, 1280, 2772, old_reading) == ("filled", True)
    # no shift, or the row carried off the screen: the reading stays as it was
    assert tick_after_layout_shift(pre, post, box, 0.0, 1280, 2772, "cleared") == ("cleared", False)
    assert tick_after_layout_shift(pre, post, box, -900.0, 1280, 2772, "cleared") == ("cleared", False)
    assert tick_after_layout_shift(pre, post, box, dy, 1280, 2772, "filled") == ("filled", False)


@pytest.mark.asyncio
async def test_refusal_the_system_resolved_itself_does_not_spend_the_cap():
    """L-229: the never-applied cap was spent before the system re-ticked the picks itself."""
    r = object.__new__(FlashRunner)
    r._reset_user_choice_state()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    r._pending_form_selections = [{"group": "G", "label": "A", "verified": False, "seen": False}]
    els = [{"index": 5, "text": "Add", "bounds": [100, 900, 900, 980]}]
    st = SimpleNamespace(indexed_elements=els)
    r._reapply_pending_form_selections = AsyncMock(return_value="System ticked 0 of the 1 form picks still to apply.")
    for _ in range(r._FORM_UNSEEN_MAX_REFUSALS + 2):
        assert await r._pending_picks_refusal("click", {"target": 5}, st, index_elements=els, context="cta")
    assert all(v == 0 for v in r._form_unseen_refusals.values())


@pytest.mark.asyncio
async def test_exit_after_a_cta_refusal_does_not_refund_the_cta_budget():
    """L-229: the refund read a leftover budget, so an exit tap gave back the CTA's earlier refusal."""
    r = object.__new__(FlashRunner)
    r._reset_user_choice_state()
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    r._pending_form_selections = [{"group": "G", "label": "A", "verified": False, "seen": False}]
    els = [
        {"index": 5, "text": "Add", "bounds": [100, 900, 900, 980]},
        {"index": 7, "data_kind": "icon", "text": "(close icon)", "bounds": [20, 40, 90, 110]},
    ]
    st = SimpleNamespace(indexed_elements=els)
    r._reapply_pending_form_selections = AsyncMock(return_value=None)
    assert await r._pending_picks_refusal("click", {"target": 5}, st, index_elements=els, context="cta")
    r._reapply_pending_form_selections = AsyncMock(return_value="System ticked 0 of the 1 form picks still to apply.")
    assert await r._pending_picks_refusal("click", {"target": 7}, st, index_elements=els, context="cta")
    assert sum(r._form_unseen_refusals.values()) == 1
