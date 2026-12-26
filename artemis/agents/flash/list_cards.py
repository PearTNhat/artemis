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

"""The cards of a list, found by how their text is set (L-303).

Every card of a list repeats one layout: a name in the same type and colour, a price or a rating next to it. Pictures
are no base for this: a product photo is read in pieces, carries words of its own, and is missing on many cards. The
colours tell a name from a tag on the same line ("Mall"), from words printed on a photo and from an old price.
"""

from __future__ import annotations

import re
from typing import Any, NamedTuple

# a price, a rating or a count: "28.000", "4.7 (307)", "$9.99", "10k+", "36%"
_FIGURE = re.compile(r"^\W*[₫$€£¥đ]?\s?(?:\d{1,3}(?:[.,]\d{3})+\d?|\d+[.,]\d{1,2}|\d+(?:[.,]\d+)?\s?(?=[kK]\b|%|[₫$€£¥đ]))(?![.,:]?\d)")
_GAP = 0.022  # the widest space between two lines of one card, of the screen height
_PRICE_GAP = 0.075  # to its price: a line of the name between them may not be readable (L-344)
_UNREAD = "(unread text)"
_WORDS = 10  # letters that make a line starting with a number ("6.0 LED display") a line of a name
_MAX_TAG = 12
_PAPER = 10  # a colour further from the page is a tag, a button or a photo
Box = tuple[int, int, int, int]


class NameStyle(NamedTuple):
    bold: bool
    line_h: float
    ink: tuple[int, int, int]
    left: int
    sides: frozenset[str]  # where the price stands


class TextCard(NamedTuple):
    title: str
    lines: tuple[str, ...]
    index: int | None
    box: Box  # its picture, or the place where the picture is
    name_box: Box
    area: Box  # picture, name and lines
    struck: frozenset[str] = frozenset()  # lines crossed out
    tag: str = ""  # a short word the app put before the name, no part of it


class CardsRead(NamedTuple):
    cards: list[TextCard]
    style: NameStyle | None = None
    priced: bool = False  # names with a price or a rating are on screen, a list or not
    lone: tuple[_Row, ...] = ()  # names that may each be the only card on screen


def card_holding(point: tuple[float, float], cards: list[TextCard]) -> TextCard | None:
    x, y = point
    return next((c for c in cards if c.area[0] <= x <= c.area[2] and c.area[1] <= y <= c.area[3]), None)


class _Row(NamedTuple):
    """One line of print: what is written after the tags and icons at its start."""

    text: str
    box: Box  # with the tags
    ink: tuple[int, int, int]
    paper: tuple[int, int, int]
    line_h: float
    bold: bool
    index: int | None
    left: int  # where the words begin
    on_page: bool  # printed on the paper of the page, not on a button or a photo
    struck: bool = False
    tag: str = ""


def _rgb(c: Any) -> tuple[int, int, int]:
    return tuple(int(str(c)[k:k + 2], 16) for k in (1, 3, 5))  # type: ignore[return-value]


def _far(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def _letters(s: str) -> int:
    return sum(ch.isalpha() for ch in s)


def is_figure(s: str) -> bool:
    return bool(_FIGURE.match(s)) or (any(c.isdigit() for c in s) and _letters(s) * 2 < sum(c.isdigit() for c in s))


def _inside(b: Box, o: Box) -> bool:
    x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return o[0] <= x <= o[2] and o[1] <= y <= o[3] and (o[3] - o[1]) > 1.5 * (b[3] - b[1])


def _on_line(a: Box, b: Box) -> bool:
    return min(a[3], b[3]) - max(a[1], b[1]) > 0.5 * min(a[3] - a[1], b[3] - b[1])


def _rows(elements: list[dict[str, Any]], w: int) -> list[_Row]:
    marks: list[tuple[Box, dict[str, Any], bool]] = []  # (box, element, it is a tag or an icon)
    papers: dict[tuple[int, int, int], int] = {}
    for e in elements:
        if e.get("ink") and e.get("paper"):
            p = _rgb(e["paper"])
            papers[p] = papers.get(p, 0) + 1
    if not papers:
        return []
    page = max(papers, key=lambda p: sum(n for q, n in papers.items() if _far(p, q) <= 6))
    for e in elements:
        b = tuple(e.get("bounds") or ())
        if len(b) != 4 or e.get("pinned_bar"):
            continue
        if e.get("ink") and e.get("paper"):
            marks.append((b, e, _far(_rgb(e["paper"]), page) > _PAPER))
        elif e.get("data_kind") in ("icon", "badge", "tile", "block") and b[3] - b[1] <= 0.06 * w:
            marks.append((b, e, True))
    words = sorted((m for m in marks if not m[2]), key=lambda m: (m[0][1], m[0][0]))
    # a word read once more inside the block of its name
    words = [m for m in words if not any(o is not m and _inside(m[0], o[0]) for o in words)]
    out, used, taken = [], set(), set()
    for n, (b, e, _) in enumerate(words):
        if n in used:
            continue
        line, right, text, last = b, b[2], str(e.get("text") or ""), b
        lh = float(e.get("line_h") or b[3] - b[1])
        ink = _rgb(e["ink"])
        for k in range(len(words)) if b[3] - b[1] <= 1.6 * lh else ():
            c, o, _ = words[k]
            if k <= n or k in used or not _on_line(last, c) or not 0 <= c[0] - right <= 0.8 * lh:
                continue
            if _far(_rgb(o["ink"]), ink) > 60 or is_figure(text) != is_figure(str(o.get("text") or "")):
                continue
            text, right, last = f"{text} {o.get('text') or ''}", c[2], c
            line = (line[0], min(line[1], c[1]), c[2], max(line[3], c[3]))
            used.add(k)
        first = (b[0], b[1], b[2], int(b[1] + lh))
        start, before = b[0], []
        for c, o, tag in sorted(marks, key=lambda m: -m[0][0]):
            if tag and _on_line(first, c) and -0.3 * lh <= start - c[2] <= 1.1 * lh and c[0] < start and c[3] - c[1] <= 1.7 * lh:
                start = c[0]
                taken.add(id(o))
                before.append(str(o.get("text") or "").strip() if o.get("data_kind") != "icon" else "")
        text = text.strip()
        row = _Row(text, (start, line[1], line[2], line[3]), ink, _rgb(e["paper"]), lh, bool(e.get("bold")), e.get("index"),
                   b[0], _far(_rgb(e["paper"]), page) <= _PAPER, "strikethrough" in str(e.get("data_state") or "").split(),
                   next((t for t in before if _letters(t) >= 2 and len(t) <= _MAX_TAG), ""))
        out.extend(_price_apart(row))
    for b, e, tag in marks:
        if tag and e.get("ink") and id(e) not in taken:
            out.append(_Row(str(e.get("text") or ""), b, _rgb(e["ink"]), _rgb(e["paper"]), float(e.get("line_h") or b[3] - b[1]),
                            bool(e.get("bold")), e.get("index"), b[0], False))
    return out


def _price_apart(r: _Row) -> list[_Row]:
    """A price read as one block with the name under it."""
    m = _FIGURE.match(r.text)
    if not m or r.box[3] - r.box[1] < 1.6 * r.line_h or _letters(r.text[m.end():]) < 4:
        return [r]
    cut = int(r.box[1] + r.line_h)
    return [r._replace(text=m.group().strip(), box=(*r.box[:3], cut)),
            r._replace(text=r.text[m.end():].strip(), box=(r.box[0], cut, *r.box[2:]))]


def _alike(a: _Row, b: _Row | NameStyle) -> bool:
    tall, ink = a.line_h / max(1.0, b.line_h), _far(a.ink, b.ink)
    if a.bold == b.bold:
        return 0.68 <= tall <= 1.47 and ink <= 60
    return 0.88 <= tall <= 1.14 and ink <= 45 and abs(a.left - b.left) <= 15  # bold is misread now and then


def _left_out(o: _Row, r: _Row, w: int) -> bool:
    """``o`` starts the last line of the block ``r``, whose first line starts after a tag."""
    return (r.box[3] - r.box[1] > 1.6 * r.line_h and o.box[3] - o.box[1] <= 1.6 * o.line_h and _alike(o, r)
            and abs(o.box[3] - r.box[3]) <= 0.3 * r.line_h and abs(r.left - o.box[2]) <= r.line_h
            and o.left <= r.box[0] + 0.02 * w)


def _whole_names(rows: list[_Row], w: int) -> list[_Row]:
    """Rows with the lines a name wrapped onto joined to it."""
    for o in list(rows):
        n = next((n for n, r in enumerate(rows) if r is not o and _left_out(o, r, w)), None)
        if n is not None and not is_figure(o.text):
            # where in the block the words stood is not known: the end keeps the readable part whole
            rows[n] = rows[n]._replace(text=f"{rows[n].text} {o.text}", box=(min(o.box[0], rows[n].box[0]), *rows[n].box[1:]))
            rows.remove(o)
    rows = sorted(rows, key=lambda r: (r.box[1], r.box[0]))
    out, used = [], set()
    for n, r in enumerate(rows):
        if n in used:
            continue
        if not is_figure(r.text):
            for k in range(n + 1, len(rows)):
                o = rows[k]
                if k in used or (is_figure(o.text) and _letters(o.text) < _WORDS) or not _alike(o, r) or not -0.3 * r.line_h <= o.box[1] - r.box[3] <= 0.6 * r.line_h:
                    continue
                after_unread_tag = 0.02 * w < r.left - o.left <= 0.36 * w and o.box[2] > r.left
                if min(abs(o.box[0] - r.box[0]), abs(o.box[0] - r.left)) > 0.02 * w and not after_unread_tag:
                    continue
                r = r._replace(text=f"{r.text} {o.text}", box=(min(r.box[0], o.box[0]), r.box[1], max(r.box[2], o.box[2]), o.box[3]))
                used.add(k)
        out.append(r)
    return out


def _figure_sides(r: _Row, figures: list[_Row], rows: list[_Row], w: int, h: int) -> set[str]:
    """Where the price or the rating that belongs to the name stands: ``below`` it, ``above`` it."""
    sides = set()
    words = [o for o in rows if o is not r and not is_figure(o.text) and abs(o.box[0] - r.box[0]) <= 0.03 * w and _alike(o, r)]
    for f in figures:
        if not -0.03 * w <= f.box[0] - r.box[0] <= 0.09 * w:
            continue
        below, above = f.box[1] - r.box[3], r.box[1] - f.box[3]
        if -5 <= below <= _PRICE_GAP * h and not any(o.box[1] >= r.box[3] and o.box[3] <= f.box[1] + 5 for o in words):
            sides.add("below")
        if -5 <= above <= 0.055 * h and not any(o.box[1] >= f.box[1] and o.box[3] <= r.box[1] + 5 for o in words):
            sides.add("above")
    return sides


def _weight(r: _Row) -> float:
    return _far(r.ink, r.paper) * r.line_h * (1.15 if r.bold else 1.0)


def _same_card(a: _Row, b: _Row, w: int, h: int, reach: float = 0.045) -> bool:
    return abs(a.box[0] - b.box[0]) <= 0.03 * w and max(a.box[1], b.box[1]) - min(a.box[3], b.box[3]) <= reach * h


def _pictured(r: _Row, images: list[Box], w: int, h: int) -> bool:
    x, y = r.box[0], r.box[1]
    return any(0.16 * w <= b[2] - b[0] <= 0.6 * w and (
        (abs(b[0] - x) <= 0.05 * w and -0.01 * h <= y - b[3] <= 0.03 * h)
        or (0 <= x - b[2] <= 0.09 * w and b[1] - 0.01 * h <= y <= (b[1] + b[3]) / 2)) for b in images)


class _Named(NamedTuple):
    rows: list[_Row]
    sides: dict[int, set[str]]  # by id of the row
    priced: list[_Row]


def _candidates(rows: list[_Row], images: list[Box], w: int, h: int) -> _Named:
    figures = [r for r in rows if _FIGURE.match(r.text)]
    named = [r for r in rows if r.on_page and not is_figure(r.text) and _letters(r.text) >= 3 and r.text != _UNREAD]
    sides = {id(r): _figure_sides(r, figures, rows, w, h) for r in named}
    priced = [r for r in named if sides[id(r)]]
    # the price may be below the edge of the screen: the picture shows that it is a card
    named = [r for r in named if r in priced or _pictured(r, images, w, h)]
    # "28 minutes" under the name of a shop is no name, though it is set like the names of its dishes
    named = [r for r in named if not any(o is not r and _weight(o) > 1.25 * _weight(r) and _same_card(o, r, w, h, 0.1) for o in named)]
    return _Named(named, sides, priced)


def _names(found: _Named, rows: list[_Row], images: list[Box], w: int, h: int, style: NameStyle | None) -> list[_Row]:
    named, sides, priced = found
    if style is not None:
        # the dishes in a strip under a shop have their price above the name, the shop its rating below
        return [r for r in named if _alike(r, style) and (not sides[id(r)] or not style.sides or sides[id(r)] & style.sides)]
    groups: list[list[_Row]] = []
    for r in named:
        # one list has its prices on one side of the names; bold type alone is misread now and then
        home = next((g for g in groups if _alike(r, g[0]) and all(
            not sides[id(r)] or not sides[id(o)] or sides[id(r)] & sides[id(o)] for o in g)), None)
        if home is None:
            groups.append([r])
        else:
            home.append(r)

    def score(g: list[_Row]) -> float:
        return sum(map(_weight, g)) / len(g) * (0.5 + 0.5 * len({r.text for r in g}) / len(g))

    kept = [g for g in groups if len(g) >= 2 and any(r in priced for r in g) and not any(
        o is not g and len(o) * 2 >= len(g) and score(o) > score(g)
        and sum(any(_same_card(r, q, w, h) for q in o) for r in g) * 2 >= len(g) for o in groups)]
    shops = _lone(found, images, w, h)
    for best in sorted(kept, key=score, reverse=True):
        lines = _in_order(best, h)
        strips = [line for line in lines if _is_strip(
            line + [o for o in priced if o not in line and _on_line(o.box, line[0].box) and sides[id(o)] == sides[id(line[0])]],
            priced, rows, images, w, h)]
        if (strips or shops) and all(sides[id(n)] <= {"above"} for n in best):
            continue  # the strip at the top of the screen belongs to a shop that scrolled away
        lines = [line for line in lines if line not in strips]
        if len(lines) >= 2 and _is_page_title(lines[0], lines[1], priced, rows):
            lines = lines[1:]
        names = [n for line in lines for n in line]
        if len(names) >= 2:
            return names
    return []


def _heading_between(a: int, b: int, weight: float, rows: list[_Row], names: list[_Row]) -> bool:
    return any(r.on_page and not is_figure(r.text) and r not in names and _weight(r) >= 1.1 * weight
               and a <= r.box[1] and r.box[3] <= b for r in rows)


def _is_page_title(first: list[_Row], then: list[_Row], priced: list[_Row], rows: list[_Row]) -> bool:
    """The shop's own card above its products: larger type, and a section heading before the first product."""
    return (len(first) == 1 and _weight(first[0]) >= 1.1 * max(map(_weight, then))
            and _heading_between(first[0].box[3], min(r.box[1] for r in then), max(map(_weight, then)), rows, [*first, *then, *priced]))


def _is_strip(line: list[_Row], priced: list[_Row], rows: list[_Row], images: list[Box], w: int, h: int) -> bool:
    """One line of small cards that belongs to an entry (a shop and its dishes, L-208): the entry stands above it with
    its picture at its side, or is set in heavier type. A section heading in between makes it a list of its own."""
    if len(line) < 2:
        return False
    top, bottom = min(r.box[1] for r in line), max(r.box[3] for r in line)
    weight = sum(map(_weight, line)) / len(line)
    for p in priced:
        if p in line:
            continue
        above = p.box[3] <= top
        beside = above and top - p.box[3] <= 0.34 * h and any(
            0.16 * w <= b[2] - b[0] and 0 <= p.box[0] - b[2] <= 0.09 * w and b[1] - 0.01 * h <= p.box[1] <= b[3] for b in images)
        if not beside and (_weight(p) < 1.1 * weight or _alike(p, line[0])):
            continue
        a, b = (p.box[3], top) if above else (bottom, p.box[1])
        if a <= b and not _heading_between(a, b, weight, rows, priced):
            return True
    return False


def _in_order(names: list[_Row], h: int) -> list[list[_Row]]:
    """The names by lines of cards, each line left to right."""
    out: list[list[_Row]] = []
    for n in sorted(names, key=lambda r: r.box[1]):
        if out and n.box[1] - out[-1][0].box[1] <= 0.02 * h:
            out[-1].append(n)
        else:
            out.append([n])
    return [sorted(line, key=lambda r: r.box[0]) for line in out]


def _in_card(n: _Row, names: list[_Row], rows: list[_Row], w: int, h: int) -> list[_Row]:
    """The lines of the card, top to bottom, the name left out."""
    rights = [o.box[0] for o in names if o.box[0] > n.box[0] + 0.2 * w and abs(o.box[1] - n.box[1]) <= 0.25 * h]
    right = min((x for x in rights if x >= n.box[2] - 0.02 * w), default=w)
    column = [r for r in rows if r is not n and n.box[0] - 0.03 * w <= r.box[0] < right - 0.01 * w and r not in names]
    own: list[_Row] = []
    figures = [r for r in rows if _FIGURE.match(r.text)]
    price_under = _figure_sides(n, figures, rows, w, h) == {"below"}
    for down in (True, False):
        edge = n.box[3] if down else n.box[1]
        for r in sorted(column, key=lambda r: r.box[1] if down else -r.box[3]):
            gap = r.box[1] - edge if down else edge - r.box[3]
            reach = _PRICE_GAP if down and price_under and not own and r in figures else _GAP
            if (r.box[1] >= n.box[1] if down else r.box[1] < n.box[1]) and gap <= reach * h and (down or r.on_page) and r not in own:
                if r.box[0] - n.box[0] > 0.12 * w and not any(_on_line(o.box, r.box) for o in own):
                    if sum(c.isalnum() for c in r.text) < 2:
                        continue  # an icon read as one tall letter, ahead of the line it stands on (L-328)
                    break  # a line of the card starts at its edge: this is print on the next photo
                own.append(r)
                edge = max(edge, r.box[3]) if down else min(edge, r.box[1])
    return sorted(own, key=lambda r: (r.box[1], r.box[0]))


def _picture(n: _Row, own: list[_Row], names: list[_Row], images: list[Box], w: int, h: int) -> Box:
    top = min([n.box[1], *(r.box[1] for r in own)])
    beside = [b for b in images if b[2] <= n.box[0] + 0.02 * w and b[1] - 0.03 * h <= n.box[1] <= b[3]]
    if beside:
        return max(beside, key=lambda b: b[2])
    over = [b for b in images if abs(b[0] - n.box[0]) <= 0.05 * w and -0.03 * h <= top - b[3] <= 0.03 * h]
    if over:
        return max(over, key=lambda b: b[3])
    if n.box[0] > 0.2 * w and not any(o.box[0] < n.box[0] - 0.2 * w for o in names):
        return (0, top, n.box[0], max([n.box[3], *(r.box[3] for r in own)]))
    lefts = sorted({o.box[0] for o in names if o.box[0] > n.box[0] + 0.2 * w})
    right = lefts[0] - 0.03 * w if lefts else w - 0.03 * w
    return (n.box[0], max(0, int(top - (right - n.box[0]))), int(right), top)


def _lone(found: _Named, images: list[Box], w: int, h: int) -> tuple[_Row, ...]:
    """Names of cards that have their line of the screen to themselves: a shop over a strip of its dishes."""
    return tuple(r for r in found.rows if "below" in found.sides[id(r)] and _pictured(r, images, w, h)
                 and not any(o is not r and _on_line(r.box, o.box) for o in found.rows))


def style_across(before: tuple[_Row, ...], now: tuple[_Row, ...], w: int) -> NameStyle | None:
    """How a name looks in a list that shows one card at a time: like a lone name of one screen and of another."""
    for r in now:
        if any(_alike(r, o) and r.text != o.text and abs(r.box[0] - o.box[0]) <= 0.03 * w for o in before):
            return NameStyle(r.bold, r.line_h, r.ink, r.left, frozenset({"below"}))
    return None


def _is_flat_logo(e: dict[str, Any]) -> bool:
    """A picture in few colours is read as a filled block; a button or a tag is not as tall as it is wide."""
    x1, y1, x2, y2 = e["bounds"]
    return e.get("data_kind") in ("block", "tile") and 0.7 * (x2 - x1) <= y2 - y1 <= 1.4 * (x2 - x1)


def text_cards(elements: Any, w: int, h: int, style: NameStyle | None = None) -> CardsRead:
    """The cards on screen and the type their names are set in. ``style``: the one known from another screen of the
    list; a screen with a single card of it is then read too."""
    els = [e for e in elements or [] if isinstance(e, dict)]
    if sum(e.get("data_kind") in ("radio", "checkbox") for e in els) >= 2:
        return CardsRead([], style)  # a form: its options have prices too
    rows = _whole_names(_rows(els, w), w)
    images = [tuple(e["bounds"]) for e in els if e.get("bounds") and (e.get("data_kind") == "image" or _is_flat_logo(e))]
    found = _candidates(rows, images, w, h)
    priced = bool(found.priced)
    names = _names(found, rows, images, w, h, style)
    if not names or (style is None and len({n.text for n in names}) < 2):
        return CardsRead([], style, priced, _lone(found, images, w, h))
    cards = []
    for n in (n for line in _in_order(names, h) for n in line):
        own = _in_card(n, names, rows, w, h)
        lines = tuple(dict.fromkeys(r.text for r in own if sum(c.isalnum() for c in r.text) >= 2 and r.text != _UNREAD))
        picture = _picture(n, own, names, images, w, h)
        parts = [picture, n.box, *(r.box for r in own)]
        right = w if picture[2] <= n.box[0] + 0.02 * w else max(b[2] for b in parts)
        area = (min(b[0] for b in parts), min(b[1] for b in parts), right, int(max(b[3] for b in parts) + 0.01 * h))
        cards.append(TextCard(n.text, lines, n.index, picture, n.box, area, frozenset(r.text for r in own if r.struck), n.tag))
    middle = sorted(names, key=lambda n: n.line_h)[len(names) // 2]
    figures = [r for r in rows if _FIGURE.match(r.text)]
    seen = [_figure_sides(n, figures, rows, w, h) for n in names]
    sides = frozenset(s for s in ("below", "above") if sum(s in x for x in seen) * 2 > len(seen))
    return CardsRead(cards, style or NameStyle(middle.bold, middle.line_h, middle.ink, middle.left, sides), priced)


def cut_names(elements: Any, w: int, h: int) -> list[str]:
    """The names of the lowest row when it stands at the edge of the screen, without the price the other cards have
    under theirs: the rest of the card is still below."""
    read = text_cards(elements, w, h)
    if read.style is None or "below" not in read.style.sides or not any(c.lines for c in read.cards):
        return []
    lowest = max(c.name_box[3] for c in read.cards)
    edge = min((e["bounds"][1] for e in elements if isinstance(e, dict) and e.get("bounds")
                and e["bounds"][1] >= lowest), default=h)
    if edge - lowest > _PRICE_GAP * h:
        return []
    return [c.title for c in read.cards if not c.lines and lowest - c.name_box[3] <= 0.03 * h]
