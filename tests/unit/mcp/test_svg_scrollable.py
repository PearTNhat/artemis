"""L-135: scrollability guessed from the SVG element list (no accessibility flag in SVG mode)."""
from artemis.vision.svg_scrollable import has_large_canvas, svg_scrollable
from artemis.vision.svg_swipe import safe_swipe

W, H = 720, 1280


def _el(kind, box, text="x", state=None):
    return {"data_kind": kind, "bounds": list(box), "text": text, "data_state": state}


def test_row_cut_by_the_nav_bar_is_scrollable():
    els = [_el("text", (20, 300, 400, 340)), _el("image", (20, 1100, 200, 1228), text="")]
    assert svg_scrollable(els, W, H) is True


def test_row_drawn_under_the_nav_bar_is_scrollable():
    els = [_el("text", (40, 1204, 300, 1230), "What's new", "under-nav-bar")]
    assert svg_scrollable(els, W, H) is True


def test_row_cut_by_a_pinned_bottom_button_is_scrollable():
    els = [_el("text", (40, 980, 300, 1050), "Topping"), _el("block", (20, 1040, 700, 1180), "Add to basket")]
    assert svg_scrollable(els, W, H) is True


def test_page_that_ends_above_the_band_is_unknown_not_false():
    els = [_el("text", (40, 300, 400, 340)), _el("text", (40, 600, 400, 640))]
    assert svg_scrollable(els, W, H) is None


def test_bottom_tab_bar_is_not_cut_content():
    els = [_el("text", (40, 500, 400, 540))]
    for i, label in enumerate(["Home", "Keypad", "Voicemail"]):
        x = 60 + i * 240
        els.append(_el("icon", (x + 20, 1120, x + 70, 1170), ""))
        els.append(_el("text", (x, 1180, x + 110, 1222), label))
    els.append(_el("block", (300, 1112, 420, 1175), ""))  # selected-tab pill
    assert svg_scrollable(els, W, H) is None


def test_bottom_sheet_reaching_the_nav_bar_is_not_cut_content():
    els = [_el("block", (0, 799, 720, 1230), "Log In New to Grab?", "under-nav-bar"),
           _el("block", (34, 951, 688, 1058), "Log In")]
    assert svg_scrollable(els, W, H) is None


def test_large_canvas():
    assert has_large_canvas([_el("image", (0, 200, 720, 1000), "")], W, H) is True
    assert has_large_canvas([_el("image", (20, 300, 220, 500), "")], W, H) is False


def test_safe_swipe_honours_max_span():
    full = safe_swipe("up", [], W, H)
    short = safe_swipe("up", [], W, H, max_span_norm=200)
    assert abs(full[1] - full[3]) > abs(short[1] - short[3])
    assert abs(short[1] - short[3]) <= int(H * 0.2)
