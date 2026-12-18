"""L-157 quantity stepper "− 1 +" and L-158 required mark "*", read from the screenshot by shape only."""

import cv2
import numpy as np

from artemis.vision.required_mark import fix_required_marks, trailing_mark
from artemis.vision.stepper import apply_steppers, find_steppers, glyph_sign


def _button(img, x, sign):
    cv2.rectangle(img, (x, 20), (x + 74, 94), (0, 0, 0), 2)
    cv2.line(img, (x + 25, 57), (x + 49, 57), (0, 0, 0), 4)
    if sign == "+":
        cv2.line(img, (x + 37, 45), (x + 37, 69), (0, 0, 0), 4)


def _stepper_image():
    img = np.full((120, 720, 3), 255, np.uint8)
    _button(img, 190, "-")
    cv2.rectangle(img, (276, 20), (383, 94), (0, 0, 0), 2)
    _button(img, 394, "+")
    return img


def test_minus_and_plus_buttons_are_told_apart_by_their_glyph():
    img = _stepper_image()
    assert glyph_sign(img, [190, 20, 264, 94], 720) == "−"
    assert glyph_sign(img, [394, 20, 468, 94], 720) == "+"
    assert glyph_sign(img, [276, 20, 383, 94], 720) is None  # the value box is not a button
    box = np.full((120, 720, 3), 255, np.uint8)
    cv2.rectangle(box, (190, 20), (264, 94), (0, 0, 0), 2)  # an empty checkbox
    assert glyph_sign(box, [190, 20, 264, 94], 720) is None


def test_a_stepper_is_rewritten_as_two_labelled_buttons_and_the_spanning_icon_goes():
    img = _stepper_image()
    els = [
        {"index": 1, "kind": "checkbox", "label": "Số lượng", "bounds": [190, 20, 264, 94], "state": "unchecked"},
        {"index": 2, "kind": "icon", "label": "", "bounds": [191, 19, 466, 94], "state": ""},
        {"index": 3, "kind": "badge", "label": "t", "bounds": [394, 20, 468, 94], "state": ""},
    ]
    svg = ('<svg>\n<g data-kind="checkbox" data-i="1" data-state="unchecked" data-label="Số lượng"></g>\n'
           '<path data-kind="icon" data-i="2" d="M0 0"/>\n<g data-kind="badge" data-i="3" data-label="t"></g>\n</svg>')
    assert len(find_steppers(img, els, 720)) == 1
    trimmed, _full = apply_steppers((svg, svg), els, img, 720)
    labels = {e["index"]: (e["kind"], e["label"]) for e in els}
    assert labels[1] == ("block", "−") and labels[3] == ("block", "+") and 2 not in labels
    assert 'data-label="−"' in trimmed and 'data-label="+"' in trimmed and 'data-i="2"' not in trimmed


def test_a_lone_plus_button_is_not_a_stepper():
    img = np.full((120, 720, 3), 255, np.uint8)
    _button(img, 394, "+")
    els = [{"index": 3, "kind": "icon", "label": "", "bounds": [394, 20, 468, 94], "state": ""}]
    assert find_steppers(img, els, 720) == []


def _heading(mark: str):
    img = np.full((60, 400, 3), 255, np.uint8)
    cv2.putText(img, "Size", (10, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2)
    if mark == "*":  # small raised asterisk
        for a in (0, 60, 120):
            dx, dy = int(7 * np.cos(np.radians(a))), int(7 * np.sin(np.radians(a)))
            cv2.line(img, (110 - dx, 20 - dy), (110 + dx, 20 + dy), (0, 0, 0), 2)
    elif mark == "2":  # a real lone character on the baseline
        cv2.putText(img, "2", (100, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2)
    elif mark == ".":  # a full stop in another colour
        cv2.circle(img, (104, 40), 2, (0, 0, 255), -1)
    return img


def test_raised_small_mark_after_a_heading_is_the_required_star():
    assert trailing_mark(_heading("*"), [8, 10, 125, 50])
    assert not trailing_mark(_heading("2"), [8, 10, 125, 50])
    assert not trailing_mark(_heading("."), [8, 10, 125, 50])


def test_fix_required_marks_rewrites_the_ocr_misread():
    img = _heading("*")
    els = [{"index": 4, "kind": "text", "label": "Size +", "bounds": [8, 10, 125, 50]}]
    svg = '<text data-i="4" x="8" y="40">Size +</text>'

    def relabel(s, i, old, new):
        return s.replace(f">{old}<", f">{new}<")

    trimmed, _ = fix_required_marks((svg, svg), els, img, relabel)
    assert els[0]["label"] == "Size *" and ">Size *<" in trimmed


_FIX = __import__("pathlib").Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"


def test_password_dot_row_read_as_an_icon_becomes_the_password_field():
    """Run 4ffb4be2: the 8 mask dots came out as an 81x6 "keyboard" icon; the field had no element."""
    from artemis.vision.svg_observation import build_svg_observation

    o = build_svg_observation((_FIX / "chrome_password_dots.png").read_bytes(), 620)
    pw = [e for e in o["elements"] if e.get("value")]
    assert len(pw) == 1 and pw[0]["text"] == "Mật khẩu" and pw[0]["value"] == "••••••••"
    assert pw[0]["data_kind"] == "input" and pw[0].get("editable")


def test_text_typed_earlier_is_written_back_over_an_ocr_misread():
    """Run 4ffb4be2: "test@example.com" read "test Wexample com" / "test dexample.com", the model retyped it."""
    from artemis.vision import caret
    from artemis.vision.svg_observation import build_svg_observation

    caret.sticky.note_typed((360, 400), "test@example.com")
    caret.sticky.note_typed((360, 560), "Abc12345")
    o = build_svg_observation((_FIX / "chrome_email_misread.jpg").read_bytes(), 682)
    assert "test@example.com" in [e["text"] for e in o["elements"]]
    assert "Wexample" not in o["svg"] and 'data-value="test@example.com"' in o["svg"]


def test_a_longer_line_holding_the_typed_text_is_not_rewritten():
    """Run 72fa4211: the toast "Đã mở: Khăn choàng len" was rewritten to the typed "Khăn choàng len"."""
    from artemis.vision import caret
    from artemis.vision.svg_observation import build_svg_observation, typed_read_matches

    assert not typed_read_matches("Đã mở: Khăn choàng len", "Khăn choàng len")
    assert typed_read_matches("test dexample.com", "test@example.com")
    caret.sticky.note_typed((360, 340), "Khăn choàng len")
    o = build_svg_observation((_FIX / "chrome_toast_contains_typed.jpg").read_bytes())
    assert any("Đã mở" in e["text"] for e in o["elements"])


def test_filled_circle_buttons_with_white_sign_are_recognised():
    """Run 06fb4b07 item 6 (L-195): solid dark filled circles with white −/+ signs."""
    img = np.full((160, 1280, 3), 255, np.uint8)
    # Dark green filled circle with white "−" inside a slightly wider box
    cv2.circle(img, (407, 80), 34, (80, 175, 92), -1)
    cv2.line(img, (391, 80), (423, 80), (255, 255, 255), 5)
    # Dark charcoal filled circle with white "+" inside a wider box
    cv2.circle(img, (872, 80), 34, (40, 40, 40), -1)
    cv2.line(img, (856, 80), (888, 80), (255, 255, 255), 5)
    cv2.line(img, (872, 64), (872, 96), (255, 255, 255), 5)
    # Digit "1" in the middle (wide gap ~4.6x button width)
    cv2.putText(img, "1", (630, 96), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (20, 20, 20), 4)

    assert glyph_sign(img, [366, 39, 448, 121], 1280) == "−"
    assert glyph_sign(img, [828, 36, 916, 124], 1280) == "+"
    # Even when the element box is noticeably larger than the filled disc (corners show white page bg)
    assert glyph_sign(img, [357, 30, 457, 130], 1280) == "−"
    assert glyph_sign(img, [822, 30, 922, 130], 1280) == "+"

    # Replacing a digit mis-classified as "(one icon)" in the gap with plain text "1".
    els = [
        {"index": 23, "kind": "icon", "icon": "remove", "label": "", "bounds": [366, 39, 448, 121], "state": ""},
        {"index": 24, "kind": "icon", "icon": "one", "label": "", "bounds": [625, 52, 655, 102], "state": ""},
        {"index": 25, "kind": "badge", "label": "E", "bounds": [828, 36, 916, 124], "state": ""},
    ]
    svg = (
        '<svg>\n'
        '<rect data-kind="icon" data-i="23" data-icon="remove"/>\n'
        '<rect data-kind="icon" data-i="24" data-icon="one"/>\n'
        '<g data-kind="badge" data-i="25" data-label="E"></g>\n'
        '</svg>'
    )
    trimmed, _ = apply_steppers((svg, svg), els, img, 1280)
    by_idx = {e["index"]: e for e in els}
    assert by_idx[23]["kind"] == "block" and by_idx[23]["label"] == "−" and "icon" not in by_idx[23]
    assert by_idx[25]["kind"] == "block" and by_idx[25]["label"] == "+"
    assert by_idx[24]["kind"] == "text" and by_idx[24]["label"] == "1" and "icon" not in by_idx[24]
    assert 'data-label="−"' in trimmed and 'data-label="+"' in trimmed and 'data-icon="one"' not in trimmed


def test_real_grab_filled_stepper_fixture_has_plus_and_minus_labels():
    """Run 06fb4b07 item 6 (L-195): cropped real Grab stepper row produces data-label='+' and '−'."""
    from artemis.vision.svg_observation import build_svg_observation

    o = build_svg_observation((_FIX / "grab_filled_stepper.jpg").read_bytes())
    assert 'data-label="−"' in o["svg"]
    assert 'data-label="+"' in o["svg"]
    assert 'data-icon="one"' not in o["svg"]
    texts = {e["text"] for e in o["elements"]}
    assert {"−", "+", "1"}.issubset(texts)

