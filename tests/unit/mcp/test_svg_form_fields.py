"""L-164: form fields read as a column (filled fields, fields without a drawn box, greyed-out fields)."""
from pathlib import Path

import pytest

from artemis.vision.form_fields import column_fields, column_text_fields, propagate_error_states, set_state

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


def test_propagate_error_states_marks_input_and_option_group_above_red_text():
    """L-209: red validation error text marks both the text and the input/option group right above it,
    while red prices/percentages/short labels (even below a radio group) are never flagged as error."""
    els = [
        {"index": 1, "kind": "block", "label": "Thông tin khác", "bounds": [55, 494, 1228, 674], "state": ""},
        {"index": 2, "kind": "text", "label": "Vui lòng điền thông tin", "bounds": [51, 687, 1191, 733], "state": ""},
        {"index": 3, "kind": "radio", "label": "Gặp mặt ở sảnh", "bounds": [1080, 1520, 1144, 1582], "state": "unchecked"},
        {"index": 4, "kind": "radio", "label": "Khác", "bounds": [1080, 1676, 1144, 1738], "state": "unchecked"},
        {"index": 5, "kind": "text", "label": "Vui lòng chọn một hướng dẫn", "bounds": [52, 1760, 760, 1804], "state": ""},
    ]
    updates = propagate_error_states(els, {1}, 1280, red_text_indexes={2, 5})
    assert updates[1] == "error"
    assert updates[2] == "error"
    assert updates[3] == "unchecked error"
    assert updates[4] == "unchecked error"
    assert updates[5] == "error"

    # Negative: red price, discount, or short badge below a radio group must NOT mark the text or the radios
    for red_label in ("478.040đ", "-50%", "Giảm 20K", "Hết hàng", "Xem Shop"):
        neg_els = [
            {"index": 1, "kind": "radio", "label": "Size M", "bounds": [1080, 500, 1144, 562], "state": "unchecked"},
            {"index": 2, "kind": "radio", "label": "Size L", "bounds": [1080, 620, 1144, 682], "state": "unchecked"},
            {"index": 3, "kind": "text", "label": red_label, "bounds": [52, 700, 320, 744], "state": ""},
        ]
        assert propagate_error_states(neg_els, set(), 1280, red_text_indexes={3}) == {}, red_label


def test_real_red_price_screenshot_has_no_error_states():
    """L-209 negative regression: real Shopee product sheet with red price ('478.040₫') and red links
    ('Xem Shop') must not mark any text or control as data-state='error'."""
    cv2 = pytest.importorskip("cv2")
    from artemis.vision.svg_observation import _cache, build_svg_observation

    _cache.clear()
    img = cv2.imread(str(FIX / "shopee_red_price_sheet.jpg"))
    obs = build_svg_observation(cv2.imencode(".jpg", img)[1].tobytes())
    err_els = [e for e in obs["elements"] if "error" in (e.get("data_state") or "").split()]
    assert err_els == [], f"Unexpected error elements on Shopee price screen: {err_els}"
    assert "validation error" not in obs["text"]


def test_real_address_error_form_marks_red_text_input_and_preserves_radio_group():
    """L-209 (run 2cc0de39): real Grab address error screenshot marks red error text lines and propagates
    data-state='error' to the grey-bordered input box above them, while preserving the radio option group
    wrapped inside the red error border."""
    cv2 = pytest.importorskip("cv2")
    from artemis.agents.flash.svg_choice import svg_form_groups
    from artemis.vision.svg_observation import build_svg_observation

    img = cv2.imread(str(FIX / "grab_address_error_form.jpg"))
    obs = build_svg_observation(cv2.imencode(".jpg", img)[1].tobytes())
    els = obs["elements"]
    svg = obs["svg"]

    # 1. Red error texts are marked data-state="error"
    err_texts = [e for e in els if e.get("data_kind") == "text" and "error" in (e.get("data_state") or "").split()]
    assert any("Vui lòng điền thông tin" in (e.get("text") or "") for e in err_texts)
    assert any("Vui lòng chọn một hướng dẫn" in (e.get("text") or "") for e in err_texts)

    # 2. The grey-bordered input box above the red error text inherits data-state="error"
    info_input = next(e for e in els if e.get("editable") and "Thông tin khác" in (e.get("text") or ""))
    assert "error" in (info_input.get("data_state") or "").split()
    assert f'data-i="{info_input["index"]}"' in svg and 'data-state="error"' in svg
    assert "validation error" in obs["text"]

    # 3. The dimmed disabled card ("Giao gián tiếp") is not falsely marked error
    indirect = [e for e in els if "Giao gián tiếp" in (e.get("text") or "")]
    assert indirect and all("error" not in (e.get("data_state") or "").split() for e in indirect)

    # 4. Radio group inside the red error outline is preserved and detected
    groups = svg_form_groups(els, width=obs["w"], height=obs["h"])
    assert len(groups) == 1
    assert [o["label"] for o in groups[0]["options"]] == ["Gặp mặt ở sảnh", "Khác"]




def test_real_multiline_field_is_a_field_and_the_red_line_under_it_is_an_error():
    """L-220 (run 4a244be7): a tall box holding a two-line pale hint and a "0/255" counter was no field, so the
    red line under it ("Vui lòng cho tài xế biết …") reached the model as plain text."""
    cv2 = pytest.importorskip("cv2")
    from artemis.vision.svg_observation import build_svg_observation

    img = cv2.imread(str(FIX / "grab_address_multiline_field_error.jpg"))
    obs = build_svg_observation(cv2.imencode(".jpg", img)[1].tobytes())
    els = obs["elements"]
    box = next(e for e in els if e.get("editable") and "Thêm hướng dẫn" in (e.get("text") or ""))
    assert box["bounds"][3] - box["bounds"][1] > 300  # the whole tall box, not one hint line
    assert {"empty", "error"} <= set((box.get("data_state") or "").split())
    line = next(e for e in els if "tài xế biết" in (e.get("text") or ""))
    assert "error" in (line.get("data_state") or "").split()
    # the dimmed "Giao gián tiếp" card is neither a field nor an error
    indirect = [e for e in els if "Giao gián tiếp" in (e.get("text") or "")]
    assert indirect and all(not e.get("editable") and "error" not in (e.get("data_state") or "") for e in indirect)


def test_multiline_field_needs_a_pale_hint_at_its_top_left():
    """A tall card with dark text (a product card, a summary box) is never a multi-line field."""
    np = pytest.importorskip("numpy")
    from artemis.vision.input_fields import multiline_field_boxes

    cv2 = pytest.importorskip("cv2")

    def page(ink: int):
        img = np.full((2772, 1280, 3), 255, np.uint8)
        cv2.putText(img, "Vi du: tang 2 sau do", (105, 1645), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (ink,) * 3, 4)
        return img

    svg = '<rect data-kind="block" x="55" y="1540" width="1173" height="375" rx="55"/>'
    dark = [{"index": 1, "kind": "text", "label": "Tổng cộng 3 món", "bounds": [100, 1595, 700, 1654]}]
    assert multiline_field_boxes(svg, dark, page(20), 1280) == []  # dark ink: a card
    img = page(170)  # pale ink: a hint
    hint = [{"index": 1, "kind": "text", "label": "Ví dụ: tầng 2", "bounds": [100, 1595, 700, 1654]},
            {"index": 2, "kind": "text", "label": "0/255", "bounds": [1063, 1812, 1180, 1856]}]
    out = multiline_field_boxes(svg, hint, img, 1280)
    assert [o[0] for o in out] == [(55, 1540, 1228, 1915)] and out[0][2] == [1]
    hint[1]["bounds"] = [100, 1700, 300, 1740]  # a "counter" at the left is just a dark number line
    assert multiline_field_boxes(svg, hint, img, 1280) == []

