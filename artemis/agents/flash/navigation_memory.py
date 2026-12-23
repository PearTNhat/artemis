"""Navigation memory of one run: which tap led away from a screen and back to it with nothing changed (L-222).

Run 22d349df looped 4 times: on a shop page the model tapped the same button, got an information dialog, closed
it (once with its button, once with Back) and was back where it started. A loop breaker keyed on whole action
sequences missed it, because the way back changed. Here a route is keyed on *where it started and what it did
first*: screen S, first tap X, ... back on S with nothing changed. How it came back does not matter.

Screens are compared from the SVG the model reads (its texts and the control states it shows), at three levels:

- ``exact``: same texts, same states.
- ``sure``: same states; at most a couple of texts differ and none of them holds a digit (a label that loaded late,
  run 22d349df "Bình Trưng"). A quantity 1 -> 2, a ticked box, a new price never pass as the same screen.
- ``near``: most texts in common (Jaccard >= 0.7). Logged only, never used to refuse a tap.

Pure functions plus a small per-run class; the guard that uses them is ``dead_end_guard``.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

#: control states that make two screens different even when every text is the same
_STATE_TOKENS = frozenset({"checked", "selected", "on", "error", "empty", "focused"})
_TEXT_RE = re.compile(r"<text\b([^>]*)>(.*?)</text>", re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_STATEFUL_RE = re.compile(r"<(?:rect|g|text)\b([^>]*\bdata-state=\"([^\"]*)\"[^>]*)>")
_LABEL_RE = re.compile(r"\bdata-label=\"([^\"]*)\"")
_INDEX_RE = re.compile(r"\bdata-i=\"(\d+)\"")
_DIGIT_RE = re.compile(r"\d")
_LETTER_RE = re.compile(r"[^\W\d_]")
# Only explicit system chrome or timer semantics justify ignoring a time value.
_VOLATILE_TIME = re.compile(r'\b(?:data-state="[^"]*\bstatus-bar\b[^"]*"|(?:role|data-kind)="timer")')
_CLOCK_RE = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")

#: actions that can start a route: the model chose a control on the screen
_ROUTE_STARTS = frozenset({"click", "long_press"})
#: how far back (model actions) a return to a screen is looked for
_WINDOW = 8
#: a route that typed something or went through the user is work, not a dead end: a contact typed and saved
#: comes back to the same list (run e2eb8a81), an answer from the user changes what the page means
_WORK = frozenset({"input_text", "ask_user_choice"})
#: the share of texts two looks at one page keep when what was done on the way changed it (a cart line, a badge)
_CHANGED_PAGE = 0.5
_MAX_ENTRIES = 40
#: who sent a tap; any other source is a guard of the system
AI, USER = "ai", "user"


@dataclass(frozen=True)
class ScreenSig:
    texts: frozenset[str]
    states: frozenset[str]

    def __bool__(self) -> bool:
        return bool(self.texts)


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


def screen_sig(svg: str | None) -> ScreenSig:
    """Texts and control states of the screen, from the SVG wireframe the model reads."""
    if not isinstance(svg, str) or "<svg" not in svg:
        return ScreenSig(frozenset(), frozenset())
    texts = set()
    for attrs, content in _TEXT_RE.findall(svg):
        text = _fold(_TAG_RE.sub(" ", content))
        if _VOLATILE_TIME.search(attrs):
            text = _CLOCK_RE.sub("<time>", text)
        texts.add(text)
    states = set()
    for attrs, raw in _STATEFUL_RE.findall(svg):
        tokens = set(raw.split()) & _STATE_TOKENS
        if not tokens:
            continue
        lab = _LABEL_RE.search(attrs)
        idx = _INDEX_RE.search(attrs)
        who = _fold(lab.group(1)) if lab else (f"#{idx.group(1)}" if idx else "?")
        states.update(f"{who}:{t}" for t in tokens)
    return ScreenSig(frozenset(t for t in texts if t), frozenset(states))


def match_level(a: ScreenSig, b: ScreenSig) -> str | None:
    """``exact`` / ``sure`` / ``near`` / None (see the module docstring)."""
    if not a or not b:
        return None
    if a.texts == b.texts and a.states == b.states:
        return "exact"
    diff = a.texts ^ b.texts
    union = a.texts | b.texts
    if (
        a.states == b.states
        and len(diff) <= 2
        and len(diff) <= 0.15 * len(union)
        and not any(_DIGIT_RE.search(t) for t in diff)
    ):
        return "sure"
    if len(a.texts & b.texts) >= 0.7 * len(union):
        return "near"
    return None


def _changed_page(a: ScreenSig, b: ScreenSig) -> bool:
    return bool(a and b) and len(a.texts & b.texts) >= _CHANGED_PAGE * len(a.texts | b.texts)


def _same(a: ScreenSig, b: ScreenSig) -> bool:
    return match_level(a, b) in ("exact", "sure")


def action_key(name: str, args: dict[str, Any] | None, target_label: str = "") -> str:
    """The model's action without its index or point: tool + the label of what it aimed at."""
    args = args if isinstance(args, dict) else {}
    if name in ("swipe",):
        return f"swipe:{str(args.get('direction') or '').lower()}"
    if name == "press_key":
        return f"key:{str(args.get('key') or '').lower()}"
    if name == "manage_app":
        return f"app:{str(args.get('action') or '').lower()}:{_fold(str(args.get('app_name') or ''))}"
    label = _fold(target_label) or _fold(str(args.get("target_text") or ""))
    return f"{name}:{label}" if label else ""


def _el_bounds(el: dict[str, Any] | None) -> tuple[int, int, int, int] | None:
    b = el.get("bounds") if isinstance(el, dict) else None
    if isinstance(b, (list, tuple)) and len(b) == 4:
        try:
            return int(b[0]), int(b[1]), int(b[2]), int(b[3])
        except (TypeError, ValueError):
            return None
    return None


def _el_text(el: dict[str, Any]) -> str:
    for k in ("text", "content_desc", "content-desc", "hint"):
        v = str(el.get(k) or "").strip()
        if v:
            return v
    return ""


#: how far above a control its item's name may sit (a "+" at the bottom of a card, the name on top), in
#: heights of the control
_ROW_ABOVE = 4


def row_context(el: dict[str, Any] | None, elements: list[dict[str, Any]] | None,
                *, unique_only: bool = False) -> str:
    """The text that tells this control apart from others with the same label: the nearest text on its row,
    else the nearest text just above it, else its position (rounded). ``""`` when it has no bounds."""
    b = _el_bounds(el)
    if not b:
        return ""
    own = _fold(_el_text(el)) if isinstance(el, dict) else ""
    l, t, r, btm = b
    h = max(btm - t, 1)
    cx, cy = (l + r) / 2, (t + btm) / 2
    counts = Counter()
    if unique_only:
        counts.update(_fold(_el_text(o)) for o in elements or () if isinstance(o, dict))
    same_row, above = [], []
    for o in elements or ():
        if not isinstance(o, dict) or o is el or o.get("index") == el.get("index"):
            continue
        txt = _fold(_el_text(o))
        ob = _el_bounds(o)
        if counts.get(txt, 0) > 1:
            continue
        if not txt or not ob or txt == own or not _LETTER_RE.search(txt):
            continue
        ocx, ocy = (ob[0] + ob[2]) / 2, (ob[1] + ob[3]) / 2
        if t - h * 0.5 <= ocy <= btm + h * 0.5:
            same_row.append((abs(ocx - cx), txt))
        elif not unique_only and t - h * _ROW_ABOVE <= ocy < t:
            above.append((cy - ocy + abs(ocx - cx) * 0.5, txt))
    for group in (same_row, above):
        if group:
            return min(group)[1]
    if unique_only:
        return ""  # ambiguous rows cannot justify refusing a tap
    return f"{int(cx) // 100},{int(cy) // 100}"



def route_key(name: str, args: dict[str, Any] | None, label: str, el: dict[str, Any] | None,
              elements: list[dict[str, Any]] | None) -> str:
    """``action_key`` that tells apart controls sharing one label: several "+" or "Details" buttons, one per row,
    are different routes. A label held by no other control on the screen stays as it is."""
    key = action_key(name, args, label)
    if name not in _ROUTE_STARTS or not isinstance(el, dict):
        return key
    folded = _fold(label)
    icon_only = not folded or (folded.startswith("(") and folded.endswith(" icon)"))
    twins = []
    for other in elements or ():
        if not isinstance(other, dict) or other is el or other.get("index") == el.get("index"):
            continue
        same_icon = icon_only and other.get("data_icon") == el.get("data_icon") and not _el_text(other)
        if same_icon or _fold(_el_text(other)) == folded:
            twins.append(other)
    if not icon_only and not twins:
        return key
    ctx = row_context(el, elements, unique_only=bool(twins))
    if twins and (not ctx or any(row_context(peer, elements, unique_only=True) == ctx for peer in twins)):
        return f"ambiguous:{key}" if key else ""
    if not ctx:
        return key
    return f"{key or name + ':'}@{ctx}"


@dataclass
class Excursion:
    screen: ScreenSig
    key: str
    label: str
    level: str  # how sure the return to ``screen`` is
    steps: int  # actions from leaving to coming back
    source: str = AI  # who sent the tap that left


@dataclass
class NavigationMemory:
    #: (screen, key, name, label, source)
    trail: list[tuple[ScreenSig, str, str, str, str]] = field(default_factory=list)
    excursions: list[Excursion] = field(default_factory=list)
    #: trail positions of actions that closed a route: the way back is not a route of its own (the dialog's
    #: "OK" in run 22d349df brought the page back; it is not a route from the dialog to the dialog)
    closing: set[int] = field(default_factory=set)
    _base: int = 0  # trail positions dropped off the front
    #: (screen swiped on, direction, did it move): a real swipe tells for sure whether a page scrolls, the
    #: picture alone can only tell that it does
    swipes: list[tuple[ScreenSig, str, bool]] = field(default_factory=list)
    #: (screen, key, screen it opened) of the taps that led into a page. Without it a way back that was not seen
    #: as one (a question on the way, a changed list, a long visit) made the next visit look like a route that
    #: starts on the page itself, and its "Back" got the blame (run 2755d873, L-260)
    entries: list[tuple[ScreenSig, str, ScreenSig]] = field(default_factory=list)

    def _led_in(self, pre: ScreenSig, key: str, post: ScreenSig) -> bool:
        return any(k == key and _changed_page(page, post) and _changed_page(came_from, pre)
                   for came_from, k, page in self.entries)

    def _note_entry(self, pre: ScreenSig, name: str, key: str, post: ScreenSig) -> None:
        if name not in _ROUTE_STARTS or not key or not pre or _same(pre, post) or self._led_in(pre, key, post):
            return
        if any(_changed_page(page, pre) and _changed_page(came_from, post) for came_from, _, page in self.entries):
            return  # back to where this page was opened from; both may have loaded more since
        self.entries = [*self.entries, (pre, key, post)][-_MAX_ENTRIES:]

    def record(self, pre: ScreenSig, name: str, key: str, label: str, post: ScreenSig,
               source: str = AI, opened: bool = True) -> Excursion | None:
        """Add one executed action; return the route it closed, if it brought the run back to a screen it left
        with a tap a few actions ago, with nothing changed there. ``opened=False``: the page it led to showed
        nothing, so coming back from there says nothing about the route."""
        if not opened:
            key = ""
        exc = self._record(pre, name, key, label, post, source)
        if exc is None and post:
            self._note_entry(pre, name, key, post)
        return exc

    def _record(self, pre: ScreenSig, name: str, key: str, label: str, post: ScreenSig, source: str) -> Excursion | None:
        self.trail.append((pre, key, name, label, source))
        if name == "swipe" and key.startswith("swipe:") and pre and post:
            self.swipes.append((pre, key.split(":", 1)[1], match_level(pre, post) not in ("exact", "sure")))
        if len(self.trail) > _WINDOW:
            drop = len(self.trail) - _WINDOW
            del self.trail[:drop]
            self._base += drop
        if not post:
            return None
        # the latest earlier screen the run is back on (the last action alone coming back is a tap with no
        # effect, another guard's business)
        for j in range(len(self.trail) - 2, -1, -1):
            start, first_key, first_name, first_label, first_source = self.trail[j]
            level = match_level(start, post)
            if level is None:
                continue
            if self._base + j in self.closing:
                continue  # that action was a way back, look further
            if self._led_in(pre, key, post):
                return None  # going in again, not coming back
            if any(match_level(start, step[0]) in ("exact", "sure") for step in self.trail[j + 1:]):
                return None  # the run was already back here before this action: that route was counted then
            if any(step[2] in _WORK for step in self.trail[j:]):
                return None  # the run did work on the way: not a dead end
            nxt = self.trail[j + 1][0]
            if first_name not in _ROUTE_STARTS or not first_key or match_level(start, nxt) in ("exact", "sure"):
                return None  # not a route that left the screen with a tap
            exc = Excursion(start, first_key, first_label, level, len(self.trail) - j, first_source)
            self.excursions.append(exc)
            self.closing.add(self._base + len(self.trail) - 1)
            return exc
        return None

    def mark(self, name: str) -> None:
        """A step outside the model's device actions (a question to the user) that no route may cross."""
        self.record(ScreenSig(frozenset(), frozenset()), name, "", "", ScreenSig(frozenset(), frozenset()))

    def routes_from(self, screen: ScreenSig, key: str, source: str | None = None) -> tuple[int, int]:
        """(confirmed, any) earlier routes from this screen that started with ``key`` (sent by ``source``) and came
        back.

        ``confirmed`` counts a route only when both its return and this screen match for sure."""
        confirmed = seen = 0
        for exc in self.excursions:
            if exc.key != key or (source and exc.source != source):
                continue
            now = match_level(exc.screen, screen)
            if now is None:
                continue
            seen += 1
            if not key.startswith("ambiguous:") and now in ("exact", "sure") and exc.level in ("exact", "sure"):
                confirmed += 1
        return confirmed, seen

    def scrolls(self, screen: ScreenSig, direction: str = "down") -> bool | None:
        """What the latest swipe in ``direction`` on this screen did: True = it moved, False = nothing moved (the
        end of the page, or a page that does not scroll), None = never swiped here."""
        for pre, way, moved in reversed(self.swipes):
            if way == direction and match_level(pre, screen) in ("exact", "sure"):
                return moved
        return None

    def tried_here(self, screen: ScreenSig) -> list[str]:
        """Labels of routes that already came back to this screen."""
        out: list[str] = []
        for exc in self.excursions:
            if exc.label and exc.label not in out and match_level(exc.screen, screen):
                out.append(exc.label)
        return out
