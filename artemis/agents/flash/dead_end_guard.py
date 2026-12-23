"""Dead-end routes: a tap that led away from a screen and back with nothing changed (L-222).

Uses ``navigation_memory``. Modes (``flash.dead_end_guard``):

- ``shadow`` (default for now): decisions are only written to ``dead_end.jsonl`` in the trace folder, nothing
  reaches the model. Used to count right and wrong calls on real runs before switching it on.
- ``warn``: when a route closes, the tool result says so and names other ways on the screen.
- ``block``: ``warn``, and the same first tap on the same screen is refused once after two routes that surely
  came back unchanged (a ``near`` match is only logged).
- ``off``.

The model still picks the next route; the system only remembers what was tried.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from artemis.agents.flash.control_states import empty_body_note
from artemis.agents.flash.navigation_memory import AI, NavigationMemory, ScreenSig, match_level, route_key, screen_sig
from artemis.mcp.tap_safety_judge import element_label
from artemis.vision.svg_scrollable import svg_scrollable
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

MODES = ("off", "shadow", "warn", "block")


def _target_el(args: dict[str, Any], elements: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    idx = args.get("target") if isinstance(args, dict) else None
    if not isinstance(idx, int) or isinstance(idx, bool):
        return None
    return next((e for e in elements or () if isinstance(e, dict) and e.get("index") == idx), None)


_SIZE_RE = re.compile(r"<svg\b[^>]*\bwidth=\"(\d+)\"[^>]*\bheight=\"(\d+)\"")


def scroll_evidence(mem: NavigationMemory, screen: ScreenSig, elements: list[dict[str, Any]] | None,
                    svg: str | None) -> bool | None:
    """Does this page scroll down? A swipe already tried here answers for sure (True / False); else the picture:
    content cut by the bottom of the scroll band says True; nothing seen says None (unknown)."""
    moved = mem.scrolls(screen, "down")
    if moved is not None:
        return moved
    size = _SIZE_RE.search(svg or "")
    if not size or not elements:
        return None
    return svg_scrollable(elements, int(size.group(1)), int(size.group(2)))


def other_ways(elements: list[dict[str, Any]] | None, tried: list[str], scroll: bool | None = None) -> str:
    """Ways that are really on this screen, nothing guessed: scrolling only with evidence that the page scrolls,
    input fields by index; with neither, going back."""
    fields = [
        f"[{e.get('index')}]"
        for e in elements or ()
        if isinstance(e, dict) and (e.get("editable") or str(e.get("data_kind") or "") == "input")
    ][:2]
    ways = []
    if scroll:
        ways.append("scroll down: this page has more below")
    if fields:
        ways.append(f"the input field {', '.join(fields)}")
    if not ways:
        ways.append("go back to the previous screen")
    tried = list(tried[:4])
    if scroll is False:
        tried.append("scrolling down (the page did not move)")
    avoid = f" Already tried from here: {', '.join(repr(t) for t in tried)}." if tried else ""
    return f"Other ways: {'; '.join(ways)}.{avoid}"


def return_note(label: str, steps: int, elements: list[dict[str, Any]] | None, tried: list[str],
                scroll: bool | None = None) -> str:
    return (
        f"Route note: '{label}' led away from this screen and back here, and nothing on this screen changed "
        f"({steps} actions). If that is not what the task needs, choose another route. "
        f"{other_ways(elements, tried, scroll)}"
    )


def blocked_note(label: str, elements: list[dict[str, Any]] | None, tried: list[str],
                 scroll: bool | None = None) -> str:
    return (
        f"Tap not sent: '{label}' has already led away and back to this same screen twice with nothing changed. "
        f"Choose another route. {other_ways(elements, tried, scroll)} If this tap really is needed now, send it again."
    )


class DeadEndGuardMixin:
    """Remembers routes of the run; reminds and refuses once by ``flash.dead_end_guard``."""

    def _dead_end_mode(self) -> str:
        mode = str(getattr(self, "dead_end_mode", "off") or "off").lower()
        return mode if mode in MODES else "off"

    def _nav_memory(self) -> NavigationMemory:
        mem = getattr(self, "_navigation_memory", None)
        if not isinstance(mem, NavigationMemory):
            mem = self._navigation_memory = NavigationMemory()
        return mem

    def _dead_end_log(self, event: str, **data: Any) -> None:
        try:
            folder = self._user_choice_trace_dir()  # the run's trace folder
        except Exception:  # pylint: disable=broad-exception-caught
            folder = None
        if not folder:
            return
        try:
            with open(os.path.join(str(folder), "dead_end.jsonl"), "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"t": time.time(), "event": event, "mode": self._dead_end_mode(), **data},
                                    ensure_ascii=False) + "\n")
        except OSError as exc:
            logger.debug(f"dead_end log skipped: {exc}")

    def _dead_end_tap(self, name: str, args: dict[str, Any], elements: list[dict[str, Any]] | None,
                      svg: str | None) -> str | None:
        """Before a model tap: refuse once a route that surely came back unchanged twice (``block`` mode)."""
        mode = self._dead_end_mode()
        if mode == "off" or name not in ("click", "long_press"):
            return None
        el = _target_el(args, elements)
        label = element_label(el)
        key = route_key(name, args, label, el, elements)
        if not key:
            return None
        mem = self._nav_memory()
        here = screen_sig(svg)
        confirmed, seen = mem.routes_from(here, key, AI)
        if not seen:
            return None
        refused = getattr(self, "_dead_end_refused", None)
        if not isinstance(refused, list):
            refused = self._dead_end_refused = []
        # refused once on this screen already: compared like routes are, so a late label or a ticking clock
        # does not make it a new screen that gets a second refusal
        already = any(k == key and match_level(s, here) in ("exact", "sure") for s, k in refused)
        would_block = confirmed >= 2 and not already
        self._dead_end_log("repeat_route", label=label, key=key, confirmed=confirmed, seen=seen,
                           would_block=would_block)
        if not would_block:
            return None
        if mode != "block":
            return None
        self._dead_end_watch(key, label, "block")
        refused.append((here, key))
        return blocked_note(label, elements, mem.tried_here(here), scroll_evidence(mem, here, elements, svg))

    def _dead_end_user_turn(self) -> None:
        """The run asked the user: no route is counted across that."""
        self._nav_memory().mark("ask_user_choice")

    def _screen_now(self) -> Any:
        """The newest reading of the screen; the same object as before when nothing was read since."""
        return getattr(getattr(self, "ctx", None), "last_svg_observation", None)

    @staticmethod
    def _reading_sig(reading: Any) -> ScreenSig:
        return screen_sig(reading.get("text") if isinstance(reading, dict) else None)

    def _page_is_blank(self, elements: list[dict[str, Any]] | None) -> bool:
        """Nothing but the top bar: not loaded yet. A picture that fills the page did open."""
        height = int(getattr(getattr(getattr(self, "ctx", None), "device", None), "device_height", 0) or 0)
        return bool(empty_body_note(elements, height)) and not any(
            str(e.get("data_kind") or "") == "image" for e in elements or [] if isinstance(e, dict))

    def _led_back_before(self, el: dict[str, Any], elements: list[dict[str, Any]] | None) -> bool:
        """A tap here on ``el`` already led away and back with nothing changed, whoever sent it. The system does not
        send it again by itself; what the user picks and the model's own taps are not held by this (L-260)."""
        key = route_key("click", {}, element_label(el), el, elements)
        return bool(key) and self._nav_memory().routes_from(self._reading_sig(self._screen_now()), key)[0] > 0

    def _note_system_tap(self, source: str, el: dict[str, Any] | None, elements: list[dict[str, Any]] | None,
                         before: Any) -> None:
        """A tap the system sent itself, into the same memory as the model's (``before``: ``_screen_now()`` just
        before the tap). It is kept in every mode of ``flash.dead_end_guard``: that setting is about the model."""
        now = self._screen_now()
        label = element_label(el)
        key = route_key("click", {}, label, el, elements)
        after = self._reading_sig(now) if now is not before else ScreenSig(frozenset(), frozenset())
        page = now.get("elements") if isinstance(now, dict) and now is not before else None
        self._nav_memory().record(self._reading_sig(before), "click", key, label, after, source,
                                  opened=not self._page_is_blank(page))
        self._dead_end_log("system_tap", source=source, label=label, key=key)

    def _dead_end_after(self, name: str, args: dict[str, Any], elements: list[dict[str, Any]] | None,
                        pre_svg: str | None, post_svg: str | None,
                        post_elements: list[dict[str, Any]] | None = None) -> str | None:
        """After a model action ran: record it; a note when it closed a route (``warn`` / ``block``)."""
        mode = self._dead_end_mode()
        el = _target_el(args, elements)
        label = element_label(el)
        key = route_key(name, args, label, el, elements)
        post = screen_sig(post_svg)
        mem = self._nav_memory()
        exc = mem.record(screen_sig(pre_svg), name, key, label, post,
                         opened=not self._page_is_blank(post_elements if post_svg else None))
        if exc is None or mode == "off":
            return None
        self._dead_end_log("route_back", label=exc.label, key=exc.key, level=exc.level, steps=exc.steps,
                           source=exc.source)
        if exc.level not in ("exact", "sure") or exc.source != AI:
            return None  # a "near" return is too loose to tell the model, and another's tap is not its to avoid
        self._dead_end_watch(exc.key, exc.label, "warn")
        if mode not in ("warn", "block"):
            return None
        tried = [t for t in mem.tried_here(post) if t != exc.label]
        return return_note(exc.label, exc.steps, post_elements, tried,
                           scroll_evidence(mem, post, post_elements, post_svg))

    def _dead_end_watch(self, key: str, label: str, kind: str) -> None:
        """A note was (or in shadow mode would have been) given: log what the model does next."""
        self._dead_end_pending = {"key": key, "label": label, "kind": kind}

    def _dead_end_follow(self, name: str, args: dict[str, Any], elements: list[dict[str, Any]] | None) -> None:
        """The model's first action after a note: did it take another route or the same one again? Logged in
        every mode, so shadow runs give the baseline (no note) and warn runs the effect of the note."""
        pending = getattr(self, "_dead_end_pending", None)
        if not isinstance(pending, dict):
            return
        self._dead_end_pending = None
        el = _target_el(args, elements)
        label = element_label(el)
        key = route_key(name, args, label, el, elements)
        self._dead_end_log("after_note", note=pending.get("kind"),
                           delivered=self._dead_end_mode() != "shadow", note_label=pending.get("label"),
                           next_action=name, next_label=label, repeated=bool(key) and key == pending.get("key"))
