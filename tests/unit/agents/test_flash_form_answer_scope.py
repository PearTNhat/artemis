"""What the user typed on a card is dropped once its form is left (L-243)."""

import pytest

from artemis.agents.flash.form_answer_scope import FormAnswerScopeMixin, card_context
from artemis.agents.flash.form_error_ask import FormErrorAskMixin
from artemis.agents.flash.form_extras import left_empty_note
from artemis.agents.flash.guard_policy import GuardPolicy
from artemis.agents.flash.typed_source_guard import TypedSourceGuardMixin
from artemis.agents.flash.user_rules import UserRules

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


# --- L-244: which text stays the user's word after the form is left -------------------------------------------


class _Typist(TypedSourceGuardMixin, FormErrorAskMixin, _R):
    user_choice_enabled = False

    def __init__(self, seen, goal="đặt trà sữa"):
        _R.__init__(self)
        self.goal, self.user_rules = goal, UserRules()
        self._card_note_offer["seen"] = seen
        self._card_field_values = {}
        self._user_given_texts = ["ít đá", "giao trước 5 giờ"]
        self._guard_policy = GuardPolicy()

    def _resolve_safety_judge_llm(self):
        return None

    def _note_user_instruction(self, text, label="", *, kind="prohibition"):
        self.user_rules.add_note(text, label, kind=kind)

    async def type(self, text, box_name):
        els = [{"index": 9, "text": box_name, "data_kind": "input", "data_state": "empty", "bounds": [40, 900, 1000, 1000]}]
        return await self._unsourced_text("input_text", {"text": text, "target": 9},
                                          type("S", (), {"indexed_elements": els})(), els)


@pytest.mark.asyncio
async def test_a_used_text_is_refused_after_its_form_and_a_general_instruction_is_not():
    r = _Typist(seen=True)
    assert await r.type("ít đá", "Ghi chú") is None
    r.go("press_key", {"key": "back"}, FORM, MENU)
    assert "never gave" in await r.type("ít đá", "Ghi chú")
    assert await r.type("giao trước 5 giờ", "Ghi chú") is None
    in_goal = _Typist(seen=True, goal="đặt 2 trà sữa ít đá")
    in_goal.go("press_key", {"key": "back"}, FORM, MENU)
    assert await in_goal.type("ít đá", "Ghi chú") is None


@pytest.mark.asyncio
async def test_a_text_not_typed_yet_stays_good_for_a_box_of_its_name_on_a_later_page():
    r = _Typist(seen=False)
    r.go("press_key", {"key": "back"}, FORM, MENU)
    assert await r.type("ít đá", "Ghi chú") is None
    assert "never gave" in await r.type("ít đá", "Tên người nhận")


def test_boxes_left_empty_and_their_pinned_line_end_with_the_form():
    r = _Typist(seen=True)
    r._set_left_empty(["Thông tin khác"])
    r._note_user_instruction("Không gọi điện", "user")
    r.go("press_key", {"key": "back"}, FORM, MENU)
    notes = " ".join(str(n) for n in r.user_rules.notes)
    assert r._fields_left_empty == [] and "Không gọi điện" in notes
    assert left_empty_note(["Thông tin khác"]) not in notes
