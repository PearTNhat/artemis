"""Every page swipe leaves rows of the screen before on screen and starts clear of what floats over it (L-263)."""

import asyncio
from types import SimpleNamespace

import pytest

from artemis.mcp.action_types import ActionResult
from artemis.vision.svg_swipe import _floating, safe_swipe, scroll_band
from tests.unit.mcp.test_commitment_gate import _make_executor

W, H = 1080, 2400
PAGES = ["dog", "cat", "bird", "fish", "horse"]


def _el(i, text, y, x=60, w=600, h=60, kind="text"):
    return {"index": i, "text": text, "bounds": [x, y, x + w, y + h], "center": [x + w // 2, y + h // 2],
            "data_kind": kind, "is_svg": True}


class ScrollPage:
    """Rows 200 px apart that follow the finger; a lift in motion carries them ``fling`` times as far."""

    started = True

    def __init__(self, rows=60, *, fling=2.6, held=1.0, pager=False):
        self.rows, self.fling, self.held, self.pager = rows, fling, held, pager
        self.at, self.sent, self.looks = 4000, [], 0

    def elements(self):
        if self.pager:
            page = PAGES[self.at // H]
            return [_el(k + 1, f"clip {page} {w}", 600 + 300 * k) for k, w in enumerate(["name", "text", "song", "likes"])]
        seen = [(r, 200 * r - self.at) for r in range(self.rows)]
        return [_el(k, f"Entry number {r}", y) for k, (r, y) in enumerate([s for s in seen if 380 <= s[1] <= 2200], 1)]

    async def call(self, _name, wire):
        self.sent.append(wire)
        finger = (wire["start"][1] - wire["end"][1]) * H / 1000
        if self.pager:
            self.at += 0 if wire.get("hold_ms") else H * (1 if finger > 0 else -1)
        else:
            self.at = max(0, int(self.at + finger * (self.held if wire.get("hold_ms") else self.fling)))
        return ActionResult.success("swipe", "sent")

    async def observe(self, settle_ms=0, **_):
        self.looks += 1
        return SimpleNamespace(ok=True, hierarchy_ok=True, screenshot_path=None, scrollable=None, elements_text="S",
                               elements=self.elements(), timings={}, height=H, width=W)


@pytest.fixture
def swipe(monkeypatch):
    async def no_sleep(*_a, **_k):
        return None

    monkeypatch.setattr("artemis.mcp.action_executor.asyncio.sleep", no_sleep)

    def run(page, direction="down", ex=None):
        if ex is None:
            ex, _ = _make_executor([])
            ex._session = page
            ex.ctx.device = SimpleNamespace(device_width=W, device_height=H)
            ex.ctx._form_probe_swipe_override = None
            ex.ctx.last_raw_observation = None
            ex.ctx.last_svg_keyboard_top = None
        els = page.elements()
        state = SimpleNamespace(indexed_elements=els, indexed_points=[e["center"] for e in els], screen_scrollable=None)
        res = asyncio.run(ex.execute("swipe", {"direction": direction}, "c", state, index_elements=els))
        return ex, res, {e["text"] for e in els} & {e["text"] for e in page.elements()}

    return run


@pytest.mark.parametrize("direction", ["down", "up"])
def test_a_page_swipe_keeps_rows_of_the_screen_before(swipe, direction):
    page = ScrollPage()
    _, res, kept = swipe(page, direction)
    assert res.status == "success" and len(kept) >= 2
    assert len(page.sent) == 1 and page.looks == 1  # no extra gesture or look on the ordinary path


def test_a_full_screen_pager_that_snaps_back_is_still_turned(swipe):
    page = ScrollPage(pager=True)
    ex, res, kept = swipe(page)
    assert not kept and res.status == "success" and len(page.sent) == 2
    assert "may have been skipped" not in res.text_summary
    swipe(page, ex=ex)
    assert len(page.sent) == 3  # known by now: one flick is enough


def test_a_picture_without_rows_is_flung_at_once(swipe):
    page = ScrollPage(pager=True)
    page.elements = lambda: [_el(1, f"photo of a {PAGES[page.at // H]}", 900)]
    swipe(page)
    assert len(page.sent) == 1 and not page.sent[0].get("hold_ms")


def test_lost_rows_are_reported_and_the_next_swipes_are_shorter(swipe):
    page = ScrollPage(held=2.6)  # a device that carries even a held drag on
    ex, res, kept = swipe(page)
    assert not kept and "may have been skipped" in res.text_summary
    ex, _, _ = swipe(page, ex=ex)
    ex, res, kept = swipe(page, ex=ex)
    assert kept and "may have been skipped" not in res.text_summary
    first, *_, last = [w["start"][1] - w["end"][1] for w in page.sent]
    assert last < first


def test_the_stroke_is_no_longer_than_the_way_of_the_lowest_row():
    """The lower half is one picture: 60% of the band would carry every row off."""
    els = [_el(1, "Title one", 700), _el(2, "Title two", 900), _el(3, "Title three", 1100)]
    top, _ = scroll_band(els, W, H)
    _, y1, _, y2 = safe_swipe("up", els, W, H)
    assert 1100 - (y1 - y2) >= top and y1 > y2


def _across(y):
    """A pill over two cards, as wide as the screen's columns the finger may use."""
    return [_el(1, "Card one", y - 400, 40, 480, 460, "image"), _el(2, "Card two", y - 400, 560, 480, 460, "image"),
            _el(3, "Open the offer", y - 50, 150, 780, 100, "block")]


@pytest.mark.parametrize("finger", ["up", "down", "left", "right"])
def test_no_swipe_starts_on_a_button_floating_over_every_column(finger):
    _, y, _, _ = safe_swipe(finger, [], W, H)
    els = _across(y)
    pill = els[2]["bounds"]
    assert _floating(tuple(pill), els, H)
    x1, y1, x2, y2 = safe_swipe(finger, els, W, H)
    pad = int(H * 0.02)
    assert not (pill[0] - pad <= x1 <= pill[2] + pad and pill[1] - pad <= y1 <= pill[3] + pad)
    assert abs(x1 - x2) + abs(y1 - y2) > 0.15 * H
