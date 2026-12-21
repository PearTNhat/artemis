"""One shared pause per action for advisory Flash guards (L-225)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from artemis.agents.flash.navigation_memory import ScreenSig, match_level, screen_sig
from artemis.mcp.tap_safety_judge import element_label
from artemis.utils.screen_diff import flatten_hierarchy

_ADVICE = {
    "pending_form_selections": "Some form choices lack confirmation. Check their ticks before finishing.",
    "wrong_group_pick_tap": "This label occurs in several groups. Check the group title against the user's choices.",
    "unasked_comparable_item": "Several options are visible. Ask the user if the intended option is unclear.",
}


_POSITION_TOLERANCE_PX = 40


@dataclass(frozen=True)
class TapTarget:
    label: str
    center: tuple[float, float] | None
    fallback: str = ""

    def matches(self, other: TapTarget) -> bool:
        if self.label != other.label or self.fallback != other.fallback:
            return False
        if self.center is None or other.center is None:
            return self.center == other.center
        return all(abs(a - b) <= _POSITION_TOLERANCE_PX for a, b in zip(self.center, other.center))


@dataclass(frozen=True)
class ActionSignature:
    screen: ScreenSig
    tool: str
    targets: tuple[TapTarget, ...]

    def matches(self, other: ActionSignature) -> bool:
        return (
            self.tool == other.tool and len(self.targets) == len(other.targets)
            and all(a.matches(b) for a, b in zip(self.targets, other.targets))
            and match_level(self.screen, other.screen) in ("exact", "sure")
        )


def _screen(elements: list[dict], svg: str | None) -> ScreenSig:
    """Use the model's SVG and preserve control state also exposed only by the element list."""
    sig = screen_sig(svg)
    texts = sig.texts or frozenset(element_label(e).casefold() for e in elements if element_label(e))
    states = set(sig.states)
    for el in elements:
        flags = set(str(el.get("data_state") or "").split()) & {"checked", "selected", "disabled", "focused", "error"}
        flags.update(k for k in ("checked", "selected", "focused", "error") if el.get(k) is True)
        if el.get("enabled") is False:
            flags.add("disabled")
        if flags:
            who = element_label(el) or str(el.get("index"))
            states.update(f"{who}:{flag}" for flag in flags)
    return ScreenSig(texts, frozenset(states))


def action_signature(name: str, args: dict, elements: list[dict], svg: str | None = None) -> ActionSignature:
    """Compare resolved targets in order. Unresolved coordinates stay in their original units."""
    flat = flatten_hierarchy(elements)
    indexed = {e["index"]: e for e in flat if isinstance(e.get("index"), int)}
    targets = []
    points = args.get("targets") or args.get("sequence") or [args.get("target", args.get("coordinates"))]
    for point in points:
        el = indexed.get(point) if isinstance(point, int) else None
        label = element_label(el) or str(args.get("target_text") or args.get("key") or "")
        label = " ".join(label.casefold().split())
        bounds = (el or {}).get("bounds")
        if isinstance(bounds, (list, tuple)) and len(bounds) == 4:
            left, top, right, bottom = bounds
            center = ((left + right) / 2, (top + bottom) / 2)
            targets.append(TapTarget(label, center))
        else:
            targets.append(TapTarget(label, None, str(point)))
    return ActionSignature(_screen(flat, svg), name, tuple(targets))


class GuardPolicy:
    """Only the three opt-in heuristics share a budget. Explicit choices and stale targets always win."""

    def __init__(self):
        self.paused: list[ActionSignature] = []

    def decide(self, event: dict[str, Any], signature: ActionSignature) -> str:
        guard = event.get("guard")
        if guard not in _ADVICE or event.get("replaces_pick") or event.get("screen_moved") \
                or event.get("unapplied_user_choice"):
            return "protect"
        if event.get("reason") == "contrary_to_user_pick":
            return "protect"
        if any(first.matches(signature) for first in self.paused):
            return "warn"
        self.paused.append(signature)
        return "pause_once"


class GuardPolicyMixin:
    def _guard_response(
        self, note: str | None, name: str, args: dict, elements: list[dict], svg: str | None = None
    ) -> str | None:
        if not note:
            return None
        event = getattr(self, "_last_guard_event", None)
        if not event:
            return note
        policy = getattr(self, "_guard_policy", None)
        if policy is None:
            policy = self._guard_policy = GuardPolicy()
        decision = policy.decide(event, action_signature(name, args, elements, svg))
        event["policy"] = decision
        if decision != "warn":
            return note
        if event["guard"] == "unasked_comparable_item":
            self._pick_escape_request = None
        self._guard_advice[event["guard"]] = _ADVICE[event["guard"]]
        self._last_guard_event = None
        return None
