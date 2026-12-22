"""What the user typed on a card is dropped once its form is left (L-243)."""

import pytest

from artemis.agents.flash.form_answer_scope import FormAnswerScopeMixin, card_context
from artemis.agents.flash.guard_policy import GuardPolicy

SIZE = (1080, 2400)
CARD = {"options": [{"label": "Size M", "group": "Chọn size"}, {"label": "Size L", "group": "Chọn size"}]}


def _page(*texts, bar=""):
    els = [{"index": i, "text": t, "data_kind": "text", "bounds": [40, 400 + 150 * i, 900, 460 + 150 * i]}
           for i, t in enumerate(texts, 1)]
    els.append({"index": 50, "text": "(left arrow icon)", "data_kind": "icon", "bounds": [40, 100, 120, 180]})
    if bar:
        els.append({"index": 60, "text": bar, "data_kind": "block", "bounds": [40, 2200, 1040, 2330]})
    return els


FORM = _page("Trà sữa A", "Chọn size", "Size M", "Size L", "Ghi chú", bar="Thêm vào giỏ")
FORM_B = _page("Trà đào B", "Chọn size", "Size M", "Size L", "Ghi chú", bar="Thêm vào giỏ")
FORM_END = _page("Đá riêng", "Ít ngọt", "Thêm trân châu", "Ghi chú", bar="Thêm vào giỏ")
MENU = _page("Thực đơn", "Món nổi bật", "Trà đào B giá 30", "Cà phê sữa", bar="Xem giỏ hàng")
PICKER = _page("Tháng 12", "Thứ hai", "Thứ ba", "Thứ tư")


class _R(FormAnswerScopeMixin):
    def __init__(self):
        self._card_note_offer = {"title": "Ghi chú", "hint": "", "given": "ít đá"}
        self._card_field_values = {"Tên": "An"}
        self._card_form_context = card_context(CARD)
        self._form_error_asked = {("ghi chu", "x", "")}
        self._asked_box_labels = {"ghi chu"}
        self._guard_policy = GuardPolicy()
        self._guard_policy.decide_typing("ghi chu#0")

    def go(self, name, args, before, after, **kw):
        self._track_card_form(name, args, before, after, SIZE, **{"success": True, "fresh": True, **kw})
        return self._card_note_offer is not None


@pytest.mark.parametrize("name,args", [
    ("click", {"target": 60}), ("click", {"target": [500, 940]}), ("click", {"target": 50}),
    ("press_key", {"key": "back"}), ("manage_app", {"action": "launch"}),
])
def test_leaving_the_form_forgets_every_answer_of_its_card(name, args):
    r = _R()
    assert not r.go(name, args, FORM, MENU)
    assert not r._has_card_answers() and not r._guard_policy.typing_refused("ghi chu#0")


@pytest.mark.parametrize("name,args,before,after,kw", [
    ("click", {"target": 60}, FORM, FORM, {}),  # refused by the app: same page
    ("click", {"target": 60}, FORM_END, FORM, {}),  # the app jumped to a group still missing a pick
    ("swipe", {"direction": "down"}, FORM, FORM_END, {}),  # a scroll never leaves the form
    ("click", {"target": 60}, FORM, MENU, {"success": False}),
    ("click", {"target": 60}, FORM, MENU, {"fresh": False}),
])
def test_the_answers_stay_while_the_form_is_open(name, args, before, after, kw):
    assert _R().go(name, args, before, after, **kw)


def test_a_picker_opened_from_the_form_and_closed_keeps_the_answers():
    r = _R()
    assert r.go("click", {"target": 5}, FORM, PICKER)
    assert r.go("click", {"target": 2}, PICKER, FORM)
    assert r.go("click", {"target": 5}, FORM, PICKER)
    assert not r.go("click", {"target": 2}, PICKER, MENU)  # a second page that is not the form


def test_another_item_of_the_same_template_does_not_get_the_first_items_answers():
    r = _R()
    r.go("press_key", {"key": "back"}, FORM, MENU)
    assert not r.go("click", {"target": 3}, MENU, FORM_B)
    # the sheet was swiped away, which is not tracked: opening item B from the menu tells
    assert not _R().go("click", {"target": 3}, MENU, FORM_B)


def test_a_runner_that_never_answered_a_card_is_untouched():
    class _Bare(FormAnswerScopeMixin):
        pass

    r = _Bare()
    r._track_card_form("click", {"target": 60}, FORM, MENU, SIZE, success=True, fresh=True)
    assert vars(r) == {}


def test_the_flash_runner_tracks_the_form():
    from artemis.agents.flash.runner import FlashRunner

    assert issubclass(FlashRunner, FormAnswerScopeMixin)
