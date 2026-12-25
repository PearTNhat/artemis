"""Run 2e915bc2: shops without their fee or minutes on the card, a link refused while its highlight faded, a run that
ended one step short (L-328 to L-330)."""

import asyncio
import base64
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from artemis.agents.flash.list_memory import ListMemory
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.svg_choice import list_rows
from artemis.mcp.action_executor import McpActionExecutor
from artemis.mcp.commitment_gate import TargetMovedError, only_highlight_faded, region_pixels_changed

FIXTURES = Path(__file__).parents[2] / "fixtures"
SHOPS = json.loads((FIXTURES / "svg_choice/shops_2e915bc2.json").read_text(encoding="utf-8"))


# --- everything a shop shows (L-328) ---

def _details(screen):
    memory, fold = ListMemory(), object.__new__(FlashRunner)._label_fold
    memory.add_screen(list_rows(SHOPS[screen], 1280, 2772), fold)
    return {it["label"]: memory.detail(it, fold) for it in memory.items}


@pytest.mark.parametrize("screen", ["first", "scrolled"])
def test_every_shop_of_the_screen_shows_its_fee_and_its_minutes(screen):
    details = _details(screen)
    assert len(details) == 3
    assert all("phút trở lên" in d and "giá cũ" in d for d in details.values()), details


# --- a highlight that fades behind the target (L-329) ---

LINK = (30, 78, 228, 130)


def _shots():
    return [cv2.imread(str(FIXTURES / "fading_highlight" / f"{n}.png")) for n in ("before", "after")]


def _png(a):
    return cv2.imencode(".png", a)[1].tobytes()


def test_a_link_whose_highlight_faded_is_the_same_link():
    before, after = _shots()
    assert region_pixels_changed(_png(before), _png(after), LINK)
    assert only_highlight_faded(_png(before), _png(after), LINK)


def test_other_words_a_scrim_a_dimmed_label_and_a_moved_line_are_not_a_fading_highlight():
    before, after = _shots()
    x1, y1, x2, y2 = LINK
    words = after.copy()
    words[y1:y2, x1:x2] = after[y1 - 66 : y2 - 66, x1:x2]
    scrim = (before * 0.5).astype(np.uint8)
    pale = after.copy()
    pale[y1:y2, x1:x2] = 255 - (255 - after[y1:y2, x1:x2]) // 3
    moved = np.roll(after, 8, axis=0)
    empty = np.full_like(after, 255)
    for live in (words, scrim, pale, moved, empty):
        assert not only_highlight_faded(_png(before), _png(live), LINK)


def _check_before_tap(live):
    class _Session:
        async def screenshot_b64(self, **_):
            return base64.b64encode(live).decode()

    ex = object.__new__(McpActionExecutor)
    ex.pre_screenshot_bytes = _png(_shots()[0])
    return asyncio.run(ex._verify_live_target_unchanged(_Session(), LINK, None, 520, 240))


def test_the_tap_goes_out_when_only_the_highlight_faded_and_not_when_the_link_is_gone():
    after = _shots()[1]
    assert _check_before_tap(_png(after)) == _png(after)
    with pytest.raises(TargetMovedError):
        _check_before_tap(_png(np.full_like(after, 255)))
