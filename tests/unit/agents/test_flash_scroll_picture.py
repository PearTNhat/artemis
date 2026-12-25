"""The card lists every option once, whatever the OCR misreads: the pictures place the screens (L-297)."""

from copy import deepcopy
from itertools import groupby
import json
from pathlib import Path
import random
from types import SimpleNamespace

from PIL import Image, ImageDraw
import pytest

from artemis.agents.flash.form_probe import FormProbeMixin
from artemis.agents.flash.scroll_picture import page_move
from artemis.vision.svg_observation import build_svg_observation

_FIX = Path(__file__).resolve().parents[2] / "fixtures"
_PICTURES = _FIX / "scroll_pictures"
W, H = 1280, 2772
DOWN = [f"down_{n}" for n in range(1, 6)]


@pytest.fixture(scope="module")
def frames():
    read = json.loads((_FIX / "svg_choice/form_end_48bcaeb0.json").read_text(encoding="utf-8"))
    read["down_5"] = build_svg_observation((_FIX / "svg_regression/form_end_48bcaeb0.jpg").read_bytes())["elements"]
    return read


def _shot(name):
    return _PICTURES / f"48bcaeb0_{name}.png"


class _Phone(FormProbeMixin):
    """The page of the run: five swipes reach its end, a swipe back up shows ``gap_5``."""

    def __init__(self, frames, down=DOWN, shots=None):
        self.frames, self.down, self.shots = frames, down, shots or {}
        self.swipes, self.at = [], -1
        self.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
        self.executor = SimpleNamespace(execute=self._execute)

    def _diagnostic_log_target(self):
        return None, None

    def _raise_if_device_offline(self, **_kw):
        return None

    async def _execute(self, _name, args, _tc, state, **_kw):
        self.swipes.append(args["direction"])
        if args["direction"] == "up":
            name = "gap_5"
        else:
            self.at = min(self.at + 1, len(self.down) - 1)
            name = self.down[self.at]
        state.indexed_elements = self.frames[name]
        state.latest_screenshot = self.shots.get(name) or _shot(name)
        end = name == self.down[-1]
        text = "End of the page reached: swipes from two places moved nothing." if end else "Scrolled."
        return SimpleNamespace(status="success", text_summary=text, metadata={})


async def _card(phone):
    state = SimpleNamespace(indexed_elements=phone.frames["initial"], latest_screenshot=_shot("initial"), screen_scrollable=True)
    card = {"kind": "form_options", "question": "?", "options": [{"id": "1", "label": "Đào Miếng"}]}
    await phone._collect_form_groups_across_scrolls(state, card, "t", keep_at_bottom=True)
    return card, [len(list(rows)) for _, rows in groupby(card["options"], key=lambda o: o.get("group"))]


def _replace(old, new):
    def change(els):
        for e in els:
            e["text"] = e["text"].replace(old, new)
    return change


def _lose_a_control(els):
    els.remove(next(e for e in els if "70%" in e["text"] and e["data_kind"] == "radio"))


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [_replace("0% đường", "O% đường"), _replace("50%", "5O%"), _replace("50%", "60%"),
                                    _lose_a_control], ids=["zero_as_o", "digit_as_o", "digit_as_digit", "lost_control"])
async def test_the_last_screen_read_otherwise_adds_no_group(frames, change):
    frames = deepcopy(frames)
    change(frames["down_5"])
    phone = _Phone(frames)
    card, sizes = await _card(phone)
    assert sizes == [11, 5, 5]
    assert phone.swipes == ["down"] * 5
    assert card["question"] == "?"


@pytest.mark.asyncio
async def test_random_misreadings_of_the_last_screen_add_nothing(frames):
    for seed in range(12):
        rnd, broken = random.Random(seed), deepcopy(frames)
        for _ in range(6):
            e = rnd.choice(broken["down_5"])
            how = rnd.randrange(3)
            if how == 0:
                broken["down_5"].remove(e)
            else:
                e["text"] = e["text"].replace("0", "O") if how == 1 else e["text"] + " 1950"
        card, _ = await _card(_Phone(broken))
        # the row the model named itself stays when the page spells it differently: it may be another option
        read = [o["group"] for o in card["options"] if o.get("group")]
        assert [len(list(rows)) for _, rows in groupby(read)] == [11, 5, 5], seed


@pytest.mark.asyncio
async def test_a_row_the_end_reads_for_the_first_time_is_kept(frames):
    frames = deepcopy(frames)
    frames["down_3"] = [e for e in frames["down_3"] if "100%" not in e["text"]]
    frames["down_4"] = [e for e in frames["down_4"] if "100%" not in e["text"]]
    card, sizes = await _card(_Phone(frames))
    assert sizes == [11, 5, 5]
    assert card["options"][-1]["label"] == "100% đường"


@pytest.mark.asyncio
async def test_misreadings_on_every_screen_neither_add_nor_lose_an_option(frames):
    """A wrong letter in a name is fine; a row that comes twice or not at all is not."""
    frames = {**frames, "down_5": frames["down_4"]}
    for seed in range(20):
        rnd, broken = random.Random(seed), deepcopy(frames)
        for els in broken.values():
            for _ in range(3):
                e = rnd.choice([e for e in els if len(e["text"]) > 3])  # not the signs on the +/- buttons
                e["text"] = rnd.choice([e["text"].replace("0", "O"), e["text"].lstrip("CTĐBNKHV"), e["text"] + " 1950"])
        card, _ = await _card(_Phone(broken))
        # the row the model named itself stays when the page spells it differently: it may be another option
        read = [o["group"] for o in card["options"] if o.get("group")]
        assert [len(list(rows)) for _, rows in groupby(read)] == [11, 5, 5], seed


@pytest.mark.asyncio
async def test_a_row_the_middle_screen_misses_is_still_one_row(frames):
    frames = deepcopy(frames)
    frames["down_4"] = [e for e in frames["down_4"] if "Bình thường" not in e["text"]]
    frames["down_5"] = [e for e in frames["down_5"] if "Bình thường" not in e["text"]]
    _, sizes = await _card(_Phone(frames))
    assert sizes == [11, 5, 5]


@pytest.mark.asyncio
@pytest.mark.parametrize("screens, told", [(("down_4", "gap_5", "down_5"), True), (("down_4",), False)])
async def test_a_control_nobody_could_name_is_reported_unless_another_screen_names_it(frames, screens, told):
    frames = deepcopy({**frames, "down_5": frames["down_4"]})
    for name in screens:
        for e in frames[name]:
            if "70% đường" in e["text"]:
                e["text"] = ""
    if told:
        frames["down_3"] = [e for e in frames["down_3"] if "70% đường" not in e["text"]]
    card, _ = await _card(_Phone(frames))
    assert (card["question"] != "?") is told


def _row(kind, text, x, y, **more):
    return {"text": text, "data_kind": kind, "bounds": [x, y, x + 60 if kind == "radio" else x + 300, y + 60], **more}


def test_a_row_cut_at_the_top_edge_is_not_the_heading_of_the_next_row():
    """Run 2755d873: the cut upper half of the first option read as bold text became the title of the second."""
    from artemis.agents.flash.form_stitcher import stitch_and_group

    first = [_row("text", "Delivery", 50, 600, bold=True), _row("radio", "Meet at the lobby", 1080, 760),
             _row("radio", "Other", 1080, 920), _row("text", "Notes", 50, 1500, bold=True)]
    second = [_row("text", "eet a lob", 220, 320, bold=True), _row("radio", "Other", 1080, 480),
              _row("text", "Notes", 50, 1060, bold=True)]
    out = stitch_and_group([first, second], width=1280, height=2772, moves=[440])
    assert [(g["title"], len(g["options"])) for g in out["groups"]] == [("Delivery", 2)]


def test_a_badge_is_no_option_when_its_heading_was_read_on_the_other_screen():
    from artemis.agents.flash.form_stitcher import stitch_and_group

    def screen(up, heading):
        els = [_row("block", "Pick 1", 1000, 1500 - up), *[_row("radio", n, 60, 1650 + 140 * i - up) for i, n in enumerate(("Hot", "Cold"))]]
        return els + ([_row("text", "Temperature", 60, 1500 - up, bold=True)] if heading else [])

    out = stitch_and_group([screen(0, True), screen(500, False)], width=1280, height=2772, moves=[500])
    assert [(g["title"], len(g["options"])) for g in out["groups"]] == [("Temperature", 2)]


@pytest.mark.asyncio
async def test_a_step_back_is_placed_where_it_belongs(frames):
    """Nothing tells how far the page moved to ``down_4``: the look back up reads the stretch between."""
    blank = _PICTURES / "blank.png"
    frames = {**deepcopy(frames), "lost": []}
    phone = _Phone(frames, down=["down_1", "down_2", "down_3", "lost", "down_4", "down_5"], shots={"lost": blank})
    _, sizes = await _card(phone)
    assert "up" in phone.swipes
    assert sizes == [11, 5, 5]


@pytest.mark.asyncio
async def test_a_stretch_nobody_read_is_reported_and_not_repeated(frames):
    """Two screens are never shown: options are missing, so the card says so, and no group comes twice."""
    phone = _Phone({**frames, "gap_5": frames["down_3"]}, down=["down_3", "down_4", "down_5"],
                   shots={"gap_5": _shot("down_3")})
    card, _ = await _card(phone)
    titles = [title for title, _ in groupby(card["options"], key=lambda o: o.get("group"))]
    assert len(titles) == len(set(titles))
    assert card["question"] != "?"


# --- how far the page moved


def _twin(name):
    return json.loads((_PICTURES / f"f94b1dc0_{name}.json").read_text(encoding="utf-8"))


def test_twin_groups_do_not_turn_a_swipe_down_into_one_up():
    """"Cup 2" and "Cup 3" are drawn alike: 332 px up fits the pictures perfectly, the page went 1184 px down."""
    args = _twin("down_3"), _twin("down_4"), _PICTURES / "f94b1dc0_down_3.png", _PICTURES / "f94b1dc0_down_4.png", H
    assert page_move(*args, "down") == pytest.approx(1184, abs=16)


@pytest.mark.parametrize("before, after, way, moved", [
    ("down_3", "down_4", "down", 575), ("down_4", "gap_5", "up", -435), ("gap_5", "down_5", "down", 435),
    ("down_4", "down_5", "down", 0), ("initial", "down_4", "down", None),
])
def test_pictures_alone_measure_the_run(before, after, way, moved):
    found = page_move([], [], _shot(before), _shot(after), H, way)
    assert found is None if moved is None else found == pytest.approx(moved, abs=16)


def _words(d, rnd, x, y):
    for _ in range(rnd.randrange(8, 28)):
        top = y + rnd.randrange(12)
        d.rectangle((x, top, x + 18, top + rnd.randrange(8, 30)), fill=0)
        x += 28


def _sheet(up):
    """A form in the lower half of the screen; the page behind it never moves."""
    im = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(im)
    rnd = random.Random(3)
    for n in range(30):
        y = 1500 + 120 * n - up
        d.rectangle((90, y, 150, y + 60), outline=0, width=5)
        _words(d, rnd, 220, y + 10)
    d.rectangle((0, 0, W, 1400), fill=255)
    for n in range(9):
        _words(d, rnd, 60, 420 + 105 * n)
    return im


def test_a_form_in_a_half_height_sheet_is_measured_on_the_part_that_moves():
    assert page_move([], [], _sheet(0), _sheet(430), H, "down") == pytest.approx(430, abs=16)
    assert page_move([], [], _sheet(0), _sheet(0), H, "down") == 0


@pytest.mark.parametrize("cover", [(150, 1900, 1130, 2060), (0, 120, W, 700)], ids=["toast", "banner"])
def test_something_over_the_page_does_not_hide_the_move(cover):
    with Image.open(_shot("down_4")) as im:
        after = im.convert("L")
    k = after.width / W
    ImageDraw.Draw(after).rectangle([v * k for v in cover], fill=40)
    assert page_move([], [], _shot("down_3"), after, H, "down") == pytest.approx(575, abs=16)
