"""Run 409329d1: a combo that needs six drinks, one was picked (L-312 to L-315)."""

import asyncio
import json
from pathlib import Path

import pytest

from artemis.agents.flash.tap_targets import from_pixels, named_beside
from artemis.agents.flash.user_choice import build_pending_choice_payload, validate_choice_selection
from tests.unit.agents.test_flash_run_fdfbd945 import GREY, NAME, TAG, _plain_cards, _Runner

SCREENS = json.loads((Path(__file__).parents[2] / "fixtures/svg_choice/combo_409329d1.json").read_text())
W, H = 1280, 2772
NAMES = ["Trà Sữa Trân Châu Hoàng Kim M", "Shan Tuyết Sữa Nhài L", "Trà Sữa Trân Châu Đen M",
         "Lục Trà Vải Bưới Hồng L", "Sữa Tươi Trân Châu Đường Đen M"]
PIXELS = [[118, 529], [118, 672], [118, 815], [118, 1101], [118, 1244]]


def _el(elements, index):
    return next(e for e in elements if e["index"] == index)


# --- points written in screen pixels (L-312) ---

def test_points_in_pixels_land_on_the_boxes_they_name():
    form = SCREENS["combo_form"]
    args = {"sequence": PIXELS, "target_descriptions": NAMES}
    fixed = from_pixels("click_sequence", args, form, W, H)["sequence"]
    for (x, y), name in zip(fixed, NAMES):
        b = next(e for e in form if e["text"] == name)["bounds"]
        assert b[0] <= x * W / 1000 <= b[2] and b[1] <= y * H / 1000 <= b[3]
    assert args["sequence"] == PIXELS
    one = from_pixels("click", {"target": [118, 1101], "target_description": NAMES[3]}, form, W, H)
    assert one["target"] == fixed[3]


@pytest.mark.parametrize("sequence, names", [
    ([[92, 191], [92, 242]], NAMES[:2]),  # already 0-1000
    (PIXELS[:2], ["Something else", NAMES[1]]),  # one name is not where the pixel is
    (PIXELS[:2], NAMES[:1]),
])
def test_other_points_are_left_alone(sequence, names):
    args = {"sequence": sequence, "target_descriptions": names}
    assert from_pixels("click_sequence", args, SCREENS["combo_form"], W, H) is args


def test_a_point_off_the_screen_goes_back_to_the_model():
    from artemis.mcp.action_executor import McpActionExecutor, _ArgError

    with pytest.raises(_ArgError, match="0-1000"):
        McpActionExecutor._resolve_sequence([[118, 815], [118, 1101]])
    assert McpActionExecutor._resolve_sequence([[0, 1000]]) == [[0, 1000]]


# --- the picture of a named card (L-313) ---

@pytest.mark.parametrize("words, known", [
    ("combo 7 ly item", True), ("combo 7 ly", True), ("combo 5 people item", False), ("item", False),
    ("today's deals", False), ("fried chicken combo", False)])
def test_a_name_printed_beside_the_picture_is_on_screen(words, known):
    menu = SCREENS["menu"]
    assert named_beside(words, _el(menu, 28), menu) is known


def test_the_tap_on_the_picture_of_the_named_dish_is_sent():
    from types import SimpleNamespace

    from artemis.agents.flash.runner import FlashRunner

    r = FlashRunner.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H))
    state = SimpleNamespace(screen_scrollable=True, indexed_elements=SCREENS["menu"])
    tap = lambda d: r._mis_aimed_tap("click", {"target": 28, "target_description": d}, SCREENS["menu"], state)  # noqa: E731
    assert tap("COMBO 7 LY item") is None
    assert "nothing on this screen" in tap("Fried chicken bucket")


# --- a group that is not full yet (L-314) ---

def _answered(chosen, form=None, max_select=6, memory=None):
    from types import SimpleNamespace

    from artemis.agents.flash.runner import FlashRunner

    r = FlashRunner.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H))
    options = [{"id": str(n), "label": x, "group": "Món mua"} for n, x in enumerate([*NAMES, "Trà sữa trân châu củ năng M"], 1)]
    card = {"kind": "form_options", "options": options,
            "groups": [{"id": "g1", "title": "Món mua", "multi_select": True, "max_select": max_select,
                        "option_ids": [o["id"] for o in options]}]}
    r._remember_form_answer(card, {"group_selections": [{"title": "Món mua", "labels": chosen}]})
    r._pending_form_selections = [{"group": "Món mua", "label": c, "verified": True} for c in chosen]
    if memory is not None:
        memory.update(runner=r, card=card)
    return r._form_reask_decision(card, form or SCREENS["combo_form"])


def test_the_model_may_ask_again_while_the_form_waits_for_more_picks():
    assert _answered(["Trà sữa trân châu củ năng M"])[0] == "card"


def test_an_answered_form_is_not_asked_again():
    ready = [{k: v for k, v in e.items() if k not in ("unavailable", "data_state") or e["index"] != 23}
             for e in SCREENS["combo_form"]]
    assert _answered(["Trà sữa trân châu củ năng M"], ready)[0] == "auto"  # fewer were enough
    assert _answered([*NAMES, "Trà sữa trân châu củ năng M"])[0] == "auto"  # full
    assert _answered(["Trà sữa trân châu củ năng M"], max_select=None)[0] == "auto"


# --- names of a list (review of L-310) ---

def _asked(cards, replies):
    r = _Runner()
    r._reset_user_choice_state()
    r.user_choice_enabled, r.goal, r.asked = True, "x", []

    async def ask(prompt):
        r.asked.append(prompt.split("ROWS:")[1].count("Row "))
        return replies[len(r.asked) - 1]

    r._ask_pick_model = ask
    r._see_list(_plain_cards(*cards))
    asyncio.run(r._settle_doubtful_rows())
    return r


def test_two_lines_set_like_the_name_are_asked_not_guessed():
    r = _asked([[("Sale A", TAG), ("Alpha tea", NAME), ("sweet", GREY), ("cold", GREY)],
                [("Sale B", TAG), ("New version", NAME), ("Beta tea", NAME)]],
               [{"names": {"1": 2}}, {"names": {"1": 3}}])
    assert r._list_labels() == ["Alpha tea", "Beta tea"]


def test_all_rows_the_sample_does_not_settle_are_asked_in_one_question():
    cards = [[("Sale A", TAG), ("New A", NAME), ("Tea A", NAME), ("cold", GREY)]]
    cards += [[(f"Sale {c}", TAG), (f"New {c}", NAME), (f"Tea {c}", NAME)] for c in "BCDE"]
    r = _asked(cards, [{"names": {"1": 3}}, {"names": {str(n): 3 for n in range(1, 5)}}])
    assert r._list_labels() == [f"Tea {c}" for c in "ABCDE"]
    assert r.asked == [1, 4]


# --- required boxes (review of L-311) ---

def _card(title, label, group_required=True, or_option="1", required=True):
    field = {"id": "f1", "label": label, "required": required, **({"or_option": or_option} if or_option else {})}
    return build_pending_choice_payload(
        choice_id="c", session_id="s", kind="form_options", question="q", multi_select=True,
        options=[{"id": "1", "label": "Does not apply", "group": title}],
        groups=[{"id": "g1", "title": title, "rule": "", "required": group_required, "multi_select": True, "option_ids": ["1"]}],
        extras={"fields": [field]})


def _refused(card, ids, text=""):
    return validate_choice_selection(
        {"choice_id": "c", "type": "options", "option_ids": ids,
         "field_values": [{"id": "f1", "text": text}] if text else []}, card)[1]


def test_text_in_the_box_answers_the_group_of_its_switch():
    card = _card("Address", "House number")
    assert _refused(card, [], "12") is None and _refused(card, ["1"]) is None
    assert "Address" in _refused(card, [])


def test_the_card_says_what_answers_each_required_item():
    assert _card("Address", "House number")["required_answers"] == [
        {"label": "Address", "option_ids": ["1"], "field_ids": ["f1"]}]
    # a box of its own: the user is told once, the form may still accept it empty (L-189)
    alone = _card("Extras", "Name", group_required=False, or_option=None)
    assert alone["required_answers"] == [{"label": "Name", "option_ids": [], "field_ids": ["f1"], "may_stay_empty": True}]
    assert _refused(alone, ["1"]) is None
    # the switch was not recognised, but it stands in the group of that name
    same = _card("Other info", "Other info", group_required=False, or_option=None)
    assert same["required_answers"][0]["option_ids"] == ["1"]
    assert "required_answers" not in _card("Extras", "Name", group_required=False, required=False)


# --- a number in the description is part of the name (L-317) ---

def _tap_note(target, words, screen=None, scrollable=True):
    from types import SimpleNamespace

    from artemis.agents.flash.runner import FlashRunner

    r = FlashRunner.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H))
    els = screen or SCREENS["menu"]
    args = {"target": target, "target_description": words}
    state = SimpleNamespace(screen_scrollable=scrollable, indexed_elements=els)
    note = r._mis_aimed_tap("click", args, els, state)
    return note, (lambda: r._mis_aimed_tap("click", args, els, state)), args


@pytest.mark.parametrize("target", [27, 28])  # the name, and the picture beside it
@pytest.mark.parametrize("words", ["COMBO 5 LY", "COMBO 17 LY", "COMBO 100 LY", "COMBO 5 LY item"])
def test_a_name_with_another_number_is_another_item(target, words):
    note, again, _ = _tap_note(target, words)
    assert note and "COMBO 7 LY" in note
    assert again() is None  # said once: the model may see better than the OCR


@pytest.mark.parametrize("target,words", [
    (27, "COMBO 7 LY"), (28, "COMBO 7 LY item"), (28, "COMBO 7 LY 194.000"), (28, "COMBO 7 LY 200.000"),
    (28, "item 3: COMBO 7 LY"), (37, "Món ngon phải thử 2"),
])
def test_a_number_that_does_not_contradict_the_name_is_left_alone(target, words):
    assert _tap_note(target, words)[0] is None


def _with_card(name):
    return [*SCREENS["menu"], {"index": 50, "text": name, "bounds": [455, 2000, 1015, 2100], "data_kind": "text"}]


def test_a_picture_is_not_taken_for_the_card_that_fits_the_description_better():
    assert "COMBO 7 LY" in (_tap_note(28, "COMBO 7 LY VIP", _with_card("COMBO 7 LY VIP - MỪNG XUÂN"))[0] or "")


def test_a_word_no_other_card_has_does_not_stop_the_tap():
    assert _tap_note(28, "COMBO 7 LY VIP")[0] is None
    assert _tap_note(28, "COMBO 7 LY item", _with_card("Item mới"))[0] is None


# --- the dimmed button may wait for another group (L-318) ---

def _size_group(picked=False):
    box = lambda n, name, y, state: {"index": n, "text": name, "bounds": [84, y, 152, y + 40], "data_kind": "radio", "data_state": state}  # noqa: E731
    return [box(41, "Lớn", 1450, "checked" if picked else "unchecked"), box(42, "Vừa", 1530, "unchecked")]


def test_the_group_left_empty_is_pointed_at_before_the_partly_filled_one():
    form = [*SCREENS["combo_form"], *_size_group()]
    memory = {}
    how, told = _answered(["Trà sữa trân châu củ năng M"], form, memory=memory)
    assert how == "auto" and "Lớn" in told and "Trà sữa trân châu" not in told
    # the group may be optional: the second question goes to the user
    assert memory["runner"]._form_reask_decision(memory["card"], form) == ("card", "group_not_full")


def test_a_filled_other_group_does_not_stop_the_question():
    form = [*SCREENS["combo_form"], *_size_group(picked=True)]
    assert _answered(["Trà sữa trân châu củ năng M"], form) == ("card", "group_not_full")
