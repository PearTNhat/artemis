"""The text boxes the user filled on a form card, typed by the system before the model goes on (L-255).

Run 5737f914: the options were ticked at the end of the page, the text for a box further up was only passed on to the
model as an instruction. It did not see the box, tapped the confirm button, and the app rejected the form."""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.form_answer_scope import page_texts, same_page
from artemis.agents.flash.form_applier import locate_on_probe_map, probe_screen_segments
from artemis.agents.flash.form_box_text import find_text_box
from artemis.agents.flash.form_error_ask import Typed
from artemis.agents.flash.form_extras import fields_instruction
from artemis.agents.flash.list_memory import MOVED
from artemis.clients.screen_client_factory import DeviceOfflineError
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_MAX_SWIPES = 16
_SPAN, _MIN_SPAN = 450, 60  # thousandths of the screen height
_THERE = 0.03  # share of the screen height


def way_to_box(label: str, elements: Any, pmap: Any, height: int) -> float | None:
    """How far the page must scroll (px, down is positive) to show the saved screen that has the box; ``None`` when
    the saved form does not tell."""
    screens = pmap.get("screens") if isinstance(pmap, dict) else None
    if not screens:
        return None
    home = next((i for i, s in enumerate(screens) if find_text_box(s.get("els"), label) is not None), None)
    here = locate_on_probe_map(elements or [], screens, 0, height)
    if home is None or here is None:
        return None
    offsets, segments = probe_screen_segments(screens, height)
    at, shift, _ = here
    return offsets[home] - offsets[at] - shift if segments[home] == segments[at] else None


class CardFieldsMixin:
    async def _fill_card_fields(
        self, fields: list[dict[str, Any]], state: Any, tc_id: str, pages: list[Any]
    ) -> dict[str, Typed]:
        """What became of each text the system tried to type; the others are left to the model. ``pages``: the
        screens of the form the card was about. Ticking an option can open another page, which may have a box of the
        same name (L-256)."""
        wanted = [f for f in fields if f.get("label") and f.get("text")]
        out: dict[str, Typed] = {}
        if not wanted:
            return out
        context = getattr(self, "_card_form_context", None)
        known = [page_texts(p) for p in pages]
        for n, field in enumerate(wanted):
            label, text, tc = str(field["label"]), str(field["text"]), f"{tc_id}_field_{n + 1}"
            try:
                if not await self._refresh_live_state(state):
                    break
                now = getattr(state, "indexed_elements", None)
                if not any(same_page(p, now, context, label) for p in known):
                    out |= {str(f.get("id")): Typed(False, moved=True) for f in wanted[n:]}
                    break
                if await self._scroll_to_box(label, state, tc):
                    here = page_texts(getattr(state, "indexed_elements", None))
                    out[str(field.get("id"))] = await self._type_into_error_box(label, text, state, tc, False, page=here)
            except DeviceOfflineError:
                raise
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logger.warning(f"Card field '{label}' not typed by the system: {exc!r}")
        return out

    def _card_fields_note(self, fields: list[dict[str, Any]], offered: list[dict[str, Any]],
                          typed: dict[str, Typed]) -> str:
        """What the model is told about the text boxes of the card."""
        unsure = {i: t for i, t in typed.items() if not t.ok and (t.sent or t.held or t.moved)}
        done = {i for i, t in typed.items() if t.ok}
        note = fields_instruction([f for f in fields if f.get("id") not in unsure],
                                  [f for f in offered if f.get("id") not in unsure], done)
        note += "".join(f" '{f['label']}':{typed[f['id']].unlike}" for f in fields
                        if f.get("id") in done and typed[f["id"]].unlike)
        return note + "".join(self._typing_result_note(str(f["label"]), str(f["text"]), unsure[f["id"]])
                              for f in fields if f.get("id") in unsure)

    async def _scroll_to_box(self, label: str, state: Any, tc_id: str) -> bool:
        """By the saved form, never past the screen that had the box: a pull beyond the top of a page can reload it
        or close a sheet with the ticks in it. Without a saved form: up to the end, then down."""
        height = self._screen_size(getattr(state, "indexed_elements", None))[1]
        pmap = getattr(self, "_form_probe_map", None)
        for n in range(_MAX_SWIPES):
            elements = getattr(state, "indexed_elements", None)
            if find_text_box(elements, label) is not None:
                return True
            way = way_to_box(label, elements, pmap, height)
            if way is None:
                break
            if abs(way) <= _THERE * height:
                return False
            span = int(min(_SPAN, max(_MIN_SPAN, round(abs(way) * 1000 / height))))
            if await self._plain_swipe("down" if way > 0 else "up", state, f"{tc_id}_map_{n}", span, why="find_box") != MOVED:
                break
        for direction in ("up", "down"):
            for n in range(_MAX_SWIPES // 2):
                if find_text_box(getattr(state, "indexed_elements", None), label) is not None:
                    return True
                if await self._plain_swipe(direction, state, f"{tc_id}_{direction}_{n}", why="find_box") != MOVED:
                    break
        return find_text_box(getattr(state, "indexed_elements", None), label) is not None
