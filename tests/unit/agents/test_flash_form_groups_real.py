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
"""L-092 on real accessibility dumps (tests/fixtures/flash_form_screens).

The dumps are the helper's raw trees saved from real Grab runs (addresses
redacted, status bar removed), turned into the runner's element list by the
same ``format_minimal_list_with_elements`` call the observation uses. Hand-made
elements hid the bug these tests guard: every real node carries
``checked="false"``, which once made every text line a "checkable" option.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_choice import extract_form_groups, find_selectable_group
from artemis.utils.visualization import format_minimal_list_with_elements

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "flash_form_screens"


def _load(name: str) -> tuple[list[dict], int, int]:
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return data["ui_tree"], data["width"], data["height"]


def _elements(tree: list[dict], width: int, height: int) -> list[dict]:
    """The dump as the SVG observation would draw it: text lines stay text; an unlabeled square
    box at the left of a row is the row's tick control (the converter draws it as a radio /
    checkbox); other unlabeled boxes are icons. The runtime has no tree (SVG only); the dumps
    are kept as real layouts."""
    _, elements, _ = format_minimal_list_with_elements(tree, width, height, compact=True)
    for e in elements:
        l, t, r, b = e["bounds"]
        if str(e.get("text") or "").strip():
            e["data_kind"] = "text"
        elif str(e.get("class") or "").endswith(".View") and (r - l) <= width * 0.15:
            e["data_kind"] = "radio"
            e["data_state"] = "checked" if str(e.get("checked")).lower() == "true" else "unchecked"
        else:
            e["data_kind"] = "icon"
    return elements


def _groups(name: str) -> list[tuple[str, str, bool | None, list[str]]]:
    tree, w, h = _load(name)
    return [
        (g["title"], g["rule"], g["multi_select"], [o["label"] for o in g["options"]])
        for g in extract_form_groups(_elements(tree, w, h), width=w, height=h)
    ]


def test_every_real_node_carries_checked_false():
    """The precondition of the bug: helper dumps mark all nodes checked='false'."""
    tree, _, _ = _load("grab_basket")
    assert all(str(n.get("checked")).lower() == "false" for n in tree)


def test_item_sheet_splits_ice_and_topping_with_verbatim_rules():
    """9420ce72 turn 12: two groups, rules shown verbatim, mode from the digits."""
    assert _groups("grab_item_ice_topping") == [
        ("Mức Đá", "Pick 1", False, ["Đá vừa", "Đá ít", "Đá riêng", "Không đá"]),
        ("Topping", "Optional, max 16", True, ["Bánh flan", "Trân châu đường đen", "Trân châu trắng 3Q"]),
    ]
    tree, w, h = _load("grab_item_ice_topping")
    topping = extract_form_groups(_elements(tree, w, h), width=w, height=h)[1]
    assert topping["max_select"] == 16
    assert [o.get("detail") for o in topping["options"]] == ["+8.000", "+7.000", "+7.000"]


def test_sugar_and_ice_stay_separate():
    """82c523b8 turn 14: the two groups used to merge into one radio group."""
    assert _groups("grab_item_sugar_ice") == [
        ("Đường", "Optional, max 1", False, ["100 % Ngọt", "50% Ngọt"]),
        ("Đá", "Optional, max 1", False, ["Đá Bình Thường", "Ít Đá", "Đá Riêng", "Không Đá"]),
    ]


def test_group_cut_at_the_fold_keeps_its_one_visible_option():
    """783fdea2 turn 7: 'Chọn đường' shows one row before the fold; a header with
    a rule is enough structure to keep it so the probe can extend it."""
    groups = _groups("grab_item_ice_sugar_topping_cut")
    assert groups[0] == ("Chọn đá", "Optional, max 1", False, ["Không Đá", "50 Đá", "Đá Riêng"])
    assert groups[1] == ("Chọn đường", "Optional, max 1", False, ["50 Đường"])


def test_combo_gift_group_is_pick_one():
    titles = {g[0]: g for g in _groups("grab_combo_gift_pick1")}
    assert titles["Món tặng"][1:3] == ("Pick 1", False)
    assert titles["Món tặng"][3] == ["Trà Sữa Truyền Thống M", "Trà Tắc Thái Đỏ XL", "Hồng Trà Tắc Bí Đao L"]


@pytest.mark.parametrize("name", ["grab_basket", "grab_search_recent_chips"])
def test_non_form_screens_yield_no_groups(name):
    """Basket and search pages are not forms: no option groups, no form hint."""
    tree, w, h = _load(name)
    elements = _elements(tree, w, h)
    assert extract_form_groups(elements, width=w, height=h) == []
    assert find_selectable_group(elements, width=w, height=h) == (None, [])


# ---------------------------------------------------------------------------
# Scroll probe: collects groups below the fold, continues a cut group, swipes back.
# ---------------------------------------------------------------------------


def _node(template: dict, *, text: str = "", bounds: tuple[int, int, int, int], clickable: bool = False) -> dict:
    n = copy.deepcopy(template)
    l, t, r, b = bounds
    n.update(
        {
            "text": text,
            "class": "android.widget.TextView" if text else "android.view.View",
            "clickable": "true" if clickable else "false",
            "bounds": f"[{l},{t}][{r},{b}]",
            "parsed_bounds": {"left": l, "top": t, "right": r, "bottom": b},
            "resource-id": "",
        }
    )
    return n


def _scrolled_screen(template: dict) -> list[dict]:
    """The same sheet one swipe lower, built from the real node shape: more
    topping rows whose header scrolled off, then a group below the fold."""
    nodes: list[dict] = []
    top = 400

    def row(label: str, price: str | None = None) -> None:
        nonlocal top
        nodes.append(_node(template, bounds=(0, top, 1280, top + 143), clickable=True))
        nodes.append(_node(template, bounds=(39, top, 195, top + 143), clickable=True))
        nodes.append(_node(template, text=label, bounds=(221, top + 32, 900, top + 110)))
        if price:
            nodes.append(_node(template, text=price, bounds=(1024, top + 32, 1202, top + 110)))
        top += 143

    row("Thạch Cà Phê", "+6.000")
    row("Kem Cheese", "+8.000")
    nodes.append(_node(template, text="Chọn size", bounds=(52, top + 40, 451, top + 160)))
    nodes.append(_node(template, text="Pick 1", bounds=(1090, top + 65, 1202, top + 120)))
    top += 160
    row("Size M")
    row("Size L", "+6.000")
    return nodes


class _ProbeExecutor:
    """Swipes between real screen A and the scrolled screen B; records calls."""

    def __init__(self, state, screens: list[list[dict]]):
        self.state = state
        self.screens = screens
        self.pos = 0
        self.calls: list[str] = []
        self.state.indexed_elements = screens[0]

    async def execute(self, name, args, tc_id, state):
        direction = args["direction"]
        self.calls.append(direction)
        new = self.pos + (1 if direction == "down" else -1)
        if 0 <= new < len(self.screens):
            self.pos = new
            state.indexed_elements = self.screens[new]
            return SimpleNamespace(status="success", text_summary=f"Scrolled {direction}.", metadata={})
        edge = "BOTTOM" if direction == "down" else "TOP"
        return SimpleNamespace(
            status="success",
            text_summary=f"No visible change after scrolling {direction}: already at the {edge} edge.",
            metadata={},
        )


@pytest.mark.asyncio
async def test_probe_collects_below_fold_groups_continues_cut_group_and_swipes_back():
    tree, w, h = _load("grab_item_ice_sugar_topping_cut")
    template = next(n for n in tree if n.get("text") == "50 Đường")
    screen_a = _elements(tree, w, h)
    screen_b = _elements(_scrolled_screen(template), w, h)

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"))
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=None)
    runner.executor = _ProbeExecutor(state, [screen_a, screen_b])
    runner._user_choice_max_form_options = 60
    runner._form_grouping = "legacy"  # synthetic 1-anchor XML screen tests legacy cut-group continuation

    args = {
        "kind": "form_options",
        "question": "Chọn đá?",
        "options": [{"id": "1", "label": "Không Đá"}, {"id": "2", "label": "50 Đá"}, {"id": "3", "label": "Đá Riêng"}],
    }
    await runner._collect_form_groups_across_scrolls(state, args, "tc1")

    by_group: dict[str, list[str]] = {}
    for opt in args["options"]:
        by_group.setdefault(opt.get("group", ""), []).append(opt["label"])
    assert list(by_group) == ["Chọn đá", "Chọn đường", "Chọn Topping", "Chọn size"]
    assert by_group["Chọn đá"] == ["Không Đá", "50 Đá", "Đá Riêng"]
    assert by_group["Chọn đường"] == ["50 Đường"]
    # Rows whose header scrolled off continue the group cut at the fold.
    assert by_group["Chọn Topping"] == [
        "TC Đen Gia Truyền Cỡ Lớn (秘製黑糖珍珠 大顆)",
        "Thạch Cà Phê",
        "Kem Cheese",
    ]
    assert by_group["Chọn size"] == ["Size M", "Size L"]
    size = next(o for o in args["options"] if o["label"] == "Size M")
    assert size["group_rule"] == "Pick 1" and size["group_multi_select"] is False
    # Screen B shares no row with A: the anchor check swipes back to look for skipped rows,
    # lands on A exactly (the screens abut, no gap), goes on; the next swipe hits the
    # bottom, then back up once (L-167).
    assert runner.executor.calls == ["down", "up", "down", "down", "up"]
    assert runner.executor.pos == 0
    assert "scrolled this form down 1 time(s)" in runner._form_probe_note
