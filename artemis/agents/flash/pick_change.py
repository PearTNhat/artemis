# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The user's newest choice wins, whichever card it was given on (L-246).

Run a082a63b: "show me more" typed on a pick card became the user's pick, a new shop named on a "stuck" card did
not, and the run failed because MUST DO still asked for the first shop.

- Names are matched against the items seen in this run first; only an unclear text costs one model question.
- A goal line that names another item of the same kind is dropped when the user picks something else. When the
  model gives no answer the user is asked; the line is never dropped on a guess.
- MUST NOT and STOP WHEN are never touched.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from langchain_core.messages import HumanMessage

from artemis.mcp.tap_safety_judge import _extract_reply_text
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_TIMEOUT_S = 15.0
_ATTEMPTS = 2
_MAX_SEEN = 80

READ_PICK_PROMPT = """A phone agent asked its user a question. Decide whether the user's answer chooses one specific item (a shop, a product, a contact, a result...) or says something else (asks to see more items, to search again, to go back, gives an instruction).

ITEMS SEEN SO FAR:
{items}

USER'S ANSWER: {text}

Return ONLY one JSON object: {{"item": "<the chosen item: its name from the list, or as the user wrote it when it is not listed>"}} or {{"item": null, "more": <true when the answer only asks to see more items of this same list; false when it adds a condition, wants another search or says anything else>}} when the answer does not choose an item."""

REPLACED_PROMPT = """A phone agent's user gave requirements, then chose an item from a list. Find the requirements the choice contradicts: they name one thing, and the user chose another thing of the same kind in its place.

First decide what kind of thing the list holds (shops, products of one shop, people, options...). A product chosen inside a shop does not contradict a requirement that names the shop, also when the names look alike: the user is still in that shop. If you are not sure, the requirement is not replaced.

REQUIREMENTS:
{lines}

THE USER'S EARLIER CHOICE: {earlier}
THE LIST THE USER CHOSE FROM NOW: {siblings}
THE USER'S CHOICE NOW: {pick}

Return ONLY one JSON object: {{"list_holds": "<kind>", "replaced": [<numbers of the replaced requirements>]}}"""


def without_ordinal(text: str) -> str:
    """The answer without a list number in front ("2. Name", "2) Name")."""
    return re.sub(r"^\s*\d{1,2}\s*[.)]\s+", "", text or "").strip()


def _words(text: str) -> list[str]:
    return re.sub(r"[^\w]+", " ", text or "").split()


def seen_item_named(typed_fold: str, items: list[tuple[str, str]]) -> str | None:
    """The one seen item a typed name means. ``items``: (folded name, name). The same name, else the start or a
    whole-word part of exactly one name (the screen cuts long names)."""
    typed = " ".join(_words(typed_fold))
    if len(typed) < 4:
        return None
    keys = [(" ".join(_words(f)), name) for f, name in items]
    exact = [n for k, n in keys if k == typed]
    if exact:
        return exact[-1]
    part = {k: n for k, n in keys if (k.startswith(typed) and len(typed.split()) >= 2) or f" {typed} " in f" {k} "}
    return next(iter(part.values())) if len(part) == 1 else None


def shares_name(typed_fold: str, item_folds: list[str]) -> bool:
    """At least half of the typed words are in one seen item: used only when the model cannot be asked."""
    typed = set(_words(typed_fold))
    return bool(typed) and any(len(typed & set(_words(f))) * 2 >= len(typed) for f in item_folds)


def maybe_replaced(line_folds: list[str], pick_fold: str, list_folds: list[str] | None = None) -> list[int]:
    """Lines that name something the pick lacks and share a word with the pick or with its list (another brand may
    share none with the pick itself). Only these are worth asking about. Spaces are ignored, since OCR splits names
    ("May Cha" / "maycha")."""
    pick_words = {w for f in [pick_fold, *(list_folds or [])] for w in _words(f)}
    squeezed = "".join(_words(pick_fold))
    out = []
    for i, line in enumerate(line_folds):
        words = _words(line)
        if any(w in pick_words for w in words) and any(w not in squeezed for w in words):
            out.append(i)
    return out


def _json_object(raw: str) -> dict[str, Any] | None:
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL | re.IGNORECASE)
    start = text.find("{")
    if start < 0:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


class PickChangeMixin:
    """Keeps MUST DO in line with the user's newest choice."""

    def _note_seen_items(self, labels: list[Any]) -> None:
        seen = getattr(self, "_seen_pick_labels", None)
        if not isinstance(seen, list):
            seen = self._seen_pick_labels = []
        for raw in labels or []:
            label = self._strip_price_suffix(str(raw or "")).strip()
            if label and label not in seen:
                seen.append(label)
        del seen[:-_MAX_SEEN]

    async def _ask_pick_model(self, prompt: str) -> dict[str, Any] | None:
        resolve = getattr(self, "_resolve_safety_judge_llm", None)
        llm = resolve() if callable(resolve) else None
        if llm is None:
            return None
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                reply = await asyncio.wait_for(llm.ainvoke([HumanMessage(content=prompt)]), _TIMEOUT_S)
                data = _json_object(_extract_reply_text(reply))
                if data is not None:
                    return data
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logger.warning(f"Pick question {attempt}/{_ATTEMPTS} got no answer: {exc!r}")
        return None

    async def _read_pick_text(self, typed: str) -> dict[str, Any] | None:
        """The model's reading of a typed answer, asked once per answer."""
        last = getattr(self, "_pick_text_read", None)
        if last and last[0] == typed:
            return last[1]
        seen = list(getattr(self, "_seen_pick_labels", None) or [])
        data = await self._ask_pick_model(
            READ_PICK_PROMPT.format(items="\n".join(f"- {s}" for s in seen[-40:]) or "- (none)", text=typed[:300]))
        self._pick_text_read = (typed, data)
        return data

    async def _asks_for_more(self, text: str) -> bool:
        """The typed answer means the "show more" button and nothing else (L-251)."""
        typed = without_ordinal(self._strip_price_suffix(str(text or "")))
        seen = [(self._label_fold(s), s) for s in getattr(self, "_seen_pick_labels", None) or []]
        if len(typed) < 3 or seen_item_named(self._label_fold(typed), seen):
            return False
        data = await self._read_pick_text(typed)
        return bool(data) and not data.get("item") and data.get("more") is True

    async def _item_chosen_by_text(self, text: str) -> str | None:
        """The item a free-text answer chooses, or ``None`` when it is an instruction ("show me more")."""
        typed = without_ordinal(self._strip_price_suffix(str(text or "")))
        if len(typed) < 3:
            return None
        seen = list(getattr(self, "_seen_pick_labels", None) or [])
        hit = seen_item_named(self._label_fold(typed), [(self._label_fold(s), s) for s in seen])
        if hit:
            return hit
        data = await self._read_pick_text(typed)
        if data is None or "item" not in data:
            return typed if shares_name(self._label_fold(typed), [self._label_fold(s) for s in seen]) else None
        item = str(data.get("item") or "").strip()
        if not item:
            return None
        return seen_item_named(self._label_fold(item), [(self._label_fold(s), s) for s in seen]) or typed

    async def _change_of_mind(self, kind: str, answer: dict[str, Any]) -> tuple[str, str] | None:
        """An answer on a card that is not a pick card, naming another item: it becomes the user's pick.
        Returns ``(item to open or "", text for the model)``."""
        if kind in ("pick_item", "form_options") or not getattr(self, "_seen_pick_labels", None):
            return None
        text = answer.get("text") if answer.get("type") == "custom" else (
            answer.get("label") if answer.get("type") == "option" else "")
        item = await self._item_chosen_by_text(str(text or ""))
        old = getattr(self, "_latest_pick", None)
        if not item or (old and self._pick_matches(old, item)):
            return None
        back = await self._settle_goal_lines(item, self._seen_pick_labels[-12:])
        if back:
            return back["item"] or "", f" {back['text']}"
        chosen = getattr(self, "_chosen_pick_items", None)
        if not isinstance(chosen, set):
            chosen = self._chosen_pick_items = set()
        if old:
            chosen -= {c for c in chosen if self._pick_matches(old, c)}
        chosen.add(self._label_fold(item))
        self._remember_pick_answer([item])
        instead = f" instead of '{old}'" if old else ""
        return item, f" The user's choice is now '{item}'{instead}: open that one and do not look for the earlier one."

    async def _ask_goal_conflict(self, pick: str, lines: list[str]) -> str:
        """The model gave no answer: two requirements that exclude each other would fail the run at its end, so the
        user settles it now. ``"replace"``, ``"back"`` or ``"both"``."""
        if not getattr(self, "user_choice_enabled", False):
            return "both"
        from artemis.agents.flash.system_ask import system_card

        names = ", ".join(f"'{ln}'" for ln in lines)
        answer = await system_card(
            self, f"Yêu cầu trước: {names}. Lựa chọn mới: '{pick}'. Bạn muốn thế nào?",
            [f"Đổi sang '{pick}'", f"Quay lại {names}", "Giữ cả hai yêu cầu"],
            "Nếu hai yêu cầu trái nhau thì tác vụ không thể hoàn thành.")
        if answer.get("type") == "custom" and str(answer.get("text") or "").strip():
            await self._classify_and_note_user_instruction(str(answer["text"]).strip(), "card")
        return {"1": "replace", "2": "back"}.get(str(answer.get("option_id")), "both")

    async def _settle_goal_lines(self, pick: str, siblings: list[Any] | None = None) -> dict[str, Any] | None:
        """Before a new pick is remembered or opened: drop the MUST DO lines of the goal it replaces. ``siblings``:
        the list it came from. Returns ``{"item", "text"}`` when the user goes back instead: ``item`` is the earlier
        pick, if there was one (L-250: the item used to be opened first, and going back had to leave it)."""
        rules = getattr(self, "user_rules", None)
        pick = self._strip_price_suffix(str(pick or "")).strip()
        if rules is None or not pick:
            return None
        previous = getattr(self, "_latest_pick", None)
        own = getattr(self, "_pick_must_do", None)
        lines = [ln for ln in rules.must_do if ln != own]
        maybe = [lines[i] for i in maybe_replaced([self._label_fold(ln) for ln in lines], self._label_fold(pick),
            [self._label_fold(x) for x in [previous, *(siblings or [])] if x])]
        if not maybe:
            return None
        data = await self._ask_pick_model(REPLACED_PROMPT.format(
            lines="\n".join(f"{i + 1}. {ln}" for i, ln in enumerate(maybe)), pick=pick, earlier=previous or "(none)",
            siblings="; ".join(str(x) for x in (siblings or [])[:12]) or "(unknown)"))
        numbers = (data or {}).get("replaced")
        if isinstance(numbers, list):
            replaced = [maybe[n - 1] for n in numbers if isinstance(n, int) and not isinstance(n, bool)
                        and 1 <= n <= len(maybe)]
        else:
            decision = await self._ask_goal_conflict(pick, maybe)
            if decision == "back":
                names = ", ".join(f"'{ln}'" for ln in maybe)
                return {"item": previous, "text": (
                    f"The user does not want '{pick}' after all and goes back to {names}: do not open '{pick}'. Offer "
                    "the items that fit with ask_user_choice(kind='pick_item'); scroll or search when none is listed.")}
            replaced = maybe if decision == "replace" else []
        if not replaced:
            return None
        rules.must_do[:] = [ln for ln in rules.must_do if ln not in replaced]
        logger.info(f"User pick '{pick}' replaces goal lines {replaced}")
        if hasattr(self, "_note_user_instruction"):
            from artemis.agents.flash.user_rules import NOTE_KIND_INSTRUCTION

            note = f"The user changed their mind: '{pick}' replaces {', '.join(repr(r) for r in replaced)} of the goal."
            system = getattr(self, "_system_note_texts", None)
            if not isinstance(system, set):
                system = self._system_note_texts = set()
            system.add(note)
            self._note_user_instruction(note, "card", kind=NOTE_KIND_INSTRUCTION)
        return None
