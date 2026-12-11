"""Screenshot-only observation (flash.element_list = "svg"): the model gets the SVG, no XML tree is read."""

import asyncio
import base64
from types import SimpleNamespace

import artemis.vision.svg_observation as svg_obs
from artemis.mcp import observation


def test_element_maps_svg_kinds_states_and_icon_names():
    el = svg_obs._element(dict(index=3, kind="checkbox", label="", state="checked", bounds=[10, 20, 30, 40],
                               icon="check box"))
    assert el["index"] == 3 and el["bounds"] == [10, 20, 30, 40] and el["center"] == [20, 30]
    assert el["class"] == "android.widget.CheckBox" and el["checked"] is True and el["checkable"] == "true"
    assert el["text"] == "(check box icon)" and el["is_hint"] is True and el["is_svg"] is True
    muted = svg_obs._element(dict(index=1, kind="text", label="Size 40", state="low-contrast", bounds=[0, 0, 9, 9]))
    assert muted["unavailable"] is True and muted["text"] == "Size 40" and "is_hint" not in muted


def test_legend_explains_only_attributes_present():
    assert "data-pos" not in svg_obs.legend_for('<text data-i="1">A</text>')
    assert 'data-pos="k/n"' in svg_obs.legend_for('<text data-i="1" data-pos="2/5">A</text>')


def test_observe_in_svg_mode_uses_the_svg_and_never_the_tree(monkeypatch):
    monkeypatch.setattr(svg_obs, "_svg_mode", True)
    fake = dict(svg='<text data-i="0">OK</text>', svg_full="", text="LEGEND\n<text data-i=\"0\">OK</text>",
                elements=[svg_obs._element(dict(index=0, kind="text", label="OK", bounds=[1, 2, 3, 4]))],
                w=1080, h=2400, timings={"svg_total": 0.5})
    monkeypatch.setattr(svg_obs, "build_svg_observation", lambda b, kb_top=None: fake)

    class Controller:
        async def get_screen_data(self, skip_settling=False):
            tree = [{"text": "from the tree", "bounds": "[0,0][10,10]"}]
            return SimpleNamespace(base64=base64.b64encode(b"jpg").decode(), elements=tree, width=1080, height=2400)

    ctx = SimpleNamespace(device=None, data_engine=None)
    result, raw = asyncio.run(observation.observe(ctx, Controller(), settle_ms=0, persist=False))
    assert result.ok and result.hierarchy_ok
    assert result.elements_text == fake["text"]
    assert [e["text"] for e in result.elements] == ["OK"]
    assert "from the tree" not in result.elements_text
    assert raw == b"jpg"


def test_flash_prompt_is_svg_only():
    from pathlib import Path

    from jinja2 import Template

    import artemis.agents.flash.runner as runner_mod

    text = (Path(runner_mod.__file__).parent / "flash_runner.md").read_text(encoding="utf-8")
    out = Template(text).render(goal="g", available_tools=frozenset({"get_step_screenshot", "manage_app"}),
                                history_mode="frozen")
    assert 'data-i="N"' in out and "x*1000/W" in out
    for gone in ("red numbered boxes", "Previous Screenshot Crop", "get_step_screenshot", "Visible UI Elements",
                 "ocr \"", "Bounds:"):
        assert gone not in out


def test_media_api_serves_the_observation_svg_with_xmlns(tmp_path, monkeypatch):
    from apps.admin_console.routers import media

    monkeypatch.setattr(media, "IMAGES_DIR", tmp_path)
    (tmp_path / ("a" * 64 + ".svg")).write_text('<svg width="10" height="10"><rect/></svg>', encoding="utf-8")
    resp = asyncio.run(media.get_image("a" * 64 + ".svg"))
    assert resp.media_type == "image/svg+xml"
    assert b'xmlns="http://www.w3.org/2000/svg"' in resp.body


def test_svg_data_i_is_renumbered_one_based_so_elements_index_minus_one_is_that_element():
    """Run 8f8cbf02: data-i started at 0 while executors resolve elements[index - 1]; tapping the Name
    field (data-i 17) hit element 16 (the avatar) and looped on the picture dialog."""
    renum = {"0": "1", "16": "17", "17": "18"}
    svg = '<text data-i="0">Create</text><rect data-i="16"/><rect data-i="17" data-label="Name"/><g data-i="99"/>'
    out = svg_obs._renumber_data_i(svg, renum)
    assert out == '<text data-i="1">Create</text><rect data-i="17"/><rect data-i="18" data-label="Name"/><g/>'


def test_directional_swipe_ignores_model_bounds_too_small_to_scroll():
    """Same run: swipe(direction='up', target=[10, 16, 90, 90]) (percent meant) scrolled a 80x74 px box."""
    from artemis.utils.coordinates import resolve_scrollable_container_bounds

    tiny = resolve_scrollable_container_bounds(target=[10, 16, 90, 90], screen_width=720, screen_height=1280)
    assert tiny == [0, 0, 720, 1280]
    big = [0, 200, 720, 1100]
    assert resolve_scrollable_container_bounds(target=big, screen_width=720, screen_height=1280) == big


def test_input_focus_in_svg_mode_taps_and_checks_the_keyboard_never_the_tree(monkeypatch):
    """Run 3e923557: focus was looked up in the accessibility tree, which SVG mode never reads."""
    from unittest.mock import AsyncMock, MagicMock

    from artemis.mcp.actuators import adb as adb_act

    monkeypatch.setattr(svg_obs, "_svg_mode", True)
    controller = MagicMock()
    controller.get_ui_elements = AsyncMock(side_effect=AssertionError("XML tree read"))
    controller.tap_at = AsyncMock(return_value=SimpleNamespace(error=None))
    controller._driver.execute_shell = AsyncMock(return_value="  mInputShown=true")
    assert asyncio.run(adb_act.ensure_focus_at_coords(controller, 360, 976)) is None
    controller.tap_at.assert_awaited_once_with(x=360, y=976)
    controller._driver.execute_shell.assert_awaited()


def test_input_text_on_an_svg_outline_is_not_refused_as_non_input(monkeypatch):
    monkeypatch.setattr(svg_obs, "_svg_mode", True)
    from artemis.mcp.action_executor import McpActionExecutor as ActionExecutor

    ex = object.__new__(ActionExecutor)
    el = svg_obs._element({"index": 1, "kind": "outline", "label": "Name", "bounds": [95, 917, 626, 1035]})
    err = ex._non_input_target_error({"target": 1}, [500, 762], None, [el])
    assert err is None


def test_input_text_on_an_explorer_element_is_not_refused_in_svg_mode(monkeypatch):
    from artemis.mcp.action_executor import McpActionExecutor

    monkeypatch.setattr(svg_obs, "_svg_mode", True)
    ex = object.__new__(McpActionExecutor)
    el = {"index": 1, "text": "phone field", "bounds": [100, 700, 600, 800], "center": [350, 750],
          "class": "android.view.View"}
    assert ex._non_input_target_error({"target": 1}, [486, 586], None, [el]) is None


def test_notched_outlined_field_is_detected_with_its_floating_label():
    """Run a9510ec9: a Material outlined field whose label sits in a gap of its top border was not an outline."""
    import sys

    import numpy as np

    sys.path.insert(0, str(svg_obs._IMG_TO_SVG))
    from img_to_svg import El, _notched_label

    edges = np.zeros((300, 400), np.uint8)
    x1, y1, x2, y2 = 20, 100, 380, 200
    edges[y1:y2, x1] = edges[y1:y2, x2 - 4] = 255  # right border a few px inside the box
    edges[y2 - 1, x1:x2] = 255
    edges[y1, x1:x2] = 255
    edges[y1, 40:160] = 0  # the gap the label sits in
    label = El("text", (50, 88, 150, 112), label="Phone (Mobile)")
    noise = El("text", (42, 88, 48, 112), label="1")
    assert _notched_label(edges, (x1, y1, x2, y2), [label, noise]) == "Phone (Mobile)"
    edges[y1:y2, x1] = 0  # no left border: not a field
    assert _notched_label(edges, (x1, y1, x2, y2), [label]) is None


def test_open_keyboard_is_folded_into_one_box_and_its_keys_are_not_elements():
    """Runs 8429154b/bcd41901/091abac1: ~40 numbered keys with wrong names (unnamed backspace, a slider)."""
    svg = "\n".join([
        '<svg width="720" height="1280" viewBox="0 0 720 1280">',
        '<rect data-kind="outline" data-i="1" data-label="Phone" x="95" y="452" width="531" height="113"/>',
        '<rect data-kind="block" data-i="2" data-label="q" x="10" y="787" width="61" height="81"/>',
        '<text data-i="3" x="133" y="739" font-size="32">Test</text>',
        "</svg>",
    ])
    out = svg_obs._fold_keyboard(svg, 683, 720, 1280)
    assert 'data-label="Phone"' in out and 'data-label="q"' not in out and ">Test<" not in out
    assert '<rect data-kind="keyboard" x="0" y="683" width="720" height="597"' in out
    assert 'press_key("delete")' in svg_obs.legend_for(out)


def test_caret_bar_marks_the_focused_field_only():
    import numpy as np

    from artemis.vision.caret import caret_in_box

    grey = np.full((400, 720), 40, np.uint8)
    grey[120:220, 300:303] = 230  # caret: 3 px wide, most of the field height
    assert caret_in_box(grey, (100, 100, 600, 240))
    grey2 = np.full((400, 720), 40, np.uint8)
    grey2[120:220, 300:316] = 230  # a wide stroke (digit "1"), not a caret
    assert not caret_in_box(grey2, (100, 100, 600, 240))
    marked = svg_obs._mark_focused('<rect data-kind="block" data-i="5" data-label="7"/>', 5)
    assert 'data-i="5" data-state="focused"' in marked


def test_two_letter_words_stay_text_but_square_misreads_become_icons():
    import sys

    sys.path.insert(0, str(svg_obs._IMG_TO_SVG))
    from img_to_svg import El, _short_word

    assert _short_word(El("text", (562, 267, 618, 300), label="AM"))  # 56x33: a word
    assert not _short_word(El("text", (100, 100, 130, 128), label="ID"))  # square: an icon read as letters


def test_switch_with_a_big_knob_over_the_track_middle_reads_on():
    """Run 4f5f3bff: dark theme, the ON knob covered the track's middle; read as OFF, the model toggled it off."""
    import sys

    import numpy as np

    sys.path.insert(0, str(svg_obs._IMG_TO_SVG))
    from img_to_svg import _knob_side_from_row

    img = np.full((80, 120, 3), 30, np.uint8)
    img[8:72, 6:111] = (255, 225, 219)  # light track (ON)
    yy, xx = np.ogrid[:80, :120]
    img[(yy - 40) ** 2 + (xx - 78) ** 2 <= 27 ** 2] = (125, 69, 50)  # dark knob reaching past the middle
    assert _knob_side_from_row(img, (6, 8, 111, 72)) is True
    flipped = np.ascontiguousarray(img[:, ::-1])
    assert _knob_side_from_row(flipped, (9, 8, 114, 72)) is False


def test_caret_touching_text_inside_a_highlighted_border_is_found():
    """Run f3e43cfc: focused border (tall bar at the edge) + caret right before "00" -> missed, read "loo"."""
    import numpy as np

    from artemis.vision.caret import caret_x

    grey = np.full((200, 220), 69, np.uint8)
    grey[0:200, 0:4] = 200  # highlighted border of the focused field
    grey[30:160, 24:28] = 230  # caret
    grey[60:120, 31:41] = 230  # first digit right after the caret
    assert caret_x(grey, (0, 0, 220, 200)) == (24, 28)


def test_reread_is_taken_only_when_it_drops_one_caret_glyph():
    from artemis.vision.caret import accept_reread, has_caret_glyph

    assert accept_reread("loo", "00")  # "|00": caret read as "l", zeros as "o"
    assert accept_reread("Svg| Test", "Svg Test")
    assert not accept_reread("loo", "100")  # longer: not a caret removal
    assert not accept_reread("Hello", "Hallo")  # a different word: keep the first reading
    assert not accept_reread("Phone", "Phon")  # dropped char is not caret-like
    assert not has_caret_glyph("00") and has_caret_glyph("loo")


def test_focus_is_carried_over_a_caret_off_frame_only_on_the_same_layout_with_keyboard_open():
    from artemis.vision.caret import StickyFocus

    els = [{"index": 1, "kind": "outline", "bounds": [10, 10, 200, 80]},
           {"index": 2, "kind": "outline", "bounds": [10, 100, 200, 170]}]
    s = StickyFocus()
    assert s.update(els, 2, True) == 2  # caret seen in field 2
    assert s.update(els, None, True) == 2  # caret blinked off, same screen: still field 2
    assert s.update(els, None, False) is None  # keyboard closed: forget
    assert s.update(els, None, True) is None
    s.update(els, 1, True)
    moved = [dict(els[0], bounds=[10, 300, 200, 370]), els[1]]
    assert s.update(moved, None, True) is None  # layout changed: forget


def test_typing_check_sees_text_land_and_an_unchanged_screen():
    """Run f6af3753: the paste was swallowed, the Name field stayed empty, input_text said success."""
    import numpy as np

    from artemis.vision.typing_check import changed, signature

    screen = np.full((1280, 720), 230, np.uint8)
    kb_top = 683
    before = signature(screen, kb_top)
    assert changed(before, signature(screen.copy(), kb_top)) is False  # nothing typed
    typed = screen.copy()
    typed[560:600, 130:300] = 20  # "Caret Two" in the field
    assert changed(before, signature(typed, kb_top)) is True
    below = screen.copy()
    below[900:1000, 0:720] = 0  # only the keyboard area changed (suggestion chip): not text in a field
    assert changed(before, signature(below, kb_top)) is False
    assert changed(None, before) is None
