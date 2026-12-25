"""Options the app had chosen beforehand (L-302): ticked on the card, and one the user unticks is cleared on the phone."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from artemis.agents.flash.form_applier import FormApplierMixin
from artemis.agents.flash.item_choice_guard import answered_nothing
from artemis.agents.flash.preselected import cleared_note, picks_to_clear
from artemis.agents.flash.user_choice import merge_form_options_across_screens, validate_choice_selection

W, H = 1280, 2772


def _pending(rule_required=False):
    groups = [
        {"title": "Drink", "rule": "", "multi_select": False,
         "options": [{"label": "Cola", "selected": True, "detail": "already selected"}, {"label": "Tea"}]},
        {"title": "Extra", "rule": "", "multi_select": True,
         "options": [{"label": "Chili", "selected": True, "detail": "already selected"}, {"label": "Ketchup"}]},
    ]
    options = merge_form_options_across_screens([], groups)
    return {
        "choice_id": "c", "kind": "form_options", "options": options,
        "groups": [
            {"id": "g1", "title": "Drink", "multi_select": False, "option_ids": ["1", "2"]},
            {"id": "g2", "title": "Extra", "multi_select": True, "option_ids": ["3", "4"], "required": rule_required},
        ],
    }


def _answer(ids, off=(), **kw):
    return validate_choice_selection(
        {"choice_id": "c", "type": "options", "option_ids": list(ids), "unselected_ids": list(off)}, _pending(**kw))


def test_the_card_knows_what_the_app_had_chosen():
    assert [o["label"] for o in _pending()["options"] if o.get("selected")] == ["Cola", "Chili"]


def test_an_unticked_option_is_told_apart_from_one_that_was_not_mentioned():
    assert _answer(["1"], ["3"])[0]["unselected"] == [{"id": "3", "group": "Extra", "label": "Chili"}]
    assert "unselected" not in _answer(["1"])[0]  # the command line lists the picks alone
    assert "unselected" not in _answer(["2"], ["1", "4", "99"])[0]  # replaced, never chosen, unknown


def test_unticking_all_is_not_an_empty_answer():
    out, _ = _answer([], ["3"])
    assert not answered_nothing(out).get("nothing")


def test_a_required_group_cannot_be_emptied():
    assert _answer([], ["3"], rule_required=True)[0] is None
    assert _answer([], [], rule_required=True)[0] is not None


class _Phone(FormApplierMixin):
    def __init__(self, on):
        self.on, self.tapped = set(on), []
        self.ctx = SimpleNamespace(device=SimpleNamespace(device_width=W, device_height=H), data_engine=None)
        self.executor = SimpleNamespace(execute=self._execute)
        self._capture_live_shot_bytes = AsyncMock(return_value=b"img")
        self._form_probe_map = {
            "start_els": None, "pinned_keys": set(), "scrolled": 0, "span": 411, "at_bottom": True,
            "group_titles": ["Extra"],
            "screens": [{"screen_idx": 0, "els": self.els(), "segment": 0, "offset": 0.0, "shift": None, "rows": [
                {"label": n, "label_fold": n.lower(), "y": 631 + 200 * i, "group_idx": 0, "unavailable": False}
                for i, n in enumerate(("Chili", "Ketchup"))]}],
        }

    def els(self):
        return [{"index": 0, "text": "Extra", "data_kind": "text", "bold": True, "bounds": [50, 400, 300, 460]}] + [
            {"index": i + 1, "text": n, "data_kind": "checkbox", "bounds": [85, 600 + 200 * i, 147, 662 + 200 * i],
             "data_state": "checked" if n in self.on else "unchecked", "checked": n in self.on}
            for i, n in enumerate(("Chili", "Ketchup"))
        ]

    def _raise_if_device_offline(self, **_kw):
        pass

    async def _refresh_live_state(self, state):
        state.indexed_elements = self.els()
        return True

    async def _execute(self, name, args, _tc_id, state, **_kw):
        if name == "click":
            self.tapped.append(args["target_description"])
            self.on ^= {args["target_description"]}
        return SimpleNamespace(status="success", text_summary="", metadata={})


async def _apply(on, picks):
    phone = _Phone(on)

    def tick(*_a, **_k):
        return "filled" if phone.tapped[-1] in phone.on else "cleared"

    phone._pending_form_selections = picks
    with (
        patch("artemis.agents.flash.form_applier.tick_change", side_effect=tick),
        patch("artemis.agents.flash.form_applier.vertical_layout_shift", return_value=0.0),
    ):
        done = await phone._apply_form_selections(SimpleNamespace(indexed_elements=phone.els(), latest_screenshot=b"i"), "t")
    return phone, done


@pytest.mark.asyncio
async def test_the_applier_clears_it_and_ticks_the_others():
    picks = [{"group": "Extra", "label": "Ketchup"}, *picks_to_clear(_answer(["4"], ["3"])[0])]
    phone, done = await _apply({"Chili"}, picks)
    assert phone.on == {"Ketchup"} and sorted(phone.tapped) == ["Chili", "Ketchup"]
    assert done["applied"] == ["Extra: 'Ketchup'"] and not done["remaining"] and not done["unconfirmed"]
    assert "cleared 'Chili'" in cleared_note(picks)


@pytest.mark.asyncio
async def test_one_that_is_clear_already_is_left_alone():
    picks = picks_to_clear(_answer([], ["3"])[0])
    phone, _ = await _apply(set(), picks)
    assert phone.tapped == [] and "cleared 'Chili'" in cleared_note(picks)


def test_the_model_is_told_to_clear_what_the_system_could_not():
    assert "tap it once if it still shows as selected" in cleared_note(picks_to_clear(_answer([], ["3"])[0]))
    assert cleared_note([{"label": "Ketchup"}]) == ""
