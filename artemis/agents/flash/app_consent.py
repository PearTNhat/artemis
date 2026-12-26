"""A dialog of the app that asks the user to agree to something is answered by the user (L-350).

The same rule as for the permission dialogs of the system (``permission_guard``), which are known by the package of
their window. One drawn by the app is known by the question about panels (``offer_panel``); from there on the card, the
tap and the memory of the answer are the same.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.dialog_consent import APP_DIALOG, NOTHING, DialogConsent
from artemis.agents.flash.svg_choice import _box, _kind, _letters, _text
from artemis.agents.flash.system_ask import dialog_buttons, permission_ask_args


def consent_card(elements: list[dict[str, Any]]) -> tuple[str, list[str]] | None:
    """What the dialog says and its buttons, or ``None`` when they are not read clearly."""
    buttons = dialog_buttons(elements)
    ask = permission_ask_args([buttons[0]["index"]], elements) if buttons else None
    if ask is None:
        return None
    top = min(_box(b)[1] for b in buttons)
    said = " ".join(_text(e) for e in elements if _kind(e) == "text" and _letters(_text(e)) >= 2 and _box(e)[3] <= top)
    return f"App đang hỏi: {said[:400]}", [o["label"] for o in ask["options"]]


class AppConsentMixin:
    async def _ask_app_consent(self, box: tuple[int, int, int, int], state: Any) -> str | None:
        """Shows the dialog as a card and taps what the user picks; what the model is told, or None."""
        from artemis.agents.flash.system_ask import system_card

        if not getattr(self, "user_choice_enabled", False):
            return None
        held = [e for e in getattr(state, "indexed_elements", None) or [] if isinstance(e, dict) and (b := _box(e))
                and box[0] <= (b[0] + b[2]) / 2 <= box[2] and box[1] <= (b[1] + b[3]) / 2 <= box[3]]
        card = consent_card(held)
        if card is None:
            return None
        dialog = self._dialog_consent = DialogConsent(
            APP_DIALOG, held, getattr(state, "latest_screenshot", None), self._user_notes())
        answer = await system_card(self, *card, "Đồng ý hay không là do bạn quyết định.", state, kind="form_options")
        dialog.answer(answer, self._user_notes())
        return None if dialog.kind == NOTHING else await self._carry_out(dialog, answer, state, "app_dialog")
