"""The text boxes the user filled on a form card, typed by the system before the model goes on (L-255).

Run 5737f914: the options were ticked at the end of the page, the text for a box further up was only passed on to the
model as an instruction. It did not see the box, tapped the confirm button, and the app rejected the form."""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.form_box_text import find_text_box
from artemis.agents.flash.list_memory import MOVED
from artemis.clients.screen_client_factory import DeviceOfflineError
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_MAX_SWIPES = 16


class CardFieldsMixin:
    async def _fill_card_fields(self, fields: list[dict[str, Any]], state: Any, tc_id: str) -> set[str]:
        """Ids of the boxes the system typed into; the others are left to the model."""
        done: set[str] = set()
        for n, field in enumerate(fields):
            label, text = str(field.get("label") or ""), str(field.get("text") or "")
            if not label or not text:
                continue
            try:
                if not await self._scroll_to_box(label, state, f"{tc_id}_field_{n + 1}"):
                    continue
                typed = await self._type_into_error_box(label, text, state, f"{tc_id}_field_{n + 1}", False)
            except DeviceOfflineError:
                raise
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logger.warning(f"Card field '{label}' not typed by the system: {exc!r}")
                continue
            if typed.ok or typed.sent:
                done.add(str(field.get("id")))
        return done

    async def _scroll_to_box(self, label: str, state: Any, tc_id: str) -> bool:
        """Up first: the options were applied from the end of the page."""
        left = _MAX_SWIPES
        for direction in ("up", "down"):
            while True:
                if find_text_box(getattr(state, "indexed_elements", None), label) is not None:
                    return True
                if left <= 0:
                    return False
                left -= 1
                if await self._plain_swipe(direction, state, f"{tc_id}_{direction}_{left}") != MOVED:
                    break
        return False
