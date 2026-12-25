"""Run 758919ec: a description taken for the dish name (L-280), a group shown twice on the form card (L-281), and the
end of the page proven twice (L-283)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from artemis.agents.flash.form_probe import FormProbeMixin
from artemis.agents.flash.form_stitcher import pair_scroll_shift, stitch_and_group
from artemis.agents.flash.svg_choice import _box, _right_title, _text

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_choice"
W, H = 1280, 2772


def _load(name):
    return json.loads((_FIX / f"{name}_758919ec.json").read_text(encoding="utf-8"))


# --- the name of a dish


def _name(*lines):
    texts = [({"data_kind": "text", "text": t, "bounds": b, **more}, tuple(b)) for t, b, more in lines]
    return _right_title((89, 1764, 402, 2080), texts, W, H)


def test_a_description_of_two_lines_is_not_the_name():
    els = _load("shop_dish_with_description")
    texts = [(e, _box(e)) for e in els if e["data_kind"] == "text" and _text(e)]
    assert _right_title((89, 1764, 402, 2080), texts, W, H) == "Trà sữa hạnh nhân"
    assert _right_title((89, 622, 430, 964), texts, W, H) == "Trà Sữa MoonChaa Lê Văn Việt"  # a name of two lines


def test_the_larger_type_is_the_name_whatever_stands_above_it():
    assert _name(("Bán chạy nhất", [456, 1770, 660, 1798], {}),
                 ("Cà phê sữa đá", [456, 1810, 760, 1856], {})) == "Cà phê sữa đá"
    assert _name(("Trà đào cam sả size lớn đặc biệt nhiều topping", [456, 1770, 1000, 1880], {}),
                 ("Trà đào thơm mát", [456, 1890, 740, 1926], {})) == "Trà đào cam sả size lớn đặc biệt nhiều topping"


def test_of_two_lines_of_one_size_the_bold_one_is_the_name():
    assert _name(("Đồ uống của quán", [456, 1770, 830, 1811], {}),
                 ("Trà sữa hạnh nhân", [456, 1830, 852, 1871], {"bold": True})) == "Trà sữa hạnh nhân"


# --- the groups of a form read over three screens


def test_a_short_last_scroll_with_a_misread_zero_does_not_repeat_a_group():
    first, second, third = _load("address_form_scrolled")
    shift, agree = pair_scroll_shift(second, third, H)
    assert 400 <= shift <= 420 and agree >= 3
    groups = stitch_and_group([first, second, third], width=W, height=H)["groups"]
    assert [(g["title"], [o["label"] for o in g["options"]]) for g in groups] == [
        ("Thông tin khác", ["Không áp dụng cho địa chỉ này"]),  # a switch in place of the box keeps the box's name
        ("Hướng dẫn giao đơn", ["Gặp mặt ở sảnh", "Khác"]),
    ]


def test_the_name_of_a_text_box_is_no_heading_of_the_choices_below_it():
    page = [
        {"index": 1, "data_kind": "text", "text": "Lời nhắn", "bounds": [53, 400, 400, 455]},
        {"index": 2, "data_kind": "block", "data_state": "empty", "editable": True, "text": "Lời nhắn", "bounds": [55, 480, 1228, 760]},
        {"index": 3, "data_kind": "radio", "data_state": "unchecked", "text": "Để ở cửa", "bounds": [1080, 860, 1144, 924]},
        {"index": 4, "data_kind": "radio", "data_state": "unchecked", "text": "Gọi điện", "bounds": [1080, 1010, 1144, 1074]},
    ]
    (group,) = stitch_and_group([page], width=W, height=H)["groups"]
    assert group["title"] == "" and len(group["options"]) == 2


def test_two_groups_with_the_same_options_stay_two():
    def group(i, title, y):
        return [{"index": i, "data_kind": "text", "text": title, "bold": True, "bounds": [53, y, 400, y + 58]}] + [
            {"index": i + n, "data_kind": "radio", "data_state": "unchecked", "text": t,
             "bounds": [1080, y + 140 * n, 1144, y + 140 * n + 64]} for n, t in enumerate(("Bình thường", "Ít", "Không"), 1)]

    page = [*group(1, "Mức đá", 300), *group(11, "Mức đường", 1000)]
    below = [{**e, "bounds": [e["bounds"][0], e["bounds"][1] - 200, e["bounds"][2], e["bounds"][3] - 200]} for e in page]
    groups = stitch_and_group([page, below], width=W, height=H)["groups"]
    assert [(g["title"], len(g["options"])) for g in groups] == [("Mức đá", 3), ("Mức đường", 3)]


def _sizes(*names, up=0):
    rows = [{"index": 1, "data_kind": "text", "text": "Nhóm máu", "bold": True, "bounds": [53, 900 - up, 400, 958 - up]}]
    return rows + [{"index": n + 2, "data_kind": "radio", "data_state": "unchecked", "text": name,
                    "bounds": [1080, 1040 + 140 * n - up, 1144, 1104 + 140 * n - up]} for n, name in enumerate(names)]


def test_an_option_o_and_an_option_0_stay_two():
    """Only two readings of the same place on the page may be one row."""
    names = ("Loại A", "O", "0", "Loại AB")
    groups = stitch_and_group([_sizes(*names), _sizes(*names, up=600)], width=W, height=H)["groups"]
    assert [[o["label"] for o in g["options"]] for g in groups] == [list(names)]


# --- the end of the page


def _page(*names, jitter=0):
    rows = [{"index": 1, "data_kind": "text", "text": f"Topping {names[0]}", "bold": True, "bounds": [53, 300, 500, 358]}]
    for n, name in enumerate(names):
        y = 500 + 140 * n
        rows.append({"index": n + 2, "data_kind": "checkbox", "data_state": "unchecked", "text": name,
                     "bounds": [84, y + jitter, 152, y + 68]})
    return rows


class _Probe(FormProbeMixin):
    """A new row becomes readable at the bottom, so the gap check still matters."""

    def __init__(self, back_to, new_row):
        self.new_row = new_row
        self.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
        self.swipes, self.back_to, self.at_end = [], back_to, False
        self.executor = SimpleNamespace(execute=self._execute)
        self._own_scroll_down = 0

    def _diagnostic_log_target(self):
        return None, None

    def _raise_if_device_offline(self, **_kw):
        return None

    async def _execute(self, _name, args, _tc, state, **_):
        self.swipes.append(args["direction"])
        n, text = len(self.swipes), "Scrolled."
        if args["direction"] == "up":
            state.indexed_elements = _page("Thạch dừa", "Kem trứng", "Nha đam")
        elif n == 1:
            names = ["Thạch dừa", "Kem trứng", "Nha đam", "Pudding", "Sương sáo"]
            state.indexed_elements = _page(*(names[:-1] if self.new_row else names))
        elif n == 2:
            text = "End of the page reached: swipes from two places moved nothing."
            state.indexed_elements = _page("Thạch dừa", "Kem trứng", "Nha đam", "Pudding", "Sương sáo", jitter=3)
        elif n == 4:
            state.indexed_elements = self.back_to
        else:
            text = "End of the page reached: swipes from two places moved nothing."
        return SimpleNamespace(status="success", text_summary=text, metadata={})


async def _probe(back_to, *, new_row=True):
    r = _Probe(back_to, new_row)
    r._focused_package_for_screen = lambda _s: _none()
    state = SimpleNamespace(indexed_elements=_page("Trân châu", "Thạch dừa", "Kem trứng"), latest_screenshot=None, screen_scrollable=True)
    args = {"kind": "form_options", "question": "?", "options": [{"id": "1", "label": "Trân châu"}]}
    await r._collect_form_groups_across_scrolls(state, args, "t", keep_at_bottom=True)
    return r, args


async def _none():
    return ""


@pytest.mark.asyncio
async def test_jitter_alone_needs_no_step_back():
    r, args = await _probe(None, new_row=False)
    assert r.swipes == ["down", "down"]
    assert {"Trân châu", "Thạch dừa", "Kem trứng", "Nha đam", "Pudding", "Sương sáo"} <= {o["label"] for o in args["options"]}


@pytest.mark.asyncio
async def test_the_end_of_the_page_is_proven_once():
    r, args = await _probe(_page("Thạch dừa", "Kem trứng", "Nha đam", "Pudding", "Sương sáo", jitter=3))
    assert r.swipes == ["down", "down", "up", "down"]
    assert r._last_form_probe_summary["stop_reason"] == "page_end_revisited"
    assert {"Trân châu", "Thạch dừa", "Kem trứng", "Nha đam", "Pudding", "Sương sáo"} <= {o["label"] for o in args["options"]}


@pytest.mark.asyncio
async def test_another_screen_after_the_step_back_is_scrolled_further():
    r, args = await _probe(_page("Hạt sen", "Đậu đỏ", "Củ năng"))
    assert len(r.swipes) > 4 and "Củ năng" in {o["label"] for o in args["options"]}
