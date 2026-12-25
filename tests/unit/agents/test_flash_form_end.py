"""Form card reconstructed from run 48bcaeb0, including the last swipe at the bottom."""

from copy import deepcopy
import json
from itertools import groupby
from pathlib import Path
from types import SimpleNamespace

import pytest

from artemis.agents.flash.form_probe import FormProbeMixin
from artemis.vision.svg_observation import build_svg_observation

_FIX = Path(__file__).resolve().parents[2] / "fixtures"


class _Form(FormProbeMixin):
    def __init__(self, frames):
        self.frames = frames
        self.swipes = []
        self.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772), data_engine=None)
        self.executor = SimpleNamespace(execute=self.execute)

    def _diagnostic_log_target(self):
        return None, None

    def _raise_if_device_offline(self, **kwargs):
        pass

    async def execute(self, name, args, tc_id, state, **kwargs):
        direction = args["direction"]
        self.swipes.append(direction)
        n = self.swipes.count("down")
        state.indexed_elements = self.frames["gap_5" if direction == "up" else f"down_{min(n, 5)}"]
        summary = "End of the page reached: swipes from two places moved nothing." if n >= 5 else "Scrolled."
        return SimpleNamespace(status="success", text_summary=summary, metadata={})


@pytest.mark.asyncio
@pytest.mark.parametrize("noise", ["jitter", "ocr", "icon", "suffix"])
async def test_jitter_at_bottom_keeps_the_note_out_of_choice_groups(noise):
    frames = json.loads((_FIX / "svg_choice/form_end_48bcaeb0.json").read_text(encoding="utf-8"))
    frames["down_5"] = build_svg_observation((_FIX / "svg_regression/form_end_48bcaeb0.jpg").read_bytes())["elements"]
    last = frames["down_5"] = deepcopy(frames["down_5"])
    if noise == "icon":
        last.remove(next(e for e in last if e["data_kind"] == "icon"))
    elif noise in ("ocr", "suffix"):
        row = next(e for e in last if e["text"] == "50% đường")
        row["text"] = "50% đuờng" if noise == "ocr" else "50% đường thế"
    form = _Form(frames)
    state = SimpleNamespace(indexed_elements=frames["initial"], latest_screenshot=None, screen_scrollable=True)
    card = {"kind": "form_options", "question": "?", "options": [{"id": "1", "label": "Đào Miếng"}]}
    await form._collect_form_groups_across_scrolls(state, card, "probe", keep_at_bottom=True)
    groups = [(title, len(list(rows))) for title, rows in groupby(card["options"], key=lambda o: o["group"])]
    assert groups == [("Thêm topping", 11), ("Chọn mức đá", 5), ("Chọn mức đường", 5)]
    assert [o["label"].lower() for o in card["options"]] == [
        "đào miếng", "thạch sương sáo", "thạch dừa nguyên vị", "trân châu 3q trắng", "thạch dừa hương đào",
        "hạt thủy tinh củ năng", "trân châu khoai môn", "kem cheese", "trân châu đường đen", "trân châu củ năng",
        "viên khoai dẻo tam sắc đã hết", "ít đá", "không đá", "nhiều đá", "để đá riêng", "bình thường",
        "0% đường", "30% đường", "50% đường", "70% đường", "100% đường",
    ]
    assert form.swipes == ["down"] * 5


def test_control_label_is_not_its_own_description():
    from artemis.agents.flash.form_stitcher import stitch_and_group

    frames = json.loads((_FIX / "svg_choice/form_end_48bcaeb0.json").read_text(encoding="utf-8"))
    groups = stitch_and_group([frames["initial"]], width=1280, height=2772)["groups"]
    options = groups[0]["options"]
    assert len(options) >= 5
    assert not [o for o in options if o["label"] == o.get("detail")]


def test_a_different_detail_on_the_same_row_survives():
    from artemis.agents.flash.form_stitcher import stitch_and_group

    page = [
        {"data_kind": "checkbox", "text": "Alpha", "bounds": [84, 1589, 151, 1657]},
        {"data_kind": "text", "text": "Alpha", "bounds": [217, 1556, 465, 1622]},
        {"data_kind": "text", "text": "Beta", "bounds": [930, 1589, 1150, 1657]},
    ]
    groups = stitch_and_group([page], width=1280, height=2772)["groups"]
    assert groups[0]["options"] == [{"label": "Alpha", "detail": "Beta"}]


def test_noisy_end_still_distinguishes_a_new_option():
    from artemis.agents.flash.form_probe import _same_form_viewport

    old, new = json.loads((_FIX / "svg_choice/form_end_36ef56da.json").read_text(encoding="utf-8"))
    assert _same_form_viewport(old, new, 2772)
    next(e for e in new if e["text"] == "50% đường thế")["text"] = "60% đường"
    assert not _same_form_viewport(old, new, 2772)


def test_a_missing_middle_screen_cannot_move_an_option_into_the_next_group():
    from artemis.agents.flash.form_stitcher import stitch_and_group

    frames = json.loads((_FIX / "svg_choice/form_end_48bcaeb0.json").read_text(encoding="utf-8"))
    result = stitch_and_group([frames["initial"], frames["down_3"]], width=1280, height=2772)
    ice = next(g for g in result["groups"] if g["title"] == "Chọn mức đá")
    assert [o["label"].lower() for o in ice["options"]] == [
        "ít đá", "không đá", "nhiều đá", "để đá riêng", "bình thường",
    ]
    assert result["probe_screens"][1]["segment"] == 1


def test_applier_keeps_the_same_position_for_repeated_bottom_screens():
    from artemis.agents.flash.form_applier import probe_screen_segments
    from artemis.agents.flash.form_stitcher import stitch_and_group

    data = json.loads((_FIX / "form_stitcher/caa16367.json").read_text(encoding="utf-8"))
    screens = [s["els"] for s in data["screens"]]
    page = stitch_and_group(screens, width=data["width"], height=data["height"])["probe_screens"]
    offsets, segments = probe_screen_segments(page, data["height"])
    assert segments[-3:] == [segments[-1]] * 3
    assert offsets[-3:] == [offsets[-1]] * 3


def test_same_bottom_after_rereading_both_real_screens():
    from artemis.agents.flash.form_probe import _same_form_viewport

    a, b = [build_svg_observation((_FIX / "svg_regression" / name).read_bytes())["elements"]
            for name in ("form_end_36ef56da.jpg", "chinese_names_form_4_23a1488b.jpg")]
    assert _same_form_viewport(a, b, 2772)


def test_fixed_pair_below_moving_text_appears_once():
    from artemis.agents.flash.form_stitcher import stitch_and_group

    frames = json.loads((_FIX / "svg_choice/pinned_pair_10ffc5dd.json").read_text(encoding="utf-8"))
    groups = stitch_and_group(frames, width=1280, height=2772)["groups"]
    assert [[o["label"] for o in g["options"]] for g in groups] == [["Không, cảm ơn", "Bật"]]
