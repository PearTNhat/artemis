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
"""L-109: MUST DO items naming past steps are covered by what the run recorded.

Rules and the final screen are from trace 7dafe7fe (Grab combo form, final
screen = the store page with "Basket • 1 Item"): the run was marked failed
because "Chọn Topping ly 1" could not be quoted from the store page.
"""

from __future__ import annotations

from types import SimpleNamespace

from artemis.agents.flash.completion_evidence import CompletionEvidenceMixin, title_band_texts
from artemis.agents.flash.user_rules import (
    must_do_segments,
    segment_covered_by_evidence,
    verify_completion_checks,
)

MUST_DO = [
    "Trang MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER",
    "Sử dụng ask_user_choice (kind=form_options)",
    "Chọn Ly Mua, Chọn Topping ly 1, Chọn Ly Tặng, Chọn Topping ly 2",
    "Bấm nút Add to Basket",
]
FINAL_SCREEN = '[3] "Basket" 121,918,239,941\n[5] "1" 279,918,296,941\n[6] "Item" 306,918,378,941'
CHECKS = [{"wanted": "Basket • 1 Item", "on_screen": "Basket • 1 Item", "match": "yes"}]
APPLIED = [
    "Chọn Ly Mua", "Trà Nho Mẫu Đơn Giã Tay L",
    "Chọn Topping ly 1", "Trân Châu Hoàng Kim",
    "Chọn Ly Tặng", "Trà Lựu Đỏ Thạch Dừa M",
    "Chọn Topping ly 2", "Thạch Dừa",
    "MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER",
]


def test_without_evidence_the_past_step_item_is_refused_as_before():
    verdict = verify_completion_checks(CHECKS, MUST_DO, xml_list=FINAL_SCREEN)
    assert verdict is not None and "Chọn Topping ly 1" in verdict[1]


def test_recorded_steps_cover_items_naming_past_screens_and_groups():
    assert verify_completion_checks(CHECKS, MUST_DO, xml_list=FINAL_SCREEN, past_evidence=APPLIED) is None


def test_group_never_applied_is_still_refused():
    """Asked on the card but no pick of 'Chọn Topping ly 2' was tapped: no evidence for it."""
    partial = [t for t in APPLIED if t not in ("Chọn Topping ly 2", "Thạch Dừa")]
    verdict = verify_completion_checks(CHECKS, MUST_DO, xml_list=FINAL_SCREEN, past_evidence=partial)
    assert verdict is not None and verdict[0] == "missing_schema"


def test_real_values_still_need_the_final_screen():
    """A short text seen earlier ('2 vé') never covers a requested quantity ('mua 2 vé')."""
    ev = ["2 vé", "30.000", "Chọn suất chiếu"]
    for item in ("mua 2 vé", "giá dưới 30.000"):
        verdict = verify_completion_checks(CHECKS, [item], xml_list=FINAL_SCREEN, past_evidence=ev)
        assert verdict is not None, item
    assert not segment_covered_by_evidence("Chọn Topping ly 3", APPLIED)


def test_money_with_comma_is_not_split():
    assert must_do_segments("giá dưới 100,000, giao trước 9h") == ["giá dưới 100,000", "giao trước 9h"]


def test_not_on_screen_entry_for_a_past_step_is_accepted():
    """Review of L-109: the model honestly marks the past step as not on the final screen."""
    checks = CHECKS + [
        {"wanted": "Chọn Ly Mua, Chọn Topping ly 1, Chọn Ly Tặng, Chọn Topping ly 2", "on_screen": "not_on_screen", "match": "yes"}
    ]
    assert verify_completion_checks(checks, MUST_DO, xml_list=FINAL_SCREEN, past_evidence=APPLIED) is None
    refused = verify_completion_checks(checks, MUST_DO, xml_list=FINAL_SCREEN)
    assert refused is not None and refused[0] in ("missing_schema", "ungrounded")
    real = CHECKS + [{"wanted": "mua 2 vé", "on_screen": "not_on_screen", "match": "yes"}]
    assert verify_completion_checks(real, ["mua 2 vé"], xml_list=FINAL_SCREEN, past_evidence=["2 vé"])[0] == "ungrounded"


def _runner():
    class R(CompletionEvidenceMixin):
        def _label_fold(self, text):
            return " ".join(str(text or "").lower().split())

    return R()


SCREEN = [
    {"index": 1, "text": "MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER", "bounds": [162, 75, 837, 109]},
    {"index": 2, "text": "Chọn Topping ly 2", "bounds": [40, 120, 441, 160]},
    {"index": 3, "text": "Thạch Dừa", "bounds": [172, 329, 380, 357]},
    {"index": 4, "text": "Mua 2 vé", "bounds": [172, 500, 380, 530]},
    {"index": 5, "text": "Lọc", "bounds": [800, 600, 900, 640]},
    {"index": 6, "text": "q", "is_keyboard": True, "bounds": [0, 900, 50, 950]},
    {"index": 7, "text": "x", "bounds": [0, 960, 10, 1000]},
]


def test_screen_texts_count_only_from_the_title_band():
    """Review of L-109: a list row 'Mua 2 vé' on a screen where the agent tapped 'Lọc' is no evidence."""
    r = _runner()
    r._form_memory = {"groups": [{"title": "Chọn Topping ly 2", "options": ["Thạch Dừa"], "chosen": ["Thạch Dừa"]}]}
    r._record_action_evidence(SCREEN, "click", {"target": 5}, SimpleNamespace(status="success"))
    ev = r._completion_evidence()
    assert "Lọc" in ev and "MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER" in ev
    assert "Mua 2 vé" not in ev and "Chọn Topping ly 2" not in ev and "Thạch Dừa" not in ev
    assert verify_completion_checks(CHECKS, ["mua 2 vé"], xml_list=FINAL_SCREEN, past_evidence=ev) is not None
    # The group title enters only once a pick in it was tapped or ticked.
    r._pending_form_selections = [{"group": "Chọn Topping ly 2", "label": "Thạch Dừa", "tapped": True}]
    r._record_form_pick_evidence()
    assert "Chọn Topping ly 2" in r._completion_evidence()


def test_many_screens_never_push_out_tapped_labels():
    r = _runner()
    r._record_action_evidence(SCREEN, "click", {"target": 3}, SimpleNamespace(status="success"))
    for n in range(400):
        other = [{"index": 1, "text": f"Trang {n}", "bounds": [100, 50, 600, 90]}, {"index": 2, "text": "OK", "bounds": [100, 800, 300, 850]}]
        r._record_action_evidence(other, "click", {"target": 2}, SimpleNamespace(status="success"))
    assert "Thạch Dừa" in r._completion_evidence()


def test_failed_or_non_tap_actions_record_nothing():
    r = _runner()
    r._record_action_evidence(SCREEN, "click", {"target": 1}, SimpleNamespace(status="error"))
    r._record_action_evidence(SCREEN, "swipe", {"direction": "down"}, SimpleNamespace(status="success"))
    r._pending_form_selections = [{"group": "Chọn Topping ly 1", "label": "Sương Sáo"}]
    r._record_form_pick_evidence()
    assert not r._completion_evidence()


def test_title_band_texts_skip_keyboard_and_hints():
    els = [{"index": 1, "text": "Title", "bounds": [0, 10, 100, 40]}, {"index": 2, "text": "hint", "is_hint": True, "bounds": [0, 10, 100, 40]}, {"index": 3, "text": "Row", "bounds": [0, 500, 100, 1000]}]
    assert title_band_texts(els) == ["Title"]
