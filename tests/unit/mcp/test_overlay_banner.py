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


def test_banner_whose_shadow_joins_a_full_width_divider_is_still_found():
    """L-178 (Grab item sheet, run 4399a689 step 28): the heads-up card's edge touched a full-width
    divider line of the page, so the raw outline spanned the screen and was dropped as an app bar."""
    page = _page()
    cv2.line(page, (0, 200), (W - 1, 200), (150, 150, 150), 3)
    assert _near(ob.banner_by_shape(_card(page)), (32, 64, 688, 324))
    assert ob.banner_by_shape(page) is None  # the divider alone is not a banner


class _Client:
    """Quick screenshots (RGB arrays) in order; the last one repeats."""

    def __init__(self, frames):
        self.frames, self.calls = list(frames), 0

    def get_screenshot(self):
        self.calls += 1
        return self.frames[min(self.calls, len(self.frames)) - 1][:, :, ::-1]


class _Driver:
    def __init__(self, frames):
        self._ui_adb_client = _Client(frames)
        self.swipes = []

    async def swipe(self, x1, y1, x2, y2, duration_ms=800, hold_ms=0):
        self.swipes.append((x1, y1, x2, y2))
        return True


class _Controller:
    def __init__(self, frames, fresh):
        self._driver = _Driver(frames)
        self.fresh = fresh

    async def get_screen_data(self, skip_settling=False):
        import base64
        return type("S", (), {"base64": base64.b64encode(cv2.imencode(".png", self.fresh)[1].tobytes()).decode()})()


def _run(ctx, controller, shot, monkeypatch):
    import asyncio
    from artemis.mcp import observation as obs_mod
    import artemis.vision.svg_observation as svg_mod

    for k in ("WAIT_POLL_S", "WAIT_FADE_S", "HIDE_SETTLE_S"):
        monkeypatch.setattr(ob, k, 0.0)
    monkeypatch.setattr(ob.wait_banner_gone, "__defaults__", (0.05,))
    monkeypatch.setattr(svg_mod, "build_svg_observation", lambda img, kb: {"fresh": True})
    return asyncio.run(obs_mod._hide_overlay_banner(
        ctx, controller, cv2.imencode(".png", shot)[1].tobytes(), {"fresh": False}, None, {}))


def _ctx(page, policy="hide"):
    ctx = _Ctx()
    ctx.last_svg_screenshot = cv2.imencode(".png", page)[1].tobytes()
    ctx.overlay_banner_policy = policy
    return ctx


def test_a_notification_is_left_alone_when_the_system_is_not_reading_the_page(monkeypatch):
    """L-178: outside form probe / auto-tick a banner is only flagged (no flick, no wait)."""
    page = _page()
    ctrl = _Controller([page], fresh=page)
    _, svg_obs, note = _run(_ctx(page, policy=None), ctrl, _card(page), monkeypatch)
    assert svg_obs == {"fresh": False} and note == ""
    assert ctrl._driver.swipes == [] and ctrl._driver._ui_adb_client.calls == 0


def test_while_reading_the_page_a_notification_is_flicked_into_the_shade(monkeypatch):
    page = _page()
    ctrl = _Controller([page], fresh=page)  # after the flick the page shows again
    _, svg_obs, note = _run(_ctx(page), ctrl, _card(page), monkeypatch)
    assert svg_obs == {"fresh": True} and "flicked up" in note
    (x1, y1, x2, y2), = ctrl._driver.swipes
    assert x1 == x2 and y1 > 250 and y2 < 64  # from the banner's lower part straight up


def test_a_notification_the_flick_did_not_move_is_waited_out(monkeypatch):
    page = _page()
    ctrl = _Controller([_card(page), _card(page), page], fresh=page)
    _, svg_obs, note = _run(_ctx(page), ctrl, _card(page), monkeypatch)
    assert svg_obs == {"fresh": True} and "waited out" in note


def test_a_notification_that_stays_is_tried_once_then_left_flagged(monkeypatch):
    page = _page()
    ctx = _ctx(page)
    ctrl = _Controller([_card(page)], fresh=page)
    _, svg_obs, note = _run(ctx, ctrl, _card(page), monkeypatch)
    assert svg_obs == {"fresh": False} and note == "" and ctx.persistent_svg_banner is not None
    _run(ctx, ctrl, _card(page), monkeypatch)  # same banner again: no new flick
    assert len(ctrl._driver.swipes) == 1


def test_no_banner_nothing_done(monkeypatch):
    page = _page()
    ctrl = _Controller([page], fresh=page)
    _, svg_obs, note = _run(_ctx(page), ctrl, page, monkeypatch)
    assert svg_obs == {"fresh": False} and note == "" and ctrl._driver.swipes == []


def test_hide_policy_is_scoped():
    from artemis.mcp.observation import overlay_banners_hidden

    ctx = _Ctx()
    with overlay_banners_hidden(ctx):
        assert ctx.overlay_banner_policy == "hide"
    assert ctx.overlay_banner_policy is None


def test_dark_notification_over_a_dark_browser_toolbar_is_split_out_by_its_own_colour():
    """L-178 (emulator, Chrome, night mode): the heads-up card and the toolbar under it are both dark, so
    the region unlike the white page is one full-width block with square corners. The card is found by
    its own fill colour (real screenshot, top 500 px of 720x1280)."""
    from pathlib import Path

    fix = Path(__file__).resolve().parents[2] / "fixtures"

    def screen(name):
        full = np.full((1280, 720, 3), 248, np.uint8)
        full[:500] = cv2.imread(str(fix / name))
        return full

    assert _near(ob.banner_by_shape(screen("heads_up_over_dark_toolbar.png")), (32, 64, 688, 309))
    assert ob.banner_by_shape(screen("dark_toolbar_no_heads_up.png")) is None  # the same page, no card


def test_a_countdown_ticking_in_a_sheet_header_of_the_app_is_not_a_banner():
    """Run bb54c25d (L-179): only the countdown digits of the app's own promo sheet changed between two looks;
    the header was called a notification from outside and the swipe that closes the sheet went up, not down."""
    from pathlib import Path

    fix = Path(__file__).resolve().parents[2] / "fixtures"
    before, after = (cv2.imread(str(fix / f"sheet_countdown_{n}.jpg")) for n in ("before", "after"))
    assert ob.find_banner(before, after) is None


def test_translucent_heads_up_over_a_header_is_found_while_a_video_plays_mid_page():
    """Run 16f0c81f (L-218): a translucent heads-up over the app's green header and service row, while a video ad
    mid-page changed its frame. The card is the changed region alone (not the header), the video is ignored."""
    from pathlib import Path

    fix = Path(__file__).resolve().parents[2] / "fixtures"
    before, after = (cv2.imread(str(fix / f"heads_up_translucent_{n}.jpg")) for n in ("before", "after"))
    found = ob.find_banner(before, after)
    assert found is not None and found[1] == "diff" and _near(found[0], (47, 176, 1233, 589))
    assert ob.find_banner(after, before) is None  # the banner leaving uncovers the page
    assert ob.find_banner(before, before) is None


def _video(img, frame):
    out = img.copy()
    cv2.rectangle(out, (40, 900), (680, 1100), (60 + 80 * frame, 120, 200 - 60 * frame), -1)
    return out


def test_a_banner_is_found_while_a_video_far_below_changes_but_not_when_the_page_moves_under_it():
    page = _page()
    assert _near(ob.banner_by_diff(_video(page, 0), _card(_video(page, 1))), (32, 64, 688, 324))
    # the page scrolled under the banner: the band right under it changed too, not an overlay over a still page
    scrolled = np.roll(_video(page, 0), -90, axis=0)
    assert ob.banner_by_diff(_video(page, 0), _card(scrolled)) is None
    # a change far below but over a large share of the screen: a new page, not a playing video
    big = _card(page)
    cv2.rectangle(big, (0, 700), (720, 1200), (40, 40, 160), -1)
    assert ob.banner_by_diff(page, big) is None
