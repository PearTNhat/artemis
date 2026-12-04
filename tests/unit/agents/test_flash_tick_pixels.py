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
"""L-111: a tap on a radio that exposes no checked state counts once its control fills.

Fixtures are crops (full resolution, 1280 px wide) of trace 6f8514ba step 10
(Grab combo form): before and after a tap on the radio of "Choco Mint The-Mát
L"; the row below ("Trà Nho Mẫu Đơn Giã Tay L") was not tapped.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.tick_pixels import control_boxes, tick_change

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "flash_form_screens"
PRE = Image.open(FIX / "grab_radio_tap_6f8514ba_pre.png").convert("RGB")
POST = Image.open(FIX / "grab_radio_tap_6f8514ba_post.png").convert("RGB")
W = 1280
TAPPED_LABEL = (224, 80, 772, 124)
OTHER_LABEL = (224, 224, 888, 277)
TAPPED_BUTTON = (38, 60, 195, 155)  # the untexted row button holding the drawn ring


def test_tapped_radio_fills_with_the_row_button_area():
    assert tick_change(PRE, POST, control_boxes(TAPPED_LABEL, [TAPPED_BUTTON], W), W) == "filled"


def test_tapped_radio_fills_with_the_square_left_of_the_label():
    assert tick_change(PRE, POST, control_boxes(TAPPED_LABEL, [], W), W) == "filled"


def test_untapped_row_and_reverse_order():
    assert tick_change(PRE, POST, control_boxes(OTHER_LABEL, [], W), W) is None
    assert tick_change(POST, PRE, control_boxes(TAPPED_LABEL, [], W), W) == "cleared"  # untick
    assert tick_change(PRE, PRE, control_boxes(TAPPED_LABEL, [], W), W) is None


def test_wide_row_elements_are_not_controls_and_unreadable_shots_decide_nothing():
    assert control_boxes(TAPPED_LABEL, [(0, 60, 1280, 155)], W) == control_boxes(TAPPED_LABEL, [], W)
    assert tick_change(b"not an image", POST, control_boxes(TAPPED_LABEL, [], W), W) is None


def _runner():
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=318))
    r._form_memory = {
        "groups": [{"title": "Chọn Ly Mua", "options": ["Choco Mint The-Mát L", "Trà Nho Mẫu Đơn Giã Tay L"], "chosen": ["Choco Mint The-Mát L"]}],
        "auto_answered": set(),
    }
    r._pending_form_selections = [
        {"group": "Chọn Ly Mua", "label": "Choco Mint The-Mát L", "verified": False, "seen": False, "no_effect_near_bottom": False}
    ]
    return r


SCREEN = [
    {"index": 1, "text": "Chọn Ly Mua", "bounds": [40, 2, 400, 40]},
    {"index": 2, "text": "", "class": "android.widget.Button", "bounds": list(TAPPED_BUTTON)},
    {"index": 3, "text": "Choco Mint The-Mát L", "bounds": list(TAPPED_LABEL)},
    {"index": 4, "text": "Trà Nho Mẫu Đơn Giã Tay L", "bounds": list(OTHER_LABEL)},
]
OK = SimpleNamespace(status="success", text_summary="Tapped.", metadata={})


def test_evidence_marks_the_pick_ticked_only_with_both_screenshots():
    r = _runner()
    r._update_form_selection_evidence(SCREEN, SCREEN, "click", {"target": 2, "target_description": "Choco Mint The-Mát L"}, OK, None)
    sel = r._pending_form_selections[0]
    assert sel["tapped"] and not sel["verified"]  # as before: no tree signal, no screenshots
    r._update_form_selection_evidence(
        SCREEN, SCREEN, "click", {"target": 2, "target_description": "Choco Mint The-Mát L"}, OK, None,
        pre_shot=PRE, post_shot=POST,
    )
    assert sel["verified"]


def test_label_that_moved_a_few_pixels_is_measured_at_its_old_place_before():
    """Review of L-111: the row moved by 8 px (within tol); the box before follows the old row."""
    shifted = Image.new("RGB", POST.size, "white")
    shifted.paste(POST.crop((0, 8, W, POST.height)), (0, 0))  # everything 8 px higher after the tap
    up = lambda b: (b[0], b[1] - 8, b[2], b[3] - 8)
    small = [(85, 73, 149, 137)]  # a tight box around the ring only
    assert tick_change(PRE, shifted, [up(small[0])], W, pre_boxes=small) == "filled"
    assert tick_change(PRE, PRE, small, W, pre_boxes=[up(small[0])]) is None


def test_radio_in_a_tall_two_line_row_counts_as_ticked():
    """Trace fc368f9b turn 3: label on two lines, row button 158 px tall: fill 0.046 -> 0.125."""
    pre = Image.open(FIX / "grab_radio_tall_row_fc368f9b_pre.png").convert("RGB")
    post = Image.open(FIX / "grab_radio_tall_row_fc368f9b_post.png").convert("RGB")
    label, button = (220, 72, 973, 231), (38, 72, 195, 231)  # crop starts at y=1100
    assert tick_change(pre, post, control_boxes(label, [button], W), W) == "filled"
    other = (220, 0, 973, 60)  # the row above, not tapped
    assert tick_change(pre, post, control_boxes(other, [], W), W) is None
