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

"""Which list on screen the user must choose from, decided by one short question of its own (L-254).

Run 65d68f1e: the refusal told the busy main model to ask the user "unless the goal already names this item (then send
the tap again)"; it sent the tap again and chose the shop itself, then a wrong dish through a "+" whose name was below
the edge. Now the reader finds the list, a separate question says what the list is for, and the system shows the card.
Without an answer the user is asked: a tap is never let through because it was repeated.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.goal_pick import listed_entries, verified_pick
from artemis.agents.flash.item_choice_guard import (
    add_control_item, addable_items, is_nameless_add, nameless_add_photo)
from artemis.agents.flash.svg_choice import _letters, _text, alike_looks
from artemis.agents.flash.twin_items import same_item
from artemis.agents.flash.user_rules import unpack_note
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_PROBE_SWIPES = 2
_NAMELESS_REFUSALS = 2
_TAP_REFUSED = "Tap not sent: "

LIST_PURPOSE_PROMPT = """A phone agent is about to open or add one entry of a list on the screen. Decide whether its user has to choose the entry.

USER'S GOAL: {goal}
USER'S LATER INSTRUCTIONS: {notes}

TEXT ON THE SCREEN, top to bottom:
{screen}

LIST FOUND BY THE SCREEN READER (it can contain rows that are no entries):
{items}

1. "purpose":
   - "choose": the entries are what the goal is about at this step: results of the search the goal asked for, or the products of the shop the user wants something from.
   - "passing": the entries are only on the way: suggestions on a home page before the search, app sections, menus, settings, advertising.
   If you are not sure, answer "choose".
2. "entry": the number of the one entry that the goal or a later instruction decides, by its full name or by a rule that picks one (the cheapest, the nearest, the first); 0 when the user still has to choose. A brand, a kind of product or search words do not decide, also when only one entry matches them. When "entry" is not 0, also give:
   - "by": "name" or "rule".
   - "quote": the exact words of the goal or the instruction that decide it.
   - "among": for a rule, the numbers of the entries it compares (the nearest shop of a brand: only the shops of that brand).
   - "proof": for a rule, the letter in [] of the line of that entry that shows it, else "".
   - "extreme": for a rule on a number "min" or "max", for a position in the list "first" or "last", else "".
3. "not_items": numbers of the rows that are no entries of the list: the page's own title, a delivery or filter control, a section heading, a button. Keep every real entry, also one that fits the goal less and a product sold as an offer. If you are not sure, leave the number out.
4. "ask_now": true when the goal cannot be finished without taking one of these entries, and the user can be shown this list right now to choose it. false when the goal is finished by knowing what the entries are (to see, read, list, count, compare or report them): nothing is taken then; when it names or describes one particular entry that is not in this list yet, or needs more of the list, so the agent has to scroll or search first; or when a step the goal asks for comes before the choice (a search, a filter, a sorting).

Return ONLY one JSON object: {{"purpose": "choose" | "passing", "entry": <number>, "by": "name" | "rule" | "", "quote": "<words>", "among": [<numbers>], "proof": "<letter>", "extreme": "min" | "max" | "first" | "last" | "", "not_items": [<numbers>], "ask_now": true | false}}"""


SAYS_WHICH_PROMPT = """A list is open on a phone and its user says: "{quote}"

Do these words by themselves say WHICH entry to take, by its place in the list or by a property the entries can be compared on? Words that only say to go on, to add or to buy something, or that name a kind of thing, do not.

Return ONLY one JSON object: {{"says_which": true | false}}"""


ROW_NAME_PROMPT = """A screen reader found the rows of a list on a phone screen, but it is not sure what each line of a row is. The user will see the name of every entry with the few facts that help to choose it.

SURE NAMES OF THIS LIST:
{names}

EXAMPLE
Row 1:
  1. New
  2. (Hot) Green tea (L)
  3. Fresh leaves picked by hand, with a light smell of flowers
  4. 25.000
  5. 4.8 (120)
Answer: {{"names": {{"1": 2}}, "facts": {{"1": [4, 5]}}}}

ROWS:
{rows}

For each row give:
- "names": the number of the line that is the name (title), what a person would call the entry. A description under the name, a delivery fee, a rating, a price, a badge, a distance or an opening time is not. 0 when the name is scrolled out of view and no line is the name. Leave out a row you are not sure about.
- "facts": the numbers of the lines with its price, rating, delivery fee, time or distance. Not the description, not a badge.
Return ONLY one JSON object: {{"names": {{"<row number>": <line number>}}, "facts": {{"<row number>": [<line numbers>]}}}}"""


def _samples(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row for each way the rows are set, the one with the most lines; a row of unknown type stands for itself."""
    groups: list[list[dict[str, Any]]] = []
    for it in rows:
        look = it["looks"].get(it["title"])
        group = next((g for g in groups if alike_looks(look, g[0]["looks"].get(g[0]["title"]))), None)
        groups.append([it]) if group is None else group.append(it)
    return [max(g, key=lambda it: len(it["lines"])) for g in groups]


def _set_like(it: dict[str, Any], look: Any) -> list[str]:
    return [x for x in (it["title"], *it["lines"]) if alike_looks(it["looks"].get(x), look)]


def _same_list(a: set[str], b: Any) -> bool:
    """Two readings of one list share most of the shorter one; two lists can share an item (L-347)."""
    return len(a & b) >= max(2, min(len(a), len(b)) / 2)


class ListChoiceMixin:
    """Turns the tap that would choose an entry for the user into the pick card."""

    async def _settle_doubtful_rows(self) -> None:
        """Asked before a card is shown, for the rows the type on the screen did not settle: what the lines of one
        sample are. The rows set like it follow; those it does not settle are asked about together. Without an answer they
        stay: a junk row is better than a lost entry."""
        fold = self._label_fold
        dropped = getattr(self, "_not_list_items", None) or set()
        for sampled in (True, False):
            listed = [it for it in getattr(getattr(self, "_list_memory", None), "items", None) or []
                      if it["label"] and fold(it["label"]) not in dropped]
            open_rows = [it for it in listed if it.get("open")]
            if not open_rows:
                return
            samples = _samples(open_rows) if sampled else open_rows
            names = [it["label"] for it in listed if not it.get("open")]
            if not await self._ask_row_lines(samples, open_rows if sampled else [], names):
                break
        for it in getattr(getattr(self, "_list_memory", None), "items", None) or []:
            it["open"] = False

    async def _ask_row_lines(self, samples: list[dict[str, Any]], open_rows: list[dict[str, Any]], names: list[str]) -> bool:
        """``False``: the model did not answer."""
        lines = [[it["title"], *it["lines"]][:8] for it in samples]
        shown = [f"Row {n}:\n" + "\n".join(f"  {k}. {line[:80]}" for k, line in enumerate(row, 1))
                 for n, row in enumerate(lines, 1)]
        data = await self._ask_pick_model(ROW_NAME_PROMPT.format(
            names="\n".join(f"- {n}" for n in names[:20]) or "- (none)", rows="\n".join(shown)))
        found, facts = ((data or {}).get(k) if isinstance((data or {}).get(k), dict) else {} for k in ("names", "facts"))
        for n, (it, row) in enumerate(zip(samples, lines), 1):
            line = found.get(str(n))
            if type(line) is not int or not 0 <= line <= len(row):
                it["open"] = False
                continue
            told = facts.get(str(n))
            hidden = [x for k, x in enumerate(row, 1) if k not in (line, *told)] if isinstance(told, list) else []
            name = row[line - 1] if line else None
            look = it["looks"].get(name)
            twins = [o for o in open_rows if o is not it and alike_looks(o["looks"].get(o["title"]), it["looks"].get(it["title"]))]
            self._settle_row(it, name, hidden)
            if name is None or len(_set_like(it, look)) != 1:
                continue  # its type does not single the name out: the others are asked about
            shown_looks = [it["looks"].get(x) for x in row if x not in hidden]
            hidden_looks = [k for x in hidden if (k := it["looks"].get(x)) and not any(alike_looks(k, s) for s in shown_looks)]
            for other in twins:
                if len(same := _set_like(other, look)) == 1:
                    self._settle_row(other, same[0], [x for k in hidden_looks for x in _set_like(other, k)])
        return data is not None

    def _settle_row(self, it: dict[str, Any], name: str | None, hidden: list[str]) -> None:
        fold = self._label_fold
        wrong = getattr(self, "_wrong_titles", None)
        if not isinstance(wrong, set):
            wrong = self._wrong_titles = set()
        if name != it["title"]:
            wrong |= {fold(it["label"]), fold(it["title"])}
        it["hidden"] |= set(hidden)
        self._list_memory.settle(it, name, fold)

    async def _judge_list(self, items: list[str], elements: Any) -> str:
        """``ask``, ``decided`` (``_goal_pick`` is the item) or ``passing``; asked once per list and per user
        instruction, and again when a list the goal decided shows new items: one of them may fit better."""
        fold = self._label_fold
        not_items = getattr(self, "_not_list_items", None)
        if not isinstance(not_items, set):
            not_items = self._not_list_items = set()
        items = [i for i in self._without_page_titles(items, self._rows_on(elements)) if fold(i) not in not_items]
        folds = {fold(i) for i in items}
        if not folds:
            return "passing"
        notes = [str(n) for n in getattr(getattr(self, "user_rules", None), "notes", None) or []]
        judged = getattr(self, "_judged_lists", None)
        if not isinstance(judged, list):
            judged = self._judged_lists = []
        self._goal_pick, self._list_ask_now = None, False
        for known, note_count, decision, pick, ask_now in reversed(judged):
            if note_count == len(notes) and len(known & folds) * 2 >= len(folds) and not (pick and folds - known):
                known |= folds  # the same list, scrolled
                self._goal_pick, self._list_ask_now = pick, ask_now
                return decision
        shown = [_text(e)[:80] for e in elements or [] if isinstance(e, dict) and _letters(_text(e)) >= 2]
        entries = self._list_entries(items[:40])
        data = await self._ask_pick_model(LIST_PURPOSE_PROMPT.format(
            goal=str(getattr(self, "goal", "") or "")[:600], notes="; ".join(notes[-5:]) or "(none)",
            screen="\n".join(shown[:60]), items=listed_entries(entries)))
        if not data or data.get("purpose") not in ("choose", "passing"):
            return "ask"
        # cards with a "+" of their own put things in a cart: never a list to pass by (the model wavers there)
        by_the_way = data["purpose"] == "passing" and not addable_items(elements, *self._screen_size(elements))
        pick = None if by_the_way else verified_pick(
            data, entries, [str(getattr(self, "goal", "") or ""), *(unpack_note(n)[1] for n in notes)], fold)
        if pick is not None and data.get("by") == "rule" and not await self._says_which(pick.quote):
            pick = None
        decision = "passing" if by_the_way else "decided" if pick else "ask"
        rows = data.get("not_items") if isinstance(data.get("not_items"), list) else []
        if decision != "passing":
            dropped = {fold(items[n - 1]) for n in rows if type(n) is int and 1 <= n <= len(items)}
            if dropped != folds:  # a list with no entry at all is a misreading
                not_items |= dropped
        self._goal_pick = pick
        self._list_ask_now = decision == "ask" and data["purpose"] == "choose" and data.get("ask_now") is True
        judged.append((folds, len(notes), decision, pick, self._list_ask_now))
        logger.info(f"List of {len(items)}: {decision} {pick or ''}, entry {data.get('entry')}, not items: {rows}")
        return decision

    async def _says_which(self, quote: str) -> bool:
        """The words alone tell a place or a property. The question about the list reads "go on" as the first entry
        when an entry is all it can answer (run d666eea5, L-265). No answer: the user chooses."""
        known = getattr(self, "_quotes_that_choose", None)
        if not isinstance(known, dict):
            known = self._quotes_that_choose = {}
        if quote not in known:
            data = await self._ask_pick_model(SAYS_WHICH_PROMPT.format(quote=quote[:200]))
            if not data:
                return False
            known[quote] = data.get("says_which") is True
        return known[quote]

    async def _ask_for_item(self, items: list[str], matched: str, reason: str, state: Any) -> str:
        self._pick_escape_request = {
            "items": items, "matched": matched, "reason": reason,
            "list_key": frozenset(self._label_fold(i) for i in items),
        }
        return await self._open_pick_escape_card(state)

    async def _look_between_turns(self, state: Any, notices: list[str]) -> tuple[Any, Any] | None:
        """What the new screen holds, before the model sees it. The newer reading when the screen was read again."""
        self._see_screen(state)
        fresh = None
        if await self._settle_permission_dialogs(state, notices):
            fresh = self._screen_as_left(state, None, None)
            if not all(fresh):
                fresh = await self._reobserve_after_resume(state)
            self._see_screen(state)
        if note := await self._settle_panel_on_sight(state):
            notices.append(note)
            fresh = self._screen_as_left(state, None, None)
            if not all(fresh):
                fresh = await self._reobserve_after_resume(state)
            self._see_screen(state)
        if note := await self._ask_list_on_sight(state):
            notices.append(note)
            opened, self._pick_escape_applied = getattr(self, "_pick_escape_applied", None), None
            fresh = (opened.get("screenshot_bytes"), opened.get("ui_elements_text")) if isinstance(opened, dict) else ()
            if not all(fresh) or not fresh:
                fresh = await self._reobserve_after_resume(state)  # the user took their time
            self._see_screen(state)
        self._add_comparable_items_hint(state, notices)
        return fresh

    def _list_is_left_to_ai(self, items: Any) -> bool:
        """The user answered "let the AI choose" for this list; what a scroll added belongs to it (L-343)."""
        fold = self._label_fold
        here, known = {fold(i) for i in items}, {fold(i) for i in self._list_labels()}
        if _same_list(here, known):
            here |= known
        return any(_same_list(here, key) for key in getattr(self, "_pick_escape_screens", None) or ())

    def _left_to_ai(self, options: Any) -> str | None:
        """Said once per list: the model asks what the user left to it. Sent again, the card opens."""
        names = [str(o.get("label") or "") for o in options or [] if isinstance(o, dict)] if isinstance(options, list) else []
        if not self._list_is_left_to_ai([n for n in names if n]):
            return None
        told, count = getattr(self, "_told_left_to_ai", 0), len(self._pick_escape_screens)
        if told >= count:
            return None
        self._told_left_to_ai = count
        return ("Not asked again: for this list the user already answered that you choose (the user lets you choose here). "
                "Pick the item that best fits the goal, say why in one line, and open it.")

    def _seen_before(self, folds: set[str]) -> bool:
        """This list was looked at already; what a scroll added belongs to it."""
        lists = getattr(self, "_sighted_lists", None)
        if not isinstance(lists, list):
            lists = self._sighted_lists = []
        known = next((k for k in lists if len(k & folds) * 2 >= len(folds)), None)
        if known is None:
            lists.append(set(folds))
            return False
        known |= folds
        return True

    def _chosen_from(self, items: set[str]) -> bool:
        """The user decided an item of this list. A pick opened from a list that shares nothing with this one was
        made there, also when an item here has the same name (L-265)."""
        def made_elsewhere(item: str) -> bool:
            origins = [others for label, others in getattr(self, "_opened_items", None) or []
                       if others and self._pick_matches(label, item)]
            return bool(origins) and not self._goal_names_only(item) and not any(
                same_item(o, i, self._label_fold) for others in origins for o in others for i in items)

        return any(self._item_is_users(i) and not made_elsewhere(i) for i in items)

    async def _ask_list_on_sight(self, state: Any) -> str | None:
        """Products with their own "+" are on screen and the choice is the user's: the card comes now, whatever the
        model would do next (L-265). Once per list; a list the user only wants to read is left alone."""
        els = getattr(state, "indexed_elements", None)
        if not isinstance(els, list) or not getattr(self, "user_choice_enabled", False) \
                or getattr(self, "_controlled_try", False) or getattr(self, "_item_added", False):
            return None
        items = addable_items(els, *self._screen_size(els))
        if len(items) < 2 or not self._current_user_choice_mode()[0]:
            return None
        known = self._list_labels() or items
        if self._seen_before({self._label_fold(i) for i in known}) or self._chosen_from({*known, *items}):
            return None
        if await self._judge_list(known, els) != "ask" or not self._list_ask_now:
            return None
        items = [i for i in self._list_labels() or items if self._label_fold(i) not in self._not_list_items]
        if len(items) < 2:
            return None
        logger.info(f"List of {len(items)} on screen: the user is asked before the next turn")
        self._pick_escape_applied = None
        note = await self._ask_for_item(items, "", "Màn này có nhiều món và bạn chưa chọn món nào.", state)
        return "The system showed the user the list on screen. " + note.removeprefix(_TAP_REFUSED)

    async def _ask_unchosen_list(self, state: Any) -> str | None:
        """The run stopped short on a list of items nobody chose from: the list is the question, not whether to go
        on (run d666eea5, L-261)."""
        els = getattr(state, "indexed_elements", None)
        items = addable_items(els, *self._screen_size(els)) if isinstance(els, list) else []
        if len(items) < 2 or not self._current_user_choice_mode()[0] or getattr(self, "_item_added", False):
            return None
        known = self._list_labels() or items
        if self._chosen_from({*known, *items}):
            return None
        if await self._judge_list(known, els) != "ask":
            return None
        items = [i for i in self._list_labels() or items if self._label_fold(i) not in self._not_list_items]
        if not items:
            return None
        note = await self._ask_for_item(items, "", "AI định báo xong mà chưa có món nào được chọn.", state)
        self._pick_escape_applied = None
        self._stop_point_tapped = True  # the next turn needs a new look
        return "Not finished yet: no item was chosen. " + note.removeprefix(_TAP_REFUSED)

    def _list_memory_has(self, name: str) -> bool:
        memory = getattr(self, "_list_memory", None)
        return memory is not None and bool(memory.family(name, self._label_fold))

    async def _unasked_item_tap(self, name: str, args: Any, index_elements: Any, state: Any) -> str | None:
        """The tap opens an entry of a list on screen that the user was not asked about."""
        self._last_guard_event = None
        verdict, refusal = self._twin_tap(name, args, index_elements, state)
        if verdict:
            return await self._open_pick_escape_card(state) if self._pick_escape_request else refusal
        note = self._unasked_comparable_item_tap(name, args, index_elements, state)
        if note is None:
            return None
        event = self._last_guard_event or {}
        if event.get("reason") == "contrary_to_user_pick":
            return await self._open_pick_escape_card(state) if self._pick_escape_request else note
        matched = str(event.get("matched_item") or "")
        items = list(getattr(self, "_pending_comparable_pick", None) or [matched])
        if self._picked_item(matched) is not None or self._list_memory_has(matched):
            items = self._list_labels()
        if self._item_is_users(matched):
            self._last_guard_event = None
            return None
        if offer := await self._offer_panel_note(index_elements, state):
            return offer
        decision = await self._judge_list(items, index_elements)
        if decision == "decided":
            return await self._hold_to_goal_pick(name, args, index_elements, matched, state)
        if decision != "ask" or self._label_fold(matched) in self._not_list_items:
            self._last_guard_event = None
            return None
        items = [i for i in items if self._label_fold(i) not in self._not_list_items]
        return await self._ask_for_item(items, matched, f"AI định bấm '{matched[:60]}' mà chưa hỏi bạn.", state)

    def _nameless_photo_target(self, name: str, args: Any, listed: Any, w: int, h: int) -> dict[str, Any] | None:
        if not isinstance(args, dict) or not getattr(self, "user_choice_enabled", False) \
                or getattr(self, "_controlled_try", False) or not self._current_user_choice_mode()[0]:
            return None
        aimed = self._aimed_indexes(name, args, listed)
        return next((e for e in listed if isinstance(e, dict) and e.get("index") in aimed
                     and nameless_add_photo(e, listed, w, h)), None)

    async def _unasked_add_tap(self, name: str, args: Any, index_elements: Any, state: Any) -> str | None:
        """The tap adds an item of a card (its "+") that the user was not asked about."""
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if name not in ("click", "long_press", "click_sequence") or not isinstance(listed, list):
            return None
        verdict, refusal = self._twin_tap(name, args, index_elements, state)
        if verdict:
            return await self._open_pick_escape_card(state) if self._pick_escape_request else refusal
        w, h = self._screen_size(listed)
        target = self._choice_tap_target(name, args, listed) or self._nameless_photo_target(name, args, listed, w, h)
        if target is None:
            return None
        item = add_control_item(target, listed, w, h)
        if not item and not is_nameless_add(target, listed, w, h) and not nameless_add_photo(target, listed, w, h):
            return None
        if item and self._item_is_users(item):
            return None
        self._last_guard_event = {"guard": "unasked_add_tap", "target": target.get("index"), "matched_item": item}
        known = self._list_labels() or addable_items(listed, w, h)
        settled = (await self._judge_list(known, listed) if known else "ask") == "decided"
        if settled:
            held = await self._hold_to_goal_pick(name, args, listed, item or "", state)
            if held or item:
                return held
        if not item and (settled or any(self._item_is_users(i) for i in known)):
            count = self._nameless_add_refusals = getattr(self, "_nameless_add_refusals", 0) + 1
            if count > _NAMELESS_REFUSALS:
                self._last_guard_event = None
                return None  # the name is not readable even after scrolling
            return (
                "Tap not sent: the name of the item here is not on the screen, so it may be another item. "
                "Scroll a little until the whole card with its name is visible, then tap the right item."
            )
        items = await self._probe_list(state, "unasked_add", _PROBE_SWIPES) or known
        if not items:
            return "Tap not sent: the name of the item here is not readable. Scroll until it is, then ask the user."
        what = f"AI định thêm '{item[:60]}' mà chưa hỏi bạn." if item else "AI định thêm một món chưa đọc được tên."
        return await self._ask_for_item(items, item or "", what, state)

    async def _fill_pick_args(self, args: Any, elements: Any) -> Any:
        """The model's pick card before it is checked: rows that are no items leave the list, and a card with one
        option gets the others (it was refused, and the model then chose by itself)."""
        if not isinstance(args, dict) or args.get("kind") != "pick_item" or not isinstance(args.get("options"), list):
            return args
        from artemis.agents.flash.list_memory import complete_options

        given = [o for o in args["options"] if isinstance(o, dict) and o.get("label")]
        labels = self._list_labels()
        if not given or len(complete_options(given, labels, self._label_fold)) <= len(given):
            return args
        await self._judge_list(labels, elements)
        if len(given) >= 2:
            return args  # the card completes these itself, after the check
        rest = [o for o in complete_options(given, self._list_labels(), self._label_fold) if o not in given
                and o.get("label") != given[0]["label"]]
        return {**args, "options": [*given, *({"label": o["label"]} for o in rest)]}
