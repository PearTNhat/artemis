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

"""Every item of the list seen while scrolling, and the way back to it (L-249).

Run a082a63b: three shops on screen, two on the card; four swipes later the card had only the last screen; the shop
the user then named was three screens up and nobody scrolled back.

The memory belongs to one list: a tap, typing, Back or another app starts a new one. It is filled from observations
the run makes anyway.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.form_applier import extract_swipe_coords, finger_px, record_internal_step
from artemis.agents.flash.pick_applier import resolve_pick_tap_target
from artemis.agents.flash.scroll_picture import PageTrack
from artemis.agents.flash.list_cards import cut_names, style_across
from artemis.agents.flash.svg_choice import (
    ListRow, _text, list_rows, read_text_cards, rows_of_cards, rows_with_lines)
from artemis.agents.flash.scroll_anchor import same_scroll_position, scroll_shift
from artemis.agents.flash.twin_items import (
    SILENT, UNCLEAR, is_mark, marked, same_card, same_item, same_lines, shortest_mark, telling_lines, which_card,
    within, without_name)
from artemis.agents.flash.twin_items import text_key as _key
from artemis.clients.screen_client_factory import DeviceOfflineError
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

MORE_LABEL = "Xem thêm lựa chọn"
_MAX_ITEMS = 60
_MAX_BACK_SWIPES = 25
_MORE_SWIPES = 4  # screens read for one "show more"
_ENOUGH_NEW = 4
_MAX_OPENED = 8
_BACK_SPAN = 225  # half a held drag
_REST_SPAN = 150  # room for the rest of a name and its price
_MAX_UNREAD = 4
_MAX_FACT, _MAX_WORDS = 60, 30  # a longer line of a card is a description
MOVED, END, FAILED, LEFT = "moved", "end", "failed", "left"


def _has_peer(row: ListRow, rows: list[ListRow]) -> bool:
    """Another card of the same size is on the screen."""
    if not row.box:
        return False
    w, h = row.box[2] - row.box[0], row.box[3] - row.box[1]
    return any(o is not row and o.box and abs(o.box[2] - o.box[0] - w) <= 0.05 * w
               and abs(o.box[3] - o.box[1] - h) <= 0.05 * h for o in rows)


class ListMemory:
    """``items``: ``name``, ``label`` (what the card shows; ``None``: a row without a name), ``mark`` (the lines the
    label adds to the name), ``title`` (the line it was read by), ``lines``, ``page``, ``open`` (the name is still to be
    asked), ``seen`` (the screens it was on), ``same`` (cards that read exactly like it). A row is known by its card,
    never by the title alone (L-256). ``at``: its place on the page, measured on the pictures: two readings at one place are
    one item, whatever was read there (L-303). ``was``: names a card may have shown for it before. ``hidden``: lines the
    card does not show, ``struck``: old prices, ``tag``: a word the app put before the name, no part of it (L-332)."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.page = 0
        self.screens = 0
        self.ended = False  # the bottom of the list was reached
        self.paged = False  # a scroll turns a whole page: two screens never share an item
        self.full = False  # an item was left out: the card says so instead of offering more
        self.style: Any = None  # the type the names of this list are set in
        self.unread: list[tuple[int, Any, Any]] = []  # screens seen before the style was known
        self.lone: tuple[Any, ...] = ()  # the names on them that may each be the only card
        self.track: PageTrack | None = None

    def follow(self, elements: Any, shot: Any, step: int, height: int, finger: float | None = None) -> tuple[int, float] | None:
        """The place of the screen on the page; ``None`` without a picture."""
        if shot is None or not height:
            self.track = None
            return None
        if self.track is None:
            self.track = PageTrack(elements, shot, height)
        elif self.track.here.els is not elements:
            self.track.follow(elements, shot, "down" if step > 0 else "up" if step < 0 else None, finger)
        return self.here()

    def here(self) -> tuple[int, float] | None:
        return (self.track.here.stretch, self.track.here.y) if self.track is not None and self.track.pictured else None

    def current_label(self, label: str) -> str:
        return next((it["label"] for it in self.items if it["label"] and label in it["was"]), label)

    def _at_place(self, row: ListRow, screen: tuple[int, float] | None, width: int, height: int, taken: set[int]) -> int | None:
        if screen is None or row.spot is None:
            return None
        x, *edges = row.spot
        # the page's header may cover the first line of a name, the edge of the screen its last one
        return next((i for i, it in enumerate(self.items) if i not in taken and it["at"] and it["at"][0] == screen[0]
                     and abs(it["at"][1] - x) <= 0.2 * width
                     and any(abs(a - screen[1] - b) <= 0.012 * height for a, b in zip(it["at"][2:], edges))), None)

    def labels(self) -> list[str]:
        return [it["label"] for it in sorted(self.items, key=lambda it: it["page"]) if it["label"]]

    def find(self, label: str, fold: Any) -> dict[str, Any] | None:
        shown = [it for it in self.items if it["label"]]
        exact = [it for it in shown if _key(fold(it["label"])) == _key(fold(label))]
        hits = exact or [it for it in shown if same_item(it["label"], label, fold)]
        return hits[0] if len(hits) == 1 else None

    def family(self, name: str, fold: Any) -> list[dict[str, Any]]:
        """The items of this name."""
        return [it for it in self.items if it["label"] and _key(fold(it["name"])) == _key(fold(name))]

    def detail(self, it: dict[str, Any], fold: Any) -> str:
        """What else tells the item from the others of its name; an item alone with its name: its price, its rating."""
        family = self.family(it["name"], fold)
        own = [without_name(o["lines"], it["name"], fold) for o in family]
        rest = [x for x in telling_lines(family.index(it), own, fold) if x not in it["mark"]][:3] if it in family else []
        if len(family) < 2 and not it["mark"]:
            facts = [x for x in own[0] if x not in it["hidden"] and _is_fact(x)] if own else []
            rest = [f"giá cũ {x}" if x in it["struck"] else x for x in facts]
        if it["same"] > 1:
            rest.append(f"có {it['same']} mục giống nhau trên màn")
        return " · ".join([*rest, it["tag"]] if it["tag"] else rest)

    def _is_row(self, it: dict[str, Any], row: ListRow, fold: Any, exact: bool) -> bool:
        def alike(name: str) -> bool:
            return _key(fold(name)) == _key(fold(row.title)) if exact else same_item(name, row.title, fold)

        if it["label"] and not it["open"] and alike(it["name"]):
            return len(self.family(it["name"], fold)) < 2
        if not alike(it["title"]) or not (row.doubtful or it["open"]):
            return False
        # a settled row that shows no other line proves nothing about a card that does
        return bool(it["lines"]) == bool(row.lines) and same_card(it["lines"], row.lines, fold) or (
            it["open"] and not (it["lines"] and row.lines))

    def _match_names(self, rows: list[ListRow], taken: set[int], fold: Any) -> set[int]:
        """Rows that share a name with each other or with known twins, matched by their cards. Returns the rows that
        are done: taken, or known but not told apart."""
        done: set[int] = set()
        for key in dict.fromkeys(_key(fold(r.title)) for r in rows):
            group = [n for n, r in enumerate(rows) if _key(fold(r.title)) == key]
            family = [it for it in self.family(rows[group[0]].title, fold) if not it["open"]]
            own = [without_name(it["lines"], it["name"], fold) for it in family]
            if len(family) == 1 and len(group) >= 2:
                cards = [rows[n].lines for n in group]
                at, _ = which_card(own[0], cards, fold)
                if at is None and all(within(own[0], c, fold) for c in cards):
                    at = 0
                if at is not None:
                    self._take(self.items.index(family[0]), rows[group[at]], taken, fold)
                    done.add(group[at])
            for n in group if len(family) >= 2 else ():
                at, how = which_card(rows[n].lines, own, fold)
                if at is None and how == SILENT and not any(within(rows[n].lines, o, fold) for o in own):
                    # a card cut on the screen before shows the rest of its lines now, or a new one
                    grown = [k for k, o in enumerate(own) if within(o, rows[n].lines, fold)
                             and self.items.index(family[k]) not in taken]
                    if len(grown) != 1:
                        continue
                    at = grown[0]
                done.add(n)
                if at is not None and self.items.index(family[at]) not in taken:
                    self._take(self.items.index(family[at]), rows[n], taken, fold)
        return done

    def add_screen(self, rows: list[ListRow | str], fold: Any, screen: tuple[int, float] | None = None,
                   size: tuple[int, int] = (0, 0)) -> None:
        """Two rows on one screen are two items, however alike their names are. ``screen``: its place (``follow``)."""
        rows = [ListRow(r) if isinstance(r, str) else r for r in rows]
        self.screens += 1
        taken: set[int] = set()
        spots = [(screen[0], r.spot[0], *(screen[1] + y for y in r.spot[1:])) if screen and r.spot else None for r in rows]
        placed = set()
        for n, row in enumerate(rows):
            i = self._at_place(row, screen, *size, taken)
            if i is not None:
                self._take(i, row, taken, fold)
                self._read_better(self.items[i], row, spots[n])
                placed.add(n)
        left = [n for n in range(len(rows)) if n not in placed]
        done = {left[k] for k in self._match_names([rows[n] for n in left], taken, fold)} | placed
        left = [n for n in range(len(rows)) if n not in done]
        for exact in (True, False):
            for n in list(left):
                hits = [i for i, it in enumerate(self.items) if i not in taken and self._is_row(it, rows[n], fold, exact)]
                if hits and (exact or len(hits) == 1):
                    self._take(hits[0], rows[n], taken, fold)
                    left.remove(n)
        for n in left:
            row = rows[n]
            if len(self.items) >= _MAX_ITEMS:
                self.full = True
                continue
            self.items.append({"name": row.title, "label": row.title, "mark": (), "title": row.title, "lines": row.lines,
                               "page": self.page, "open": row.doubtful, "seen": set(), "same": row.same,
                               "at": spots[n], "was": set(), "looks": {}, "struck": set(), "hidden": set(), "tag": row.tag})
            self._take(len(self.items) - 1, row, taken, fold)
        self._relabel(fold)

    def _take(self, i: int, row: ListRow, taken: set[int], fold: Any) -> None:
        it = self.items[i]
        taken.add(i)
        it["seen"].add(self.screens)
        it["same"] = max(it["same"], row.same)
        it["looks"].update(row.looks)
        it["struck"] |= row.struck
        it["tag"] = it["tag"] or row.tag
        if len(row.lines) >= len(it["lines"]):
            it["lines"] = row.lines
        if it["label"] and not it["mark"] and len(row.title) > len(it["name"]) and same_item(it["name"], row.title, fold):
            it["name"] = row.title

    def _read_better(self, it: dict[str, Any], row: ListRow, spot: Any) -> None:
        """The longer reading of one card wins: the page's header may have covered the first line of the name."""
        if it["label"] and not it["open"] and len(row.title) > 1.2 * len(it["name"]):
            it["was"].add(it["label"])
            it["name"] = it["title"] = row.title
            it["at"] = spot

    def _relabel(self, fold: Any) -> None:
        """The name, plus the fewest lines that no other item of the name has. A label the user saw stays while it
        still says which item it is."""
        named = [it for it in self.items if it["label"]]
        for it in named:
            family = self.family(it["name"], fold)
            own = [without_name(o["lines"], it["name"], fold) for o in family]
            n = next(k for k, o in enumerate(family) if o is it)
            if len(family) < 2:
                it["mark"] = ()
            elif not (it["mark"] and within(it["mark"], own[n], fold) and is_mark(it["mark"], n, own, fold)):
                it["mark"] = shortest_mark(n, own, fold, [o["lines"] for o in named if o not in family])
            it["label"] = marked(it["name"], it["mark"])

    def settle(self, it: dict[str, Any], name: str | None, fold: Any) -> None:
        """``name`` is the right name of the row, ``None`` when it is not in view. The row stays known either way."""
        it["open"], it["mark"] = False, ()
        others = [o for o in self.items if o is not it and o["label"] and not o["open"] and name
                  and same_item(o["name"], name, fold)]
        it["name"], it["label"] = name or it["title"], name
        twin = others[0] if others and not self._is_another(it, others, fold) else None
        if twin is not None:
            twin["same"] += bool(it["lines"] and it["seen"] & twin["seen"])
            it["label"] = None
        self._relabel(fold)

    def _is_another(self, it: dict[str, Any], others: list[dict[str, Any]], fold: Any) -> bool:
        """Seen next to an item of the same name with other lines; on different screens it is the same item."""
        own = without_name(it["lines"], it["name"], fold)
        lines = [without_name(o["lines"], it["name"], fold) for o in others]
        if any(it["seen"] & o["seen"] for o in others):
            return not any(it["seen"] & o["seen"] and same_lines(own, x, fold) for o, x in zip(others, lines))
        return len(others) >= 2 and which_card(own, lines, fold)[1] == SILENT and not any(within(own, x, fold) for x in lines)


def _is_fact(line: str) -> bool:
    """A price, a rating, a time, a short word on it; a sentence without a number describes the item."""
    return len(line) <= _MAX_FACT and (any(c.isdigit() for c in line) or sum(c.isalpha() for c in line) <= _MAX_WORDS)


def complete_options(options: list[dict[str, Any]], labels: list[str], fold: Any) -> list[dict[str, Any]]:
    """The model's options plus the items of the same list it left out, in list order. Unchanged when fewer than
    half of its options are in the list: the card is then about something else."""
    options = [o for o in options if isinstance(o, dict) and o.get("label")]
    left = list(options)
    hits: dict[int, dict[str, Any]] = {}
    for exact in (True, False):  # an option with the name of one item is not given to another one (L-332)
        for n, label in enumerate(labels):
            hit = None if n in hits else next(
                (o for o in left if (_key(fold(o["label"])) == _key(fold(label)) if exact
                                     else same_item(str(o["label"]), label, fold))), None)
            if hit is not None:
                left.remove(hit)
                hits[n] = hit
    matched = len(hits)
    rows: list[dict[str, Any]] = []
    for n, label in enumerate(labels):
        hit = hits.get(n, {"label": label})
        if sum(same_item(str(hit["label"]), lb, fold) for lb in labels) > 1:
            # its words fit several items: only the name on screen tells them apart, and its index may be the other's
            hit = {k: v for k, v in hit.items() if k != "index"} | {"label": label}
        rows.append(hit)
    if not matched or matched * 2 < len(options):
        return options
    return [{**o, "id": str(i + 1)} for i, o in enumerate([*rows, *left][:_MAX_ITEMS])]


def with_more_option(kind: str, options: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
    if kind != "pick_item" or not options:
        return options, None
    ids = {str(o.get("id")) for o in options}
    mid = next(str(n) for n in range(len(options) + 1, len(options) * 2 + 3) if str(n) not in ids)
    return [*options, {"id": mid, "label": MORE_LABEL}], mid


def without_more_option(answer: dict[str, Any], mid: str | None) -> dict[str, Any]:
    """"Show more" is an instruction, not a pick; next to a real pick it is ignored."""
    if mid is None or answer.get("type") not in ("option", "options"):
        return answer
    ids = [str(i) for i in answer.get("option_ids") or [answer.get("option_id")]]
    if mid not in ids:
        return answer
    if len(ids) == 1:
        return {"choice_id": answer.get("choice_id"), "type": "custom", "text": MORE_LABEL, "more": True}
    keep = [k for k, i in enumerate(ids) if i != mid]
    out = dict(answer)
    for key in ("option_ids", "labels", "details"):
        if isinstance(out.get(key), list):
            out[key] = [out[key][k] for k in keep if k < len(out[key])]
    return out


def _worded(elements: Any) -> set[str]:
    return {t for e in elements or [] if isinstance(e, dict)
            and len(t := _key(str(e.get("text") or "").lower())) >= 4 and _text(e)}


def swipe_outcome(before: Any, after: Any, summary: str, height: int) -> str:
    """``END``: the swipe was sent and the list stood still. ``LEFT``: nothing of the old screen is left. A drag of
    less than half a screen always keeps something, so this is another page and its items are not of this list."""
    if "no visible change" in str(summary or "").lower() or _shown(before) == _shown(after):
        return END
    if not _worded(before) & _worded(after):
        return LEFT
    return END if same_scroll_position(before, after, height) else MOVED


def _shown(elements: Any) -> set[tuple[str, str]]:
    return {(str(e.get("text")), str(e.get("bounds"))) for e in elements or [] if isinstance(e, dict)}


class ListMemoryMixin:
    """Collects the list on screen and scrolls back to an item of it."""

    def _list_labels(self) -> list[str]:
        memory = getattr(self, "_list_memory", None)
        dropped = getattr(self, "_not_list_items", None) or ()
        labels = memory.labels() if isinstance(memory, ListMemory) else []
        return [lb for lb in labels if self._label_fold(lb) not in dropped] if dropped else labels

    def _forget_list(self) -> None:
        self._list_memory = None

    def _note_opened_item(self, label: str) -> None:
        """The item now open and the other entries of the list it came from."""
        others = [n for n in self._list_labels() if not self._pick_matches(label, n)]
        self._opened_items = [*(getattr(self, "_opened_items", None) or []), (label, others)][-_MAX_OPENED:]

    def _without_page_titles(self, names: list[str], rows: list[ListRow]) -> list[str]:
        """``names`` without the title of the page of an opened item: a shop's page shows its own card above its
        products (run 2755d873 opened that card five times, L-259). Next to other entries of its list the item is an
        entry again. A dish may be named like its shop: a card among cards of its size is an entry (L-321)."""
        entries = {r.title for r in rows if _has_peer(r, rows)}
        for label, others in getattr(self, "_opened_items", None) or []:
            if not others or any(same_item(n, o, self._label_fold) for n in names for o in others):
                continue
            title = [n for n in names if n not in entries and self._pick_matches(label, n)]
            if len(title) == 1:
                names = [n for n in names if n != title[0]]
        return names

    def _see_screen(self, state: Any) -> None:
        """Once a turn: what the list and the amount bar show now."""
        elements = getattr(state, "indexed_elements", None)
        self._see_list(elements, shot=getattr(state, "latest_screenshot", None))
        self._track_cart_bar(elements)

    def _rows_on(self, elements: Any) -> list[ListRow]:
        from artemis.agents.flash.item_choice_guard import addable_cards

        w, h = self._screen_size(elements)
        memory = getattr(self, "_list_memory", None)
        style = memory.style if isinstance(memory, ListMemory) else None
        rows = rows_of_cards(read_text_cards(elements, w, h, style).cards) if style else list_rows(elements, w, h)
        for more in rows_with_lines(addable_cards(elements, w, h), elements, w, h):
            if not any(same_item(more.title, r.title, self._label_fold) for r in rows):
                rows = [*rows, more]
        return rows

    def _items_lost(self, before: Any, after: Any) -> bool:
        """Both screens show items and none is on both: a pinned title that stayed proves nothing about them, two
        texts that moved the same way do (a grid of two rows keeps no whole card, L-266)."""
        if scroll_shift(before, after, self._screen_size(before)[1])[1] >= 2:
            return False
        old, new = self._rows_on(before), self._rows_on(after)
        return bool(old and new) and not any(same_item(a.title, b.title, self._label_fold) for a in old for b in new)

    def _see_list(self, elements: Any, step: int = 0, shot: Any = None, place: Any = None) -> None:
        """Add the items on screen. ``step``: +1 after a scroll toward the bottom, -1 toward the top. ``shot``: the
        picture of the screen, ``place``: where it is on the page, when that is known already."""
        if not isinstance(elements, list) or not getattr(self, "user_choice_enabled", False):
            return
        memory = getattr(self, "_list_memory", None)
        if not isinstance(memory, ListMemory):
            memory = ListMemory()
        self._list_memory = memory
        memory.page += step
        size = self._screen_size(elements)
        place = place or memory.follow(elements, shot, step, size[1])
        self._learn_style(memory, elements, place, size)
        self._add_rows(memory, elements, place, size)

    def _learn_style(self, memory: ListMemory, elements: Any, place: Any, size: tuple[int, int]) -> None:
        """The first screen with two cards tells how a name of this list looks. A screen before it may have shown one
        card (a shop over a strip of its dishes): it is read again."""
        if memory.style is not None:
            return
        read = read_text_cards(elements, *size)
        memory.style = read.style if read.cards else style_across(memory.lone, read.lone, size[0])
        memory.lone += read.lone
        if memory.style is None:
            if read.priced:
                memory.unread = [*memory.unread, (memory.page, elements, place)][-_MAX_UNREAD:]
            return
        now = memory.page
        for page, els, at in memory.unread:
            memory.page = page
            self._add_rows(memory, els, at, size)
        memory.page, memory.unread = now, []

    def _add_rows(self, memory: ListMemory, elements: Any, place: Any, size: tuple[int, int]) -> None:
        rows = self._rows_on(elements)
        entries = self._without_page_titles([r.title for r in rows], rows)
        rows = [r for r in rows if r.title in entries]
        page_name = getattr(self, "_latest_pick", None)
        if rows and page_name and not _has_peer(rows[0], rows) and self._pick_matches(page_name, rows[0].title):
            rows = rows[1:]  # the header of the shop the user picked, above its products
        if rows:
            memory.add_screen(rows, self._label_fold, place, size)
            self._note_seen_items([r.title for r in rows])

    def _complete_pick_options(self, options: list[dict[str, Any]]) -> list[dict[str, Any]]:
        labels = self._list_labels()
        if not labels:
            return options
        memory, used, named = self._list_memory, set(), []
        for o in options:
            o = {**o, "label": memory.current_label(str(o.get("label") or ""))}
            twins = memory.family(str(o.get("label") or ""), self._label_fold)
            twins = twins if len(twins) > 1 else []
            free = next((t["label"] for t in twins if t["label"] not in used), None)
            if free:
                used.add(free)
                o = {k: v for k, v in o.items() if k != "index"} | {"label": free}
            if free or not twins:
                named.append(o)
        out = []
        for o in complete_options(named, labels, self._label_fold):
            item = memory.find(o["label"], self._label_fold)
            detail = memory.detail(item, self._label_fold) if item else ""  # the model's own is often one fact (L-323)
            out.append({**o, "detail": detail} if detail else o)
        return out

    def _corrected_options(self, options: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The card after rows got their right name: lines that turned out to be no name leave it (L-256)."""
        fold = self._label_fold
        labels = self._list_labels()
        gone = (getattr(self, "_wrong_titles", None) or set()) - {fold(lb) for lb in labels}
        gone |= getattr(self, "_not_list_items", None) or set()
        left = [o for o in options if fold(o.get("label")) not in gone]
        if left:
            return self._complete_pick_options(left)
        return [{"id": str(n), "label": lb} for n, lb in enumerate(labels, 1)] or options

    async def _list_swipe(self, direction: str, state: Any, tc_id: str, why: str) -> str:
        """One scroll of the list. Only ``MOVED`` adds items. A scroll that kept no item jumped over some: half a
        scroll back, once, reads those; when that shows no item of the old screen either, a page that shares nothing
        with the old one is another page (L-265)."""
        before = list(getattr(state, "indexed_elements", None) or [])
        outcome = await self._plain_swipe(direction, state, tc_id, why=why)
        memory = getattr(self, "_list_memory", None)
        if outcome in (MOVED, LEFT) and not getattr(memory, "paged", False) \
                and self._items_lost(before, getattr(state, "indexed_elements", None)):
            jumped = getattr(state, "indexed_elements", None) or []
            jumped_to = memory.here() if isinstance(memory, ListMemory) else None
            back = await self._plain_swipe("up" if direction == "down" else "down", state, f"{tc_id}_between", _BACK_SPAN,
                                           why="read_skipped")
            now = getattr(state, "indexed_elements", None)
            if back == FAILED:
                return outcome
            if same_scroll_position(before, now, self._screen_size(now or before)[1]):
                if isinstance(memory, ListMemory):
                    memory.paged = True
                outcome = await self._plain_swipe(direction, state, f"{tc_id}_again", why=why)
            elif not self._items_lost(before, now):
                outcome = MOVED
            elif outcome == MOVED:
                self._see_list(jumped, place=jumped_to)
                logger.warning("List scroll: no item of the screen before was found again, some may be missing")
        if outcome == MOVED:
            self._see_list(getattr(state, "indexed_elements", None), 1 if direction == "down" else -1,
                           getattr(state, "latest_screenshot", None))
        return outcome

    async def _plain_swipe(self, direction: str, state: Any, tc_id: str, span: int | None = None, *, why: str) -> str:
        """One scroll without fling, of ``span`` thousandths of the screen at most: ``MOVED``, ``END``, ``FAILED`` or
        ``LEFT``. ``why`` is shown to the user (``REASONS_TO_SCROLL`` in ``system-notice.util.ts``)."""
        from artemis.vision.svg_swipe import HELD_DRAG

        shot = getattr(state, "latest_screenshot", None)
        before = list(getattr(state, "indexed_elements", None) or [])
        self.ctx._form_probe_swipe_override = {**HELD_DRAG, **({"max_span_norm": span} if span else {})}
        try:
            res = await self.executor.execute("swipe", {"direction": direction}, tc_id, state)
        finally:
            self.ctx._form_probe_swipe_override = None
        self._raise_if_device_offline(exec_result=res)
        sent = getattr(res, "status", "") == "success"
        record_internal_step(
            self.ctx, action="swipe",
            args={"direction": direction, "target_description": f"System scroll {direction}", "phase": "system_scroll"},
            coordinates=extract_swipe_coords(res), pre_shot=shot,
            post_shot=getattr(res, "screenshot_bytes", None) or getattr(state, "latest_screenshot", None),
            result_text=str(getattr(res, "text_summary", "") or ""), status="dispatched" if sent else "failed",
            phase="system_scroll", post_ui_tree=getattr(res, "ui_elements_text", None),
            extra={"system_notice": {"kind": "scrolled", "why": why}})
        if not sent:
            return FAILED
        after = getattr(state, "indexed_elements", None)
        memory = getattr(self, "_list_memory", None)
        if isinstance(memory, ListMemory):
            height = self._screen_size(after or before)[1]
            memory.follow(after, getattr(state, "latest_screenshot", None), 1 if direction == "down" else -1, height,
                          finger_px(res, height))
        return swipe_outcome(before, after, getattr(res, "text_summary", ""), self._screen_size(after or before)[1])

    async def _more_of_list(self, state: Any, tc_id: str) -> str:
        """Scroll down until a few new items were read. ``MOVED`` when the card can be shown again."""
        self._see_list(getattr(state, "indexed_elements", None), shot=getattr(state, "latest_screenshot", None))
        memory = self._list_memory
        known = len(memory.items)
        below = max([it["page"] for it in memory.items], default=memory.page) - memory.page
        outcome, still = MOVED, 0
        try:
            for k in range(_MORE_SWIPES + max(0, below)):
                outcome = await self._list_swipe("down", state, f"{tc_id}_more_{k + 1}", "more_items")
                # a list that loads its next part stands still once: only the second time is the end
                still = still + 1 if outcome == END else 0
                if outcome in (FAILED, LEFT) or still == 2 or memory.full or len(memory.items) - known >= _ENOUGH_NEW:
                    break
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"Show more stopped: {exc!r}")
            outcome = FAILED
        if still == 2:
            memory.ended = True
        elif outcome == MOVED and not memory.full:
            await self._finish_cut_cards(state, tc_id)
        # items read before the failure are worth a card; without any the model takes over
        if outcome == LEFT or (outcome == FAILED and len(memory.items) == known):
            return outcome
        return MOVED

    async def _finish_cut_cards(self, state: Any, tc_id: str) -> bool:
        """The last row may stop at the edge of the screen in the middle of its name: a short scroll shows the rest
        before the card opens (L-344). ``True``: the page moved."""
        els = getattr(state, "indexed_elements", None)
        if not els or not cut_names(els, *self._screen_size(els)):
            return False
        try:
            if await self._plain_swipe("down", state, f"{tc_id}_rest", _REST_SPAN, why="more_items") != MOVED:
                return False
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"Rest of the last row not read: {exc!r}")
            return False
        self._see_list(getattr(state, "indexed_elements", None), 1, getattr(state, "latest_screenshot", None))
        return True

    def _without_cut_items(self, options: list[dict[str, Any]], state: Any) -> list[dict[str, Any]]:
        """The card without the items whose name or price is still below the edge: "show more" brings them back whole
        (L-346). An item read whole on another screen stays."""
        els, memory = getattr(state, "indexed_elements", None), getattr(self, "_list_memory", None)
        if not els or not isinstance(memory, ListMemory) or memory.ended:
            return options
        cut = {self._label_fold(t) for t in cut_names(els, *self._screen_size(els))}
        half = {it["label"] for it in memory.items if it["label"] and not it["lines"] and self._label_fold(it["title"]) in cut}
        kept = [o for o in options if o.get("label") not in half]
        return [{**o, "id": str(n)} for n, o in enumerate(kept, 1)] if 2 <= len(kept) < len(options) else options

    async def _ask_from_list(self, show: Any, norm_args: dict[str, Any], state: Any, tc_id: str,
                             screenshot: Any) -> tuple[dict[str, Any], float]:
        """The pick card. "Show more" scrolls and shows it again, without a model turn (L-250)."""
        waited = 0.0
        question = norm_args["question"]
        if await self._finish_cut_cards(state, tc_id):
            # an index belongs to the screen it was read from
            norm_args["options"] = self._complete_pick_options(
                [{k: v for k, v in o.items() if k != "index"} for o in norm_args["options"]])
            screenshot = getattr(state, "latest_screenshot", None) or screenshot
        while True:
            await self._settle_doubtful_rows()
            norm_args["options"] = self._without_cut_items(self._corrected_options(norm_args["options"]), state)
            self._offered_pick_options = [dict(o) for o in norm_args["options"]]
            memory = getattr(self, "_list_memory", None)
            done = isinstance(memory, ListMemory) and (memory.ended or memory.full)
            options, more_id = (norm_args["options"], None) if done else with_more_option("pick_item", norm_args["options"])
            answer, seconds = await show(options, question, screenshot)
            waited += seconds
            answer = without_more_option(answer, more_id)
            if not done and answer.get("type") == "custom" and not answer.get("more"):
                self._pick_text_read = None
                if await self._asks_for_more(str(answer.get("text") or "")):
                    answer = {**answer, "more": True}
            if not answer.get("more"):
                self._note_picked_cards(answer.get("labels") or [answer.get("label")])
                return answer, waited
            known = len(norm_args["options"])
            if await self._more_of_list(state, tc_id) != MOVED:
                return answer, waited
            # an index belongs to the screen it was read from
            kept = [{k: v for k, v in o.items() if k != "index"} for o in norm_args["options"]]
            norm_args["options"] = self._complete_pick_options(kept)
            self._offered_pick_options = [dict(o) for o in norm_args["options"]]
            screenshot = getattr(state, "latest_screenshot", None) or screenshot
            new = len(norm_args["options"]) - known
            memory = self._list_memory
            what = f"thêm {new} mục" if new > 0 else "không thấy mục mới"
            limit = f"; chỉ giữ {_MAX_ITEMS} mục" if memory.full else "; đã hết danh sách" if memory.ended else ""
            question = f"{norm_args['question']} ({what}{limit})"

    async def _probe_list(self, state: Any, tc_id: str, swipes: int = 4) -> list[str]:
        """Look further down the list before the system shows its card."""
        self._see_list(getattr(state, "indexed_elements", None), shot=getattr(state, "latest_screenshot", None))
        try:
            for k in range(swipes):
                if await self._list_swipe("down", state, f"{tc_id}_list_{k + 1}", "read_list") != MOVED:
                    break
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"List probe stopped: {exc!r}")
        return self._list_labels()

    def _pick_index_on_screen(self, label: str, elements: Any) -> int | None:
        """The index of the row to open, ``None`` when the item is not on screen. The exact name wins over a
        similar one: two branches of a shop differ only at the end."""
        els = [e for e in elements or [] if isinstance(e, dict)]
        fold = self._label_fold
        item = self._picked_item(label)
        if item and self._has_twins(item):
            return self._twin_on_screen(item, els)[0]
        exact = [e for e in els if _key(fold(e.get("text"))) == _key(fold(label)) and isinstance(e.get("index"), int)]
        if len(exact) == 1:
            return exact[0]["index"]
        dev = getattr(getattr(self, "ctx", None), "device", None)
        el = resolve_pick_tap_target(label, els, fold_fn=self._pick_match_fold, match_fn=self._pick_matches,
                                     screen_h=int(getattr(dev, "device_height", 0) or 0))
        if not el:
            return None
        own = _key(fold(el.get("text")))
        if own != _key(fold(label)) and any(_key(fold(other)) == own for other in self._list_labels()):
            return None  # that row is another item of the list
        return el.get("index")

    def _has_twins(self, item: dict[str, Any]) -> bool:
        return item["same"] > 1 or len(self._list_memory.family(item["name"], self._label_fold)) > 1

    def _in_list(self, label: str) -> bool:
        memory = getattr(self, "_list_memory", None)
        return isinstance(memory, ListMemory) and memory.find(label, self._label_fold) is not None

    async def _scroll_to_item(self, label: str, state: Any, tc_id: str) -> int | None:
        """Scroll the remembered list until the item is on screen; its index, or ``None`` when it was not found."""
        memory = getattr(self, "_list_memory", None)
        item = memory.find(label, self._label_fold) if isinstance(memory, ListMemory) else None
        if item is None:
            return None
        direction = "up" if item["page"] <= memory.page else "down"
        turned = False
        try:
            for k in range(min(_MAX_BACK_SWIPES, 2 * abs(memory.page - item["page"]) + 8)):
                index = self._pick_index_on_screen(label, getattr(state, "indexed_elements", None))
                if index is not None:
                    return index
                if self._has_twins(item) and self._twin_on_screen(item, state.indexed_elements)[1] == UNCLEAR:
                    return None  # the user is asked about the cards in view
                outcome = await self._list_swipe(direction, state, f"{tc_id}_back_{k + 1}", "find_pick")
                if outcome != MOVED:
                    if turned or outcome != END:
                        return None
                    turned, direction = True, "down" if direction == "up" else "up"
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"Scroll back to '{label}' stopped: {exc!r}")
        return self._pick_index_on_screen(label, getattr(state, "indexed_elements", None))
