"""SVG-mode scroll swipes stay off the keyboard, pinned bottom bars and small controls (no UI tree)."""

from artemis.vision.svg_swipe import parse_keyboard_top, safe_swipe, scroll_band

W, H = 720, 1280


def _el(l, t, r, b, kind="block"):
    return {"bounds": [l, t, r, b], "data_kind": kind}


def test_keyboard_top_comes_from_dumpsys_only_when_shown():
    win = "    touchable region=SkRegion((0,700,720,1280))"
    assert parse_keyboard_top("  mInputShown=true", win, H) == 700
    assert parse_keyboard_top("  mInputShown=false", win, H) is None


def test_keyboard_top_ignores_a_small_floating_piece_listed_first():
    """Chrome form, 2026-12-14: the region listed a popup (16,334,128,446) before the keyboard; its top (334)
    made the typing check look only above the field, so every typed field read as unchanged."""
    win = "    touchable region=SkRegion((16,334,128,446)(0,1184,720,1280))"
    assert parse_keyboard_top("  mInputShown=true", win, H) == 1184


def test_scroll_up_stays_above_the_keyboard():
    x1, y1, x2, y2 = safe_swipe("up", [], W, H, kb_top=700)
    assert max(y1, y2) < 700 and y1 > y2


def test_pinned_bottom_bar_shrinks_the_band():
    bar = _el(40, 1100, 680, 1200)  # Sticky Bottom CTA
    top, bottom = scroll_band([bar], W, H)
    assert bottom < 1100
    x1, y1, x2, y2 = safe_swipe("up", [bar], W, H)
    assert max(y1, y2) < 1100


def test_swipe_never_starts_on_a_small_control():
    top, bottom = scroll_band([], W, H)
    band = bottom - top
    y_start = bottom - int(band * 0.12)
    fab = _el(330, y_start - 30, 390, y_start + 30, "icon")  # floating button at the centre start point
    x1, y1, x2, y2 = safe_swipe("up", [fab], W, H)
    assert not (330 <= x1 <= 390)


def test_scroll_down_direction_moves_finger_down():
    x1, y1, x2, y2 = safe_swipe("down", [], W, H)
    assert y2 > y1


def test_slider_drag_goes_from_the_knob_to_the_wanted_point_of_the_track():
    """Run 4f1308ab: the model sent pixel x=420 as 420 per mille; to_percent needs no coordinates."""
    from artemis.vision.svg_swipe import slider_drag

    assert slider_drag([144, 528, 664, 552], "53%", 30) == (420, 540, 300, 540)
    x1, y1, x2, y2 = slider_drag([144, 528, 664, 552], None, 100)
    assert x2 == 664 and y1 == y2 == 540 and x1 != x2  # unknown knob: press-and-hold drag at the target


def test_control_labels_are_not_items_to_pick():
    from artemis.agents.flash.user_choice import find_comparable_items

    rows = [{"index": i + 1, "text": name, "bounds": [144, 400 + 180 * i, 664, 440 + 180 * i],
             "class": "android.widget.SeekBar", "data_kind": "slider", "is_svg": True}
            for i, name in enumerate(["Media volume", "Notification volume", "Alarm volume"])]
    assert find_comparable_items(rows, 720, 1280) == []


def test_swipe_does_not_start_on_an_app_bar_drawn_right_above_the_keyboard():
    """Run eff188b1: Chrome's autofill bar (e-mail chip, key / card icons) sits on top of the keyboard
    (dumpsys top 682); the swipe started at y=602 on it and scrolled the bar, not the page."""
    els = [_el(15, 569, 451, 667, "outline"), _el(590, 602, 629, 633, "icon"), _el(30, 300, 600, 400, "block")]
    x1, y1, x2, y2 = safe_swipe("down", els, W, H, kb_top=682)
    assert max(y1, y2) < 569
    assert abs(y1 - y2) > 150  # still a real scroll


def test_a_field_far_above_the_keyboard_is_not_taken_for_its_accessory():
    _, bottom = scroll_band([_el(30, 300, 600, 400, "block")], W, H, kb_top=682)
    assert bottom > 600


def test_swipe_skips_an_edge_to_edge_bar_a_little_above_the_keyboard():
    """Run 0bc85657: Chrome's autofill bar (0,497)-(720,622) with the keyboard top at 682; the swipe started at
    y=602 on the bar."""
    els = [_el(0, 497, 720, 622, "block"), _el(556, 544, 595, 575, "icon"), _el(30, 200, 600, 300, "block")]
    x1, y1, x2, y2 = safe_swipe("down", els, W, H, kb_top=682)
    assert max(y1, y2) < 497


def test_swipe_keeps_off_a_floating_button_drawn_across_two_cards():
    """Grab run 17c78cf3: the scroll started next to the "GrabMore" pill floating over two cards (427 px wide, so
    not a small control) and the page did not move."""
    from artemis.vision.svg_swipe import safe_swipe

    w, h = 1280, 2772
    els = [
        {"index": 39, "data_kind": "image", "bounds": [57, 2162, 597, 2503]},
        {"index": 35, "data_kind": "block", "text": "Món ngon phải thử", "bounds": [82, 2185, 484, 2254]},
        {"index": 38, "data_kind": "image", "bounds": [683, 2133, 1280, 2503]},
        {"index": 36, "data_kind": "block", "text": "Được yêu thích", "bounds": [722, 2185, 1017, 2254]},
        {"index": 37, "data_kind": "block", "text": "GrabMore", "bounds": [428, 2254, 855, 2382]},
        {"index": 22, "data_kind": "text", "text": "Ưu đãi hôm nay", "bounds": [51, 1370, 600, 1430]},
    ]
    x1, y1, x2, y2 = safe_swipe("up", els, w, h)
    pad = int(h * 0.02)
    assert not (428 - pad <= x1 <= 855 + pad and 2254 - pad <= y1 <= 2382 + pad)
    assert safe_swipe("up", [e for e in els if e["index"] != 37], w, h)[0] == 640  # no pill: the middle column


def test_retry_starts_higher_with_a_shorter_stroke_in_another_column():
    """The fallback after a swipe that did not move the page changes column, height and length (L-201)."""
    from artemis.vision.svg_swipe import safe_swipe

    w, h = 1280, 2772
    x1, y1, x2, y2 = safe_swipe("up", [], w, h)
    rx1, ry1, rx2, ry2 = safe_swipe("up", [], w, h, avoid_x=x1, retry=True)
    assert rx1 != x1 and ry1 < y1 and (ry1 - ry2) < (y1 - y2)
    assert rx1 == rx2 and ry2 > 0


def test_a_swipe_where_no_text_moved_did_not_scroll():
    """Grab run 17c78cf3: three swipes on the shop page moved nothing, two were reported as "scrolled" because one
    icon changed. No text of the page moving is the evidence (L-201)."""
    from artemis.mcp.action_executor import _content_held_still

    h = 2772
    texts = ["Trà sữa MayCha", "Đặt đơn nhóm", "Chia sẻ", "Ưu đãi hôm nay", "Nổi bật nhất", "GrabMore"]
    pre = [{"text": t, "bounds": [50, 500 + 300 * i, 600, 560 + 300 * i]} for i, t in enumerate(texts)]
    post = [dict(e) for e in pre] + [{"text": "(reddit icon)", "bounds": [10, 1000, 60, 1050]}]
    assert _content_held_still(pre, post, h)
    scrolled = [{**e, "bounds": [50, e["bounds"][1] - 700, 600, e["bounds"][3] - 700]} for e in pre]
    assert not _content_held_still(pre, scrolled, h)
    assert not _content_held_still(pre[:3], post[:3], h)  # too few texts to tell


def test_real_grab_shop_screen_swipe_starts_clear_of_grabmore():
    """Phone check 2026-12-18 on the MayCha shop page: the old start (448, 2239) moved 0.33% of the screen, the
    new start (256, 2241) scrolled the menu into view. No column is clear at both ends there: the touch-down
    point wins, and a badge touching the pill's edge 2 px deep is not drawn over it."""
    import json
    from pathlib import Path

    from artemis.vision.svg_swipe import safe_swipe

    fx = json.loads((Path(__file__).parents[2] / "fixtures" / "svg_swipe" / "grab_shop_grabmore.json").read_text())
    els, w, h = fx["elements"], fx["width"], fx["height"]
    x1, y1, _, _ = safe_swipe("up", els, w, h)
    pill = next(e["bounds"] for e in els if e.get("text") == "GrabMore")
    pad = int(h * 0.02)
    assert not (pill[0] - pad <= x1 <= pill[2] + pad and pill[1] - pad <= y1 <= pill[3] + pad)
    rx, ry, _, _ = safe_swipe("up", els, w, h, avoid_x=x1, retry=True)
    assert rx != x1 and ry < y1


def test_what_stood_still_while_the_page_scrolled_is_kept_out_of_later_swipes():
    """Phone check on the Grab shop page: after a real scroll only the top bar, "GrabMore" and the bottom bar kept
    their place. They are remembered (below the top bar) and the next swipe does not start on them (L-201)."""
    from artemis.mcp.action_executor import live_still_zones, still_zones_after_scroll
    from artemis.vision.svg_swipe import safe_swipe

    w, h = 1280, 2772
    pill = {"text": "GrabMore", "bounds": [428, 2252, 857, 2382]}
    bar = {"text": "Thêm món để mở khoá ưu đãi 7.000", "bounds": [78, 2544, 881, 2598]}
    title = {"text": "Trà sữa MayCh...", "bounds": [200, 200, 700, 260]}
    menu = ["Trà Sữa Trân Châu Phô Mai", "COMBO 5 LY BEST SELLER", "COMBO 3 LY TRÁI CÂY", "Milo Dầm Trân Châu"]
    pre = [title, pill, bar] + [{"text": t, "bounds": [50, 900 + 400 * i, 600, 960 + 400 * i]} for i, t in enumerate(menu)]
    post = [title, pill, bar] + [{"text": t, "bounds": [50, 500 + 400 * i, 600, 560 + 400 * i]} for i, t in enumerate(menu)]
    zones = still_zones_after_scroll(pre, post, h)
    assert len(zones) == 2 and zones[0][1] == (428, 2252, 857, 2382)  # the pill and the bottom bar, not the title
    assert all(z[1][1] >= 0.15 * h for z in zones)
    assert still_zones_after_scroll(pre, pre, h) == []  # nothing scrolled: nothing learned
    live = live_still_zones(zones, post, h)
    assert len(live) == 2 and live_still_zones(zones, post[3:], h) == []  # gone from the screen: dropped
    # a lone pill crossing nothing is not "floating" by shape; the memory still keeps the swipe off it
    x1, y1, _, _ = safe_swipe("up", [pill], w, h)
    pad = int(h * 0.02)
    on_pill = lambda x, y: 428 - pad <= x <= 857 + pad and 2252 - pad <= y <= 2382 + pad  # noqa: E731
    assert on_pill(x1, y1)
    x1, y1, _, _ = safe_swipe("up", [pill], w, h, still_zones=live)
    assert not on_pill(x1, y1)


def test_page_end_is_stated_once_the_page_scrolled_that_way_before():
    """After real scrolls down, two swipes far apart that move nothing mean the end of the page, said plainly so
    the model stops scrolling; on a page never scrolled that way the answer stays open (L-201)."""
    from unittest.mock import Mock

    from artemis.mcp.action_executor import McpActionExecutor

    ctx = Mock()
    ctx.device.device_width, ctx.device.device_height = 720, 1280
    actuator = Mock()
    actuator.extensions.return_value = []
    ex = McpActionExecutor(ctx, actuator=actuator)
    kw = dict(base_message="Scrolled", pre_elements=[], post_elements=[], direction="down", screen_unchanged=True,
              scrollable=None, curr_sig="s", tried_starts=[[256, 2241], [448, 1866]])
    msg = ex._apply_swipe_outcome_feedback(**kw)
    assert "Either the end of the page" in msg and ex._scroll_edge_hint is None
    ex._scrolled_dirs = {"down"}
    msg = ex._apply_swipe_outcome_feedback(**kw)
    assert msg.startswith("End of the page reached") and ex._scroll_edge_hint == ("bottom", "s")
    assert "Either" in ex._apply_swipe_outcome_feedback(**{**kw, "tried_starts": [[256, 2241]]})  # one try only
