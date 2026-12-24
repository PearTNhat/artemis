"""The applier walks to a pick by its place on the page, whichever saved screen it recognised (L-299)."""

import json
from itertools import groupby
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from PIL import Image

from artemis.agents.flash.form_applier import FormApplierMixin
from artemis.agents.flash.form_probe import FormProbeMixin

W, H = 1280, 2772
SEEN = (330, 2330)  # rows between the title bar and the action bar
OFFSETS = [0.0, 1140.0, 2280.0, 3420.0]


def _screen(pos):
    """The part of a 38 row radio list the phone shows when the page is scrolled by ``pos``."""
    return [
        {"index": n, "data_kind": "radio", "text": f"Option {n:02d}", "bounds": [85, y - 30, 147, y + 30]}
        for n in range(38) if SEEN[0] < (y := 600 + 143 * n - round(pos)) < SEEN[1]
    ]


class _Runner(FormApplierMixin):
    def __init__(self, pos):
        self.pos, self.swipes, self.tapped = pos, [], []
        self.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
        self.executor = SimpleNamespace(execute=self._execute)
        self._capture_live_shot_bytes = AsyncMock(return_value=b"img")
        self._form_probe_map = {
            "start_els": None, "pinned_keys": set(), "scrolled": 3, "span": 411, "at_bottom": True, "group_titles": ["Cup"],
            "screens": [
                {"screen_idx": i, "els": _screen(o), "segment": 0, "offset": o, "shift": (1140.0, 2) if i else None,
                 "rows": [{"label": e["text"], "label_fold": e["text"].lower(), "y": (e["bounds"][1] + e["bounds"][3]) / 2,
                           "group_idx": 0, "unavailable": False} for e in _screen(o)]}
                for i, o in enumerate(OFFSETS)
            ],
        }

    def _raise_if_device_offline(self, **_kw):
        pass

    async def _execute(self, name, args, _tc_id, state, **_kw):
        if name == "click":
            self.tapped.append(args["target_description"])
        else:
            self.swipes.append(args["direction"])
            px = self.ctx._form_probe_swipe_override["max_span_norm"] * H / 1000
            self.pos = min(OFFSETS[-1], max(0.0, self.pos + (px if args["direction"] == "down" else -px)))
            state.indexed_elements = _screen(self.pos)
        return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})


@pytest.mark.asyncio
@pytest.mark.parametrize("known_by", ["nearest", 0, 1, 2])
@pytest.mark.parametrize("start, option, way", [(1668, 7, "up"), (1668, 28, "down"), (3420, 2, "up"), (3420, 12, "up")])
async def test_a_stop_between_two_saved_screens_still_leads_to_the_pick(known_by, start, option, way):
    """Run on 24/12: the page stopped 1668 px down, recognised as "screen 0 plus 1668". The pick was saved on
    screen 1, so the applier went down and back up until it gave up, with the pick right above."""
    runner = _Runner(float(start))
    runner._pending_form_selections = [{"group": "Cup", "label": f"Option {option:02d}"}]

    def located(_els, _screens, _curr, _height, motion=None):
        i = min(range(4), key=lambda k: abs(OFFSETS[k] - runner.pos))
        if known_by != "nearest" and abs(OFFSETS[known_by] - runner.pos) < 1700:  # it still shares two rows
            i = known_by
        return i, runner.pos - OFFSETS[i], 5

    state = SimpleNamespace(indexed_elements=_screen(start), latest_screenshot=b"img")
    with (
        patch("artemis.agents.flash.form_applier.locate_on_probe_map", side_effect=located),
        patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0),
    ):
        done = await runner._apply_form_selections(state, "t", skip_final_observe=True)
    assert runner.tapped == [f"Option {option:02d}"], done["stop_reason"]
    assert set(runner.swipes) <= {way} and len(runner.swipes) <= 3



_PAGE = Path(__file__).parents[2] / "fixtures/scroll_pictures"


class _ComboPhone(FormProbeMixin, FormApplierMixin):
    """The real promotion page of 24/12 (five cups with the same ten drinks, then 23 toppings), scrolled by a finger."""

    _user_choice_max_form_options = 100

    def __init__(self, tmp_path):
        page = json.loads((_PAGE / "combo5_page.json").read_text())
        self.rows, self.chrome, self.end, self.pos = page["rows"], page["chrome"], page["end"], 0
        self.page, self.frame = (Image.open(_PAGE / f"combo5_{n}.png").convert("L") for n in ("page", "frame"))
        self.tmp, self.shots, self.tapped, self.swipes = tmp_path, 0, [], []
        self.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
        self.executor = SimpleNamespace(execute=self._execute)
        self._capture_live_shot_bytes = AsyncMock(return_value=b"img")
        self.state = SimpleNamespace(screen_scrollable=True)
        self._show()

    def _diagnostic_log_target(self):
        return None, None

    def _raise_if_device_offline(self, **_kw):
        pass

    def _show(self):
        top, bottom = (0 if self.pos == 0 else 345), 2330
        picture = self.frame.copy()
        picture.paste(self.page.crop((0, (self.pos + top) // 4, 320, (self.pos + bottom) // 4)), (0, top // 4))
        self.shots += 1
        self.state.latest_screenshot = str(self.tmp / f"{self.shots}.png")
        picture.save(self.state.latest_screenshot)
        rows = [{**r, "bounds": [x, y - self.pos, x2, y2 - self.pos]} for r in self.rows
                for x, y, x2, y2 in [r["bounds"]] if top < (y + y2) / 2 - self.pos < bottom]
        self.state.indexed_elements = [{**e, "index": n} for n, e in enumerate(rows + (self.chrome if self.pos else []))]

    async def _execute(self, name, args, _tc_id, state, **_kw):
        if name == "click":
            y = state.indexed_elements[args["target"]]["bounds"][1] + self.pos
            cup = sum(r["text"].startswith(("Chọn Ly", "Chọn topping")) and r["bounds"][1] < y for r in self.rows)
            self.tapped.append((cup, args["target_description"]))
            return SimpleNamespace(status="success", text_summary="Tapped.", metadata={})
        drag = self.ctx._form_probe_swipe_override
        finger = min(618 if "travel" in drag else 436, drag["max_span_norm"])  # what the scroll band leaves it
        down = args["direction"] == "down"
        self.swipes.append(args["direction"])
        px = max(0, round(finger * H / 1000) - 66)
        was, self.pos = self.pos, min(self.end, max(0, self.pos + (px if down else -px))) // 4 * 4
        self._show()
        return SimpleNamespace(status="success", metadata={"normalized_coordinates": [500, 172, 500, 172 + finger]},
                               text_summary="End of the page reached: x" if was == self.pos else "Scrolled.")


async def _read(phone, keep_at_bottom):
    card = {"kind": "form_options", "question": "?", "options": []}
    await phone._collect_form_groups_across_scrolls(phone.state, card, "t", keep_at_bottom=keep_at_bottom)
    return card


@pytest.mark.asyncio
async def test_five_cups_with_the_same_drinks_are_read_and_the_page_goes_back_to_its_top(tmp_path):
    phone = _ComboPhone(tmp_path)
    card = await _read(phone, keep_at_bottom=False)
    groups = [(g, len(list(rows))) for g, rows in groupby(card["options"], key=lambda o: o.get("group"))]
    assert groups == [(f"Chọn Ly {n}", 10) for n in range(1, 6)] + [("Chọn topping", 23)]
    assert card["question"] == "?" and phone.pos == 0


@pytest.mark.asyncio
async def test_five_cups_with_the_same_drinks_are_each_ticked(tmp_path):
    """On the phone the applier knew the cups by the names of their drinks only: it took cup 3 for cup 1, met "the top
    of the page" there, and left the other cups empty."""
    phone = _ComboPhone(tmp_path)
    await _read(phone, keep_at_bottom=True)
    want = [(1, "Trà Sữa Thái L"), (2, "Choco Mint The Mát M"), (3, "Trà Sữa Truyền Thống L"),
            (4, "Trà Nho Mẫu Đơn Giã Tay M"), (5, "Trà Sữa Olong Tứ Quý L"), (6, "Full Topping")]
    phone._pending_form_selections = [
        {"group": f"Chọn Ly {c}" if c < 6 else "Chọn topping", "label": label} for c, label in want
    ]
    with (
        patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0),
    ):
        done = await phone._apply_form_selections(phone.state, "t", skip_final_observe=True)
    assert sorted(phone.tapped) == want, (done["stop_reason"], done["remaining"])


@pytest.mark.asyncio
async def test_the_card_tells_the_extra_price_of_each_option_and_never_repeats_its_name(tmp_path):
    card = await _read(_ComboPhone(tmp_path), keep_at_bottom=True)
    told = {(o["group"], o["label"]): o.get("detail", "") for o in card["options"]}
    for cup in range(1, 6):
        assert told[f"Chọn Ly {cup}", "Triple Luck Choco M"] == "+7.000"
        assert told[f"Chọn Ly {cup}", "Choco Mint The Mát M"] == "+5.000"
        assert told[f"Chọn Ly {cup}", "Trà Sữa Thái L"] == ""
    assert not [(o["label"], o["detail"]) for o in card["options"] if o["label"][:12] in o.get("detail", "")]
