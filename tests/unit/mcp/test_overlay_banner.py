"""Banner over the top of the app (heads-up notification), pixels only (Clock timer over Settings)."""

import cv2
import numpy as np

from artemis.mcp.observation import _mark_overlay_banner
from artemis.vision import overlay_banner as ob

W, H = 720, 1280
BG = (245, 240, 240)  # BGR light page


def _page():
    img = np.full((H, W, 3), BG, np.uint8)
    cv2.putText(img, "Settings", (48, 330), cv2.FONT_HERSHEY_SIMPLEX, 2.4, (30, 30, 30), 5)
    for y in range(600, 1200, 180):
        cv2.putText(img, "Network & internet", (145, y), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (30, 30, 30), 2)
    return img


def _card(img, box=(32, 64, 688, 324), colour=(120, 70, 50), radius=40):
    out = img.copy()
    x1, y1, x2, y2 = box
    cv2.rectangle(out, (x1 + radius, y1), (x2 - radius, y2), colour, -1)
    cv2.rectangle(out, (x1, y1 + radius), (x2, y2 - radius), colour, -1)
    for cx, cy in ((x1 + radius, y1 + radius), (x2 - radius, y1 + radius), (x1 + radius, y2 - radius), (x2 - radius, y2 - radius)):
        cv2.circle(out, (cx, cy), radius, colour, -1)
    cv2.rectangle(out, (137, 221), (297, 293), (255, 255, 255), -1)  # "Stop"
    cv2.putText(out, "Time's up", (136, 170), cv2.FONT_HERSHEY_SIMPLEX, 1, (240, 220, 220), 2)
    return out


def _near(box, want, tol=12):
    return box is not None and all(abs(a - b) <= tol for a, b in zip(box, want))


def test_a_card_that_appeared_over_an_unchanged_page_is_a_banner():
    page = _page()
    assert _near(ob.banner_by_diff(page, _card(page)), (32, 64, 688, 324))
    assert ob.banner_by_diff(page, page) is None
    assert ob.banner_by_diff(_card(page), page) is None  # the banner leaving uncovers the page: not a banner


def test_shape_alone_finds_a_rounded_card_but_not_a_search_pill_or_an_app_bar():
    page = _page()
    assert _near(ob.banner_by_shape(_card(page)), (32, 64, 688, 324))
    assert ob.banner_by_shape(_card(page, box=(32, 64, 688, 164), radius=50, colour=(255, 255, 255))) is None
    assert ob.banner_by_shape(_card(page, box=(0, 46, 720, 300), radius=1)) is None  # full-width bar


def test_page_change_under_the_banner_is_not_an_overlay():
    page, other = _page(), _page()
    cv2.putText(other, "Battery", (145, 900), cv2.FONT_HERSHEY_SIMPLEX, 2, (30, 30, 30), 4)
    other = cv2.flip(other, 0)
    assert ob.banner_by_diff(page, other) is None


class _Ctx:
    pass


def test_observation_names_the_banner_and_a_swipe_on_it_flicks_it_up():
    page = _page()
    ctx = _Ctx()
    els = [{"index": 1, "text": "Time's up", "center": [196, 160], "bounds": [133, 144, 260, 183]},
           {"index": 2, "text": "Stop", "center": [217, 257], "bounds": [137, 221, 297, 293]},
           {"index": 3, "text": "Network & internet", "center": [300, 600], "bounds": [145, 570, 600, 620]}]
    note, out = _mark_overlay_banner(ctx, cv2.imencode(".png", page)[1].tobytes(), els)
    assert note == "" and ctx.last_svg_banner is None
    note, out = _mark_overlay_banner(ctx, cv2.imencode(".png", _card(page))[1].tobytes(), els)
    assert "data-i 1, 2" in note and "Stop" in note and out[1]["overlay"] and "overlay" not in out[2]
    assert "overlay" not in els[1]  # the cached SVG elements stay untouched
    x1, y1, x2, y2 = ob.hide_gesture(ctx.last_svg_banner)
    assert x1 == x2 and y1 > 250 and y2 < 64
