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
"""L-110: a tap on an option listed in several groups, made after the group title scrolled off.

Screens are the element lists of trace 7dafe7fe (Grab combo form): "Trân Châu
Hoàng Kim" is in both topping groups; after a swipe down the screen shows no
group title; the tap put a tick node beside the label, yet the run recorded
nothing and the Add to Basket tap was refused 4 times.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from artemis.agents.flash.runner import FlashRunner

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "flash_form_screens" / "grab_combo_topping_scrolled_7dafe7fe.json"
TOPPINGS_1 = ["Sợi Pha Lê", "Sương Sáo", "Trân Châu Dừa", "Trân Châu Hoàng Kim", "Thạch Dừa", "Cheese Ball"]
TOPPINGS_2 = ["Sợi Pha Lê", "Sương Sáo", "Trân Châu Dừa", "Trân Châu Hoàng Kim", "Thạch Củ Năng", "Thạch Dừa"]
OK = SimpleNamespace(status="success", text_summary="Tapped.", metadata={})
SWIPED = SimpleNamespace(status="success", text_summary="Scrolled down.", metadata={})


def _screens():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _runner(picks):
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000))
    r._form_memory = {
        "groups": [
            {"title": "Chọn Ly Mua", "options": ["Trà Nho Mẫu Đơn Giã Tay L"], "chosen": ["Trà Nho Mẫu Đơn Giã Tay L"]},
            {"title": "Chọn Topping ly 1", "options": TOPPINGS_1, "chosen": [lb for g, lb in picks if g.endswith("1")]},
            {"title": "Chọn Ly Tặng", "options": ["Trà Lựu Đỏ Thạch Dừa M"], "chosen": []},
            {"title": "Chọn Topping ly 2", "options": TOPPINGS_2, "chosen": [lb for g, lb in picks if g.endswith("2")]},
        ],
        "auto_answered": set(),
    }
    r._pending_form_selections = [
        {"group": g, "label": lb, "verified": False, "seen": False, "no_effect_near_bottom": False} for g, lb in picks
    ]
    return r


def test_tap_after_title_scrolled_off_counts_for_the_carried_group():
    s = _screens()
    r = _runner([("Chọn Topping ly 1", "Trân Châu Hoàng Kim")])
    r._update_form_selection_evidence(s["before_swipe"], s["after_swipe_before_tap"], "swipe", {"direction": "down"}, SWIPED, None)
    assert r._form_scroll_group == "chon topping ly 1"
    r._update_form_selection_evidence(
        s["after_swipe_before_tap"], s["after_tap"], "click",
        {"target": 43, "target_description": "Trân Châu Hoàng Kim"}, OK, None,
    )
    sel = r._pending_form_selections[0]
    assert sel["seen"] and sel.get("tapped") and sel["verified"]  # the new tick node beside the label


def test_swipe_that_jumped_past_everything_carries_no_group():
    """No text moved from one screen to the next: the swipe may have passed the next group's title."""
    s = _screens()
    r = _runner([("Chọn Topping ly 1", "Trân Châu Hoàng Kim")])
    cut = [e for e in s["before_swipe"] if e["bounds"][1] < 560]  # nothing shared with the next screen
    r._update_form_selection_evidence(cut, s["after_swipe_before_tap"], "swipe", {"direction": "down"}, SWIPED, None)
    assert r._form_scroll_group is None
    r._update_form_selection_evidence(
        s["after_swipe_before_tap"], s["after_tap"], "click",
        {"target": 43, "target_description": "Trân Châu Hoàng Kim"}, OK, None,
    )
    assert not r._pending_form_selections[0].get("tapped")


def test_carried_group_survives_taps_on_the_same_screen():
    s = _screens()
    r = _runner([("Chọn Topping ly 1", "Trân Châu Hoàng Kim"), ("Chọn Topping ly 1", "Thạch Dừa")])
    r._update_form_selection_evidence(s["before_swipe"], s["after_swipe_before_tap"], "swipe", {"direction": "down"}, SWIPED, None)
    r._update_form_selection_evidence(
        s["after_swipe_before_tap"], s["after_tap"], "click",
        {"target": 43, "target_description": "Trân Châu Hoàng Kim"}, OK, None,
    )
    row = next(e for e in s["after_tap"] if e["text"] == "Thạch Dừa")
    button = next(
        e for e in s["after_tap"] if not e["text"] and e["bounds"][1] <= row["bounds"][1] <= e["bounds"][3] and e["bounds"][0] < 200
    )
    r._update_form_selection_evidence(
        s["after_tap"], s["after_tap"], "click", {"target": button["index"], "target_description": "Thạch Dừa"}, OK, None,
    )
    assert r._pending_form_selections[1].get("tapped")


def test_group_after_swipe_up_is_the_one_before_the_top_title():
    s = _screens()
    r = _runner([("Chọn Topping ly 1", "Trân Châu Hoàng Kim")])
    # Top title on screen is "Chọn Topping ly 1"; a swipe up moves the rows down 450 and
    # leaves no title on screen: they belong to the group above it.
    pre = [e for e in s["before_swipe"] if 170 <= e["bounds"][1] <= 600]
    post = [
        dict(e, bounds=[e["bounds"][0], e["bounds"][1] + 450, e["bounds"][2], e["bounds"][3] + 450])
        for e in pre
        if e["bounds"][1] + 450 < 900
    ]
    assert r._carry_form_scroll_group(pre, post, "swipe", {"direction": "up"}) == "chon ly mua"



def test_jump_into_a_repeated_list_with_shared_prices_carries_nothing():
    """Review of L-110: same toppings and prices in both groups, no title on either screen."""
    s = _screens()
    r = _runner([("Chọn Topping ly 2", "Trân Châu Hoàng Kim")])
    pre = [e for e in s["after_swipe_before_tap"] if e["bounds"][1] < 870]
    # The same rows one group further down: every text one whole group lower, no title between.
    post = [dict(e, bounds=[e["bounds"][0], e["bounds"][1] - 700 + 760, e["bounds"][2], e["bounds"][3] - 700 + 760]) for e in pre]
    r._form_scroll_group = "chon topping ly 1"
    assert r._carry_form_scroll_group(pre, post, "swipe", {"direction": "down"}) is None  # moved against the swipe
    shuffled = [dict(e, bounds=[e["bounds"][0], (e["bounds"][1] * 7) % 800 + 100, e["bounds"][2], (e["bounds"][1] * 7) % 800 + 128]) for e in pre]
    r._form_scroll_group = "chon topping ly 1"
    assert r._carry_form_scroll_group(pre, shuffled, "swipe", {"direction": "down"}) is None  # no common shift
    prices_only = [e for e in post if not any(c.isalpha() for c in e["text"])]
    r._form_scroll_group = "chon topping ly 1"
    assert r._carry_form_scroll_group(pre, prices_only, "swipe", {"direction": "down"}) is None
