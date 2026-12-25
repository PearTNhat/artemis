"""What names a tapped element besides its own text (L-331). The real taps are in ``test_flash_guard_cases.py``."""

import json
from pathlib import Path

import pytest

from artemis.agents.flash.guard_replay import decide
from artemis.agents.flash.tap_context import _fold, icon_names_box, is_title_of, is_typed_box, named_card_label

FIXTURES = Path(__file__).parents[2] / "fixtures"
BOOK = json.loads((FIXTURES / "guard_cases/cases.json").read_text(encoding="utf-8"))


def _screen(case_id):
    case = next(c for c in BOOK["cases"] if c["id"] == case_id)
    screen = BOOK["screens"][case["screen"]]
    return screen["elements"], screen["memory"]


def _tap(case_id, target, description, name="click", **extra):
    elements, memory = _screen(case_id)
    return decide(name, {"target": target, "target_description": description, **extra}, elements, memory)["outcome"]


@pytest.mark.parametrize("button, dish, expected", [
    (18, "Trà Sữa Trân Châu Phô Mai", "sent"), (22, "Trà Sữa Kem Trứng Khè", "sent"),
    (18, "Trà Sữa Kem Trứng Khè", "stopped"), (22, "Trà Sữa Trân Châu Phô Mai", "stopped"),
])
def test_an_add_button_belongs_to_the_dish_beside_the_same_picture(button, dish, expected):
    assert _tap("a97e3859:15", button, f"Thêm {dish}") == expected


@pytest.mark.parametrize("target, said, expected", [(10, "Size S", "sent"), (11, "Size M", "sent"), (13, "Size M", "stopped"),
                                                    (10, "Size L", "stopped"), (13, "third size option", "sent")])
def test_an_option_is_not_its_neighbour(target, said, expected):
    assert _tap("665aac6d:3~1", target, f"{said} radio button") == expected


def test_every_option_of_the_sample_forms_takes_its_own_name_and_few_take_the_next_ones():
    own = wrong = missed = 0
    for path in sorted((FIXTURES / "form_stitcher").glob("*.json"))[:12]:
        book = json.loads(path.read_text(encoding="utf-8"))
        for screen in book.get("screens", []) if isinstance(book, dict) else []:
            elements = (screen.get("els") if isinstance(screen, dict) else screen) or []
            options = [e for e in elements if e.get("data_kind") in ("radio", "checkbox") and len(_fold(e.get("text")).split()) >= 2]
            names = [_fold(e["text"]) for e in options]
            if len(set(names)) < len(names) or len(names) < 2:
                continue
            memory = {"width": 1280, "height": 2772, "scrollable": True, "asks_user": True}
            for n, option in enumerate(options):
                other = options[(n + 1) % len(options)]["text"]
                for said in (option["text"], other):
                    got = decide("click", {"target": option["index"], "target_description": f"{said} option"}, elements, memory)
                    if said == option["text"]:
                        own += got["outcome"] == "sent"
                        assert got["outcome"] == "sent", (path.name, said, got)
                    elif _fold(said) not in names[n] and names[n] not in _fold(said):
                        wrong += 1
                        missed += got["outcome"] == "sent"
    assert own > 50 and wrong > 50 and missed <= 0.03 * wrong, (own, wrong, missed)


def test_a_box_goes_by_its_title_or_its_icon_and_another_box_does_not():
    elements, _ = _screen("48bcaeb0:48")
    by = {e["index"]: e for e in elements}
    assert is_title_of(by[13], by[14]) and not is_title_of(by[5], by[14])
    elements, _ = _screen("fc0fc166:4")
    box = next(e for e in elements if e["index"] == 9)
    assert icon_names_box("search input field", box, elements) and not icon_names_box("phone field", box, elements)


def test_a_suggestion_that_reads_the_typed_words_is_not_the_box():
    box = {"index": 1, "data_kind": "block", "text": "Khăn choàng len", "bounds": [30, 280, 690, 360]}
    row = {**box, "index": 2, "bounds": [30, 420, 690, 500]}
    typed = ["khăn choàng len"]
    assert is_typed_box(box, [box, row], typed, 720) and not is_typed_box(row, [box, row], typed, 720)
    assert not is_typed_box(box, [box, row], [], 720)


def test_a_card_without_a_picture_gives_no_name():
    elements, memory = _screen("65d68f1e:13")
    button = next(e for e in elements if e["index"] == 45)
    assert named_card_label("add button for oreo mint", button, elements, memory["width"]) == ""
