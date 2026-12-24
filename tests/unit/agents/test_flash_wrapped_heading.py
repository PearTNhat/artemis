"""A group heading that wraps onto a second line keeps its whole name and its rule (L-301), on the real screens of a
noodle shop: only the last line, "đậu)", was the name of the group."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from artemis.agents.flash.form_applier import heading_group_above, visible_group_headings
from artemis.agents.flash.form_stitcher import stitch_and_group
from artemis.agents.flash.svg_choice import svg_form_groups
from artemis.agents.flash.user_choice import fold_choice_label

_SCREENS = Path(__file__).parents[2] / "fixtures/svg_choice/wrapped_heading_screens.json"
W, H = 1280, 2772
NAME, RULE = "Món Gọi Thêm (Bún đậu)", "Không bắt buộc, tối đa 6"


@pytest.fixture
def screens():
    return json.loads(_SCREENS.read_text())


def _groups(screens, **kw):
    return [(g["title"], g["rule"], len(g["options"])) for g in stitch_and_group(screens, width=W, height=H, **kw)["groups"]]


@pytest.mark.parametrize("measured", [True, False])
def test_the_card_names_the_group_with_both_lines(screens, measured):
    groups = _groups(screens, **({"moves": _moves(screens)} if measured else {}))
    assert groups[1:] == [("Nước chấm nhà Đậu", "Chọn 1", 4), (NAME, RULE, 6)]


def _moves(screens):
    def top(els, name):
        return next(e["bounds"][1] for e in els if e["text"].startswith(name))

    return [float(top(screens[0], "Nước tương") - top(screens[1], "Nước tương")),
            float(top(screens[1], "Bún thêm") - top(screens[2], "Bún thêm")),
            float(top(screens[2], "Bún thêm") - top(screens[3], "Bún thêm"))]


def test_one_screen_alone_names_it_the_same(screens):
    assert (NAME, RULE) in [(g["title"], g["rule"]) for g in svg_form_groups(screens[1], width=W, height=H)]


def test_its_rows_are_not_given_to_the_group_above(screens):
    titles = [fold_choice_label(t) for t in ("Kiểu chiên Đậu", "Nước chấm nhà Đậu", NAME)]
    row = next(e for e in screens[1] if e["text"].startswith("Bún thêm"))
    assert heading_group_above(visible_group_headings(screens[1], titles), row["bounds"][1]) == 2


def test_two_headings_with_room_between_them_stay_two(screens):
    """The control: a word that had room beside the line above starts a heading of its own."""
    els = deepcopy(screens[1])
    upper = next(e for e in els if e["text"].startswith("Món Gọi"))
    upper["text"], upper["bounds"][2] = "Món Gọi", 260
    assert "đậu)" in [g["title"] for g in svg_form_groups(els, width=W, height=H)]
