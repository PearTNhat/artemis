"""Tests for pairwise spatial stitching and single-pass visual form grouping (Đợt A)."""

from __future__ import annotations

from difflib import SequenceMatcher
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from artemis.agents.flash.form_stitcher import (
    drop_geometric_pinned,
    geometric_pinned_boxes,
    pair_scroll_shift,
    stitch_and_group,
)
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_choice import fold_choice_label

FIX_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "form_stitcher"
GROUND_TRUTH = json.loads((FIX_DIR / "ground_truth.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("trace_id", sorted(GROUND_TRUTH.keys()))
def test_stitch_and_group_matches_real_screenshot_ground_truth(trace_id: str) -> None:
    """Every rebuilt real-screenshot fixture matches its ground_truth.json groups and options."""
    exp = GROUND_TRUTH[trace_id]
    data = json.loads((FIX_DIR / f"{trace_id}.json").read_text(encoding="utf-8"))
    screens = [s["els"] if isinstance(s, dict) else s for s in data["screens"]]
    res = stitch_and_group(screens, width=data["width"], height=data["height"])

    got_groups = res["groups"]
    exp_groups = exp["groups"]
    assert len(got_groups) == len(exp_groups), (
        f"{trace_id}: got {[g['title'] for g in got_groups]} != expected {[g['title'] for g in exp_groups]}"
    )

    for i, (gg, eg) in enumerate(zip(got_groups, exp_groups)):
        assert (
            SequenceMatcher(
                None,
                fold_choice_label(gg["title"]),
                fold_choice_label(eg["title"]),
            ).ratio()
            >= 0.70
        ), f"{trace_id} g{i}: {gg['title']!r} != {eg['title']!r}"
        assert bool(gg.get("multi_select")) == bool(eg.get("multi_select")), (
            f"{trace_id} g{i} ({eg['title']}): multi_select mismatch"
        )
        assert len(gg.get("options") or []) >= int(eg.get("min_options", 0)), (
            f"{trace_id} g{i} ({eg['title']}): {len(gg.get('options') or [])} < {eg['min_options']}"
        )
        if "n_options" in eg:  # exact: a junk row (badge, half a label) or a duplicate must not slip in
            assert len(gg.get("options") or []) == int(eg["n_options"]), (
                f"{trace_id} g{i} ({eg['title']}): {[o.get('label') for o in gg.get('options') or []]}"
            )
        got_opts = [fold_choice_label(o.get("label", "")) for o in gg.get("options") or []]
        for must in eg.get("must_include", []):
            mf = fold_choice_label(must)
            assert any(SequenceMatcher(None, mf, go).ratio() >= 0.90 for go in got_opts), (
                f"{trace_id} g{i} ({eg['title']}): missing {must!r} in {got_opts}"
            )


def test_geometric_pinned_boxes_catches_price_changing_bottom_cta() -> None:
    """A bottom CTA whose text changes (e.g. price updates) is still dropped by geometry."""
    h = 1280
    screens = [
        [
            {"kind": "text", "text": "Option A", "bounds": [44, 400, 300, 440]},
            {"kind": "text", "text": "Option B", "bounds": [44, 600, 300, 640]},
            {"kind": "text", "text": "Option C", "bounds": [44, 800, 300, 840]},
            {"kind": "text", "text": "Add to Basket - 42.000", "bounds": [34, 1114, 688, 1208]},
        ],
        [
            {"kind": "text", "text": "Option B", "bounds": [44, 300, 300, 340]},
            {"kind": "text", "text": "Option C", "bounds": [44, 500, 300, 540]},
            {"kind": "text", "text": "Option D", "bounds": [44, 700, 300, 740]},
            {"kind": "text", "text": "Add to Basket - 49.000", "bounds": [34, 1114, 688, 1208]},
        ],
        [
            {"kind": "text", "text": "Option C", "bounds": [44, 250, 300, 290]},
            {"kind": "text", "text": "Option D", "bounds": [44, 450, 300, 490]},
            {"kind": "text", "text": "Option E", "bounds": [44, 650, 300, 690]},
            {"kind": "text", "text": "Add to Basket - 56.000", "bounds": [34, 1114, 688, 1208]},
        ],
    ]
    boxes = geometric_pinned_boxes(screens, h)
    assert any(b[1] >= 1100 for b in boxes)
    cleaned = drop_geometric_pinned(screens[1], boxes, h)
    assert all("Add to Basket" not in str(e.get("text") or "") for e in cleaned)


def test_unanchored_boundary_does_not_deduplicate_across_jump() -> None:
    """When two adjacent screens share <2 anchors, pair_scroll_shift returns None and stitcher keeps them separate."""
    h = 1280
    s0 = [
        {"kind": "text", "text": "Group Alpha", "bold": True, "bounds": [30, 300, 250, 345]},
        {"kind": "radio", "text": "Same Name", "bounds": [44, 400, 84, 440]},
        {"kind": "text", "text": "Unique One", "bounds": [44, 500, 300, 540]},
    ]
    s1 = [
        {"kind": "text", "text": "Group Beta", "bold": True, "bounds": [30, 300, 250, 345]},
        {"kind": "radio", "text": "Same Name", "bounds": [44, 400, 84, 440]},
        {"kind": "text", "text": "Unique Two", "bounds": [44, 500, 300, 540]},
    ]
    assert pair_scroll_shift(s0, s1, h) is None
    res = stitch_and_group([s0, s1], width=720, height=h)
    assert [g["title"] for g in res["groups"]] == ["Group Alpha", "Group Beta"]


@pytest.mark.asyncio
async def test_form_probe_respects_form_grouping_flag() -> None:
    """FlashRunner._collect_form_groups_across_scrolls honors _form_grouping='stitch' and 'legacy'."""
    data = json.loads((FIX_DIR / "edb5cbab.json").read_text(encoding="utf-8"))
    screens = [s["els"] for s in data["screens"]]
    w, h = data["width"], data["height"]

    class _Exec:
        session = None

        def __init__(self) -> None:
            self.pos = 0

        async def execute(self, name, args, tc_id, state, *, skip_observe=False, **kw):
            if name == "swipe":
                new = self.pos + (1 if args["direction"] == "down" else -1)
                if 0 <= new < len(screens):
                    self.pos = new
                    state.indexed_elements = screens[new]
                    return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})
                return SimpleNamespace(status="success", text_summary="No visible change.", metadata={})
            return SimpleNamespace(status="success", text_summary="OK.", metadata={})

    for mode in ("stitch", "legacy"):
        runner = object.__new__(FlashRunner)
        runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"))
        runner.executor = _Exec()
        runner.controller = MagicMock()
        runner._user_choice_max_form_options = 100
        runner._form_grouping = mode
        state = SimpleNamespace(screen_scrollable=True, indexed_elements=screens[0], latest_screenshot=b"img")
        args = {
            "kind": "form_options",
            "question": "?",
            "options": [{"id": "1", "label": "Trà Lựu Đỏ Thạch Dừa L", "group": "Chọn Ly Mua"}],
        }
        await runner._collect_form_groups_across_scrolls(state, args, f"tc_{mode}", keep_at_bottom=True)
        assert runner._form_probe_map is not None
        if mode == "stitch":
            assert len(runner._form_probe_map["group_titles"]) == 6
            assert runner._form_probe_map.get("pinned_boxes")



@pytest.mark.asyncio
async def test_form_probe_falls_back_to_legacy_when_stitch_fails(monkeypatch) -> None:
    """A layout the stitcher cannot read (exception or no group) falls back to the legacy merge, not an empty card."""
    import artemis.agents.flash.form_stitcher as stitcher_mod

    data = json.loads((FIX_DIR / "edb5cbab.json").read_text(encoding="utf-8"))
    screens = [s["els"] for s in data["screens"]]
    w, h = data["width"], data["height"]

    class _Exec:
        session = None

        def __init__(self) -> None:
            self.pos = 0

        async def execute(self, name, args, tc_id, state, *, skip_observe=False, **kw):
            if name == "swipe":
                new = self.pos + (1 if args["direction"] == "down" else -1)
                if 0 <= new < len(screens):
                    self.pos = new
                    state.indexed_elements = screens[new]
                    return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})
                return SimpleNamespace(status="success", text_summary="No visible change.", metadata={})
            return SimpleNamespace(status="success", text_summary="OK.", metadata={})

    def _boom(*a, **k):
        raise ValueError("unreadable layout")

    for broken in (_boom, lambda *a, **k: {"groups": [], "pinned_keys": [], "pinned_boxes": [], "probe_screens": []}):
        monkeypatch.setattr(stitcher_mod, "stitch_and_group", broken)
        runner = object.__new__(FlashRunner)
        runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"))
        runner.executor = _Exec()
        runner.controller = MagicMock()
        runner._user_choice_max_form_options = 100
        runner._form_grouping = "stitch"
        state = SimpleNamespace(screen_scrollable=True, indexed_elements=screens[0], latest_screenshot=b"img")
        args = {
            "kind": "form_options",
            "question": "?",
            "options": [{"id": "1", "label": "Trà Lựu Đỏ Thạch Dừa L", "group": "Chọn Ly Mua"}],
        }
        await runner._collect_form_groups_across_scrolls(state, args, "tc_fb", keep_at_bottom=True)
        assert runner._form_probe_map is not None
        assert len(runner._form_probe_map["group_titles"]) >= 4


def _cups_run(name="f40ea603"):
    d = json.loads((FIX_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return [s["els"] for s in d["screens"]], d["width"], d["height"]


@pytest.mark.parametrize("name", ["f40ea603", "f40ea603_misread"])
def test_cups_with_the_same_drinks_keep_their_own_exact_titles(name) -> None:
    """Run f40ea603 (L-183): "Cup 1" lost its title and two groups were both called "Cup 2"."""
    screens, w, h = _cups_run(name)
    groups = stitch_and_group(screens, width=w, height=h)["groups"]
    assert [g["title"] for g in groups] == ["Chọn Ly 1", "Chọn Ly 2", "Chọn Ly 3", "Chọn topping"]


def test_screens_in_page_order_never_shift_back() -> None:
    screens, _w, h = _cups_run()
    for a, b in zip(screens, screens[1:]):
        shift = pair_scroll_shift(a, b, h)
        assert shift is None or shift[0] >= 0


def test_applier_finds_the_right_cup_from_any_screen_it_believes_it_is_on() -> None:
    """The twin cups matched each other, so a pick for one cup could be ticked in the next one."""
    from artemis.agents.flash.form_applier import locate_on_probe_map, match_screen_rows, probe_screen_segments

    screens, w, h = _cups_run()
    probe = stitch_and_group(screens, width=w, height=h)["probe_screens"]
    offsets, segments = probe_screen_segments(probe, h)
    assert offsets == sorted(offsets) and set(segments) == {0}
    for i, els in enumerate(screens):
        for belief in range(len(probe)):
            idx, shift, _ = locate_on_probe_map(els, probe, belief, h)
            assert abs(offsets[idx] + shift - offsets[i]) < 60, (i, belief, idx)
    rows = match_screen_rows(screens[2], probe, 2, 0.0, w, h)
    assert [r["group_idx"] for r in rows] == [0] * 4 + [1] * 8  # four rows left of cup 1, then cup 2


def test_heading_with_rule_chip_shorter_than_checkbox_box_stays_separate() -> None:
    """Run 169974ef: a group heading paired with a right-side rule ('Tuỳ chọn') whose OCR box is ~34 px tall
    against 46 px tall checkbox bounds must still split its checkboxes from the radio group above even when
    bold is not detected on that frame."""
    screen = [
        {"index": 1, "data_kind": "text", "text": "Mức đường *", "bold": True, "bounds": [30, 378, 236, 417]},
        {"index": 2, "data_kind": "text", "text": "Chọn 1", "bounds": [606, 384, 690, 415]},
        {"index": 3, "data_kind": "radio", "text": "Bình thường", "bounds": [44, 454, 84, 494]},
        {"index": 4, "data_kind": "radio", "text": "Ít", "bounds": [44, 554, 84, 594]},
        {"index": 5, "data_kind": "radio", "text": "Không", "bounds": [44, 654, 84, 694]},
        # bold=False and height=34 px < 0.82 * 46 px, but paired with rule 'Tuỳ chọn' on the right
        {"index": 6, "data_kind": "text", "text": "Ghi chú thêm", "bold": False, "bounds": [31, 770, 235, 804]},
        {"index": 7, "data_kind": "text", "text": "Tuỳ chọn", "bounds": [581, 775, 693, 809]},
        {"index": 8, "data_kind": "checkbox", "text": "Ống hút giấy", "bounds": [39, 842, 85, 888]},
        {"index": 9, "data_kind": "checkbox", "text": "Không lấy túi", "bounds": [39, 948, 85, 994]},
        {"index": 10, "data_kind": "checkbox", "text": "Thêm ly đá riêng", "bounds": [39, 1054, 85, 1100]},
    ]
    groups = stitch_and_group([screen], width=720, height=1280)["groups"]
    assert [g["title"] for g in groups] == ["Mức đường", "Ghi chú thêm"]
    assert [o["label"] for o in groups[0]["options"]] == ["Bình thường", "Ít", "Không"]
    assert [o["label"] for o in groups[1]["options"]] == ["Ống hút giấy", "Không lấy túi", "Thêm ly đá riêng"]
