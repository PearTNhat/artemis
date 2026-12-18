"""L-164: form fields read as a column (filled fields, fields without a drawn box, greyed-out fields)."""
from pathlib import Path

import pytest

from artemis.vision.form_fields import column_fields, column_text_fields, set_state

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"


def _t(i, label, b):
    return {"index": i, "kind": "text", "label": label, "bounds": b}


def _box(i, label, b):
    return {"index": i, "kind": "outline", "label": label, "bounds": b}


def test_filled_box_in_a_column_with_a_sure_field_is_a_field():
    els = [_t(1, "Name", [20, 40, 120, 70]), _box(2, "Type your name", [20, 80, 700, 150]),
           _t(3, "Email", [20, 170, 120, 200]), _box(4, "an@example.com", [20, 210, 700, 280])]
    assert column_fields(els, {2}, [4], 720) == [4]


def test_box_under_a_search_bar_without_form_labels_is_not_a_field():
    # Settings > Apps (n18): a search bar, then a list row box; neither sits under a form label
    els = [_box(2, "Search apps", [20, 80, 700, 150]), _box(4, "7 app updates", [20, 210, 700, 280])]
    assert column_fields(els, {2}, [4], 720) == []


def test_stacked_pills_under_labels_are_not_fields():
    svg = ('<rect data-kind="block" data-i="2" x="20" y="80" width="680" height="70" rx="35"/>'
           '<rect data-kind="block" data-i="4" x="20" y="210" width="680" height="70" rx="35"/>')
    els = [_t(1, "Dec 24", [20, 40, 120, 70]), _box(2, "Christmas Eve", [20, 80, 700, 150]),
           _t(3, "Dec 25", [20, 170, 120, 200]), _box(4, "Christmas Day", [20, 210, 700, 280])]
    assert column_fields(els, set(), [2, 4], 720, svg) == []


def test_two_labelled_boxes_of_one_column_are_fields_without_a_hint():
    els = [_t(1, "Name", [20, 40, 120, 70]), _box(2, "An", [20, 80, 700, 150]),
           _t(3, "Email", [20, 170, 120, 200]), _box(4, "an@example.com", [20, 210, 700, 280])]
    assert sorted(column_fields(els, set(), [2, 4], 720)) == [2, 4]


def test_a_lone_labelled_box_is_not_taken_for_a_field():
    # a section title over one card row is the same shape: one box alone is not a form
    els = [_t(1, "Account", [20, 40, 160, 70]), _box(2, "Profile", [20, 80, 700, 150])]
    assert column_fields(els, set(), [2], 720) == []


def test_text_line_where_a_field_of_the_column_would_be_is_a_field():
    els = [_t(1, "Name", [20, 40, 120, 70]), _box(2, "Type your name", [20, 80, 700, 150]),
           _t(3, "Code", [20, 170, 120, 200]), _t(4, "Type the code", [36, 228, 300, 262])]
    got = column_text_fields(els, {2}, 720)
    assert [i for i, _ in got] == [4]
    assert got[0][1][0] == 20 and got[0][1][2] == 700


def test_set_state_replaces_and_removes():
    svg = '<rect data-kind="input" data-i="3" data-state="low-contrast" data-label="x"/>'
    assert 'data-state="disabled"' in set_state(svg, 3, "disabled")
    assert "data-state" not in set_state(svg, 3, "")


@pytest.mark.parametrize("name,locked,free", [
    ("form_fields_bootstrap.png", {"Nhập mã giới thiệu", "Hà Nội"}, {"Nhập họ tên", "an@example.com"}),
    ("form_fields_pill_undrawn_disabled.png", {"Nhập mã giới thiệu", "Hà Nội"}, {"Nhập họ tên", "an@example.com"}),
])
def test_real_form_fields_filled_and_hint_states(name, locked, free):
    cv2 = pytest.importorskip("cv2")
    from artemis.vision.svg_observation import build_svg_observation

    img = cv2.imread(str(FIX / name))
    els = build_svg_observation(cv2.imencode(".png", img)[1].tobytes())["elements"]

    def find(label):
        # OCR reads "@" as "o" or "D": match on the start of the text
        from difflib import SequenceMatcher
        return max(els, key=lambda e: SequenceMatcher(None, e.get("text") or "", label).ratio())

    for label in locked | free:
        e = find(label)
        assert e.get("editable"), label  # written data-kind="input" in the SVG
        assert "disabled" not in (e.get("data_state") or ""), label  # locked fields are not marked (L-164)
        assert "low-contrast" not in (e.get("data_state") or ""), label


@pytest.mark.parametrize("name,empty_labels,filled_labels", [
    ("form_fields_bootstrap.png", {"Nhập mã giới thiệu"}, {"an@example.com", "Hà Nội"}),
    ("form_fields_pill_undrawn_disabled.png", {"Nhập họ tên"}, {"an@example.com", "Hà Nội"}),
])
def test_real_form_fields_mark_placeholder_as_empty_and_hint(name, empty_labels, filled_labels):
    """L-197: pale placeholder text marks the input with data-state='empty' (keeping data-label)
    and populates el['hint']; filled fields (even locked ones like 'Hà Nội') are never marked empty."""
    cv2 = pytest.importorskip("cv2")
    from difflib import SequenceMatcher
    from artemis.vision.svg_observation import build_svg_observation

    img = cv2.imread(str(FIX / name))
    obs = build_svg_observation(cv2.imencode(".png", img)[1].tobytes())
    els = obs["elements"]
    svg = obs["svg"]

    def find(label):
        return max(els, key=lambda e: SequenceMatcher(None, e.get("text") or "", label).ratio())

    for label in empty_labels:
        e = find(label)
        assert "empty" in (e.get("data_state") or "").split(), label
        assert e.get("hint") == e.get("text"), label
        assert f'data-i="{e["index"]}"' in svg and 'data-state="empty"' in svg
        assert f'data-label="{e["text"]}"' in svg

    for label in filled_labels:
        e = find(label)
        assert "empty" not in (e.get("data_state") or "").split(), label
        assert not e.get("hint"), label


