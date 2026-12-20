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
"""L-107: options drawn dimmed (sold out / disabled) are found from pixels and locked.

Element lists come from real Grab accessibility dumps (tests/fixtures/
flash_form_screens); the screenshots are drawn here so each label's ink level
is known: normal text at grey 21, the sold-out row at grey 82 (both measured on
trace 6f8514ba), a coloured label in brand green.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw
import pytest

from artemis.agents.flash.dimmed_options import find_dimmed_options, flag_dimmed_options
from artemis.agents.flash.runner import FlashRunner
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

NORMAL = (21, 21, 21)
DIMMED = (82, 82, 82)
GREEN = (0, 177, 79)


def _draw(elements, w, h, *, ink=None, bg=None, scale=1.0):
    """White screen; every text element gets glyph-like strokes in its ink colour."""
    ink = ink or {}
    bg = bg or {}
    img = Image.new("RGB", (int(w * scale), int(h * scale)), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    for el in elements:
        text = str(el.get("text") or "").strip()
        b = el.get("bounds")
        if not text or not b:
            continue
        l, t, r, btm = (int(v * scale) for v in b)
        if text in bg:
            draw.rectangle((l, t, r, btm), fill=bg[text])
        colour = ink.get(text, NORMAL)
        step = max(3, (btm - t) // 6)
        for y in range(t + step, btm - step, step * 2):
            draw.rectangle((l, y, r, y + step // 2), fill=colour)
    return img


def _screen(name="grab_item_ice_topping"):
    tree, w, h = _load(name)
    els = _elements(tree, w, h)
    return els, w, h, extract_form_groups(els, width=w, height=h)


def test_dimmed_label_is_found_in_its_group():
    els, w, h, groups = _screen()
    img = _draw(els, w, h, ink={"Đá riêng": DIMMED})
    assert find_dimmed_options(els, groups, img, width=w, height=h) == [("Mức Đá", "Đá riêng")]


def test_no_dimmed_label_means_no_flag():
    els, w, h, groups = _screen()
    assert find_dimmed_options(els, groups, _draw(els, w, h), width=w, height=h) == []


def test_screenshot_scaled_from_device_pixels_and_bytes_input():
    els, w, h, groups = _screen()
    img = _draw(els, w, h, ink={"Đá ít": DIMMED}, scale=0.5)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    assert find_dimmed_options(els, groups, buf.getvalue(), width=w, height=h) == [("Mức Đá", "Đá ít")]


def test_under_bar_row_is_never_judged():
    els, w, h, groups = _screen()
    covered = [dict(e, under_bar=True) if e.get("text") == "Đá riêng" else e for e in els]
    img = _draw(els, w, h, ink={"Đá riêng": DIMMED})
    assert find_dimmed_options(covered, groups, img, width=w, height=h) == []


def test_row_on_a_different_background_is_not_judged():
    """A row half under a pinned bar or banner sits on another background."""
    els, w, h, groups = _screen()
    img = _draw(els, w, h, ink={"Đá riêng": (190, 190, 190)}, bg={"Đá riêng": (245, 245, 245)})
    assert find_dimmed_options(els, groups, img, width=w, height=h) == []


def test_coloured_label_is_not_dimmed():
    els, w, h, groups = _screen()
    img = _draw(els, w, h, ink={"Đá riêng": GREEN})
    assert find_dimmed_options(els, groups, img, width=w, height=h) == []


def test_small_group_dimmed_option_is_found_using_same_screen_options():
    """L-203: a 1- or 2-option group ('Đường' on grab_item_sugar_ice, or a lone promo group) is still judged
    against other same-background options on the same screen via largest-gap clustering."""
    els, w, h, groups = _screen("grab_item_sugar_ice")
    img = _draw(els, w, h, ink={"50% Ngọt": DIMMED})
    assert find_dimmed_options(els, groups, img, width=w, height=h) == [("Đường", "50% Ngọt")]


def test_screen_with_too_few_total_labels_is_skipped():
    """Fewer than 3 measured options across the entire screen gives no reliable cluster."""
    els, w, h, groups = _screen("grab_item_sugar_ice")
    only_sugar = [g for g in groups if g["title"] == "Đường"]
    img = _draw(els, w, h, ink={"50% Ngọt": DIMMED})
    assert find_dimmed_options(els, only_sugar, img, width=w, height=h) == []


def test_majority_dimmed_screen_still_separates_normal_from_dimmed():
    """L-203: even when >50% of options on the screen are dimmed, largest-gap clustering flags all of them."""
    els, w, h, groups = _screen("grab_item_sugar_ice")
    all_labels = [o["label"] for g in groups for o in g["options"]]
    keep_normal = all_labels[0]
    dim_map = {lab: DIMMED for lab in all_labels if lab != keep_normal}
    img = _draw(els, w, h, ink=dim_map)
    found = {lab for _, lab in find_dimmed_options(els, groups, img, width=w, height=h)}
    assert keep_normal not in found
    assert found == set(dim_map)


def test_unreadable_screenshot_flags_nothing():
    els, w, h, groups = _screen()
    assert flag_dimmed_options(els, groups, "/no/such/file.png", width=w, height=h) == []
    assert not any(o.get("unavailable") for g in groups for o in g["options"])


def test_merge_carries_flag_and_note_to_card_options():
    els, w, h, groups = _screen()
    flag_dimmed_options(els, groups, _draw(els, w, h, ink={"Đá riêng": DIMMED}), width=w, height=h)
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


def _runner(w, h):
    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"))
    runner._user_choice_max_form_options = 60
    return runner


def test_unscrollable_form_still_locks_dimmed_options(tmp_path):
    els, w, h, _ = _screen()
    shot = tmp_path / "shot.png"
    _draw(els, w, h, ink={"Đá riêng": DIMMED}).save(shot)
    runner = _runner(w, h)
    state = SimpleNamespace(screen_scrollable=False, indexed_elements=els, latest_screenshot=str(shot))
    args = {
        "kind": "form_options",
        "question": "Chọn đá?",
        "options": [
            {"id": "1", "label": "Đá vừa", "group": "Mức Đá"},
            {"id": "2", "label": "Đá riêng", "group": "Mức Đá"},
        ],
    }
    import asyncio

    asyncio.run(runner._collect_form_groups_across_scrolls(state, args, "tc1"))
    assert args["options"][1].get("unavailable") is True
    assert not args["options"][0].get("unavailable")


class _ShotExecutor:
    """Two screens; each swipe result carries the new screen's screenshot bytes."""

    def __init__(self, state, screens, shots):
        self.state, self.screens, self.shots, self.pos = state, screens, shots, 0
        state.indexed_elements = screens[0]

    async def execute(self, name, args, tc_id, state):
        new = self.pos + (1 if args["direction"] == "down" else -1)
        if not 0 <= new < len(self.screens):
            return SimpleNamespace(status="success", text_summary="No visible change after scrolling.", metadata={})
        self.pos = new
        state.indexed_elements = self.screens[new]
        return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={}, screenshot_bytes=self.shots[new])


@pytest.mark.asyncio
async def test_probe_flags_option_measured_dimmed_on_a_later_screen(tmp_path):
    """Seen normal-or-unmeasured first, dimmed on the scrolled screen: the card locks it."""
    els, w, h, _ = _screen()
    shifted = [dict(e, bounds=[b[0], b[1] - 40, b[2], b[3] - 40]) if (b := e.get("bounds")) else e for e in els]

    def png(img):
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    first = tmp_path / "first.png"
    _draw(els, w, h).save(first)  # the first screen shows nothing dimmed
    second = png(_draw(shifted, w, h, ink={"Bánh flan": DIMMED}))
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=None, latest_screenshot=str(first))
    runner = _runner(w, h)
    runner.executor = _ShotExecutor(state, [els, shifted], [None, second])
    runner._diagnostic_log_target = lambda: (None, None)
    runner._raise_if_device_offline = lambda **_: None
    args = {"kind": "form_options", "question": "Chọn?", "options": [{"id": "1", "label": "Đá vừa"}]}
    await runner._collect_form_groups_across_scrolls(state, args, "tc1")
    flan = next(o for o in args["options"] if o["label"] == "Bánh flan")
    assert flan.get("unavailable") is True and UNAVAILABLE_NOTE in flan.get("detail", "")
    assert not any(o.get("unavailable") for o in args["options"] if o["label"] != "Bánh flan")


def test_required_header_with_star_keeps_the_group_above_measurable():
    """extract_form_groups drops the trailing '*' of a required header; the span must still find it."""
    els, w, h, _ = _screen()
    starred = [dict(e, text="Topping *") if e.get("text") == "Topping" else e for e in els]
    groups = extract_form_groups(starred, width=w, height=h)
    assert [g["title"] for g in groups] == ["Mức Đá", "Topping"]
    img = _draw(els, w, h, ink={"Đá riêng": DIMMED, "Bánh flan": DIMMED})
    assert sorted(find_dimmed_options(starred, groups, img, width=w, height=h)) == [
        ("Mức Đá", "Đá riêng"),
        ("Topping", "Bánh flan"),
    ]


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
