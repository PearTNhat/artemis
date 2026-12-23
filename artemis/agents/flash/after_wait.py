"""What the system read before it waited for the user may be out of date when the answer comes (L-269).

The user can scroll, tick or open another page while a card is up. Whatever the system does by itself after the
answer starts from a screen read again; a tap planned before the card is sent only if it still aims at the same thing.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

from artemis.agents.flash.form_answer_scope import page_texts
from artemis.agents.flash.guard_policy import action_signature
from artemis.clients.screen_client_factory import DeviceOfflineError
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

_TOP_BAR, _NAV_BAR = 0.045, 0.975  # the clock and the gesture bar say nothing about the page
_BLOCK = 16  # of the quarter-size frame: a tick box fills a good part of one
_BLOCK_DIFF = 3.0
_KNOWN_FORM = 0.7


def frame_changed(before: Any, now: Any) -> bool:
    """Any small part of the page differs; ``True`` too when a frame cannot be read."""
    import numpy as np
    from PIL import Image

    grays = []
    for shot in (before, now):
        try:
            raw = shot if isinstance(shot, (bytes, bytearray)) else Path(str(shot)).read_bytes()
            with Image.open(BytesIO(raw)) as im:
                small = im.convert("L").resize((max(1, im.width // 4), max(1, im.height // 4)), Image.Resampling.BOX)
        except (OSError, ValueError):
            return True
        grays.append(np.asarray(small, dtype=np.int16))
    a, b = grays
    if a.shape != b.shape:
        return True
    h, w = a.shape
    diff = np.abs(a - b)[int(_TOP_BAR * h): int(_NAV_BAR * h)]
    rows, cols = diff.shape[0] // _BLOCK, w // _BLOCK
    if not rows or not cols:
        return bool(diff.mean() > _BLOCK_DIFF)
    blocks = diff[: rows * _BLOCK, : cols * _BLOCK].reshape(rows, _BLOCK, cols, _BLOCK).mean(axis=(1, 3))
    return bool(blocks.max() > _BLOCK_DIFF)


def _page(elements: list[dict] | None, height: int) -> list[dict]:
    """Without the status bar: its clock is not a change of the page."""
    return [e for e in elements or [] if isinstance(e, dict)
            and not (e.get("bounds") and height and e["bounds"][3] <= _TOP_BAR * height)]


def tap_still_aims(
    name: str, args: dict[str, Any], before: list[dict] | None, now: list[dict] | None, width: int, height: int
) -> bool:
    """The tap planned on ``before`` meets the same control at the same place of the same screen in ``now``."""
    old, new = _page(before, height), _page(now, height)
    planned = action_signature(name, args, old, None, width, height)
    if not planned.targets or any(t.center is None for t in planned.targets):
        return False
    there = []
    for t in planned.targets:
        x, y = t.center
        for e in new:
            b = e.get("bounds")
            if b and b[0] <= x <= b[2] and b[1] <= y <= b[3]:
                found = action_signature("click", {"target": e.get("index")}, new, None, width, height)
                if found.targets and t.matches(found.targets[0]):
                    there.append(t)
                    break
    return len(there) == len(planned.targets) and planned.matches(
        type(planned)(action_signature(name, {}, new).screen, name, planned.targets))


def same_view(before: list[dict] | None, now: list[dict] | None, height: int) -> bool:
    """The whole screen is the one from before, not only the place of the button."""
    old, new = _page(before, height), _page(now, height)
    return bool(old and new) and action_signature("", {}, old).matches(action_signature("", {}, new))


class AfterWaitMixin:
    async def _moved_since_asked(self, state: Any) -> bool:
        """After "yes, tap it": the yes was for the screen the user was asked on."""
        asked_on = getattr(state, "indexed_elements", None)
        return state is not None and await self._read_after_wait(state) and not same_view(
            asked_on, state.indexed_elements, self._screen_size(asked_on)[1])

    def _form_still_open(self, state: Any) -> bool:
        """The screen is a part of the answered form. Two forms may share a button and an option name, so most of
        what is on screen must be known from the form, or the form's own title or unpicked options must show."""
        now = getattr(state, "indexed_elements", None)
        saved = getattr(self, "_form_probe_map", None) or {}
        known = set().union(*(page_texts(sc.get("els")) for sc in saved.get("screens") or []))
        texts = page_texts(now)
        if texts and len(texts & known) >= _KNOWN_FORM * len(texts):
            return True
        return bool(self._screen_shows_form(now))

    async def _read_after_wait(self, state: Any) -> bool:
        """Bring ``state`` to the screen of now. ``True`` when it is not the screen the user was asked on; it holds
        no elements then if it could not be read, so nothing can aim at old rows. One picture when nothing moved."""
        live = await self._capture_live_shot_bytes(state)
        if live and not frame_changed(getattr(state, "latest_screenshot", None), live):
            return False
        try:
            read = await self._refresh_live_state(state)
        except DeviceOfflineError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(f"Reading the screen after the user's answer failed: {exc!r}")
            read = False
        if not read:
            logger.warning("The screen could not be read after the user's answer; nothing is aimed with the old one")
            state.indexed_elements = []
        return True
