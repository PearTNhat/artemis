"""L-134: SVG element flags read whole state tokens ("unchecked" is not checked)."""
from artemis.vision.svg_observation import _element


def _el(kind, state):
    return _element({"index": 1, "kind": kind, "state": state, "label": "x", "bounds": [0, 0, 10, 10]})


def test_unchecked_and_unselected_are_not_flagged():
    assert "checked" not in _el("radio", "unchecked")
    assert "checked" not in _el("checkbox", "unchecked")
    assert "selected" not in _el("block", "unselected")
    assert "checked" not in _el("switch", "off under-nav-bar")


def test_checked_selected_on_focused_are_flagged():
    assert _el("radio", "checked")["checked"] is True
    assert _el("switch", "on")["checked"] is True
    assert _el("block", "selected")["selected"] is True
    assert _el("outline", "focused")["focused"] is True
    assert _el("text", "low-contrast")["unavailable"] is True


# --- L-143: the field the keyboard types into is an input, its text is typed text ---------------------------

def test_field_being_typed_into_is_written_as_input_with_its_text_as_value():
    from artemis.vision.svg_observation import _mark_input

    svg = '<rect class="w0" data-kind="block" data-i="8" data-state="focused" data-label="Khăn choàng len" x="37"/>'
    out = _mark_input(svg, 8)
    assert 'data-kind="input"' in out and 'data-value="Khăn choàng len"' in out
    assert "data-label" not in out


def test_page_block_that_took_the_typed_text_as_its_name_loses_it():
    from artemis.vision.svg_observation import _drop_label, _typed_field_owners

    els = [
        {"index": 9, "label": "Khăn choàng len", "bounds": [0, 264, 720, 544]},  # page block around the box
        {"index": 8, "label": "Khăn choàng len", "bounds": [37, 288, 689, 362]},  # the search box
        {"index": 12, "label": "Khăn choàng len", "bounds": [20, 600, 350, 700]},  # a result: not around the box
    ]
    assert _typed_field_owners(els, 8) == [9]
    svg = '<rect data-kind="block" data-i="9" data-label="Khăn choàng len" x="0"/>'
    assert "data-label" not in _drop_label(svg, 9)


def test_field_typed_into_stays_focused_when_the_caret_is_off_and_the_page_changed():
    """Run 79d5fb64: after typing, the search filtered the list (layout changed) and the caret was off,
    so nothing was marked; the field input_text typed into is still the keyboard's field."""
    from artemis.vision.caret import StickyFocus

    s = StickyFocus()
    s.note_typed((360, 325))
    els = [
        {"index": 10, "kind": "block", "bounds": [0, 266, 720, 544]},  # page block around the box
        {"index": 9, "kind": "block", "bounds": [37, 288, 689, 362]},  # the search box
        {"index": 11, "kind": "block", "bounds": [21, 647, 351, 759]},
    ]
    assert s.update(els, None, keyboard_open=True) == 9
    assert s.update(els, None, keyboard_open=False) is None  # keyboard closed: forgotten
    assert s.update(els, None, keyboard_open=True) is None


def test_a_close_ocr_read_of_the_field_input_text_just_typed_is_that_text():
    """Run d2075d46: OCR read "test@example.com" as "test dexample.com" and the model retyped it 6 times."""
    from artemis.vision.caret import StickyFocus
    from artemis.vision.svg_observation import _relabel_any, typed_read_matches

    assert typed_read_matches("test dexample.com", "test@example.com")
    assert not typed_read_matches("••••••••", "Abc12345")  # masked password: leave the read alone
    assert not typed_read_matches("Mật khẩu", "Ha Noi")
    sf = StickyFocus()
    sf.note_typed((360, 400), "test@example.com")
    assert sf.typed_text_in([33, 359, 689, 447]) == "test@example.com"
    assert sf.typed_text_in([33, 518, 689, 606]) is None
    svg = ('<rect data-kind="input" data-i="8" data-value="test dexample.com" x="33"/>'
           '<text x="56" y="414">test dexample.com</text>')
    svg = svg.replace('data-value', 'data-label')
    out = _relabel_any(svg, 8, "test dexample.com", "test@example.com")
    assert "dexample" not in out


def test_remembered_typing_point_never_lands_on_the_keyboard_accessory_bar():
    """Run 0bc85657: after typing the password, Chrome scrolled the field up and its autofill bar now covered
    the typing point; the bar was marked as the focused field (value "On", OCR of a key icon) and the
    explorer sent the next text there."""
    from artemis.vision.caret import StickyFocus

    sf = StickyFocus()
    sf.note_typed((360, 560), "Abc12345")
    els = [{"index": 10, "kind": "block", "bounds": [0, 497, 720, 622]},
           {"index": 17, "kind": "block", "bounds": [37, 289, 685, 369]}]
    assert sf.update(els, None, True, 682, 720, 1280) is None
    assert sf.update([{"index": 3, "kind": "block", "bounds": [40, 500, 680, 600]}], None, True, 682, 720, 1280) == 3


def test_typed_history_never_strips_whole_word_suffix_digits_or_choice_controls():
    """Run aabcd13b (L-203): after typing 'Trà Sữa Trân Châu Phô Mai' into search, the form's two size
    radios ('... M' and '... L') were overwritten to the typed string and collapsed into one option."""
    from pathlib import Path
    from artemis.vision import caret, svg_observation as so

    assert so.typed_read_matches("test dexample.com", "test@example.com")
    assert so.typed_read_matches("test d example.com", "test@example.com")
    assert not so.typed_read_matches("Trà Sữa Trân Châu Phô Mai M", "Trà Sữa Trân Châu Phô Mai")
    assert not so.typed_read_matches("Trà Sữa Trân Châu Phô Mai L", "Trà Sữa Trân Châu Phô Mai")
    assert not so.typed_read_matches("Đã mở: Khăn choàng len", "Khăn choàng len")
    assert not so.typed_read_matches("Phòng 302", "Phòng 301")

    fix = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression" / "grab_size_ml_form.jpg"
    prev_hist = list(getattr(caret.sticky, "typed_history", []) or [])
    try:
        caret.sticky.typed_history = ["Trà Sữa Trân Châu Phô Mai"]
        so._cache.clear()
        obs = so.build_svg_observation(fix.read_bytes())
        radios = [e["text"] for e in obs["elements"] if e.get("data_kind") == "radio"]
        assert "Trà Sữa Trân Châu Phô Mai M" in radios
        assert "Trà Sữa Trân Châu Phô Mai L" in radios
    finally:
        caret.sticky.typed_history = prev_hist
        so._cache.clear()

