"""Form probe first undoes the model's own scrolls down (run 665aac6d), never more than it made."""

import asyncio
from types import SimpleNamespace

from artemis.agents.flash.form_probe import FormProbeMixin


class _Exec:
    def __init__(self, moves):
        self.calls, self.moves = [], list(moves)

    async def execute(self, name, args, tc_id, state):
        self.calls.append(args["direction"])
        moved = self.moves.pop(0) if self.moves else True
        return SimpleNamespace(status="success", text_summary="Scrolled up" if moved else "(no visible change)")


class _R(FormProbeMixin):
    def _raise_if_device_offline(self, **_):
        return None


def test_probe_scrolls_back_up_as_often_as_the_model_scrolled_down():
    r = _R()
    r.executor = _Exec([True, True, True])
    r._own_scroll_down = 2
    assert asyncio.run(r._undo_own_scroll(SimpleNamespace(), "t")) == 2
    assert r.executor.calls == ["up", "up"] and r._own_scroll_down == 0


def test_probe_makes_no_swipe_when_the_model_did_not_scroll():
    r = _R()
    r.executor = _Exec([])
    r._own_scroll_down = 0
    assert asyncio.run(r._undo_own_scroll(SimpleNamespace(), "t")) == 0 and r.executor.calls == []


def test_probe_stops_at_the_top_when_a_swipe_moves_nothing():
    r = _R()
    r.executor = _Exec([True, False, True])
    r._own_scroll_down = 3
    assert asyncio.run(r._undo_own_scroll(SimpleNamespace(), "t")) == 1 and r.executor.calls == ["up", "up"]


def test_probe_does_not_undo_scrolls_made_on_another_page():
    """Run 37370bba: the model scrolled the menu, the user's pick opened the item; the probe pulled the item down."""
    r = _R()
    r.executor = _Exec([True])
    r._own_scroll_down = 1
    r._own_scroll_keys = frozenset({"menu a", "menu b", "menu c"})
    item = SimpleNamespace(indexed_elements=[{"text": t} for t in ("combo 3 ly", "chọn ly 1", "topping")])
    assert asyncio.run(r._undo_own_scroll(item, "t")) == 0
    assert r.executor.calls == [] and r._own_scroll_down == 0


def test_page_transition_then_scroll_only_undoes_the_new_page():
    r = _R()
    r.executor = _Exec([True])
    for i in range(3):
        r._record_page_scroll([{"text": f"A{i}"}], [{"text": f"A{i + 1}"}], 1)
    assert r._own_scroll_down == 3
    page = [{"text": "B1"}]
    r._record_page_scroll([{"text": "B0"}], page, 1)
    assert asyncio.run(r._undo_own_scroll(SimpleNamespace(indexed_elements=page), "t")) == 1
    assert r.executor.calls == ["up"]
