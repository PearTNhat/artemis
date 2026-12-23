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

"""Items of one name, told apart by their whole card (L-257).

Two branches of a shop, one shirt in two colours: the name does not say which card the user picked. One line does
not either: a waiting time changes, a badge is on many cards. So the lines of the card are compared with those of the
other cards of that name. Words that differ decide; numbers (a price, a rating, minutes) only when no words do, and
only when all of them agree. Otherwise nothing is tapped and the user is asked.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from difflib import SequenceMatcher
from itertools import combinations
from typing import Any

from artemis.agents.flash.pick_answer import CONTRARY_TAPS_BEFORE_REASK
from artemis.agents.flash.svg_choice import ListRow, _card_at, _letters, list_rows
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

FOUND, PLAIN, UNCLEAR, SILENT = "found", "plain", "unclear", "silent"
MINE, OTHER = "mine", "other"
_MAX_LABEL_LINES = 3
_UNCLEAR_REFUSALS = 2
BY_HAND = "Tôi đã tự bấm đúng mục trên điện thoại"
ANY_OF_THEM = "Mục nào cũng được"


def text_key(fold: str) -> str:
    return "".join(re.findall(r"\w+", fold or ""))


def _is_cut(label: str) -> bool:
    return bool(re.search(r"(?:\.{1,}|…)\s*$", label or ""))


def same_item(a: str, b: str, fold: Any) -> bool:
    """Two readings of one name on two screens: OCR marks differ, and the screen may cut the end."""
    ka, kb = text_key(fold(a)), text_key(fold(b))
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    if re.findall(r"\d+", fold(a)) != re.findall(r"\d+", fold(b)) and not (_is_cut(a) or _is_cut(b)):
        return False
    short, long_, cut = (ka, kb, _is_cut(a)) if len(ka) <= len(kb) else (kb, ka, _is_cut(b))
    if len(short) >= 10 and long_.startswith(short) and (cut or len(short) >= 0.75 * len(long_)):
        return True
    return len(short) >= 10 and SequenceMatcher(None, ka, kb).ratio() >= 0.93


def _mostly_digits(line: str) -> bool:
    digits = sum(ch.isdigit() for ch in line)
    return digits > 0 and digits >= _letters(line)


def same_line(a: str, b: str, fold: Any) -> bool:
    if (_mostly_digits(a) or _mostly_digits(b)) and re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False  # "1.2 km" is not "12 km"
    return same_item(a, b, fold)


def _holders(line: str, family: Sequence[Sequence[str]], fold: Any) -> set[int]:
    return {k for k, lines in enumerate(family) if any(same_line(line, x, fold) for x in lines)}


def _differs_by_number(line: str, family: Sequence[Sequence[str]], holders: set[int], fold: Any) -> bool:
    if _mostly_digits(line):
        return True
    worded = re.sub(r"\d", "", text_key(fold(line)))
    return worded != text_key(fold(line)) and any(
        re.sub(r"\d", "", text_key(fold(x))) == worded for k, lines in enumerate(family) if k not in holders for x in lines)


def which_card(lines: Sequence[str], family: Sequence[Sequence[str]], fold: Any) -> tuple[int | None, str]:
    """The member of ``family`` (the lines of cards of one name) that a card with ``lines`` is.

    ``FOUND``; ``PLAIN``: it reads exactly like a member that has no line of its own, so it may also be another one
    with a line out of view; ``UNCLEAR``: its lines point at several members; ``SILENT``: no line tells."""
    words, numbers = [], []
    for line in lines:
        holders = _holders(line, family, fold)
        if 0 < len(holders) < len(family):
            (numbers if _differs_by_number(line, family, holders, fold) else words).append(holders)
    left = set(range(len(family)))
    for votes in (words, numbers):
        for holders in votes:
            left &= holders
        if not left:
            return None, UNCLEAR
        if votes and len(left) == 1:
            return left.pop(), FOUND
    if lines:
        same = [k for k in left if len(family[k]) and same_lines(lines, family[k], fold)]
        if len(same) == 1:
            return same[0], PLAIN
    return None, SILENT


def same_lines(a: Sequence[str], b: Sequence[str], fold: Any) -> bool:
    return within(a, b, fold) and within(b, a, fold)


def within(a: Sequence[str], b: Sequence[str], fold: Any) -> bool:
    return all(any(same_line(x, y, fold) for y in b) for x in a)


def same_card(a: Sequence[str], b: Sequence[str], fold: Any) -> bool:
    """Two readings of one card whose name is not known: the words of the shorter one are all in the other, and the
    numbers do not all differ."""
    def split(lines: Sequence[str]) -> tuple[list[str], list[str]]:
        return [x for x in lines if not _mostly_digits(x)], [x for x in lines if _mostly_digits(x)]

    (wa, na), (wb, nb) = split(a), split(b)
    short, long_ = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    if bool(short) != bool(long_) or not within(short, long_, fold):
        return False
    return not (na and nb) or any(same_line(x, y, fold) for x in na for y in nb)


def telling_lines(n: int, family: Sequence[Sequence[str]], fold: Any, elsewhere: Sequence[Sequence[str]] = ()) -> list[str]:
    """The lines of member ``n`` that not every member has, best first: words before numbers, and a line that cards of
    other names carry too (a badge) after the ones only this name has."""
    out = []
    for at, line in enumerate(family[n]):
        holders = _holders(line, family, fold)
        if len(holders) < len(family):
            out.append((_differs_by_number(line, family, holders, fold), len(_holders(line, elsewhere, fold)), at, line))
    return [x[-1] for x in sorted(out)]


def shortest_mark(n: int, family: Sequence[Sequence[str]], fold: Any,
                  elsewhere: Sequence[Sequence[str]] = ()) -> tuple[str, ...]:
    """The fewest lines no other member has together; empty when member ``n`` has none."""
    lines = telling_lines(n, family, fold, elsewhere)[:6]
    for size in range(1, _MAX_LABEL_LINES + 1):
        for combo in combinations(lines, size):
            if is_mark(combo, n, family, fold):
                return tuple(sorted(combo, key=list(family[n]).index))
    return ()


def is_mark(mark: Sequence[str], n: int, family: Sequence[Sequence[str]], fold: Any) -> bool:
    return not any(within(mark, lines, fold) for k, lines in enumerate(family) if k != n)


def marked(name: str, mark: Sequence[str]) -> str:
    return " · ".join([name, *mark])


def without_name(lines: Sequence[str], name: str, fold: Any) -> tuple[str, ...]:
    return tuple(x for x in lines if not same_item(x, name, fold))


class TwinItemsMixin:
    """Finds the card of a picked item among cards of the same name, and asks when the screen does not tell."""

    def _picked_item(self, label: str) -> dict[str, Any] | None:
        memory = getattr(self, "_list_memory", None)
        return memory.find(label, self._label_fold) if memory is not None else None

    def _plain_name(self, label: str) -> str:
        """The name alone of an item the card shows with the lines that tell it from its twins."""
        return (getattr(self, "_plain_names", None) or {}).get(self._label_fold(label), label)

    def _note_picked_cards(self, labels: list[Any]) -> None:
        """Keep what the picked cards look like: the list is forgotten once one is opened."""
        memory = getattr(self, "_list_memory", None)
        cards = getattr(self, "_picked_cards", None)
        if not isinstance(cards, dict):
            cards = self._picked_cards = {}
        for label in labels:
            item = self._picked_item(str(label or ""))
            if item is None:
                continue
            fold, name = self._label_fold, item["name"]
            others = [o for o in memory.family(name, fold) if o is not item]
            if not others:
                cards.pop(text_key(fold(name)), None)
                continue
            self._plain_names = {**(getattr(self, "_plain_names", None) or {}), fold(label): name}
            cards[text_key(fold(name))] = {"label": item["label"], "name": name, "family": [
                without_name(o["lines"], name, fold) for o in (item, *others)]}

    def _rows_named(self, name: str, elements: Any) -> list[tuple[ListRow, tuple[str, ...]]]:
        fold = self._label_fold
        els = [e for e in elements or [] if isinstance(e, dict)]
        return [(r, without_name(r.lines, name, fold)) for r in list_rows(els, *self._screen_size(els))
                if any(text_key(fold(x)) == text_key(fold(name)) for x in (r.title, *r.lines))
                or same_item(r.title, name, fold)]

    def _twin_on_screen(self, item: dict[str, Any], elements: Any) -> tuple[int | None, str]:
        """Index of the item's row, and ``UNCLEAR`` when a row of its name may or may not be it."""
        fold, name = self._label_fold, item["name"]
        members = [item, *(o for o in self._list_memory.family(name, fold) if o is not item)]
        family = [without_name(o["lines"], name, fold) for o in members]
        rows = self._rows_named(name, elements)
        seen = [(row, *which_card(lines, family, fold)) for row, lines in rows]
        mine = [(row, how) for row, at, how in seen if at == 0]
        if len(mine) == 1 and mine[0][0].same == 1:
            row, how = mine[0]
            # a card without a line of its own may be a twin cut above it: its twin on the same screen settles that
            if how == FOUND or any(at not in (None, 0) and h == FOUND for _, at, h in seen):
                return row.index, FOUND
        if mine or any(how == UNCLEAR for _, _, how in seen) or (len(members) == 1 and any(r.same > 1 for r, _ in rows)):
            return None, UNCLEAR
        return None, SILENT

    async def _one_of_family(self, label: str, state: Any) -> str:
        """The user typed a name that several items have: ask which one."""
        from artemis.agents.flash.system_ask import system_card

        memory = getattr(self, "_list_memory", None)
        labels = [it["label"] for it in memory.family(label, self._label_fold)] if memory is not None else []
        if len(labels) < 2 or self._picked_item(label) is not None:
            return label
        answer = await system_card(self, f"Có {len(labels)} mục tên '{label[:60]}'. Bạn muốn mục nào?", labels,
                                   "Tên này có ở nhiều mục trong danh sách.", state)
        picked = str(answer.get("label") or "")
        return picked if picked in labels else label

    async def _ask_which_twin(self, item: dict[str, Any], state: Any) -> dict[str, Any] | None:
        """One question about the cards of this name on screen. ``{"index"}``, ``{"by_user"}`` or ``None``."""
        from artemis.agents.flash.system_ask import system_card

        fold, name = self._label_fold, item["name"]
        asked_on = getattr(state, "indexed_elements", None)
        rows = [(r, lines) for r, lines in self._rows_named(name, asked_on) if r.index is not None]
        if not rows:
            return None
        family = [lines for _, lines in rows]
        labels = [marked(name, shortest_mark(n, family, fold)) for n in range(len(rows))]
        clear = len(set(labels)) == len(labels) and all(r.same == 1 for r, _ in rows)
        answer = await system_card(
            self, f"Trên màn có mục trùng tên '{name[:60]}', AI không chắc mục nào là '{item['label'][:80]}'. "
                  "Bạn muốn mở mục nào?",
            [*labels, BY_HAND] if clear else [BY_HAND, ANY_OF_THEM],
            "Các mục này chỉ khác nhau ở phần AI không đọc chắc được.", state)
        picked = str(answer.get("label") or "")
        if picked == BY_HAND or answer.get("type") == "manual":
            return {"by_user": True}
        if picked == ANY_OF_THEM or answer.get("type") == "auto":
            row = rows[0]
        elif picked in labels:
            row = rows[labels.index(picked)]
        else:
            text = str(answer.get("text") or "").strip()
            if text:
                await self._classify_and_note_user_instruction(text, "card")
            return None
        item["lines"] = row[1]
        self._note_picked_cards([item["label"]])
        if state.indexed_elements is not asked_on:  # read again after the answer: find the card once more (L-269)
            now = [r.index for r, lines in self._rows_named(name, state.indexed_elements)
                   if r.index is not None and lines == row[1]]
            return {"index": now[0]} if len(now) == 1 else None
        return {"index": row[0].index}

    def _tapped_rows(self, name: str, args: Any, listed: Any) -> list[ListRow]:
        els = [e for e in listed or [] if isinstance(e, dict)]
        aimed = self._aimed_indexes(name, args, els)
        w, h = self._screen_size(els)
        rows = [r for r in list_rows(els, w, h) if r.box]
        boxes = [e["bounds"] for e in els if e.get("index") in aimed and e.get("bounds")]
        at = [_card_at(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), [(r.box, r.title) for r in rows], w, h) for b in boxes]
        return [rows[k] for k in at if k is not None]

    def _twin_tap(self, name: str, args: Any, index_elements: Any, state: Any) -> tuple[str | None, str | None]:
        """``(MINE, None)``, ``(OTHER, refusal)`` or ``(None, None)``: a tap on a card that has the picked item's name.
        The name alone let the model open the other branch."""
        cards = getattr(self, "_picked_cards", None)
        if not cards or name not in ("click", "long_press", "click_sequence") or not isinstance(args, dict) \
                or not getattr(self, "user_choice_enabled", False) or getattr(self, "_controlled_try", False) \
                or not self._current_user_choice_mode()[0]:
            return None, None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        els = [e for e in listed or [] if isinstance(e, dict)]
        fold = self._label_fold
        mine = False
        for row in self._tapped_rows(name, args, els):
            card = next((cards[k] for x in (row.title, *row.lines) if (k := text_key(fold(x))) in cards), None)
            if card is None:
                continue
            member, how = which_card(without_name(row.lines, card["name"], fold), card["family"], fold)
            if member == 0:
                mine = True
                continue
            counts = getattr(self, "_twin_refusals", None)
            if not isinstance(counts, dict):
                counts = self._twin_refusals = {}
            key = (fold(card["label"]), OTHER if member else UNCLEAR)
            counts[key] = counts.get(key, 0) + 1
            if not member and counts[key] > _UNCLEAR_REFUSALS:
                continue
            self._last_guard_event = {"guard": "twin_item_tap", "target": row.index, "user_pick": card["label"],
                                      "why": how, "count": counts[key]}
            if not member:
                return OTHER, (
                    f"Tap not sent: several items are named '{card['name']}' and the user chose '{card['label']}'. This "
                    "card does not show which one it is. Scroll a little until the whole card is visible, then tap it.")
            if counts[key] >= CONTRARY_TAPS_BEFORE_REASK:
                counts[key] = 0
                items = self._list_labels() or [card["label"]]
                self._pick_escape_request = {
                    "items": items, "matched": card["label"], "list_key": frozenset(fold(i) for i in items),
                    "reason": f"Bạn đã chọn '{card['label'][:60]}' nhưng AI vẫn định bấm mục khác cùng tên. "
                              "Bạn muốn mục nào?"}
            return OTHER, (
                f"Tap not sent: the user chose '{card['label']}'. This card has the same name but is another item. Find "
                f"the card named '{card['name']}' that shows: {'; '.join(card['family'][0][:4]) or 'no other line'}. "
                "Do not ask again.")
        return (MINE if mine else None), None
