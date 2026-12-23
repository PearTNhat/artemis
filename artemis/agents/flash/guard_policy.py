"""One shared pause per action for advisory Flash guards (L-225)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from artemis.agents.flash.navigation_memory import ScreenSig, match_level, screen_sig
from artemis.agents.flash.tap_targets import tap_targets as tap_targets_of
from artemis.mcp.tap_safety_judge import element_label
from artemis.utils.screen_diff import flatten_hierarchy

_ADVICE = {
    "pending_form_selections": "Some form choices lack confirmation. Check their ticks before finishing.",
    "wrong_group_pick_tap": "This label occurs in several groups. Check the group title against the user's choices.",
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


def action_signature(
    name: str, args: dict, elements: list[dict], svg: str | None = None, width: int = 0, height: int = 0
) -> ActionSignature:
    """Compare targets in order, resolved by the shared ``tap_targets`` (L-229): the same button sent by index
    and then by coordinates is the same target. A point over no known element is compared by its pixel place."""
    flat = flatten_hierarchy(elements)
    targets = []
    resolved = tap_targets_of(name, args, flat, width, height)
    for t in resolved:
        label = " ".join((element_label(t.element) if t.element else "").casefold().split())
        bounds = (t.element or {}).get("bounds")
        if isinstance(bounds, (list, tuple)) and len(bounds) == 4:
            left, top, right, bottom = bounds
            targets.append(TapTarget(label, ((left + right) / 2, (top + bottom) / 2)))
        elif t.point is not None and width and height:
            targets.append(TapTarget("", (t.point[0] * width / 1000.0, t.point[1] * height / 1000.0)))
        else:
            targets.append(TapTarget(label, None, str(t.index if t.index is not None else t.point)))
    if not resolved:  # press_key, input_text...: what the action names
        label = " ".join(str(args.get("target_text") or args.get("key") or "").casefold().split())
        targets.append(TapTarget(label, None, str(args.get("target", args.get("coordinates")))))
    return ActionSignature(_screen(flat, svg), name, tuple(targets))


class GuardPolicy:
    """Only the two opt-in heuristics share a budget. Explicit choices and stale targets always win."""

    def __init__(self):
        self.paused: list[ActionSignature] = []
        self.typing_refusals: dict[str, int] = {}

    def typing_refused(self, field: str | None) -> bool:
        """Text the user never gave was already refused for this field: no need to judge the new text."""
        return bool(field) and self.typing_refusals.get(field, 0) > 0

    def decide_typing(self, field: str | None) -> str:
        """Unsourced typing (L-236): ``protect`` the first time, ``ask_user`` once on the same field after that,
        then ``protect`` again. Never ``warn``: text the user did not give is never let through. A field with no
        name (``None``) is not counted: two such boxes would share one budget."""
        if not field:
            return "protect"
        count = self.typing_refusals.get(field, 0) + 1
        self.typing_refusals[field] = count
        return "ask_user" if count == 2 else "protect"

    def clear_typing(self, field: str | None) -> None:
        self.typing_refusals.pop(field or "", None)

    def decide(self, event: dict[str, Any], signature: ActionSignature) -> str:
        guard = event.get("guard")
        if guard not in _ADVICE or event.get("replaces_pick") or event.get("screen_moved") \
                or event.get("unapplied_user_choice"):
            return "protect"
        if any(first.matches(signature) for first in self.paused):
            return "ask_user" if guard == "pending_form_selections" and event.get("context") == "cta" else "warn"
        self.paused.append(signature)
        return "pause_once"


class GuardPolicyMixin:
    def _cards_allowed(self) -> bool:
        return bool(getattr(self, "user_choice_enabled", False)) and bool(self._current_user_choice_mode()[0])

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
        dev = getattr(getattr(self, "ctx", None), "device", None)
        signature = action_signature(
            name, args, elements, svg,
            int(getattr(dev, "device_width", 0) or 0), int(getattr(dev, "device_height", 0) or 0),
        )
        decision = policy.decide(event, signature)
        if decision == "ask_user" and not self._cards_allowed():
            decision = "warn"
        event["policy"] = decision
        if decision != "warn":
            return note
        self._pass_with_advice(event["guard"])
        return None

    def _pass_with_advice(self, guard: str) -> None:
        self._guard_advice[guard] = _ADVICE[guard]
        self._last_guard_event = None
