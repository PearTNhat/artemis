"""Runs e4b84fe7 and b221a7f3: a brand nobody asked for, a dish taken for the shop, thin shop details (L-320 to L-323)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from artemis.agents.flash.runner import FlashRunner

SCREENS = json.loads((Path(__file__).parents[2] / "fixtures/svg_choice/runs_e4b84fe7_b221a7f3.json").read_text())
SHOP = "Trà Sữa HongKong Baley - Nguyễn"
GOAL = "vào app chọn đồ ăn tìm kiếm món trà sữa"


def _runner(goal=GOAL):
    r = object.__new__(FlashRunner)
    r.goal, r.user_choice_enabled = goal, True
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=1280, device_height=2772), data_engine=None)
    r.executor = SimpleNamespace(_typed_values=["trà sữa"])
    return r


# --- a search suggestion that adds a word (L-320) ---

def _tap(r, target, screen="suggestions", listed=None):
    args = {"target": target, "target_description": "x"}
    return r._query_drift_tap("click", args, listed or SCREENS[screen], None), args["target"]


@pytest.mark.parametrize("target", [11, 10, 14, 16])  # either half of "Trà Sữa Maycha", "… Matcha", "… Sunday Basic"
def test_a_brand_nobody_asked_for_moves_to_the_row_that_reads_the_query(target):
    r = _runner()
    assert _tap(r, target) == (None, 8)
    assert "[8] 'Trà Sữa'" in r._redirect_note


def test_the_plain_row_and_a_brand_the_user_named_are_left_alone():
    assert _tap(_runner(), 8) == (None, 8)
    assert _tap(_runner(goal="tìm trà sữa maycha"), 11) == (None, 11)
    told = _runner()
    told._user_given_texts = ["quán Maycha nha"]
    assert _tap(told, 11) == (None, 11)


def test_without_a_plain_row_the_typed_words_are_searched_and_insisting_goes_through():
    listed = [e for e in SCREENS["suggestions"] if e["index"] not in (7, 8)]
    r = _runner()
    note, target = _tap(r, 11, listed=listed)
    assert target == 11 and "'Maycha'" in note and "ENTER" in note
    assert _tap(r, 11, listed=listed) == (None, 11)


def _suggestions_without_icons():
    return [e for e in SCREENS["suggestions"] if not (e.get("data_kind") == "icon" and e["bounds"][1] > 500)]


@pytest.mark.parametrize("target", [11, 10, 14, 16])
def test_a_suggestion_is_known_by_the_search_under_way_not_by_its_icon(target):
    r = _runner()
    assert _tap(r, target, listed=_suggestions_without_icons()) == (None, 8)


def test_an_arrow_at_the_end_of_each_suggestion_changes_nothing():
    arrows = [{"index": 100 + n, "data_kind": "icon", "text": "(arrow up left icon)", "bounds": [1150, y, 1200, y + 50]}
              for n, y in enumerate((561, 749, 937, 1121, 1310))]
    assert _tap(_runner(), 11, listed=_suggestions_without_icons() + arrows) == (None, 8)


def _text_line(index, text, y, x=60):
    return {"index": index, "data_kind": "text", "text": text, "bounds": [x, y, x + 22 * len(text), y + 50]}


def test_results_without_pictures_are_not_suggestions():
    box = [e for e in SCREENS["suggestions"] if e["index"] <= 4]
    pairs = [("Trà Sữa Maycha", "Trà sữa, đồ uống"), ("Trà Sữa Tocotoco", "Trà sữa, ăn vặt"), ("Trà Sữa Mây", "Trà sữa, chè")]
    two_lines = [_text_line(10 + 2 * n + k, t, 500 + 300 * n + 70 * k) for n, pair in enumerate(pairs) for k, t in enumerate(pair)]
    assert _tap(_runner(), 10, listed=box + two_lines) == (None, 10)
    names = [_text_line(10 + n, t, 500 + 200 * n, x=300) for n, (t, _) in enumerate(pairs)]
    photos = [{"index": 30 + n, "data_kind": "image", "text": "", "bounds": [60, 450 + 200 * n, 240, 620 + 200 * n]} for n in range(3)]
    assert _tap(_runner(), 10, listed=box + names + photos) == (None, 10)


def test_a_result_with_a_longer_name_is_not_a_suggestion():
    r = _runner()
    for el in SCREENS["results"]:
        if el.get("data_kind") == "text":
            assert _tap(r, el["index"], "results") == (None, el["index"]), el["text"]


# --- a dish named like its shop (L-321) ---

def _in_shop(pick=SHOP):
    r = _runner()
    r._see_list(SCREENS["promo_sheet"])
    r._note_opened_item(pick)
    r._latest_pick, r._list_memory = pick, None
    for step, screen in enumerate(("shop_dishes", "shop_dishes_next")):
        r._see_list(SCREENS[screen], min(step, 1))
    return r


def test_a_dish_named_like_the_shop_stays_on_the_card():
    labels = _in_shop()._list_labels()
    assert "Trà Sữa Hongkong" in labels and "Trà Olong Xoài Sữa" in labels


# --- the same facts for every entry (L-323) ---

def test_the_models_short_detail_does_not_hide_the_price_and_the_time():
    r = _runner()
    r._see_list(SCREENS["results"])
    label = next(x for x in r._list_labels() if x.startswith("Trà Hú"))
    out = r._complete_pick_options([{"id": "1", "label": label, "detail": "4.7 (472) - $$$$ - Trà Sữa"}])
    first = out[0]["detail"]
    assert "10.000đ" in first and "28 phút" in first and first.count("4.7 (472)") == 1


def test_a_detail_of_an_entry_that_was_never_read_is_kept():
    r = _runner()
    r._see_list(SCREENS["results"])
    out = r._complete_pick_options([{"id": "1", "label": "Quán khác hẳn", "detail": "gần nhà"}])
    assert next(o for o in out if o["label"] == "Quán khác hẳn")["detail"] == "gần nhà"


# --- an offer the app slid over the page (L-322) ---

def _panel_phone(tmp_path, monkeypatch, panel, names_it=False, goal=GOAL, stuck=False):
    """The real panel, over a page with a search box."""
    from tests.unit.agents.flash_phone import Phone, text

    grab = next(e["text"] for e in SCREENS["promo_sheet"] if e.get("data_kind") == "drag-handle")
    screens = {"panel": SCREENS["promo_sheet"], "page": [text(1, "Tìm món", 200, center=[510, 230])], "shop": [text(1, SHOP, 200)]}
    moves = {("panel", grab): "page", ("panel", "swipe down"): "page", ("panel", "back"): "page", ("panel", SHOP): "shop"}
    if stuck:
        del moves["panel", grab], moves["panel", "swipe down"]
    asked = []

    def think(prompt):
        asked.append(prompt)
        if "slid up over the page" in prompt:
            return {"panel": panel, "goal_names_it": names_it}
        return {"purpose": "choose", "entry": 0, "ask_now": True, "not_items": []}

    def answer(kw):
        return {"type": "option", "option_id": "1", "label": kw["options"][0]["label"]}

    phone = Phone(tmp_path, monkeypatch, screens, moves, "panel", goal=goal, think=think, answer=answer)
    phone.asked = asked
    return phone


async def _ask(phone):
    return await phone.turn("ask_user_choice", kind="pick_item", question="Quán nào?", reason="nhiều quán",
                            options=[{"label": SHOP}, {"label": "Bún Đậu Mẹt Gánh - Trần Não"}])


@pytest.mark.asyncio
@pytest.mark.parametrize("move", ["tap", "ask"])
async def test_shops_of_an_offer_nobody_asked_for_are_no_question_for_the_user(tmp_path, monkeypatch, move):
    phone = _panel_phone(tmp_path, monkeypatch, "offer")
    said = await (phone.tap(SHOP) if move == "tap" else _ask(phone))
    assert phone.cards == [] and phone.sent == ["swipe down"] and phone.at == "page"
    assert "closed the panel" in said and phone.ai == 1
    assert [e["text"] for e in phone.state.indexed_elements] == ["Tìm món"]


@pytest.mark.asyncio
@pytest.mark.parametrize("move", ["tap", "ask"])
async def test_a_panel_that_does_not_close_is_left_to_the_model(tmp_path, monkeypatch, move):
    phone = _panel_phone(tmp_path, monkeypatch, "offer", stuck=True)
    said = await (phone.tap(SHOP) if move == "tap" else _ask(phone))
    grab = next(e["index"] for e in SCREENS["promo_sheet"] if e.get("data_kind") == "drag-handle")
    assert phone.cards == [] and phone.sent == ["swipe down"]
    assert f"target=[{grab}]" in said and "BACK" in said
    assert phone.r._last_guard_event["guard"] == "offer_panel" and phone.ai == 1


@pytest.mark.asyncio
async def test_the_model_that_insists_gets_the_card_and_the_panel_is_judged_once(tmp_path, monkeypatch):
    phone = _panel_phone(tmp_path, monkeypatch, "offer", stuck=True)
    await phone.tap(SHOP)
    assert phone.sent == ["swipe down"]
    await phone.tap(SHOP)
    assert len(phone.cards) == 1
    assert sum("slid up over the page" in p for p in phone.asked) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("panel, names_it", [("step", False), ("offer", True), (None, False)])
async def test_a_panel_the_goal_needs_is_asked_about_as_before(tmp_path, monkeypatch, panel, names_it):
    phone = _panel_phone(tmp_path, monkeypatch, panel, names_it)
    await phone.tap(SHOP)
    assert len(phone.cards) == 1 and "swipe down" not in phone.sent


@pytest.mark.asyncio
async def test_a_list_without_a_panel_costs_no_question_about_one(tmp_path, monkeypatch):
    phone = _panel_phone(tmp_path, monkeypatch, "offer")
    phone.screens["panel"] = [e for e in SCREENS["promo_sheet"] if e.get("data_kind") != "drag-handle"]
    phone._show(phone.state)
    await phone.tap(SHOP)
    assert len(phone.cards) == 1 and not any("slid up over the page" in p for p in phone.asked)


@pytest.mark.asyncio
async def test_after_the_panel_closed_the_way_goes_on_and_the_same_panel_is_not_judged_again(tmp_path, monkeypatch):
    phone = _panel_phone(tmp_path, monkeypatch, "offer")
    phone.moves["page", "Tìm món"] = "shop"
    await phone.tap(SHOP)
    await phone.tap("Tìm món")
    assert phone.at == "shop" and phone.sent == ["swipe down", "Tìm món"] and phone.cards == []
    phone.at = "panel"  # the app shows it once more: closing it over and over would be a loop
    phone.xml = phone._show(phone.state)
    await phone.tap(SHOP)
    assert phone.sent.count("swipe down") == 1
