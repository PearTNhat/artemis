"""L-220 (Grab run 4a244be7): form validation errors after a tap, required items before the bottom button, the
"go on" text of the stop-point card, and the text boxes of the form card."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from artemis.agents.flash.form_errors import open_required_items, tap_form_error_note
from artemis.agents.flash.required_field_guard import required_field_note
from artemis.agents.flash.stop_point_guard import go_on_text

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"

CTA = {"index": 19, "text": "Xác nhận địa chỉ", "data_kind": "block", "bounds": [82, 2519, 1202, 2692]}
BOX = {"index": 20, "text": "Thêm hướng dẫn để giúp tài xế giao nhanh hơn", "data_kind": "block",
       "editable": True, "data_state": "empty", "bounds": [55, 1540, 1228, 1915]}
LABEL = {"index": 10, "text": "Thêm hướng dẫn để giúp tài xế giao nhanh hơn *", "data_kind": "text",
         "bounds": [53, 1447, 1078, 1501]}
LINE = {"index": 14, "text": "Vui lòng cho tài xế biết họ cần đến đâu", "data_kind": "text",
        "bounds": [53, 1941, 933, 1982]}
CHECKED = {"index": 7, "text": "Khác", "data_kind": "radio", "data_state": "checked", "checked": True,
           "bounds": [1080, 915, 1144, 979]}


def _err(el: dict) -> dict:
    return {**el, "data_state": " ".join(x for x in (el.get("data_state"), "error") if x)}


def test_error_line_that_appears_after_the_tap_is_told_with_its_box():
    before = [CHECKED, LABEL, BOX, CTA]
    after = [CHECKED, LABEL, _err(BOX), _err(LINE), CTA]
    note = tap_form_error_note(before, after, same_screen=True, unchanged=False, tapped=CTA)
    assert note and "Form error on screen" in note
    assert "'Vui lòng cho tài xế biết họ cần đến đâu' under [20]" in note and "(empty)" in note
    # the same error still there, the tap changed nothing: said again
    again = tap_form_error_note(after, after, same_screen=True, unchanged=True, tapped=CTA)
    assert again and "Form error on screen" in again
    # the same error still there after a tap that changed something else: not repeated
    assert tap_form_error_note(after, after, same_screen=True, unchanged=False, tapped=CTA) is None
    # another screen: not this form's verdict
    assert tap_form_error_note(before, after, same_screen=False, unchanged=False, tapped=CTA) is None


def test_new_sentence_under_a_box_after_a_button_tap_is_a_likely_validation_message():
    """No red read (the error colour was missed): the cause and effect still says it."""
    before = [CHECKED, LABEL, BOX, CTA]
    after = [CHECKED, LABEL, BOX, LINE, CTA]
    note = tap_form_error_note(before, after, same_screen=True, unchanged=False, tapped=CTA)
    assert note and "most likely the form rejecting" in note and "[20]" in note
    # a tap on an option, not a button: what appears under a control is not a verdict
    assert tap_form_error_note(before, after, same_screen=True, unchanged=False, tapped=CHECKED) is None
    # a short new label is no sentence
    short = {**LINE, "text": "Bắt buộc"}
    assert tap_form_error_note(before, [*before, short], same_screen=True, unchanged=False, tapped=CTA) is None


def test_open_required_items():
    radios = [
        {"index": 12, "text": "Gặp mặt ở sảnh", "data_kind": "radio", "data_state": "unchecked",
         "bounds": [1080, 1519, 1144, 1583]},
        {"index": 13, "text": "Khác", "data_kind": "radio", "data_state": "unchecked",
         "bounds": [1080, 1675, 1144, 1739]},
    ]
    items = open_required_items([LABEL, BOX, *radios, CTA], 2772)
    # an empty box with the '*' is open; where OCR dropped the mark, only the app's own error mark counts (L-335)
    group, box = "options [12] 'Gặp mặt ở sảnh', [13] 'Khác' (none chosen)", f"[20] '{BOX['text']}' (empty, required)"
    assert items == [box, group]
    unmarked = {**LABEL, "text": BOX["text"]}
    assert open_required_items([unmarked, BOX, *radios, CTA], 2772) == [group]
    # a chosen radio closes its group
    assert open_required_items([unmarked, BOX, CHECKED, CTA], 2772) == []
    # a box marked by the app is open
    assert open_required_items([LABEL, _err(BOX), CTA], 2772) == [
        "[20] 'Thêm hướng dẫn để giúp tài xế giao nhanh hơn' (empty, marked as an error)"
    ]


def test_bottom_button_is_refused_once_while_the_form_lacks_a_required_answer():
    unchosen = {**CHECKED, "data_state": "unchecked", "checked": False}
    els = [unchosen, LABEL, BOX, CTA]
    refused: set = set()
    note = required_field_note("click", 19, CTA, els, 1280, 2772, None, refused)
    assert note and "[19] 'Xác nhận địa chỉ' submits this form" in note and "[7] 'Khác'" in note
    assert required_field_note("click", 19, CTA, els, 1280, 2772, None, refused) is None  # sent again
    # a tap that is not the bottom action bar
    assert required_field_note("click", 7, unchosen, els, 1280, 2772, None, set()) is None
    # an empty box holds the tap when it is required, not otherwise
    assert required_field_note("click", 19, CTA, [CHECKED, LABEL, BOX, CTA], 1280, 2772, None, set())
    optional = {**LABEL, "text": BOX["text"]}
    assert required_field_note("click", 19, CTA, [CHECKED, optional, BOX, CTA], 1280, 2772, None, set()) is None
    # the app marked the box the user left empty on the card: the tap is held, even so (L-198)
    marked = [CHECKED, LABEL, _err(BOX), _err(LINE), CTA]
    assert required_field_note("click", 19, CTA, marked, 1280, 2772, [BOX["text"]], set())


def test_go_on_text_sends_the_model_to_the_form_first():
    assert "tap [19] 'Xác nhận địa chỉ' now" in go_on_text(19, "Xác nhận địa chỉ")
    text = go_on_text(19, "Xác nhận địa chỉ", ["options [9] 'Gặp mặt ở sảnh' (none chosen)"])
    assert "form on this screen is not complete" in text and "ask_user_choice" in text
    assert "now to reach" not in text


def test_runner_guard_reads_the_device_size():
    from artemis.agents.flash.runner import FlashRunner

    r = FlashRunner.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772))
    els = [CHECKED, LABEL, _err(BOX), _err(LINE), CTA]
    assert r._required_field_tap("click", {"target": 19}, els, None)
    assert r._required_field_tap("click", {"target": 19}, els, None) is None


def test_card_offers_the_page_boxes_and_never_a_dimmed_card_as_the_note():
    """Run 4a244be7 step 68: the card's note was the dimmed "Giao gián tiếp" card and "Thông tin khác" was
    missing. Real screens: the required-form screen and the one with the multi-line box."""
    cv2 = pytest.importorskip("cv2")
    from artemis.agents.flash.form_extras import detect_form_extras, merge_text_fields
    from artemis.vision.svg_observation import build_svg_observation

    screens = []
    for name in ("grab_address_error_form.jpg", "grab_address_multiline_field_error.jpg"):
        img = cv2.imread(str(FIX / name))
        data = cv2.imencode(".jpg", img)[1].tobytes()
        screens.append((build_svg_observation(data)["elements"], data))
    extras = detect_form_extras(screens)
    assert extras["note"]["title"].startswith("Thêm hướng dẫn")
    assert extras["note"]["hint"].startswith("Ví dụ")
    assert [f["label"] for f in extras["fields"]] == ["Thông tin khác"]
    # the model's own boxes stay, page boxes are added once
    merged = merge_text_fields(extras["fields"], [{"id": "f1", "label": "Thông tin khác", "required": True}], None)
    assert [(f["id"], f["label"], f["required"]) for f in merged] == [("f1", "Thông tin khác", True)]
