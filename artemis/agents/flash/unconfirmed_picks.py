"""Form picks that were tapped but show no tick (L-268, L-269).

A sent tap proves nothing. Before the form's main button goes, the system looks at those rows again, ticks the ones
drawn empty, and asks the user only about what it cannot read. What the user does not speak of stays unconfirmed.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.after_wait import tap_still_aims
from artemis.agents.flash.system_ask import system_card

_ALL_THERE = "Không thiếu mục nào"
_GUARD = "pending_form_selections"


def unconfirmed(picks: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [p for p in picks or [] if isinstance(p, dict) and p.get("tapped") and not p.get("verified")]


def pick_name(pick: dict[str, Any]) -> str:
    return f"{pick['group']}: {pick['label']}" if pick.get("group") else str(pick["label"])


class UnconfirmedPicksMixin:
    async def _look_up_hidden_ticks(self, summary: Any, state: Any, tc_id: str) -> None:
        """Right after the applier: the page may have carried a ticked row out of view. Look at it now; the guard of
        the form's button would do it two turns later (L-333)."""
        if not isinstance(summary, dict) or not summary.get("unconfirmed") or summary.get("remaining"):
            return
        picks = [p for p in unconfirmed(self._pending_form_selections) if not p.get("rechecked")]
        # the applier may have ended on the screen from before its last tap: an old empty box would be tapped again
        if not picks or not await self._refresh_live_state(state):
            return
        for p in picks:
            p["rechecked"] = True
        await self._apply_only(picks, state, f"{tc_id}_recheck", recheck=True)
        seen = [name for p in picks if p.get("verified")
                for name in [f"{p['group']}: '{p['label']}'" if p.get("group") else f"'{p['label']}'"]
                if name in summary["unconfirmed"]]
        summary["unconfirmed"] = [n for n in summary["unconfirmed"] if n not in seen]
        summary["applied"] = [*(summary.get("applied") or []), *seen]
        summary["applied_count"] = int(summary.get("applied_count") or 0) + len(seen)

    async def _pending_picks_tap(
        self, name: str, args: dict, state: Any, index_elements: list[dict] | None, elements: list[dict],
        svg: str | None,
    ) -> str | None:
        """The pending-picks guard of a tap, with the shared policy applied."""
        note = await self._pending_picks_refusal(name, args, state, index_elements=index_elements, context="cta")
        note = self._guard_response(note, name, args, elements, svg)
        event = getattr(self, "_last_guard_event", None) or {}
        if not note or event.get("policy") != "ask_user":
            return note
        seen = getattr(state, "indexed_elements", None)
        note = await self._settle_unconfirmed_picks(state)
        if note or getattr(state, "indexed_elements", None) is seen:
            return note
        device = getattr(self.ctx, "device", None)
        w, h = int(getattr(device, "device_width", 0) or 0), int(getattr(device, "device_height", 0) or 0)
        if tap_still_aims(name, args, elements, state.indexed_elements, w, h):
            return None
        self._last_guard_event = {"guard": _GUARD, "screen_moved": True}
        return "Tap not sent: the form choices were checked and the screen has moved. Look at it, then go on."

    async def _settle_unconfirmed_picks(self, state: Any) -> str | None:
        picks = unconfirmed(self._pending_form_selections)
        unread = [p for p in picks if not p.get("rechecked")]
        if unread:
            for p in unread:
                p["rechecked"] = True
            await self._apply_only(unread, state, "recheck", recheck=True)
            picks = [p for p in picks if not p.get("verified")]
            if not picks:
                self._last_guard_event = None
                return None
        if not picks:
            self._pass_with_advice(_GUARD)
            return None
        return await self._ask_unconfirmed_picks(picks, state)

    async def _ask_unconfirmed_picks(self, picks: list[dict[str, Any]], state: Any) -> str | None:
        names = [pick_name(p) for p in picks]
        reason = "Hệ thống đã bấm nhưng không đọc được dấu tick."
        if any(self._tick_spent(p) for p in picks):
            reason += " Mục đã bấm lại một lần sẽ không được tự bấm nữa: nếu còn thiếu, bạn hãy chọn trên máy."
        answer = await system_card(
            self, "Mục nào CHƯA được chọn trên máy? (chọn được nhiều mục)", [_ALL_THERE, *names], reason, state,
            multi=True)
        kind = answer.get("type")
        if kind == "manual":
            return "Tap not sent: the user is operating the phone; look at the new screen before acting."
        if kind == "custom":
            text = str(answer.get("text") or "").strip()
            ledger = getattr(self.ctx, "transcript_ledger", None)
            await self._classify_and_note_user_instruction(text, ledger.elapsed_label() if ledger else "")
            return f"Tap not sent: no tick was seen for {', '.join(names)}. The user said: \"{text}\". Do that."
        ids = {str(i) for i in answer.get("option_ids") or [answer.get("option_id")] if i}
        missing = [p for n, p in enumerate(picks, 2) if str(n) in ids]
        if missing:
            return await self._tick_missing(missing, state)
        if "1" in ids:
            for p in picks:
                p["verified"] = True
            self._last_guard_event = None
        else:
            self._pass_with_advice(_GUARD)  # nobody confirmed the picks
        return None

    async def _tick_missing(self, missing: list[dict[str, Any]], state: Any) -> str:
        left_to_user = [p for p in missing if self._tick_spent(p)]
        todo = [p for p in missing if not self._tick_spent(p)]
        for p in todo:
            p["tapped"] = False
        if todo:
            await self._apply_only(todo, state, "user_says_missing")
        for p in todo:
            if not p.get("tapped") and not p.get("verified"):
                p["not_reached"] = int(p.get("not_reached") or 0) + 1
        parts = []
        for what, group in (
            ("now shows as selected", [p for p in todo if p.get("verified")]),
            ("tapped again, still no tick seen", unconfirmed(todo)),
            ("could not be tapped yet, find its row", [p for p in todo if not p.get("tapped") and not p.get("verified")]),
            ("already tried twice, the user selects it: do not tap it", left_to_user),
        ):
            if group:
                parts.append(f"{', '.join(pick_name(p) for p in group)} ({what})")
        return (f"Tap not sent: the user says some choices are missing on the form. {'; '.join(parts)}. "
                "Look at the new screen before tapping.")

    @staticmethod
    def _tick_spent(pick: dict[str, Any]) -> bool:
        """Taps that reached the phone: one, and one more after it was found missing. A refused tap or a row that was
        not found is no tap; those searches have their own end."""
        return int(pick.get("sent") or 0) >= 2 or int(pick.get("not_reached") or 0) >= 2

    async def _apply_only(self, picks: list[dict[str, Any]], state: Any, tc_id: str, *, recheck: bool = False) -> Any:
        """The form applier for some of the pending picks (the same dicts: their flags update the full list)."""
        if not self._form_still_open(state):
            return None
        everything, self._pending_form_selections = self._pending_form_selections, picks
        try:
            return await self._apply_form_selections(state, tc_id, recheck=recheck)
        finally:
            self._pending_form_selections = everything
