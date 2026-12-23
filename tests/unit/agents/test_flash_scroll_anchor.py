"""Scroll anchors (L-167): real-device screens of trace 1e3508aa (option sheet, 1280x2772)."""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from artemis.agents.flash.scroll_anchor import (
    drop_pinned,
    is_pinned,
    pinned_keys,
    scroll_shift,
    title_is_option_text,
)

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "scroll_anchor" / "sticky_title_probe.json"


def _data():
    d = json.loads(FIX.read_text(encoding="utf-8"))
    return d["screens"], d["height"]


def test_sticky_collapsed_title_is_pinned_despite_pixel_jitter():
    screens, h = _data()
    keys = pinned_keys(screens, h)
    assert "mua1mónmớitặng1be" in keys  # letters and digits only: the dash is read on some frames only
    # first screen after the swipe (title appears for the first time) is covered too
    first = [e["text"] for e in screens[1] if is_pinned(e, keys, h)]
    assert "MUA 1 MÓN MỚI - TẶNG 1 BE.." in first
    # OCR glued the title to the row under it: still chrome
    glued = [e["text"] for e in screens[4] if is_pinned(e, keys, h)]
    assert any(t.startswith("MUA 1 MÓN MỚI - TẶNG 1 BE..Trà Sữa") for t in glued)
    # option rows are never dropped
    kept = {e["text"] for s in screens for e in drop_pinned(s, keys, h)}
    assert {"Triple Luck Matcha M", "Thạch Củ Năng", "Sợi Pha Lê", "Trà Sữa Full Topping M"} <= kept
    # the expanded header on the first screen moves with the page: not pinned
    assert not any(is_pinned(e, keys, h) for e in screens[0] if e["text"] == "MUA 1 MÓN MỚI")


def test_scroll_shift_measures_the_fling():
    screens, h = _data()
    shift, n = scroll_shift(screens[1], screens[2], h)
    # the 360/1000 swipe (~1000 px) moved the page ~1770 px: a fling
    assert n >= 1 and 1700 < shift < 1850


def test_scroll_shift_none_without_common_rows():
    a = [{"text": "Alpha row", "bounds": [0, 100, 100, 150]}]
    b = [{"text": "Beta row", "bounds": [0, 100, 100, 150]}]
    assert scroll_shift(a, b, 1000) == (None, 0)


def test_title_that_is_its_own_option_with_badge_first():
    assert title_is_option_text("Đã hếtTrân Châu Phô Mai", [{"label": "Trân Châu Phô Mai Đã hết"}])
    assert not title_is_option_text("Chọn Topping ly 2", [{"label": "Sợi Pha Lê"}])


def _row(label, top, kind):
    return [
        {"text": label, "bounds": [172, top, 600, top + 30], "class": "android.widget.TextView", "data_kind": "text"},
        {"text": "", "bounds": [30, top - 10, 152, top + 40], "data_kind": kind, "data_state": "unchecked"},
    ]


def _hdr(title, rule, top):
    return [
        {"text": title, "bounds": [40, top, 300, top + 35], "data_kind": "text"},
        {"text": rule, "bounds": [700, top + 5, 939, top + 30], "data_kind": "text"},
    ]


@pytest.mark.asyncio
async def test_probe_does_not_make_a_group_of_a_sticky_title(tmp_path):
    """1e3508aa: the item title pinned at the top after the first swipe (bounds jitter by
    2 px) became a group: the rest of 'Chọn Ly Mua' and of the topping list went under it."""
    from types import SimpleNamespace

    from artemis.agents.flash.runner import FlashRunner

    sticky = lambda dy: {"text": "MUA 1 TẶNG 1 BE..", "bounds": [206, 60 + dy, 900, 90 + dy], "data_kind": "text"}  # noqa: E731
    s1 = [
        *_hdr("Chọn Ly Mua", "Chọn 1", 300),
        *_row("Trà Lựu", 360, "radio"),
        *_row("Trà Nho", 430, "radio"),
        *_row("Trà Thơm", 500, "radio"),
    ]
    s2 = [
        sticky(0),
        *_row("Trà Thơm", 200, "radio"),
        *_row("Trà Ổi", 270, "radio"),
        *_row("Triple Luck", 340, "radio"),
        *_hdr("Topping ly 1", "Tối đa 20", 450),
        *_row("Sợi Pha Lê", 510, "checkbox"),
        *_row("Hạt Nổ", 580, "checkbox"),
    ]
    s3 = [
        sticky(2),
        *_row("Hạt Nổ", 200, "checkbox"),
        *_row("Thạch Dừa", 270, "checkbox"),
        *_row("Bánh Flan", 340, "checkbox"),
    ]
    screens = [s1, s2, s3]

    class _Exec:
        pos = 0

        async def execute(self, name, args, tc_id, state):
            new = self.pos + (1 if args["direction"] == "down" else -1)
            if 0 <= new < len(screens):
                self.pos = new
                state.indexed_elements = screens[new]
                return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})
            return SimpleNamespace(status="success", text_summary="No visible change.", metadata={})

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000, device_id="t"))
    runner.executor = _Exec()
    runner._user_choice_max_form_options = 60
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=s1)
    args = {"kind": "form_options", "question": "?", "options": [{"id": "1", "label": "Trà Lựu"}]}
    await runner._collect_form_groups_across_scrolls(state, args, "tc_sticky")

    by_group: dict[str, list[str]] = {}
    for o in args["options"]:
        by_group.setdefault(o.get("group", ""), []).append(o["label"])
    assert list(by_group) == ["Chọn Ly Mua", "Topping ly 1"]
    assert by_group["Chọn Ly Mua"] == ["Trà Lựu", "Trà Nho", "Trà Thơm", "Trà Ổi", "Triple Luck"]
    assert by_group["Topping ly 1"] == ["Sợi Pha Lê", "Hạt Nổ", "Thạch Dừa", "Bánh Flan"]


class _FakeShell:
    def __init__(self, reply=""):
        self.cmds: list[str] = []
        self.reply = reply

    def shell(self, cmd):
        self.cmds.append(cmd)
        return self.reply


@pytest.mark.asyncio
async def test_adb_swipe_with_hold_pauses_before_lifting():
    from artemis.drivers.android.adb_driver import AndroidAdbDriver as AdbDriver

    drv = object.__new__(AdbDriver)
    drv._device = _FakeShell()
    assert await drv.swipe(500, 1800, 500, 800, duration_ms=700, hold_ms=150)
    (cmd,) = drv.device.cmds
    assert cmd.startswith("input motionevent DOWN 500 1800")
    assert "sleep 0.150 && input motionevent MOVE 500 800 ; input motionevent UP 500 800" in cmd
    assert "input swipe" not in cmd


@pytest.mark.asyncio
async def test_adb_swipe_with_hold_falls_back_on_old_android():
    from artemis.drivers.android.adb_driver import AndroidAdbDriver as AdbDriver

    drv = object.__new__(AdbDriver)
    drv._device = _FakeShell(reply="Error: Unknown command: motionevent")
    assert await drv.swipe(500, 1800, 500, 800, duration_ms=700, hold_ms=150)
    assert drv.device.cmds[-1] == "input swipe 500 1800 500 800 700"
    drv.device.cmds.clear()
    await drv.swipe(500, 1800, 500, 800, duration_ms=700, hold_ms=150)  # remembered: no retry
    assert drv.device.cmds == ["input swipe 500 1800 500 800 700"]


@pytest.mark.asyncio
async def test_plain_swipe_unchanged():
    from artemis.drivers.android.adb_driver import AndroidAdbDriver as AdbDriver

    drv = object.__new__(AdbDriver)
    drv._device = _FakeShell()
    await drv.swipe(1, 2, 3, 4, duration_ms=400)
    assert drv.device.cmds == ["input swipe 1 2 3 4 400"]


def test_only_page_scrolls_count_as_own_scroll():
    """Run 5567b4ab: the sheet grab-bar drag (no swipe_debug) was counted as a scroll down; the form probe
    then 'undid' it at the top of the page and Chrome reloaded, bringing the promo sheet back."""
    from types import SimpleNamespace

    from artemis.agents.flash.scroll_anchor import own_scroll_step

    def res(meta, summary="Scrolled down."):
        return SimpleNamespace(status="success", text_summary=summary, metadata=meta)

    page = {"swipe_debug": {"direction": "down"}}
    assert own_scroll_step({"direction": "down"}, res(page)) == 1
    assert own_scroll_step({"direction": "up"}, res(page)) == -1
    assert own_scroll_step({"direction": "down", "target": 19}, res({})) == 0  # grab bar / slider / banner
    assert own_scroll_step({"direction": "down"}, res(page, "No visible change after scrolling down")) == 0


def test_same_scroll_position():
    from artemis.agents.flash.scroll_anchor import same_scroll_position

    a = [{"text": f"Row {i}", "bounds": [0, 100 * i, 300, 100 * i + 40]} for i in range(1, 6)]
    b = [{"text": e["text"], "bounds": [0, e["bounds"][1] + 3, 300, e["bounds"][3] + 3]} for e in a]
    c = [{"text": e["text"], "bounds": [0, e["bounds"][1] - 200, 300, e["bounds"][3] - 200]} for e in a]
    assert same_scroll_position(a, b, 1000)
    assert not same_scroll_position(a, c, 1000)
    assert not same_scroll_position(a[:2], b[:2], 1000)  # too few anchors to tell


def test_sold_out_badge_on_an_option_row_is_not_a_group_heading():
    """Run a7a60f37 (promo_form.html): the "Đã hết" badge left of a sold-out radio became a group titled
    "Đã hết" with the option's name as its rule, and took the options under it."""
    from artemis.agents.flash.user_choice import extract_form_groups

    d = json.loads((FIX.parent / "sold_out_badge_rows.json").read_text(encoding="utf-8"))
    for els in d["screens"]:
        groups = extract_form_groups(els, width=d["width"], height=d["height"])
        assert groups and all(g["title"] != "Đã hết" for g in groups)
    first = extract_form_groups(d["screens"][0], width=d["width"], height=d["height"])
    labels = [o["label"] for o in first[0]["options"]]
    assert first[0]["title"].startswith("Chọn Ly Mua")
    assert "Trà Sữa Kem Trứng Khè L" in labels and "Triple Luck Choco L" in labels


@pytest.mark.asyncio
async def test_probe_merges_an_overlap_row_read_with_other_marks():
    """Run a7a60f37: the overlap row read "Hạt Nổ Củ Năng" on one screen and "Hạt Nổ Cú Năng" on the next
    became two options; two spellings on the same screen stay two options."""
    from types import SimpleNamespace

    from artemis.agents.flash.runner import FlashRunner

    s1 = [*_hdr("Topping", "Tối đa 20", 300), *_row("Sợi Pha Lê", 360, "checkbox"),
          *_row("Hạt Nổ Củ Năng", 430, "checkbox"), *_row("Trà Bơ", 500, "checkbox")]
    s2 = [*_row("Hạt Nổ Cú Năng", 200, "checkbox"), *_row("Trà Bơ", 270, "checkbox"),
          *_row("Trà Bò", 340, "checkbox"), *_row("Sương Sáo", 410, "checkbox")]
    screens = [s1, s2]

    class _Exec:
        pos = 0

        async def execute(self, name, args, tc_id, state):
            new = self.pos + (1 if args["direction"] == "down" else -1)
            if 0 <= new < len(screens):
                self.pos = new
                state.indexed_elements = screens[new]
                return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})
            return SimpleNamespace(status="success", text_summary="No visible change.", metadata={})

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1000, device_height=1000, device_id="t"))
    runner.executor = _Exec()
    runner._user_choice_max_form_options = 60
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=s1)
    args = {"kind": "form_options", "question": "?", "options": [{"id": "1", "label": "Sợi Pha Lê"}]}
    await runner._collect_form_groups_across_scrolls(state, args, "tc_marks")
    labels = [o["label"] for o in args["options"] if o.get("group") == "Topping"]
    assert labels == ["Sợi Pha Lê", "Hạt Nổ Củ Năng", "Trà Bơ", "Trà Bò", "Sương Sáo"]


@pytest.mark.parametrize("fixture", ["promo_form_probe.json", "promo_form_probe_2.json", "promo_form_probe_3.json",
                                     "promo_form_probe_4.json"])
@pytest.mark.asyncio
async def test_probe_replays_the_promo_form_run(fixture):
    """The probe screens of runs 37481589 and 37eac4da (promo_form.html) replayed through the probe: no
    "Đã hết" / misread-line groups (the title clipped under the pinned bar), one group per heading despite
    "Chọn" / "Chon", the second topping group (same names as the first) is not taken for a repeat."""
    from types import SimpleNamespace

    from artemis.agents.flash.runner import FlashRunner

    d = json.loads((FIX.parent / fixture).read_text(encoding="utf-8"))
    screens, w, h = d["screens"], d["width"], d["height"]

    class _Exec:
        pos = 0
        calls: list[str] = []

        async def execute(self, name, args, tc_id, state):
            self.calls.append(args["direction"])
            new = self.pos + (1 if args["direction"] == "down" else -1)
            if 0 <= new < len(screens):
                self.pos = new
                state.indexed_elements = screens[new]
                return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})
            return SimpleNamespace(status="success", text_summary="No visible change.", metadata={})

    runner = object.__new__(FlashRunner)
    runner.ctx = SimpleNamespace(device=SimpleNamespace(device_width=w, device_height=h, device_id="t"))
    runner.executor = _Exec()
    runner.executor.calls = []
    runner._user_choice_max_form_options = 80
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=screens[0])
    args = {"kind": "form_options", "question": "?", "options": [
        {"id": "1", "label": "Trà Lựu Đỏ Thạch Dừa L", "group": "Chọn Ly Mua"},
        {"id": "2", "label": "Trà Sữa Truyền Thống L", "group": "Chọn Ly Tặng"},  # made up by the model (27b58d27)
    ]}
    await runner._collect_form_groups_across_scrolls(state, args, "tc_promo")

    by_group: dict[str, list[str]] = {}
    for o in args["options"]:
        by_group.setdefault(o.get("group", ""), []).append(o["label"])
    from artemis.agents.flash.user_choice import fold_choice_label as fold

    titles = list(by_group)
    assert [fold(t) for t in titles[:4]] == [fold(t) for t in
                                              ("Chọn Ly Mua", "Chọn Topping ly 1", "Chọn Ly Tặng", "Chọn Topping ly 2")]
    assert all(t.lower().startswith(("chọn", "chon", "mức")) for t in titles)  # no "Đã hết", no misread line
    assert len(by_group["Chọn Ly Mua"]) == 9 and "Triple Luck Matcha M" in by_group["Chọn Ly Mua"]
    assert {"Thạch Dừa", "Kem Trứng Khè"} <= set(by_group[titles[1]])
    assert "Trà Sữa Trân Châu Hồ Phách L" in by_group["Chọn Ly Tặng"]
    assert "Thạch Dừa" in by_group[titles[3]]
    if len(screens) > 12:  # the run reached the end of the form: the second topping group is whole and
        # both same-label groups are there ("Mức đá" / "Mức đường": Bình thường, Ít, Không)
        assert "Kem Trứng Khè" in by_group[titles[3]]
        assert [fold(t) for t in titles[4:6]] == [fold("Mức đá"), fold("Mức đường")]
        assert len(by_group[titles[5]]) == 3
    assert "Trà Sữa Truyền Thống L" not in [o["label"] for o in args["options"]]
    assert runner.executor.calls.count("down") >= len(screens) - 1  # walked to the end, no early stale stop


def test_pinned_bars_alone_do_not_mean_back_at_the_start():
    """Run f45553c3: scrolling back stopped 11 swipes short of the top because the address bar, the pinned
    title and the sticky action bar were at the same height on both screens."""
    from artemis.agents.flash.scroll_anchor import same_scroll_position

    d = json.loads((FIX.parent / "back_scroll_pinned_only.json").read_text(encoding="utf-8"))
    assert not same_scroll_position(d["start"], d["back_2"], d["height"])
    assert same_scroll_position(d["start"], d["start"], d["height"])


def test_recovered_square_icon_is_not_marked_unavailable_without_dim_signal():
    """A checkbox/radio read as '(square icon)' is recovered into its group without assuming it is
    unavailable unless the icon or its label carries unavailable state (pixel dimming handles the rest)."""
    from artemis.agents.flash.svg_choice import svg_form_groups

    els = [
        {"data_kind": "text", "text": "Toppings", "bounds": [40, 100, 300, 140], "bold": True},
        {"data_kind": "checkbox", "text": "", "bounds": [40, 180, 82, 222]},
        {"data_kind": "text", "text": "Boba", "bounds": [100, 184, 240, 218]},
        {"data_kind": "checkbox", "text": "", "bounds": [40, 260, 82, 302]},
        {"data_kind": "text", "text": "Pudding", "bounds": [100, 264, 260, 298]},
        # Styled checkbox misread as a plain square icon, but still available (no unavailable flag)
        {"data_kind": "icon", "text": "(square icon)", "bounds": [40, 340, 82, 382]},
        {"data_kind": "text", "text": "Grass Jelly", "bounds": [100, 344, 300, 378]},
        # Dimmed option whose label carries unavailable=True from low-contrast/disabled SVG state
        {"data_kind": "icon", "text": "(square icon)", "bounds": [40, 420, 82, 462]},
        {"data_kind": "text", "text": "Cheese Pearl", "bounds": [100, 424, 320, 458], "unavailable": True},
    ]
    groups = svg_form_groups(els, width=1080, height=2400)
    assert len(groups) == 1
    by_label = {o["label"]: o for o in groups[0]["options"]}
    assert set(by_label) == {"Boba", "Pudding", "Grass Jelly", "Cheese Pearl"}
    assert not by_label["Grass Jelly"].get("unavailable")
    assert by_label["Cheese Pearl"].get("unavailable") is True


def test_row_clipped_by_the_pinned_bar_is_not_a_group_heading():
    """Run 89c26acd: a row half hidden under the pinned bar (29 px of a 48 px tick box, price read
    "+TU.UUU") became a group "Tran Chau Pho Mai" with the next option under it."""
    from artemis.agents.flash.user_choice import extract_form_groups

    d = json.loads((FIX.parent / "clipped_row_under_pinned_bar.json").read_text(encoding="utf-8"))
    groups = extract_form_groups(d["screen"], width=d["width"], height=d["height"])
    titles = [g["title"] for g in groups]
    assert "Tran Chau Pho Mai" not in titles
    assert titles[-2:] == ["Mức đá", "Mức đường"]


def test_pinned_title_read_with_and_without_its_dash_is_one_key():
    """Run fc0fc166: OCR dropped the dash on some frames; that frame's title must still be pinned chrome."""
    with_dash = {"text": "MUA 1 MÓN MỚI - TẶNG 1 BE..", "bounds": [205, 223, 1040, 286]}
    without = {"text": "MUA 1 MÓN MỚI TẶNG 1 BE..", "bounds": [205, 220, 1038, 286]}
    row = lambda t, y: {"text": t, "bounds": [100, y, 600, y + 40]}  # noqa: E731
    screens = [
        [with_dash, row("Sợi Pha Lê", 900), row("Thạch Dừa", 1100), row("Bánh Flan", 1300)],
        [without, row("Sợi Pha Lê", 300), row("Thạch Dừa", 500), row("Bánh Flan", 700)],
    ]
    keys = pinned_keys(screens, 2772)
    assert is_pinned(without, keys, 2772) and is_pinned(with_dash, keys, 2772)


def test_a_price_repeated_on_every_row_is_not_pinned():
    """Run 1f772626: '+7.000' on evenly spaced rows sat at the same height on two screens by chance."""
    title = {"text": "MUA 1 MÓN MỚI - TẶNG 1 BE..", "bounds": [205, 223, 1040, 286]}
    price = lambda y: {"text": "+7.000", "bounds": [1000, y, 1150, y + 40]}  # noqa: E731
    row = lambda t, y: {"text": t, "bounds": [100, y, 600, y + 40]}  # noqa: E731
    screens = [
        [title, price(2500), row("Sợi Pha Lê", 900), row("Thạch Dừa", 1100), row("Bánh Flan", 1300)],
        [title, price(2500), row("Sợi Pha Lê", 300), row("Thạch Dừa", 500), row("Bánh Flan", 700)],
    ]
    keys = pinned_keys(screens, 2772)
    assert "mua1mónmớitặng1be" in keys and "7000" not in keys


# --- L-238: a heading and the chip of a tab bar pinned after the swipe are not one anchor (run f8fa4fee turn 8) ---

from pathlib import Path as _Path

from artemis.agents.flash.scroll_anchor import pinned_keys, same_role, scroll_shift, shared_anchors

_REG = _Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"


def _t(text, top, kind="text", left=55, width=400, height=60):
    return {"text": text, "data_kind": kind, "bounds": [left, top, left + width, top + height]}


def test_heading_matched_to_a_newly_pinned_tab_chip_is_not_a_scroll_shift():
    """Real screens, read by the SVG reader end to end: store page, then the menu grid with a pinned tab bar."""
    pytest.importorskip("cv2")
    from artemis.vision.svg_observation import build_svg_observation

    pre, post = (build_svg_observation((_REG / f"list_scroll_pinned_tab_f8fa4fee_{w}.jpg").read_bytes())["elements"]
                 for w in ("pre", "post"))
    shift, n = scroll_shift(pre, post, 2772)
    assert n == 0 and shift is None  # no shared row: not evidence of any distance (form probe recovers on 0)
    assert "dành cho bạn" not in shared_anchors(pre, post)
    assert pinned_keys([pre, post], 2772) == set()


def test_role_needs_both_a_kind_change_and_a_width_change():
    heading, chip = _t("Dành cho bạn", 2039, width=394), _t("Dành cho bạn", 359, "outline", width=681)
    assert not same_role(heading, chip)
    assert same_role(_t("Size M", 900), _t("Size M", 400, "outline", width=440))  # a kind flip alone: kept
    assert same_role(_t("Bánh", 900, "outline", width=600), _t("Bánh", 400, "block", width=300))  # both framed
    assert same_role(_t("Bánh", 900), _t("Bánh", 400, "icon", width=100))  # not text vs framed


def test_two_independent_anchors_still_give_the_distance():
    pre = [_t("Trà A", 1500), _t("Trà B", 1700), _t("Dành cho bạn", 2039, width=394)]
    post = [_t("Trà A", 900), _t("Trà B", 1100), _t("Dành cho bạn", 359, "outline", width=681)]
    shift, n = scroll_shift(pre, post, 2772)
    assert n == 2 and shift == 600


def test_executor_still_screen_check_ignores_a_role_changed_label():
    from artemis.mcp.action_executor import _content_held_still

    rows = [_t(f"Món {i}", 600 + 150 * i) for i in range(5)]
    pre = rows + [_t("Dành cho bạn", 2039, width=394)]
    post = rows + [_t("Dành cho bạn", 359, "outline", width=681)]
    assert _content_held_still(pre, post, 2772)  # the five rows did not move; the heading/chip pair is no row
    moved = [_t(f"Món {i}", 400 + 150 * i) for i in range(5)]
    assert not _content_held_still(pre, moved + [post[-1]], 2772)


@pytest.mark.asyncio
@pytest.mark.parametrize("end", [800, 2100])
async def test_a_held_drag_carries_the_page_as_far_as_the_finger(end):
    """Settings and Grab on a phone: the MOVE that starts the scroll moves nothing, so half the drag was lost when it
    was the first of two equal steps (1100 px of finger, 550 px of page; L-264)."""
    from artemis.drivers.android.adb_driver import AndroidAdbDriver

    sent = []

    class Drv(AndroidAdbDriver):
        device = SimpleNamespace(shell=lambda cmd: sent.append(cmd) or "")

    drv = object.__new__(Drv)
    drv._height = 2772
    assert await drv._drag_without_fling(640, 1500, 640, end, 700, 150)
    moves = [int(m) for m in re.findall(r"MOVE 640 (\d+)", sent[0])]
    slop = 16 * 520 / 160  # the larger touch slop of Android, on that phone
    assert slop < abs(moves[0] - 1500) and abs(end - moves[0]) >= 0.85 * abs(end - 1500)
    assert moves[-1] == end and sent[0].endswith(f"UP 640 {end}")


def test_a_page_whose_pinned_bar_alone_is_found_again_did_scroll():
    """A shop page moved 934 px; OCR read the shared dish as "Bưới", then "Bưởi", so only the pinned bar matched and
    the page passed for still: a flick was sent on top and skipped dishes (L-264)."""
    from artemis.mcp.action_executor import _content_held_still

    d = json.loads((FIX.parent / "shop_page_scrolled_pinned_bar.json").read_text(encoding="utf-8"))
    assert not _content_held_still(d["before"], d["after"], d["height"], least=3)
    assert not _content_held_still(d["before"], d["after"], d["height"])
    assert _content_held_still(d["before"], d["before"], d["height"])
