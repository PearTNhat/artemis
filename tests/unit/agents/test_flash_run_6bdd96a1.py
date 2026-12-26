"""Run 6bdd96a1: the title of a group wrapped onto a second line after a tick, and everything that followed from it."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from artemis.agents.flash import form_applier as fa
from artemis.agents.flash.form_applier import FormApplierMixin
from artemis.agents.flash.form_card_trim import groups_from_memory
from artemis.agents.flash.form_stitcher import stitch_and_group
from artemis.agents.flash.list_cards import cut_names, text_cards
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.scroll_anchor import drop_pinned
from artemis.agents.flash.svg_choice import whole_headings
from artemis.agents.flash.user_choice import merge_form_options_across_screens
from artemis.utils import foreign_script

RUN = json.loads((Path(__file__).parents[2] / "fixtures/svg_choice/title_wraps_after_tick_6bdd96a1.json").read_text())
W, H = RUN["screen"]
SUGAR = "3 mức 100% 70% và 50% đường"
SOLD_OUT = "Trân Châu Đường Đen Đã hết"


@pytest.fixture(scope="module")
def form():
    return stitch_and_group(RUN["form"], width=W, height=H)


def _runner(form, picks):
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    options, groups = [], []
    for g in form["groups"]:
        ids = []
        for o in g["options"]:
            ids.append(str(len(options) + 1))
            options.append({"id": ids[-1], "label": o["label"], "group": g["title"], "unavailable": o.get("unavailable")})
        groups.append({"title": g["title"], "max_select": g.get("max_select"), "option_ids": ids})
    card = {"kind": "form_options", "options": options, "groups": groups}
    r._remember_form_answer(card, {"group_selections": [{"title": t, "labels": ls} for t, ls in picks.items()]})
    r._pending_form_selections = [{"group": t, "label": x} for t, ls in picks.items() for x in ls]
    return r, card


# --- the rows the applier can use (L-340) ---

@pytest.mark.parametrize("shot, there", [
    ("762440d4da", {"Kem Cheese", "Trân Châu Củ Năng", "Trân Châu Khoai Môn", "100% đường", "Không đá"}),
    ("264d1571f5", {"Kem Cheese", "Trân Châu Củ Năng", "Thạch Sương Sáo", "70% đường"}),
    ("e9193b0e35", {"Trân Châu Củ Năng"}),
])
def test_a_row_is_known_by_its_name_when_the_page_grew_a_line(form, shot, there):
    screens, titles = form["probe_screens"], [fa.fold_choice_label(g["title"]) for g in form["groups"]]
    now = drop_pinned(RUN["after_tick"][shot], set(form["pinned_keys"]), H)
    at, shift, _ = fa.locate_on_probe_map(now, screens, 2, H)
    rows = {r["label"]: r["group_idx"] for r in fa.match_screen_rows(now, screens, at, shift, W, H, titles)}
    assert there <= set(rows)
    for label, group in rows.items():
        assert fa.fold_choice_label(label) in [fa.fold_choice_label(o["label"]) for o in form["groups"][group]["options"]]


def test_a_name_in_two_groups_still_needs_its_place():
    row = lambda label, y, g: {"label": label, "label_fold": fa.fold_choice_label(label), "y": y, "group_idx": g}  # noqa: E731
    box = lambda n, label, y: {"index": n, "data_kind": "checkbox", "text": label, "bounds": [84, y - 30, 144, y + 30]}  # noqa: E731
    saved = [{"els": [box(1, "Pearl", 600), box(2, "Jelly", 1500)], "rows": [row("Pearl", 600, 0), row("Jelly", 1500, 1)]},
             {"els": [], "rows": [row("Pearl", 2000, 1)]}]
    rows = fa.match_screen_rows([box(1, "Pearl", 1100), box(2, "Jelly", 900)], saved, 0, 0.0, W, H)
    assert [(r["label"], r["group_idx"]) for r in rows] == [("Jelly", 1)]


# --- the group of a row (L-341) ---

def test_a_heading_read_in_three_pieces_is_one_heading():
    texts = [e["text"] for e in whole_headings(RUN["after_tick"]["762440d4da"], W)]
    assert SUGAR in texts and "đường" not in texts


def test_two_bold_words_far_apart_on_a_line_stay_two():
    els = [{"data_kind": "text", "bold": True, "text": t, "bounds": [x, 500, x + 150, 550]} for t, x in (("Size M", 60), ("Size L", 300))]
    assert [e["text"] for e in whole_headings(els, W)] == ["Size M", "Size L"]


def test_a_topping_is_not_taken_for_a_sugar_level(form):
    r, _ = _runner(form, {"Thêm topping": ["Trân Châu Củ Năng"], SUGAR: ["100% đường"]})
    now = RUN["after_tick"]["762440d4da"]
    row = next(e for e in now if e["text"] == "Trân Châu Củ Năng")
    assert r._owning_form_group(row, now) == r._label_fold("Thêm topping")


# --- the form is not asked again while picks are still to be ticked (L-341) ---

def _button_dimmed():
    return [{**e, "unavailable": True} if e["text"].startswith("Thêm vào giỏ") else e for e in RUN["after_tick"]["762440d4da"]]


def test_picks_still_to_tick_explain_the_dimmed_button(form):
    r, card = _runner(form, {"Thêm topping": ["Kem Cheese", "Trân Châu Củ Năng"], SUGAR: ["100% đường"], "Chọn mức đá": ["Để đá riêng -"]})
    assert r._form_reask_decision(card, _button_dimmed())[0] == "card"  # no map of the form: nothing the system can do
    r._form_probe_map = {"screens": form["probe_screens"]}
    assert r._form_reask_decision(card, _button_dimmed())[0] == "auto"
    assert r._form_reask_decision(card, _button_dimmed())[0] == "auto"
    r._form_reapply_tries = fa._MAX_REAPPLY  # the system could not do it: the user decides
    assert r._form_reask_decision(card, _button_dimmed())[0] == "card"


def test_with_every_pick_ticked_a_dimmed_button_may_need_more(form):
    r, card = _runner(form, {"Thêm topping": ["Kem Cheese"], SUGAR: ["100% đường"], "Chọn mức đá": ["Không đá"]})
    for sel in r._pending_form_selections:
        sel["verified"] = True
    assert r._form_reask_decision(card, _button_dimmed()) == ("card", "group_not_full")


# --- a sold-out option (L-342) ---

SOLD_OUT_ROW = {"label": SOLD_OUT, "unavailable": True, "name": fa.fold_choice_label("Trân Châu Đường Đen")}


def test_the_reader_keeps_the_name_without_the_words_that_say_it_is_sold_out(form):
    rows = [o for g in form["groups"] for o in g["options"] if o.get("unavailable")]
    assert rows and all(o["name"] == SOLD_OUT_ROW["name"] for o in rows)


def test_an_option_whose_name_starts_like_a_sold_out_one_stays_on_the_card():
    """The reader missed the row "Trân Châu"; the model named it."""
    groups = [{"title": "Topping", "options": [{"label": "Kem Cheese"}, SOLD_OUT_ROW]}]
    out = merge_form_options_across_screens([{"label": "Trân Châu", "group": "Thêm"}], groups)
    assert [o["label"] for o in out] == ["Kem Cheese", SOLD_OUT, "Trân Châu"]


def test_a_name_that_starts_like_a_sold_out_one_is_another_row(form):
    screen = next(s for s in form["probe_screens"] if any(r.get("unavailable") for r in s["rows"]))
    rows = fa.match_screen_rows(screen["els"], form["probe_screens"], form["probe_screens"].index(screen), 0.0, W, H)
    pick = {"label_fold": fa.fold_choice_label("Trân Châu"), "group_idx": None}
    assert fa._rows_of(pick, rows) == []
    assert [r["label"] for r in fa._rows_of({**pick, "label_fold": SOLD_OUT_ROW["name"]}, rows)] == [SOLD_OUT]


def test_the_models_name_for_a_sold_out_option_is_that_option():
    groups = [{"title": "Topping", "options": [{"label": "Kem Cheese"}, SOLD_OUT_ROW]}]
    asked = [{"label": "Kem Cheese", "group": "Thêm"}, {"label": "Trân Châu Đường Đen", "group": "Thêm"}]
    out = merge_form_options_across_screens(asked, groups)
    assert [(o["label"], bool(o.get("unavailable"))) for o in out] == [("Kem Cheese", False), (SOLD_OUT, True)]


def test_a_longer_name_that_can_be_picked_is_another_option():
    groups = [{"title": "Topping", "options": [{"label": "Trân Châu Đường Đen Lớn"}, {"label": "Kem"}]}]
    out = merge_form_options_across_screens([{"label": "Trân Châu Đường Đen", "group": "Thêm"}], groups)
    assert "Trân Châu Đường Đen" in [o["label"] for o in out]


def test_a_group_cut_off_at_the_top_is_the_one_seen_before(form):
    r, _ = _runner(form, {"Thêm topping": ["Kem Cheese"]})
    cut = [{"title": "", "options": [{"label": "Kem Cheese", "selected": True}, {"label": "Trân Châu Củ Năng"}]},
           {"title": "đường", "options": [{"label": "50% đường"}, {"label": "70% đường"}]}]
    whole = groups_from_memory(cut, r._form_memory["groups"])
    assert [g["title"] for g in whole] == ["Thêm topping", SUGAR]
    toppings = {o["label"]: o for o in whole[0]["options"]}
    assert list(toppings) == [o["label"] for o in form["groups"][0]["options"]]
    assert toppings[SOLD_OUT]["unavailable"] and toppings["Kem Cheese"]["selected"]


def test_a_group_never_seen_before_is_left_as_it_was_read(form):
    r, _ = _runner(form, {"Thêm topping": ["Kem Cheese"]})
    new = [{"title": "", "options": [{"label": "Size M"}, {"label": "Size L"}]}]
    assert groups_from_memory(new, r._form_memory["groups"]) == new


def test_a_pick_that_turns_out_sold_out_is_let_go():
    row = {"label_fold": fa.fold_choice_label(SOLD_OUT), "group_idx": 0, "unavailable": True, "name": SOLD_OUT_ROW["name"]}
    pick = {"label_fold": fa.fold_choice_label("Trân Châu Đường Đen"), "group_idx": 0}
    assert fa._rows_of(pick, [row]) == [row]
    assert fa._rows_of(pick, [{**row, "unavailable": False}]) == []


# --- "let the AI choose" (L-343) ---

@pytest.mark.asyncio
async def test_the_list_left_to_the_ai_is_not_brought_up_again(monkeypatch):
    from artemis.agents.flash import choice_handler

    r = object.__new__(FlashRunner)
    r.user_choice_enabled, r.goal = True, "mua trà sữa"
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    monkeypatch.setattr(choice_handler, "find_comparable_items", lambda *_a: ["Trà Xanh Sữa", "Hồng Trà Vải"])
    r._current_user_choice_mode = lambda: (True, None)
    state, notes = SimpleNamespace(indexed_elements=RUN["list"]), []
    r._pick_escape_screens = {frozenset(map(r._label_fold, ["Trà Xanh Sữa", "Hồng Trà Vải", "Trà Ô Long"]))}
    r._add_comparable_items_hint(state, notes)
    assert notes == []
    r._pick_escape_screens = set()
    r._add_comparable_items_hint(state, notes)
    assert "pick_item" in notes[0]
    assert r._left_to_ai([{"label": "Trà Xanh Sữa"}, {"label": "Hồng Trà Vải"}]) is None
    r._pick_escape_screens = {frozenset(map(r._label_fold, ["Trà Xanh Sữa", "Hồng Trà Vải"]))}
    assert "lets you choose" in r._left_to_ai([{"label": "Trà Xanh Sữa"}, {"label": "Hồng Trà Vải"}])


# --- the whole walk over a page that grows a line after a tick (L-340) ---

def test_another_list_with_one_item_of_the_same_name_is_still_the_users():
    r = object.__new__(FlashRunner)
    left = ["Trà đào", "Trà vải", "Trà chanh", "Trà sữa"]
    r._pick_escape_screens = {frozenset(map(r._label_fold, left))}
    assert not r._list_is_left_to_ai(["Trà đào", "Bún bò", "Phở", "Cơm tấm"])
    assert r._list_is_left_to_ai(["Trà chanh", "Trà sữa", "Hồng trà", "Trà ô long"])  # the same list, scrolled


class _GrowingPage(FormApplierMixin):
    """Eleven toppings, three sugar levels, five ice levels. The first tick of a sugar level makes its title wrap."""

    TOPPINGS = ["Aloe", "Basil seed", "Coconut jelly", "Grass jelly", "Konjac", "Lychee", "Peach", "Pudding", "Red bean",
                "Taro ball", "White pearl"]
    SUGAR = ["Half sugar", "Less sugar", "Full sugar"]
    ICE = ["Little ice", "No ice", "Much ice", "Ice apart", "Usual ice"]

    def __init__(self):
        self.pos, self.grown, self.on, self.swipes = 0, 0, [], []
        self.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
        self.executor = SimpleNamespace(execute=self._execute)
        self._capture_live_shot_bytes = AsyncMock(return_value=b"img")
        screens = []
        for pos in (0, 900, 1500):
            self.pos = pos
            screens.append(self.look())
        st = stitch_and_group(screens, width=W, height=H)
        assert [g["title"] for g in st["groups"]] == ["Extra topping", "Sugar level", "Ice level"]
        self._form_probe_map = {
            "start_els": None, "pinned_keys": st["pinned_keys"], "scrolled": 2, "span": 411, "at_bottom": True,
            "group_titles": [g["title"] for g in st["groups"]], "screens": st["probe_screens"]}

    def _raise_if_device_offline(self, **_kw):
        pass

    def page(self):
        y, out = 700, []
        for title, options, kind in (("Extra topping", self.TOPPINGS, "checkbox"), ("Sugar level", self.SUGAR, "radio"),
                                     ("Ice level", self.ICE, "radio")):
            out.append({"data_kind": "text", "bold": True, "text": title, "bounds": [54, y, 54 + 26 * len(title), y + 56]})
            y += 150 + (self.grown if title == "Sugar level" else 0)
            for o in options:
                out.append({"data_kind": kind, "text": o, "bounds": [84, y - 30, 144, y + 30],
                            "data_state": "checked" if o in self.on else "unchecked", "checked": o in self.on})
                y += 144
            y += 90
        return out

    def look(self):
        rows = [{**e, "bounds": [e["bounds"][0], e["bounds"][1] - self.pos, e["bounds"][2], e["bounds"][3] - self.pos]}
                for e in self.page()]
        return [{**e, "index": n} for n, e in enumerate(rows) if 320 < e["bounds"][1] and e["bounds"][3] < 2400]

    async def _execute(self, name, args, _tc_id, state, **_kw):
        if name == "click":
            label = next(e["text"] for e in state.indexed_elements if e["index"] == args["target"])
            self.on.append(label)
            self.grown = 130 if set(self.on) & set(self.SUGAR) else 0
        else:
            self.swipes.append(args["direction"])
            px = int(self.ctx._form_probe_swipe_override["max_span_norm"] * H / 1000)
            self.pos = min(1500 + self.grown, max(0, self.pos + (px if args["direction"] == "down" else -px)))
        state.indexed_elements = self.look()
        return SimpleNamespace(status="success", text_summary="Scrolled.", metadata={})


@pytest.mark.asyncio
@pytest.mark.parametrize("start", [0, 700, 1500])
async def test_every_pick_is_ticked_without_going_back_and_forth(start):
    phone = _GrowingPage()
    phone.pos = start
    picks = [("Extra topping", "Konjac"), ("Extra topping", "Taro ball"), ("Sugar level", "Full sugar"), ("Ice level", "Ice apart")]
    phone._pending_form_selections = [{"group": g, "label": o} for g, o in picks]
    state = SimpleNamespace(indexed_elements=phone.look(), latest_screenshot=b"img")
    with patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"), \
            patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0):
        done = await phone._apply_form_selections(state, "t", skip_final_observe=True)
    assert sorted(phone.on) == sorted(o for _, o in picks), (done["stop_reason"], phone.swipes)
    assert len(phone.swipes) <= 3, phone.swipes


class _PageWithASoldOutNamesake(_GrowingPage):
    BETWEEN = [*_GrowingPage.TOPPINGS[:9], "Mango", "Papaya", "Longan"]

    def __init__(self, first, last):
        self.TOPPINGS = [first, *self.BETWEEN, last]
        super().__init__()

    def page(self):
        out = super().page()
        row = next(e for e in out if e["text"].endswith("Sold out"))
        row["unavailable"] = True
        return [*out, {"data_kind": "text", "text": "Taro ball", "bounds": [180, row["bounds"][1], 400, row["bounds"][3]]}]


@pytest.mark.asyncio
@pytest.mark.parametrize("start", [0, 1500])
@pytest.mark.parametrize("rows", [("Taro ball Sold out", "Taro"), ("Taro", "Taro ball Sold out")])
async def test_a_sold_out_row_met_first_does_not_take_the_place_of_the_pick(rows, start):
    phone = _PageWithASoldOutNamesake(*rows)
    phone.pos = start
    phone._pending_form_selections = [{"group": "Extra topping", "label": "Taro"}]
    state = SimpleNamespace(indexed_elements=phone.look(), latest_screenshot=b"img")
    with patch("artemis.agents.flash.form_applier.tick_change", return_value="filled"), \
            patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0):
        await phone._apply_form_selections(state, "t", skip_final_observe=True)
    assert phone.on == ["Taro"]


# --- prices and names on the pick card (L-344) ---

def _cards(elements=None):
    return {c.title: c for c in text_cards(elements or RUN["list"], W, H).cards}


def test_a_line_nobody_can_read_does_not_cut_the_price_off():
    cards = _cards()
    assert cards["Hồng Trà Vải Thiều"].lines == ("24.000",)
    assert cards["Trà Ô Long Nho"].lines == ("35.000",)
    assert cards["Trà Xanh Sữa 4"].lines == ("29.000",)


def test_a_price_further_down_belongs_to_nobody():
    far = [{**e, "bounds": [49, 2150, 213, 2197]} if e.get("text") == "24.000" else e for e in RUN["list"]]
    assert _cards(far)["Hồng Trà Vải Thiều"].lines == ()


def test_the_last_row_is_cut_only_when_its_price_is_out_of_view():
    assert cut_names(RUN["list"], W, H) == ["Hồng Trà Chanh Đài", "Hồng Trà Chanh Vải"]
    assert cut_names([e for e in RUN["list"] if e["bounds"][1] < 2094], W, H) == []  # its last row has its prices
    assert cut_names([], W, H) == []


def _list_phone(rest):
    """The list of the run; a short scroll shows ``rest`` under the last row (``None``: the page stands still)."""
    r = object.__new__(FlashRunner)
    r.user_choice_enabled = True
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
    state, spans = SimpleNamespace(indexed_elements=RUN["list"], latest_screenshot=None), []

    async def swipe(_direction, state, _tc_id, span=None, *, why):
        spans.append(span)
        if rest is None:
            return "end"
        state.indexed_elements = [
            {**e, "bounds": [e["bounds"][0], e["bounds"][1] - 300, e["bounds"][2], e["bounds"][3] - 300]}
            for e in RUN["list"] if e["bounds"][1] > 700] + rest
        return "moved"

    r._plain_swipe = swipe
    r._see_list(state.indexed_elements)
    return r, state, spans


def _words(index, words, x, y, bold=False):
    return {"index": index, "data_kind": "text", "text": words, "bounds": [x, y, x + 160, y + 46], "ink": "#3f3f3f",
            "paper": "#ffffff", "line_h": 47, **({"bold": True, "ink": "#161616"} if bold else {})}


REST = [_words(90, "Loan", 53, 2432), _words(91, "23.000", 49, 2520, True), _words(92, "25.000", 691, 2520, True)]


async def _card(r, state):
    """The options and their details as the first card shows them."""
    shown = []

    async def show(options, _question, _shot):
        shown.append(options)
        return {"type": "auto"}, 0.0

    items = [{"id": str(n), "label": lb, "index": n} for n, lb in enumerate(r._list_labels(), 1)]
    await r._ask_from_list(show, {"question": "?", "options": items}, state, "t", None)
    return {o["label"]: o for o in shown[0]}


@pytest.mark.asyncio
async def test_the_first_card_shows_the_last_row_whole():
    r, state, spans = _list_phone(REST)
    card = await _card(r, state)
    assert len(spans) == 1 and spans[0] <= 200
    assert "23.000" in card["Hồng Trà Chanh Đài Loan"]["detail"] and "25.000" in card["Hồng Trà Chanh Vải"]["detail"]
    assert "Hồng Trà Chanh Đài" not in card
    assert not any("index" in o for o in card.values())  # they were read before the page moved


@pytest.mark.asyncio
async def test_an_item_that_cannot_be_read_whole_waits_for_show_more():
    r, state, _ = _list_phone(None)
    card = await _card(r, state)
    assert "Hồng Trà Vải Thiều" in card and not any(lb.startswith("Hồng Trà Chanh") for lb in card)
    assert "Hồng Trà Chanh Đài" in r._list_labels()  # known, only not shown yet


@pytest.mark.asyncio
async def test_a_list_whose_last_row_is_whole_is_not_scrolled():
    r, state, spans = _list_phone(REST)
    r._list_memory = None
    state.indexed_elements = [e for e in RUN["list"] if e["bounds"][1] < 2094]
    r._see_list(state.indexed_elements)
    assert len(await _card(r, state)) == 5 and spans == []


@pytest.mark.parametrize("han, score, text", [
    ("烏龍茶", 0.80, "烏龍茶"), ("烏龍茶", 0.60, "LÊ F"), ("龍茶", 0.80, "LÊ F"), ("龍Lê", 0.80, "LÊ F")])
def test_a_line_of_han_letters_is_not_turned_into_latin_ones(monkeypatch, han, score, text):
    from PIL import Image

    chars = [foreign_script._Char(c, (n + 0.5) / len(han), score) for n, c in enumerate(han)]
    monkeypatch.setattr(foreign_script, "_load", lambda: object())
    monkeypatch.setattr(foreign_script, "_look", lambda _img: chars)
    assert foreign_script.read_again(Image.new("RGB", (90, 40)), "LÊ F", lambda _img: "Lê") == text
