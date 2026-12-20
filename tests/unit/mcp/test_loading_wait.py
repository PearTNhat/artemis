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
