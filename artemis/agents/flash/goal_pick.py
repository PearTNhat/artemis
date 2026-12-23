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

"""The item the goal itself decides ("open the nearest shop"), and proof that it does (L-258).

The question about a list used to answer only "the goal decides": the main model could then tap any item. Now the
answer names the item, the words of the goal and the line of the card that show it. The screen has to bear that out,
otherwise the user is asked. A tap on another item opens the named one instead.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from artemis.agents.flash.item_choice_guard import goal_names
from artemis.agents.flash.twin_items import same_item, same_line, text_key, which_card, without_name
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_FAILED_OPENINGS = 2
_LINE_NAMES = "abcdefgh"  # numbers were mixed up with the numbers of the entries


class Entry(NamedTuple):
    label: str
    lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class GoalPick:
    label: str
    quote: str
    ranked: bool  # by a rule that compares the entries
    seen: int


def listed_entries(entries: Sequence[Entry]) -> str:
    return "\n".join(f"{n}. {e.label}" + "".join(f"\n   [{k}] {x[:80]}" for k, x in zip(_LINE_NAMES, e.lines))
                     for n, e in enumerate(entries, 1))


def _words(text: str, fold: Any) -> list[str]:
    return re.findall(r"\w+", fold(text) or "")


def number_and_unit(line: str) -> tuple[float, str] | None:
    """The one number of a line and the words around it; ``None`` when there is none or several."""
    found = re.findall(r"\d+(?:[.,]\d+)*", line)
    if len(found) != 1:
        return None
    whole = re.split(r"[.,]", found[0])
    decimal = len(whole) > 1 and len(whole[-1]) != 3
    value = float("".join(whole[:-1]) + "." + whole[-1]) if decimal else float("".join(whole))
    return value, text_key(line.replace(found[0], "").lower())


def _beaten(entry: Entry, others: Sequence[Entry], line: str, extreme: str) -> bool:
    """Another entry has a better number of the same unit. Other units are not converted: the model decides there."""
    own = number_and_unit(line)
    if own is None:
        return False
    for other in others:
        same_unit = [v for x in other.lines if (p := number_and_unit(x)) for v, unit in [p] if unit == own[1]]
        if len(same_unit) == 1 and (same_unit[0] < own[0] if extreme == "min" else same_unit[0] > own[0]):
            return True
    return False


def verified_pick(data: dict[str, Any], entries: Sequence[Entry], said: Sequence[str], fold: Any) -> GoalPick | None:
    """The entry the answer names, when the user's words (``said``) and its card show that it is that one."""
    n = data.get("entry")
    if type(n) is not int or not 1 <= n <= len(entries):
        return None
    entry = entries[n - 1]
    quote = _words(str(data.get("quote") or ""), fold)
    if not quote or not any(f" {' '.join(quote)} " in f" {' '.join(_words(s, fold))} " for s in said):
        return None
    if data.get("by") == "name":
        cards = [set(_words(" ".join([e.label, *e.lines]), fold)) for e in entries]
        shown = set(quote) & cards[n - 1]
        if not shown or any(shown <= c for k, c in enumerate(cards) if k != n - 1):
            return None
        return GoalPick(entry.label, str(data["quote"]), False, len(entries))
    if data.get("by") != "rule":
        return None
    among = {k for k in data.get("among") or [] if type(k) is int and 1 <= k <= len(entries)}
    group = sorted(among) if n in among else list(range(1, len(entries) + 1))
    others = [entries[k - 1] for k in group if k != n]
    extreme = data.get("extreme")
    dropped = {k for k in data.get("not_items") or [] if type(k) is int}
    if extreme in ("first", "last") and len(set(range(1, len(entries) + 1)) - dropped) < 2:
        return None  # the only entry is the first of nothing: the words did not choose it (L-261)
    line = dict(zip(_LINE_NAMES, entry.lines)).get(str(data.get("proof") or "").strip("[] ").lower())
    if extreme in ("first", "last"):
        proven = n == group[0 if extreme == "first" else -1]
    elif line is None:
        proven = False
    elif extreme in ("min", "max"):
        proven = any(ch.isdigit() for ch in line) and not _beaten(entry, others, line, extreme)
    else:
        proven = not any(same_line(line, x, fold) for o in others for x in o.lines)
    return GoalPick(entry.label, str(data["quote"]), extreme in ("min", "max", "last"), len(entries)) if proven else None


class GoalPickMixin:
    """Holds a tap on a list to the item the goal decides."""

    def _list_entries(self, labels: list[str]) -> list[Entry]:
        out = []
        for label in labels:
            item = self._picked_item(label)
            out.append(Entry(label, tuple(without_name(item["lines"], item["name"], self._label_fold)) if item else ()))
        return out

    def _goal_names_only(self, item: str) -> bool:
        """The goal spells out this item, and no other one of the list goes by those words."""
        fold = self._label_fold
        goal, own = fold(getattr(self, "goal", "") or ""), fold(item)
        if not goal_names(goal, own):
            return False
        memory = getattr(self, "_list_memory", None)
        items = [it["name"] for it in memory.items if it["label"]] if memory is not None else []
        folds = [fold(i) for i in items or getattr(self, "_pending_comparable_pick", None) or []]
        if sum(text_key(f) == text_key(own) for f in folds) > 1:
            return False
        return not any(f.startswith(f"{own} ") or goal_names(goal, f) for f in folds if text_key(f) != text_key(own))

    def _tap_is_on(self, label: str, name: str, args: Any, listed: Any, matched: str) -> bool:
        fold = self._label_fold
        item = self._picked_item(label)
        rows = self._tapped_rows(name, args, listed)
        if item is None or not rows:
            return same_item(matched, self._plain_name(label), fold)
        family = [item, *(o for o in self._list_memory.family(item["name"], fold) if o is not item)]
        lines = [without_name(o["lines"], item["name"], fold) for o in family]
        for row in rows:
            if not any(same_item(x, item["name"], fold) for x in (row.title, *row.lines)):
                return False
            if len(family) > 1 and which_card(without_name(row.lines, item["name"], fold), lines, fold)[0] != 0:
                return False
        return True

    async def _hold_to_goal_pick(self, name: str, args: Any, listed: Any, matched: str, state: Any) -> str | None:
        """``None``: the tap is on the item the goal decides. Otherwise that item was opened, or the user was asked."""
        pick: GoalPick | None = getattr(self, "_goal_pick", None)
        if pick is None:
            return None
        memory = getattr(self, "_list_memory", None)
        partial = pick.ranked and not (memory is not None and memory.ended)
        limit = (f" It is the one by '{pick.quote}' among the {pick.seen} items seen so far, not in the whole list: say "
                 "so in your final report.") if partial else ""
        if self._tap_is_on(pick.label, name, args, listed, matched):
            advice = getattr(self, "_guard_advice", None)
            if limit and isinstance(advice, dict):
                advice["goal_pick"] = limit.strip()
            self._last_guard_event = None
            return None
        self._last_guard_event = {"guard": "goal_pick", "matched_item": matched, "goal_item": pick.label}
        opened_before = getattr(self, "_goal_pick_opened", None) or set()
        if text_key(self._label_fold(pick.label)) in opened_before:
            opened: dict[str, Any] | None = {"led_back": True}
        else:
            logger.info(f"Tap on '{matched}' while the goal decides '{pick.label}' ({pick.quote})")
            opened = await self._apply_pick_selection(pick.label, state, "goal_pick", skip_observe=False, source="goal_pick")
        if opened and opened.get("led_back"):
            # opening it again leads back here: what this tap is for is not what the goal names (L-259)
            items = self._list_labels()
            items += [matched] if matched and matched not in items else []
            return await self._ask_for_item(items or [pick.label], matched, (
                f"'{pick.label[:60]}' đã được mở theo yêu cầu, giờ AI định bấm '{matched[:60]}'."), state)
        if isinstance(opened, dict) and opened.get("applied"):
            self._pick_escape_applied = opened
            blank = self._page_is_blank(getattr(state, "indexed_elements", None))
            self._goal_pick_failures = getattr(self, "_goal_pick_failures", 0) + 1 if blank else 0
            if not blank or self._goal_pick_failures >= _FAILED_OPENINGS:
                self._goal_pick_opened = opened_before | {text_key(self._label_fold(pick.label))}
            return (f"Tap not sent: by '{pick.quote}' the goal decides '{pick.label}', not '{matched}'. The system opened "
                    f"'{pick.label}': look at the new screen and proceed.{limit}")
        self._goal_pick_failures = getattr(self, "_goal_pick_failures", 0) + 1
        if self._goal_pick_failures >= _FAILED_OPENINGS:
            self._goal_pick_failures = 0
            return await self._ask_for_item(self._list_labels() or [pick.label], matched,
                                            f"AI không mở được '{pick.label[:60]}' theo yêu cầu.", state)
        return (f"Tap not sent: by '{pick.quote}' the goal decides '{pick.label}', not '{matched}'. Find '{pick.label}' "
                f"(scroll if needed) and tap it.{limit}")
