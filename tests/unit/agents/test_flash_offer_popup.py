"""An offer the app shows over its darkened page, with no grab bar (L-346)."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from artemis.agents.flash.offer_panel import Panel, panel_on
from artemis.vision.popup_panel import close_mark, empty_spot, panel_box, scrims_of
from artemis.vision.svg_observation import build_svg_observation

PICTURES = Path(__file__).parents[2] / "fixtures/svg_regression"


def _picture(name):
    return (PICTURES / name).read_bytes()


@pytest.mark.parametrize("name, top, bottom", [
    ("offer_popup_x.jpg", 620, 1864), ("offer_popup_x_unnamed.jpg", 724, 2020), ("offer_popup_leaves_by_itself.jpg", 1524, 2196),
    ("shopee_red_price_sheet.jpg", 840, 2688)])
def test_a_panel_over_a_darkened_page_is_found(name, top, bottom):
    box = panel_box(_picture(name))
    assert box and abs(box[1] - top) <= 12 and abs(box[3] - bottom) <= 12


@pytest.mark.parametrize("name", [
    "dark_alarms_page.jpg", "dark_search_with_light_keyboard.jpg", "chrome_inputs_form_dark.png", "clock_time_picker_keyboard_091abac1.jpg",
    "shopee_product_grid.jpg", "grab_menu_basket_bar.jpg", "grab_home_header_search.jpg", "grab_home_translucent_heads_up.jpg",
    "chrome_password_dots.png", "launcher_icon_glyph_in_disc.jpg", "settings_screen_timeout_radios.png"])
def test_a_dark_app_a_keyboard_and_a_plain_page_are_no_panel(name):
    assert panel_box(_picture(name)) is None


def test_a_page_darkened_almost_to_black_needs_the_readers_backdrop():
    seen = build_svg_observation(_picture("popup_over_dimmed_page.jpg"))
    assert panel_box(_picture("popup_over_dimmed_page.jpg")) is None
    assert panel_box(_picture("popup_over_dimmed_page.jpg"), scrims_of(seen["svg"])) is not None


@pytest.mark.parametrize("name", ["offer_popup_x.jpg", "offer_popup_x_unnamed.jpg"])
def test_the_x_at_the_corner_is_the_way_out(name):
    seen = build_svg_observation(_picture(name))
    panel = panel_on(seen["elements"], _picture(name), seen["svg"])
    x1, y1, x2, y2 = next(e["bounds"] for e in seen["elements"] if e["index"] == panel.close)
    assert abs((x1 + x2) / 2 - panel.box[2]) < 60 and abs((y1 + y2) / 2 - panel.box[1]) < 60


def _pasted(at):
    """The real popup without an X, with the real X of another app put somewhere else."""
    page = cv2.imdecode(np.frombuffer(_picture("offer_popup_leaves_by_itself.jpg"), np.uint8), cv2.IMREAD_COLOR)
    x = cv2.imdecode(np.frombuffer(_picture("offer_popup_x.jpg"), np.uint8), cv2.IMREAD_COLOR)[620:722, 1074:1176]
    disc = cv2.circle(np.zeros(x.shape[:2], np.uint8), (51, 51), 50, 1, -1).astype(bool)
    page[at[1] - 51:at[1] + 51, at[0] - 51:at[0] + 51][disc] = x[disc]
    return cv2.imencode(".jpg", page, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()


@pytest.mark.parametrize("at", [(640, 2311), (392, 1592), (888, 1592)])
def test_the_x_is_found_by_its_shape_wherever_apps_put_it(at):
    picture = _pasted(at)
    found = close_mark(picture, panel_box(picture))
    assert found and abs(found[0] - at[0]) <= 6 and abs(found[1] - at[1]) <= 6


@pytest.mark.parametrize("name", ["offer_popup_leaves_by_itself.jpg", "shopee_red_price_sheet.jpg"])
def test_only_two_crossing_lines_are_an_x(name):
    found = close_mark(_picture(name), panel_box(_picture(name)))
    assert (found is None) == (name == "offer_popup_leaves_by_itself.jpg")


@pytest.mark.parametrize("name, at", [
    ("offer_popup_x_not_in_list.jpg", (1124, 671)), ("offer_popup_x.jpg", (1125, 671)), ("offer_popup_x_unnamed.jpg", (1122, 777))])
def test_the_tap_that_closes_a_real_offer_lands_on_its_x(name, at):
    """The first one was closed this way on the phone; its X was not in the list of elements (L-348)."""
    seen = build_svg_observation(_picture(name))
    close = panel_on(seen["elements"], _picture(name), seen["svg"]).close
    x, y = [close[0] * 1.28, close[1] * 2.772] if isinstance(close, list) else next(e["center"] for e in seen["elements"] if e["index"] == close)
    assert abs(x - at[0]) <= 12 and abs(y - at[1]) <= 12


def test_the_tap_beside_a_popup_has_nothing_under_it():
    name = "offer_popup_leaves_by_itself.jpg"
    seen = build_svg_observation(_picture(name))
    taken = [e["bounds"] for e in seen["elements"]]
    x, y = empty_spot(_picture(name), panel_box(_picture(name)), taken)
    assert not any(b[0] - 60 <= x <= b[2] + 60 and b[1] - 60 <= y <= b[3] + 60 for b in taken)


def test_a_sheet_with_options_to_choose_is_a_step():
    seen = build_svg_observation(_picture("play_update_sheet_close_x.jpg"))
    panel = panel_on(seen["elements"], _picture("play_update_sheet_close_x.jpg"), seen["svg"])
    assert panel.close and not panel.asks
    more = [*seen["elements"], {"index": 99, "data_kind": "radio", "text": "Rating", "bounds": [60, 700, 100, 740]}]
    assert panel_on(more, _picture("play_update_sheet_close_x.jpg"), seen["svg"]).asks


# --- the turn code over a phone of real pictures drawn here ---

W, H = 1220, 2712


def _drawn(top, bottom, left, right, x_at=None):
    """A light page darkened by a backdrop, with a panel on it."""
    img = np.full((H, W, 3), 140, np.uint8)
    for y in range(200, H, 90):
        cv2.putText(img, "What shall we deliver today", (60, y), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (40, 40, 40), 4)
    cv2.rectangle(img, (left, top), (right, bottom), (255, 255, 255), -1)
    if x_at:
        cx, cy = x_at
        cv2.circle(img, x_at, 50, (245, 245, 245), -1)
        cv2.line(img, (cx - 20, cy - 20), (cx + 20, cy + 20), (110, 110, 110), 6, cv2.LINE_AA)
        cv2.line(img, (cx + 20, cy - 20), (cx - 20, cy + 20), (110, 110, 110), 6, cv2.LINE_AA)
    return cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tobytes()


PLAIN = cv2.imencode(".png", np.full((H, W, 3), 255, np.uint8))[1].tobytes()
POPUP, SHEET = _drawn(800, 1900, 160, 1060), _drawn(1500, H, 0, W)
POPUP_X = _drawn(800, 1900, 160, 1060, (1050, 810))


def _phone(tmp_path, monkeypatch, *, picture, says="offer", close_x=False, leaves=False, second=False, beside=None, commits=False):
    from tests.unit.agents import flash_phone
    from tests.unit.agents.flash_phone import Phone, text

    offer = [text(1, "Big sale today", 1000 if picture is not SHEET else 1700, 200), text(2, "Shop now", 1700 if picture is not SHEET else 2300, 200),
             {"index": 3, "data_kind": "text", "text": "Page", "bounds": [0, 200, W, 260]}]
    if close_x:
        offer.append({"index": 4, "data_kind": "icon", "data_icon": "close", "text": "(close icon)", "center": [1050, 810],
                      "bounds": [1020, 780, 1080, 840]})
    after = [text(1, "Try our new card", 1000, 200), text(2, "Get it", 1700, 200), offer[-1]]
    screens = {"offer": offer, "second": after, "page": [text(1, "Search food", 200)]}
    moves = {("offer", "(close icon)"): "second" if second else "page", ("second", "(close icon)"): "page",
             ("offer", "swipe None"): "page"}
    pictures = {id(offer): picture, id(after): picture}
    monkeypatch.setattr(flash_phone, "picture_of", lambda els: pictures.get(id(els), PLAIN))
    asked = []

    def think(prompt):
        asked.append(prompt)
        return {"panel": says, "goal_names_it": False, "button_commits": commits}

    phone = Phone(tmp_path, monkeypatch, screens, moves, "offer", goal="order a tea", think=think)
    phone.asked = asked
    if leaves:
        look = phone._observe

        async def gone(*a, **k):
            phone.at = "page"
            return await look(*a, **k)

        phone.r._reobserve_after_resume = lambda _s: gone()

        async def photo(_s):
            return PLAIN

        phone.r._capture_live_shot_bytes = photo
    else:
        async def again(_s):
            return b"IMG", phone._show(phone.state)

        phone.r._reobserve_after_resume = again
    execute = phone.r.executor.execute

    phone.points = []

    async def run(name, args, *a, **k):
        if isinstance(args.get("target"), list):
            phone.points.append(args["target"])
            phone.at = beside or phone.at
            phone._show(phone.state)
            return SimpleNamespace(status="success", text_summary="Done.", metadata={}, screenshot_bytes=b"IMG", ui_elements_text="")
        return await execute(name, {"direction": None, **args}, *a, **k)

    phone.r.executor.execute = run
    return phone


@pytest.mark.asyncio
async def test_an_offer_with_an_x_is_closed_before_the_model_looks(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, picture=POPUP_X, close_x=True)
    said = await phone.look()
    assert phone.sent == ["(close icon)"] and phone.at == "page" and "closed it" in said
    assert phone.looks == 2  # the first screen and the page after the tap (23 s on the phone with one more)
    assert "Big sale today" in phone.asked[0] and "Page" not in phone.asked[0].split("top to bottom:")[1].split("- \"offer\"")[0].split("\n")
    assert await phone.look() == "" and len(phone.asked) == 1


@pytest.mark.asyncio
async def test_a_sheet_without_an_x_or_a_bar_is_closed_by_a_tap_beside_it(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, picture=SHEET, beside="page")
    assert "closed it" in await phone.look()
    assert len(phone.points) == 1 and phone.points[0][1] * H / 1000 < 1500
    assert phone.sent == [] and phone.at == "page"


@pytest.mark.parametrize("commits", [False, True, None])
@pytest.mark.asyncio
async def test_the_button_of_a_sheet_nothing_closes_is_the_last_way_unless_it_commits(tmp_path, monkeypatch, commits):
    """No grab bar: nothing to drag (L-351)."""
    phone = _phone(tmp_path, monkeypatch, picture=SHEET, commits=commits)
    said = await phone.look()
    assert "still open" in said and ("tap its button" in said) is (commits is False) and ("do not tap it" in said) is (commits is not False)
    assert len(phone.points) == 1 and phone.sent == [] and phone.at == "offer"


def test_the_model_is_told_which_button_of_the_real_sheet():
    name = "sheet_without_bar_or_x.jpg"
    seen = build_svg_observation(_picture(name))
    panel = replace(panel_on(seen["elements"], _picture(name), seen["svg"]), commits=False)
    assert panel.bar is None and panel.close is None and panel.button[1].replace(" ", "") == "Startthefeastnow"
    assert f"click target=[{panel.button[0]}]" in panel.still_open


def test_an_offer_with_an_x_is_never_entered_through_its_button():
    assert "do not open" in Panel(box=(0, 0, 9, 9), texts=[], close=4, button=(5, "Buy")).still_open


@pytest.mark.asyncio
async def test_a_popup_that_goes_away_by_itself_is_not_touched(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, picture=POPUP, leaves=True)
    await phone.look()
    assert phone.sent == [] and phone.at == "page"


@pytest.mark.asyncio
async def test_a_popup_without_an_x_is_closed_by_a_tap_beside_it(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, picture=POPUP, beside="page")
    assert "closed it" in await phone.look()
    assert phone.at == "page" and len(phone.points) == 1
    x, y = phone.points[0][0] * W / 1000, phone.points[0][1] * H / 1000
    assert not (160 <= x <= 1060 and 800 <= y <= 1900) and 0.08 * H < y < 0.9 * H


@pytest.mark.asyncio
async def test_a_popup_that_nothing_closes_is_left_to_the_model(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, picture=POPUP)
    said = await phone.look()
    assert "still open" in said and "back" not in phone.sent and len(phone.points) == 1
    assert await phone.look() == "" and len(phone.asked) == 1 and len(phone.points) == 1


@pytest.mark.asyncio
async def test_a_panel_that_is_a_step_stays_and_is_asked_about_once(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, picture=POPUP_X, says="step", close_x=True)
    assert await phone.look() == "" and await phone.look() == ""
    assert phone.sent == [] and len(phone.asked) == 1


@pytest.mark.asyncio
async def test_a_second_offer_behind_the_first_is_closed_too(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, picture=POPUP_X, close_x=True, second=True)
    await phone.look()
    await phone.look()
    assert phone.at == "page" and len(phone.asked) == 2


@pytest.mark.asyncio
async def test_a_page_without_a_panel_costs_no_question(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, picture=POPUP_X, close_x=True)
    phone.at = "page"
    phone._show(phone.state)
    assert await phone.look() == "" and phone.asked == []


@pytest.mark.asyncio
@pytest.mark.parametrize("tapped, asked", [("Big sale today", 0), ("Food", 1)])
async def test_a_panel_about_the_thing_just_tapped_is_no_offer(tmp_path, monkeypatch, tapped, asked):
    from artemis.agents.flash.navigation_memory import ScreenSig

    phone = _phone(tmp_path, monkeypatch, picture=POPUP_X, close_x=True)
    nowhere = ScreenSig(frozenset(), frozenset())
    phone.r._nav_memory().record(nowhere, "click", "k", tapped, nowhere)
    await phone.look()
    assert len(phone.asked) == asked and phone.at == ("page" if asked else "offer")
    assert not asked or "click on 'Food'" in phone.asked[0]


@pytest.mark.asyncio
async def test_a_panel_about_the_item_the_user_picked_is_no_offer_though_its_picture_was_tapped(tmp_path, monkeypatch):
    phone = _phone(tmp_path, monkeypatch, picture=POPUP_X, close_x=True)
    phone.r._chosen_pick_items = {"big sale today - main street"}
    await phone.look()
    assert phone.asked == [] and phone.sent == [] and phone.at == "offer"


@pytest.mark.parametrize("name", ["offer_popup_x_not_in_list.jpg", "offer_popup_x.jpg", "offer_popup_x_unnamed.jpg"])
def test_the_model_reads_the_x_of_an_offer_in_the_svg(name):
    seen = build_svg_observation(_picture(name))
    close = [e for e in seen["elements"] if e.get("data_icon") == "close"]
    assert len(close) == 1 and f'data-i="{close[0]["index"]}"' in seen["text"] and 'data-icon="close"' in seen["text"]
    assert [e["index"] for e in seen["elements"]] == list(range(1, len(seen["elements"]) + 1))
    assert 'data-kind="popup"' not in seen["text"]  # the frame made the model close sheets it needed (L-349)


def test_a_panel_without_an_x_gets_none():
    seen = build_svg_observation(_picture("offer_popup_leaves_by_itself.jpg"))
    assert 'data-icon="close"' not in seen["svg"]


@pytest.mark.parametrize("says, beside, drawn", [("offer", None, True), ("offer", "page", False), ("step", None, False)])
@pytest.mark.asyncio
async def test_only_an_offer_that_stays_open_is_framed_for_the_model(tmp_path, monkeypatch, says, beside, drawn):
    phone = _phone(tmp_path, monkeypatch, picture=SHEET, says=says, beside=beside)
    phone.r.ctx.last_look = ("shot", b"IMG", '- legend\n<svg width="9">\n</svg>')
    await phone.look()
    assert ('data-kind="popup"' in phone.r.ctx.last_look[2]) is drawn
