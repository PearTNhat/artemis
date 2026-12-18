"""L-178 (Grab store page, run 4399a689 step 14): a tap on a badge printed on a product photo whose
card name was below the fold opened an item nobody had read."""

from __future__ import annotations

from types import SimpleNamespace

from artemis.agents.flash.nameless_card_guard import (
    MAX_REFUSALS, NamelessCardGuardMixin, nameless_card_picture, only_readable_card,
)

W, H = 1280, 2772


def _store(with_names: bool):
    els = [{"index": 1, "data_kind": "text", "text": "For you", "bounds": [52, 2040, 450, 2110]}]
    i = 2
    for x in (52, 683):
        els.append({"index": i, "data_kind": "image", "text": "", "bounds": [x, 2133, x + 545, 2503]})
        els.append({"index": i + 1, "data_kind": "block", "text": "Badge", "bounds": [x + 30, 2185, x + 320, 2254]})
        if with_names:
            els.append({"index": i + 2, "data_kind": "text", "text": f"Milk tea number {x}",
                        "bounds": [x, 2520, x + 500, 2570]})
        i += 3
    return els


def _by_index(els, i):
    return next(e for e in els if e["index"] == i)


def test_badge_on_a_card_picture_without_a_visible_name_is_caught():
    els = _store(with_names=False)
    assert nameless_card_picture(_by_index(els, 3), els, W, H) == (52, 2133, 597, 2503)
    assert nameless_card_picture(_by_index(els, 2), els, W, H) == (52, 2133, 597, 2503)


def test_card_with_its_name_on_screen_is_not_caught():
    els = _store(with_names=True)
    assert nameless_card_picture(_by_index(els, 3), els, W, H) is None


def test_a_lone_photo_is_not_a_card_list():
    els = _store(with_names=False)[:3]
    assert nameless_card_picture(_by_index(els, 3), els, W, H) is None


def test_text_outside_any_picture_is_not_caught():
    els = _store(with_names=False)
    assert nameless_card_picture(_by_index(els, 1), els, W, H) is None


class _Runner(NamelessCardGuardMixin):
    def __init__(self):
        self.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H))


def test_guard_refuses_a_resend_too_but_never_traps_the_model():
    r, els = _Runner(), _store(with_names=False)
    args = {"target": 3, "target_description": "Badge"}
    for _ in range(MAX_REFUSALS):
        note = r._nameless_card_tap("click", args, els, None)
        assert note and "name is not on screen" in note
        assert r._last_guard_event["guard"] == "nameless_card_tap"
    assert r._nameless_card_tap("click", args, els, None) is None


def test_guard_steps_aside_when_the_page_did_not_scroll():
    """Grab run 17c78cf3: the advice is "scroll until the name shows", but the page did not move on the last swipe."""
    r, els = _Runner(), _store(with_names=False)
    r.executor = SimpleNamespace(last_swipe_stalled=True)
    assert r._nameless_card_tap("click", {"target": 3}, els, None) is None
    r.executor.last_swipe_stalled = False
    assert r._nameless_card_tap("click", {"target": 3}, els, None)


def test_guard_checks_every_tap_of_a_sequence():
    r, els = _Runner(), _store(with_names=False)
    assert r._nameless_card_tap("click_sequence", {"targets": [1, 6]}, els, None)
    assert r._nameless_card_tap("swipe", {"direction": "down"}, els, None) is None


def test_a_tap_by_point_on_the_picture_is_caught_and_a_point_is_not_read_as_two_indexes():
    """Review of L-178: ``target=[x, y]`` (normalized 0-1000) was read as two element indexes."""
    r, els = _Runner(), _store(with_names=False)
    pt = [round(300 * 1000 / W), round(2300 * 1000 / H)]  # inside the first card's picture
    assert r._nameless_card_tap("click", {"target": pt}, els, None)
    r2 = _Runner()
    assert r2._nameless_card_tap("click", {"target": [3, 1]}, els, None) is None  # top-left corner, not [3]
    assert r2._nameless_card_tap("click_sequence", {"targets": [[3, 1], pt]}, els, None)


def test_refusal_count_is_per_screen_not_per_slot_of_the_grid():
    """Review of L-178: two refusals on one screen must not let the first tap on another card in the
    same grid slot of a later screen through."""
    r, els = _Runner(), _store(with_names=False)
    for _ in range(MAX_REFUSALS):
        assert r._nameless_card_tap("click", {"target": 3}, els, None)
    other = [dict(e, text="Other badge") if e["data_kind"] == "block" else e for e in els]
    assert r._nameless_card_tap("click", {"target": 3}, other, None)


def test_banner_text_under_a_picture_is_not_the_cards_name():
    """Review of L-178: a heads-up's line under the picture must not count as the card's name."""
    els = _store(with_names=False) + [{"index": 99, "data_kind": "text", "text": "Reply Mark as read",
                                       "bounds": [52, 2520, 600, 2570], "overlay": True}]
    assert nameless_card_picture(_by_index(els, 3), els, W, H) == (52, 2133, 597, 2503)


def _shop_page():
    import json
    from pathlib import Path

    fix = Path(__file__).resolve().parents[2] / "fixtures" / "svg_choice" / "shop_header_over_dishes.json"
    return json.loads(fix.read_text(encoding="utf-8"))["elements"]


def _asking_runner(goal="find milk tea", ask=True):
    r = NamelessCardGuardMixin()
    r.user_choice_enabled, r.goal = True, goal
    r._current_user_choice_mode = lambda: (ask, None)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H))
    return r


def test_opening_the_only_dish_that_can_be_read_is_refused_once():
    """Run bb54c25d step 17 (L-179): one promo combo had a readable name, the dishes under it only pictures."""
    els = _shop_page()
    dish = next(e for e in els if e["text"].startswith("MUA 1 MÓN"))
    r, args = _asking_runner(), {"target": dish["index"]}
    note = r._only_readable_card_tap("click", args, els, None)
    assert note and "pick_item" in note and dish["text"][:20] in note
    assert r._only_readable_card_tap("click", args, els, None) is None  # sent again: the model had a reason


def test_only_readable_card_passes_when_named_picked_or_not_asking():
    els = _shop_page()
    dish = next(e for e in els if e["text"].startswith("MUA 1 MÓN"))
    args = {"target": dish["index"]}
    assert _asking_runner(goal=f"open {dish['text']}")._only_readable_card_tap("click", args, els, None) is None
    assert _asking_runner(ask=False)._only_readable_card_tap("click", args, els, None) is None
    r = _asking_runner()
    r._chosen_pick_items = {"mua 1 mon moi"}
    assert r._only_readable_card_tap("click", args, els, None) is None
    other = next(e for e in els if "nhóm" in e["text"])
    assert _asking_runner()._only_readable_card_tap("click", {"target": other["index"]}, els, None) is None


def _combo():
    els = _shop_page()
    return els, next(e for e in els if e["text"].startswith("MUA 1 MÓN"))


def _point(x, y):
    return [round(x * 1000 / W), round(y * 1000 / H)]


def test_shop_logo_with_its_name_does_not_count_as_a_second_readable_dish():
    """Review of L-179 (L-182): counting named pictures naively gives 2 here and would switch the guard off."""
    els, dish = _combo()
    assert only_readable_card(dish, els, W, H) == dish["text"]
    logo = {"bounds": [89, 466, 430, 807]}
    assert only_readable_card(logo, els, W, H) == ""


def test_several_readable_dishes_are_not_called_the_only_one():
    """L-182: three named dishes and two more cut off at the bottom edge; ``pick_item`` covers this screen."""
    els = []
    for k, (x, y) in enumerate([(52, 300), (683, 300), (52, 1100), (52, 2300), (683, 2300)]):
        els.append({"index": 2 * k + 1, "data_kind": "image", "text": "", "bounds": [x, y, x + 545, y + 400]})
        if y < 2000:
            els.append({"index": 2 * k + 2, "data_kind": "text", "text": f"Dish number {k}",
                        "bounds": [x, y + 420, x + 500, y + 470]})
    assert all(only_readable_card(e, els, W, H) == "" for e in els)
    one = [e for e in els if e["text"] in ("", "Dish number 0")]
    assert only_readable_card(one[0], one, W, H) == "Dish number 0"


def test_only_readable_dish_is_caught_by_point_and_in_a_sequence():
    els, dish = _combo()
    b = dish["bounds"]
    on_name, on_picture = _point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), _point(256, 1680)
    for name, args in (("click", {"target": on_name}), ("click", {"target": on_picture}),
                       ("click_sequence", {"targets": [[500, 20], dish["index"]]})):
        assert _asking_runner()._only_readable_card_tap(name, args, els, None), (name, args)
    assert _asking_runner()._only_readable_card_tap("click", {"target": [500, 20]}, els, None) is None
