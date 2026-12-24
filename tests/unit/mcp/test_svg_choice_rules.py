"""L-166 step 2-3: rule helpers around the choice classifier (benchmarks/img_to_svg): labels merged by OCR into
one paragraph, one kind per group of options, faint option boxes found beside a column of labels."""

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")
from artemis.vision.svg_convert.img_to_svg import El  # noqa: E402
from artemis.vision.svg_convert.choice_controls import label_controls, unify_column_kinds  # noqa: E402
from artemis.vision.svg_convert.choice_candidates import label_anchored_candidates  # noqa: E402


def _text(label, box, lines=None):
    t = El("text", box, label=label, color="#222222", bg="#ffffff")
    if lines:
        t.lines = lines
    return t


def test_two_stacked_labels_merged_by_ocr_are_split():
    # OCR gave "Size M Size L" as one paragraph spanning both rows: each radio must keep its own line
    para = _text("Size M Size L", (84, 144, 181, 235),
                 lines=[((84, 144, 170, 176), "Size M", "#222222", ""), ((84, 203, 168, 235), "Size L", "#222222", "")])
    r1 = El("radio", (46, 147, 75, 176), state="unchecked")
    r2 = El("radio", (47, 204, 75, 232), state="unchecked")
    label_controls([r1, r2], [para])
    assert (r1.label, r2.label) == ("Size M", "Size L")


def _col(kinds_states, x=40, step=40, y0=100):
    return [El(k, (x, y0 + i * step, x + 24, y0 + i * step + 24), state=s) for i, (k, s) in enumerate(kinds_states)]


def test_group_with_ticked_options_turns_empty_circles_into_checkboxes():
    col = _col([("checkbox", "checked"), ("radio", "unchecked"), ("checkbox", "checked"), ("radio", "unchecked")])
    assert unify_column_kinds(col) == 2
    assert {o.kind for o in col} == {"checkbox"}


def test_separate_groups_in_one_column_keep_their_kind():
    # radios of one question, then a title gap, then the checkboxes of the next one: same x, different groups
    radios = _col([("radio", "unchecked"), ("radio", "checked"), ("radio", "unchecked")])
    checks = _col([("checkbox", "checked"), ("checkbox", "unchecked"), ("checkbox", "unchecked")], y0=400)
    assert unify_column_kinds(radios + checks) == 0
    assert [o.kind for o in radios] == ["radio"] * 3


def test_hairline_boxes_beside_a_column_of_labels_become_candidates():
    img = np.full((400, 360, 3), 255, np.uint8)
    texts = []
    for i, y in enumerate((100, 160, 220)):
        cv2.rectangle(img, (40, y - 9), (58, y + 9), (228, 228, 228), 1)  # faint frame: 27 grey levels off white
        cv2.putText(img, f"Option {i}", (80, y + 7), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (30, 30, 30), 2)
        texts.append(_text(f"Option {i}", (80, y - 10, 180, y + 10)))
    got = label_anchored_candidates(img, texts, [], 1.0)
    assert len(got) == 3
    assert all(abs((b[0] + b[2]) / 2 - 49) <= 3 for b in got)


def test_no_candidate_beside_lines_with_nothing_drawn():
    img = np.full((400, 360, 3), 255, np.uint8)
    texts = [_text(f"Line {i}", (80, y - 10, 180, y + 10)) for i, y in enumerate((100, 160, 220))]
    assert label_anchored_candidates(img, texts, [], 1.0) == []


def test_switch_before_its_label_takes_the_line_after_it():
    # web form switch (Bootstrap / Pico): the switch comes first, its label follows on the same row
    from artemis.vision.svg_convert.choice_controls import switch_label_lines
    sw = El("switch", (40, 100, 80, 120), state="off")
    texts = [_text("Thông báo", (92, 100, 200, 120)), _text("Mô tả khác", (92, 160, 220, 180))]
    assert [t.label for t in switch_label_lines(sw, texts, [sw])] == ["Thông báo"]


def test_settings_switch_keeps_the_title_on_its_left():
    from artemis.vision.svg_convert.choice_controls import switch_label_lines
    sw = El("switch", (300, 100, 340, 120), state="on")
    texts = [_text("Wi-Fi", (20, 100, 90, 120)), _text("Bật", (350, 100, 358, 120))]
    assert [t.label for t in switch_label_lines(sw, texts, [sw])] == ["Wi-Fi"]


def test_box_cut_by_the_label_box_is_refit_to_its_ink():
    # OCR took the right half of a small filled checkbox into the label's box: the icon left is half a box
    from artemis.vision.svg_convert.choice_controls import _refit
    img = np.full((120, 300, 3), 255, np.uint8)
    cv2.rectangle(img, (40, 40), (61, 61), (230, 110, 30), -1)
    cv2.line(img, (44, 51), (49, 56), (255, 255, 255), 3)  # the white tick crosses the box's centre
    cv2.line(img, (49, 56), (58, 44), (255, 255, 255), 3)
    fit = _refit(img, (40, 40, 51, 62))
    assert fit is not None and abs(fit[0] - 40) <= 1 and abs(fit[2] - 62) <= 1


def test_label_box_reaching_into_a_small_checkbox_still_labels_it():
    box = El("checkbox", (32, 426, 53, 447), state="checked")
    label_controls([box], [_text("Trân châu đen", (46, 423, 250, 452))])
    assert box.label == "Trân châu đen"


def test_switches_after_labels_of_one_list_are_peers():
    # web form: each switch right after its label, so their x differs, but the labels share one left edge
    from artemis.vision.svg_convert.choice_controls import _same_list_switch
    a = El("switch", (277, 963, 345, 1002), state="on")
    b = El("switch", (239, 1031, 305, 1070), state="off")
    texts = [_text("Thông báo đơn hàng", (62, 962, 249, 995)), _text("Chế độ tiết kiệm", (62, 1033, 215, 1066))]
    assert _same_list_switch(a, b, "switch", "switch", texts)
    assert not _same_list_switch(a, b, "switch", "radio", texts)


def test_greyed_option_anchored_by_options_the_rules_found():
    # only the greyed-out option is faint; the two clear ones were found already and anchor the column
    img = np.full((400, 360, 3), 255, np.uint8)
    texts = []
    for i, y in enumerate((100, 160, 220)):
        texts.append(_text(f"Option {i}", (80, y - 10, 180, y + 10)))
        cv2.putText(img, f"Option {i}", (80, y + 7), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (30, 30, 30), 2)
    cv2.circle(img, (49, 220), 9, (232, 232, 232), 1)  # the faint one
    found = [(40, 91, 58, 109), (40, 151, 58, 169)]
    assert label_anchored_candidates(img, texts, found, 1.0) == []          # alone: no column of new spots
    got = label_anchored_candidates(img, texts, found, 1.0, controls=found)  # anchored by the found options
    assert len(got) == 1 and abs((got[0][1] + got[0][3]) / 2 - 220) <= 3


def test_short_label_narrower_than_the_box_still_labels_it():
    # "ít" (a little) is narrower than its radio: t327, 16/12
    r = El("radio", (37, 417, 93, 473), state="checked")
    label_controls([r], [_text("ít", (110, 430, 135, 462))])
    assert r.label == "ít"
