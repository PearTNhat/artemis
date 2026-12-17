"""A tap that lands on a notification over the app: hide the notification first (L-178).

A heads-up notification is outside the app. Left alone it does no harm (its elements are flagged
``overlay`` and the model is told to ignore them), but a tap on the spot it covers would press the
notification instead of the page. The system then flicks it up into the shade (the existing
``swipe(target=<overlay data-i>)`` gesture, ``action_executor._banner_swipe``), the screen is observed
again, and the tap is handed back to the model to aim on the new screen.

Geometry only (AGENTS §2.7): the banner box comes from ``vision/overlay_banner.py``.
"""

from __future__ import annotations

import logging
from typing import Any

from artemis.agents.flash.nameless_card_guard import _is_point, tap_targets

logger = logging.getLogger(__name__)

TAP_TOOLS = ("click", "long_press", "click_sequence", "input_text")


def _center(el: dict[str, Any]) -> tuple[float, float] | None:
    c = el.get("center")
    if isinstance(c, (list, tuple)) and len(c) == 2:
        return float(c[0]), float(c[1])
    b = el.get("bounds")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        return (float(b[0]) + float(b[2])) / 2, (float(b[1]) + float(b[3])) / 2
    return None


def tap_points_on_banner(
    name: str,
    args: dict,
    listed: list[dict[str, Any]],
    box: Any,
    width: int | None,
    height: int | None,
) -> bool:
    """True when one of the action's taps lands on the banner ``box`` (pixels)."""
    if name not in TAP_TOOLS or not isinstance(args, dict):
        return False
    if not (isinstance(box, (list, tuple)) and len(box) == 4):
        return False
    by_index = {el.get("index"): el for el in listed if isinstance(el, dict)}
    for t in tap_targets(name, args):
        pt = None
        if _is_point(t):
            if width and height:
                pt = (float(t[0]) * width / 1000, float(t[1]) * height / 1000)
        elif isinstance(t, int) and not isinstance(t, bool) and t in by_index:
            el = by_index[t]
            if el.get("overlay"):
                return True
            pt = _center(el)
        if pt and box[0] <= pt[0] <= box[2] and box[1] <= pt[1] <= box[3]:
            return True
    return False


class BannerGuardMixin:
    """``FlashRunner`` side of the guard: flicks the banner away and refuses the tap once per banner."""

    async def _tap_under_banner(
        self,
        name: str,
        args: dict,
        index_elements: list[dict] | None,
        state: Any,
        tc_id: str,
    ) -> str | None:
        ctx = getattr(self, "ctx", None)
        box = getattr(ctx, "last_svg_banner", None)
        if not box:
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        if not isinstance(listed, list):
            return None
        device = getattr(ctx, "device", None)
        w, h = getattr(device, "device_width", None), getattr(device, "device_height", None)
        if not tap_points_on_banner(name, args, listed, box, w, h):
            return None
        tried = getattr(self, "_banner_hide_tries", None)
        if not isinstance(tried, set):
            tried = self._banner_hide_tries = set()
        key = tuple(int(v) // 24 for v in box)
        if key in tried:
            return None  # flicked once and it is still there: let the tap through
        overlay_idx = next((el.get("index") for el in listed if isinstance(el, dict) and el.get("overlay")), None)
        executor = getattr(self, "executor", None)
        if overlay_idx is None or executor is None or not hasattr(executor, "execute"):
            return None
        tried.add(key)
        from artemis.clients.screen_client_factory import DeviceOfflineError

        try:
            res = await executor.execute(
                "swipe", {"target": overlay_idx, "direction": "down"}, f"{tc_id}_banner_hide", state
            )
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.debug(f"Banner hide skipped: {exc}")
            return None
        self._last_guard_event = {
            "guard": "tap_under_banner",
            "target": args.get("target") if name != "click_sequence" else args.get("targets"),
            "target_desc": args.get("target_description"),
            "banner": list(box),
            "hide_status": getattr(res, "status", ""),
        }
        return (
            "Tap not sent: a notification from outside this app was over that spot, so the tap would have "
            "pressed the notification. It was flicked away and the screen was observed again; the element "
            "indexes may have changed. Aim the tap again on the new screen."
        )
