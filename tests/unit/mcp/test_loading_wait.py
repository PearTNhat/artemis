"""L-215: a page still loading (skeleton bars) is observed again before the model sees it (run 28e8879e)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from artemis.mcp.loading_wait import body_text_count, looks_loading, placeholder_bars, wait_out_loading

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "loading_pages"
W, H = 1280, 2772


def _svg(name: str) -> str:
    return (_FIX / name).read_text(encoding="utf-8")


def _obs(svg: str, elements: list[dict], ok: bool = True) -> SimpleNamespace:
    return SimpleNamespace(ok=ok, width=W, height=H, elements_text=svg, elements=elements, hierarchy_ok=True)


# The search page right after tapping a suggestion (step 13 -> 14): only the search box carries text.
_SKELETON_ELEMENTS = [
    {"index": 1, "text": "", "center": [116, 255]},
    {"index": 2, "text": "trà sữa maycha", "center": [719, 258]},
    {"index": 3, "text": "", "center": [273, 256]},
    {"index": 4, "text": "", "center": [1162, 256]},
]
_LOADED_ELEMENTS = [
    {"index": 7, "text": "Trà Sữa MoonChaa Lê Văn Việt", "center": [670, 660]},
    {"index": 26, "text": "Ưu đãi hôm nay", "center": [300, 1480]},
    {"index": 28, "text": "Trà sữa hạnh nhân", "center": [650, 1650]},
    {"index": 31, "text": "22.000", "center": [500, 1845]},
]


def test_search_skeleton_of_the_run_is_a_loading_page():
    svg = _svg("search_results_skeleton_28e8879e.svg")
    assert placeholder_bars(svg, W, H) == 8
    assert body_text_count(_SKELETON_ELEMENTS, H) == 0
    assert looks_loading(_obs(svg, _SKELETON_ELEMENTS))


def test_loaded_store_page_is_not_a_loading_page():
    svg = _svg("store_menu_loaded_28e8879e.svg")
    assert not looks_loading(_obs(svg, _LOADED_ELEMENTS))
    # even with few texts read, its passive blocks hold text or are not bar-shaped
    assert placeholder_bars(svg, W, H) < 3


def test_a_passive_card_with_text_inside_is_not_a_placeholder():
    svg = ('<svg width="1280" height="2772"><rect data-kind="block" x="55" y="600" width="1100" height="140"/>'
           '<text x="80" y="680">Giao hàng</text></svg>')
    assert placeholder_bars(svg, W, H) == 0


def _pale(tmp_path, change=None):
    from PIL import Image

    path = _FIX / "pale_skeleton_669f403f.jpg"
    if change:
        img = Image.open(path).convert("RGB")
        change(img)
        path = tmp_path / "shot.png"
        img.save(path)
    chips = [{"index": 1, "text": "Lọc theo", "center": [400, 893]}, {"index": 2, "text": "Trà sữa", "center": [170, 748]}]
    foot = [{"index": 3, "text": "Deal", "center": [400, 2467]}, {"index": 4, "text": "Khám phá", "center": [130, 2684]}]
    obs = _obs("<svg></svg>", chips + foot)
    obs.screenshot_path = str(path)
    return obs


def test_thin_pale_bars_under_a_tall_header_are_a_loading_page(tmp_path):
    """Run 48bcaeb0: the bars are too thin and pale for the SVG, and the header ends below a third of the screen."""
    assert looks_loading(_pale(tmp_path))


def test_a_page_whose_rest_is_loading_is_not_a_loading_page(tmp_path):
    obs = _pale(tmp_path)
    obs.elements = obs.elements + [{"index": 9 + n, "text": "Món", "center": [500, 1300 + 200 * n]} for n in range(3)]
    assert not looks_loading(obs)


def test_an_empty_page_is_not_a_loading_page(tmp_path):
    assert not looks_loading(_pale(tmp_path, lambda img: img.paste((255, 255, 255), (0, 1000, 1280, 2380))))


class _Session:
    def __init__(self, frames: list[SimpleNamespace]) -> None:
        self.frames = frames
        self.calls = 0

    async def observe(self, settle_ms: int = 0) -> SimpleNamespace:
        self.calls += 1
        return self.frames.pop(0)


@pytest.mark.asyncio
async def test_skeleton_is_observed_again_until_the_page_loads():
    skeleton = _obs(_svg("search_results_skeleton_28e8879e.svg"), _SKELETON_ELEMENTS)
    loaded = _obs(_svg("store_menu_loaded_28e8879e.svg"), _LOADED_ELEMENTS)
    session = _Session([skeleton, loaded])
    detail: list[dict] = []
    obs, note = await wait_out_loading(session, skeleton, legacy_check=False, observe_detail=detail,
                                       timings=lambda _o: {})
    assert obs is loaded and note == ""
    assert session.calls == 2 and [d["why"] for d in detail] == ["loading", "loading"]


@pytest.mark.asyncio
async def test_page_still_loading_after_the_cap_is_handed_over_with_the_time_waited():
    skeleton = _obs(_svg("search_results_skeleton_28e8879e.svg"), _SKELETON_ELEMENTS)
    session = _Session([skeleton] * 10)
    t = iter([0.0, 0.0, 3.0, 6.0, 9.0, 9.0, 9.0])
    obs, note = await wait_out_loading(session, skeleton, legacy_check=False, observe_detail=[],
                                       timings=lambda _o: {}, clock=lambda: next(t))
    assert obs is skeleton
    assert "loading placeholders" in note and "9 s" in note and "wait_for_screen_change" in note


@pytest.mark.asyncio
async def test_a_loaded_page_is_not_observed_again():
    loaded = _obs(_svg("store_menu_loaded_28e8879e.svg"), _LOADED_ELEMENTS)
    session = _Session([])
    obs, note = await wait_out_loading(session, loaded, legacy_check=True, observe_detail=[],
                                       timings=lambda _o: {})
    assert obs is loaded and note == "" and session.calls == 0


def _png_b64(img) -> str:
    import base64
    import cv2

    ok, buf = cv2.imencode(".png", img)
    assert ok
    return base64.b64encode(buf.tobytes()).decode("ascii")


def _poll_frames():
    import cv2
    import numpy as np

    page = cv2.imread(str(_FIX.parent / "svg_regression" / "grab_shop_preview_strip.jpg"))
    h, w = page.shape[:2]
    skel = np.full_like(page, 255)
    skel[: int(h * 0.12)] = page[: int(h * 0.12)]
    for i in range(7):
        y = int(h * 0.2) + i * int(h * 0.1)
        cv2.rectangle(skel, (40, y), (int(w * 0.73), y + int(h * 0.03)), (235, 235, 235), -1)
    return _png_b64(skel), _png_b64(page)


class _PollingSession:
    def __init__(self, b64_frames: list[str], obs_frames: list[SimpleNamespace]) -> None:
        self._b64_frames = list(b64_frames)
        self._obs_frames = list(obs_frames)
        self.polls = 0
        self.observes = 0

    async def screenshot_b64(self, timeout: float = 2.0) -> str:
        self.polls += 1
        return self._b64_frames.pop(0) if len(self._b64_frames) > 1 else self._b64_frames[0]

    async def observe(self, settle_ms: int = 0) -> SimpleNamespace:
        self.observes += 1
        return self._obs_frames.pop(0)


@pytest.mark.asyncio
async def test_lightweight_polling_skips_heavy_observe_until_pixels_change():
    skel_b64, page_b64 = _poll_frames()
    skeleton = _obs(_svg("search_results_skeleton_28e8879e.svg"), _SKELETON_ELEMENTS)
    loaded = _obs(_svg("store_menu_loaded_28e8879e.svg"), _LOADED_ELEMENTS)
    # 1 initial baseline capture + 3 unchanged skeleton polls + 1 changed poll -> triggers observe ONCE
    session = _PollingSession([skel_b64, skel_b64, skel_b64, skel_b64, page_b64], [loaded])
    now = [0.0]

    async def _fast_sleep(dt: float) -> None:
        now[0] += dt

    detail: list[dict] = []
    obs, note = await wait_out_loading(
        session, skeleton, legacy_check=False, observe_detail=detail, timings=lambda _o: {},
        clock=lambda: now[0], sleep=_fast_sleep,
    )
    assert obs is loaded and note == ""
    assert session.observes == 1 and session.polls == 5
    assert detail == [{"why": "loading", "polls": 4}]


@pytest.mark.asyncio
async def test_lightweight_polling_hits_cap_with_zero_heavy_observes_when_still():
    skel_b64, _ = _poll_frames()
    skeleton = _obs(_svg("search_results_skeleton_28e8879e.svg"), _SKELETON_ELEMENTS)
    session = _PollingSession([skel_b64], [])
    now = [0.0]

    async def _fast_sleep(dt: float) -> None:
        now[0] += dt

    detail: list[dict] = []
    obs, note = await wait_out_loading(
        session, skeleton, legacy_check=False, observe_detail=detail, timings=lambda _o: {},
        clock=lambda: now[0], sleep=_fast_sleep,
    )
    assert obs is skeleton
    assert session.observes == 0 and session.polls > 1
    assert "loading placeholders" in note and "8 s" in note
    assert detail and detail[0]["why"] == "loading_poll"


def _bars_svg(top_y: int, n: int = 5) -> str:
    rects = "".join(
        f'<rect data-kind="block" x="55" y="{top_y + i * 200}" width="933" height="80" rx="25"/>' for i in range(n)
    )
    return f'<svg width="{W}" height="{H}">{rects}</svg>'


def test_filter_chips_above_the_skeleton_do_not_hide_it():
    """A chip row / tab strip (y 16-24%) above the bars (from 26%) is page chrome, not loaded content."""
    chips = [{"index": i, "text": t, "center": [200 + 300 * i, 560]} for i, t in enumerate(["Gần tôi", "Đánh giá",
                                                                                            "Khuyến mãi"])]
    assert looks_loading(_obs(_bars_svg(int(H * 0.26)), _SKELETON_ELEMENTS + chips))
    # a text among the bars is real content
    among = [{"index": 9, "text": "Trà sữa", "center": [300, int(H * 0.4)]},
             {"index": 10, "text": "22.000", "center": [300, int(H * 0.5)]}]
    assert not looks_loading(_obs(_bars_svg(int(H * 0.26)), _SKELETON_ELEMENTS + chips + among))


def test_loaded_page_with_a_lazy_loading_tail_is_not_a_loading_page():
    """Content on the upper 70% and 3 placeholder bars at the bottom: the page is usable, do not wait."""
    content = [{"index": i, "text": f"Món {i}", "center": [400, int(H * (0.2 + 0.1 * i))]} for i in range(5)]
    assert not looks_loading(_obs(_bars_svg(int(H * 0.70), n=3), content))


@pytest.mark.asyncio
async def test_strong_shimmer_backs_off_and_caps_the_heavy_observes():
    """Every poll differs (dark-mode shimmer) but each observation still shows the skeleton: at most
    MAX_LOADING_OBSERVES heavy observations, polled slower after the first, then handed over."""
    from artemis.mcp.loading_wait import BACKOFF_POLL_S, MAX_LOADING_OBSERVES, POLL_INTERVAL_S

    skel_b64, page_b64 = _poll_frames()
    skeleton = _obs(_svg("search_results_skeleton_28e8879e.svg"), _SKELETON_ELEMENTS)
    session = _PollingSession([skel_b64] + [page_b64, skel_b64] * 20, [skeleton] * 10)
    now = [0.0]
    sleeps: list[float] = []

    async def _fast_sleep(dt: float) -> None:
        sleeps.append(dt)
        now[0] += dt

    obs, note = await wait_out_loading(
        session, skeleton, legacy_check=False, observe_detail=[], timings=lambda _o: {},
        clock=lambda: now[0], sleep=_fast_sleep,
    )
    assert obs is skeleton and "loading placeholders" in note
    assert session.observes == MAX_LOADING_OBSERVES
    assert sleeps[0] == POLL_INTERVAL_S and all(s == BACKOFF_POLL_S for s in sleeps[1:])
