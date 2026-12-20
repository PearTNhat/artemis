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
"""L-107 / L-214: options the SVG reader marks unavailable are locked on the choice card.

Element lists come from real Grab accessibility dumps (tests/fixtures/flash_form_screens). The XML-era
pixel scanner (``dimmed_options``) is gone: ``choice_controls.mark_disabled`` measures disabled rows on the
real text pixels, and this module only carries that ``unavailable`` flag onto the card options.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.unavailable_options import apply_unavailable_to_options, unavailable_pairs
from artemis.agents.flash.user_choice import (
    UNAVAILABLE_NOTE,
    build_pending_choice_payload,
    extract_form_groups,
    merge_form_options_across_screens,
    validate_ask_user_choice_args,
    validate_choice_selection,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_flash_form_groups_real import _elements, _load  # noqa: E402


def _screen(name="grab_item_ice_topping", unavailable=()):
    tree, w, h = _load(name)
    els = [dict(e, unavailable=True) if e.get("text") in unavailable else e for e in _elements(tree, w, h)]
    return els, w, h, extract_form_groups(els, width=w, height=h)


def test_unavailable_pairs_lists_only_flagged_options_with_their_group():
    _, _, _, groups = _screen(unavailable=("Đá riêng",))
    assert unavailable_pairs(groups) == [("Mức Đá", "Đá riêng")]
    _, _, _, clean = _screen()
    assert unavailable_pairs(clean) == []
    assert unavailable_pairs(None) == []


def test_apply_flags_card_option_by_group_and_label_only():
    options = [
        {"id": "1", "label": "Đá vừa", "group": "Mức Đá"},
        {"id": "2", "label": "Đá riêng", "group": "Mức Đá"},
        {"id": "3", "label": "Đá riêng", "group": "Topping"},  # same label, other group: untouched
    ]
    assert apply_unavailable_to_options(options, [("Mức Đá", "Đá riêng")]) == 1
    assert options[1]["unavailable"] is True and options[1]["detail"] == UNAVAILABLE_NOTE
    assert not options[0].get("unavailable") and not options[2].get("unavailable")


def test_merge_carries_flag_and_note_to_card_options():
    _, _, _, groups = _screen(unavailable=("Đá riêng",))
    merged = merge_form_options_across_screens([{"id": "1", "label": "Đá vừa"}], groups)
    opt = next(o for o in merged if o["label"] == "Đá riêng")
    assert opt["unavailable"] is True and opt["detail"] == UNAVAILABLE_NOTE
    assert not next(o for o in merged if o["label"] == "Đá vừa").get("unavailable")


def _pending():
    options = [
        {"id": "1", "label": "Đá vừa", "group": "Mức Đá", "group_rule": "Pick 1"},
        {"id": "2", "label": "Đá riêng", "group": "Mức Đá", "group_rule": "Pick 1",
         "unavailable": True, "detail": UNAVAILABLE_NOTE},
        {"id": "3", "label": "Bánh flan", "group": "Topping"},
    ]
    ok, _, norm = validate_ask_user_choice_args({"kind": "form_options", "question": "q", "options": options})
    assert ok
    norm["options"][1].update(unavailable=True, detail=UNAVAILABLE_NOTE)
    return build_pending_choice_payload(
        choice_id="c1", session_id=None, kind="form_options", question="q",
        options=norm["options"], multi_select=True, groups=norm.get("groups"),
    )


def test_unavailable_option_cannot_be_answered():
    pending = _pending()
    out, err = validate_choice_selection({"choice_id": "c1", "type": "option", "option_id": "2"}, pending)
    assert out is None and "không chọn được" in err
    out, err = validate_choice_selection({"choice_id": "c1", "type": "options", "option_ids": ["2", "3"]}, pending)
    assert out is None and "Đá riêng" in err
    out, err = validate_choice_selection({"choice_id": "c1", "type": "options", "option_ids": ["1", "3"]}, pending)
    assert err is None and out["labels"] == ["Đá vừa", "Bánh flan"]


def test_unscrollable_form_still_locks_options_the_reader_marked_unavailable():
    els, w, h, _ = _screen(unavailable=("Đá riêng",))
    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"))
    runner._user_choice_max_form_options = 60
    state = SimpleNamespace(screen_scrollable=False, indexed_elements=els, latest_screenshot=None)
    args = {
        "kind": "form_options",
        "question": "Chọn đá?",
        "options": [
            {"id": "1", "label": "Đá vừa", "group": "Mức Đá"},
            {"id": "2", "label": "Đá riêng", "group": "Mức Đá"},
        ],
    }
    asyncio.run(runner._collect_form_groups_across_scrolls(state, args, "tc1"))
    assert args["options"][1].get("unavailable") is True
    assert not args["options"][0].get("unavailable")


def test_model_label_with_price_does_not_duplicate_extracted_option():
    """dca4de18: the model wrote 'Triple Luck Choco L (+2.000)', the screen 'Triple Luck Choco L'."""
    from artemis.agents.flash.user_choice import choice_label_core

    ai = [
        {"id": "1", "label": "Choco Mint The-Mát L", "group": "Chọn Ly Mua"},
        {"id": "2", "label": "Triple Luck Choco L (+2.000)", "group": "Chọn Ly Mua"},
        {"id": "3", "label": "Trà Nho Mẫu Đơn Đá Xay L (+4.000)", "group": "Chọn Ly Mua"},
    ]
    extracted = [
        {
            "title": "Chọn Ly Mua",
            "rule": "Pick 1",
            "options": [
                {"label": "Choco Mint The-Mát L"},
                {"label": "Triple Luck Choco L", "detail": "+2.000"},
                {"label": "Trà Nho Mẫu Đơn Đá Xay L", "detail": "+4.000"},
            ],
        }
    ]
    merged = merge_form_options_across_screens(ai, extracted)
    assert [o["label"] for o in merged] == ["Choco Mint The-Mát L", "Triple Luck Choco L", "Trà Nho Mẫu Đơn Đá Xay L"]
    assert [o["id"] for o in merged] == ["1", "2", "3"]
    # Only a signed / thousands-separated price tail is dropped, never a size or a count.
    assert choice_label_core("Đá vừa +5.000đ") == "đá vừa"
    assert choice_label_core("Ly (2)") == "ly (2)"
    assert choice_label_core("Nước 1.5L") == "nước 1.5l"
    assert choice_label_core("Giảm -10%") == "giảm -10%"
