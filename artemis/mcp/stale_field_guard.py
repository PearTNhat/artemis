"""Right before a tap or typing: is the target still where the model saw it? (L-179, L-181)

Run bb54c25d: the page was only a skeleton when the model looked; the content loaded while it was thinking and
a promo banner took the place of the search box. The tap opened the promo and the result still said "Typed".

One check for ``click``, ``long_press`` and ``input_text``, pixels only, inside the target's box, as the last thing
before the device call. Two strengths:

- ordinary step: a failed screenshot lets it through, and it is refused at most once in a row for a spot, so a
  control drawn over a video can still be used;
- step the safety judge had to rule on (``judged``): judging takes seconds, so the target is compared again with the
  frame that was judged. A failed screenshot or a target that keeps changing is always refused.

A refused step returns the new screen. It is not a forbidden step: ``commitment_blocked`` stays off.
"""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

from artemis.mcp.commitment_gate import CommitmentBlockError, JudgedTarget, TargetMovedError, robust_parse_bounds
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

SAME_SPOT = 15  # of 1000
JUST_CHECKED_S = 0.5  # a cached verdict: the frame that was judged is still the live one


async def ensure_target_in_place(
    executor: Any,
    session: Any,
    raw_name: str,
    point: Any,
    target: Any,
    state: Any,
    index_elements: list[dict[str, Any]] | None,
    judged: list[JudgedTarget] | None = None,
    *,
    ordinary: bool = True,
) -> None:
    """Raises ``TargetMovedError`` when the target is gone from its place. ``ordinary=False``: judged steps only."""
    width, height = executor._screen_size()
    whole_box = raw_name == "input_text"
    if judged:
        for item in judged:
            if time.monotonic() - item.at >= JUST_CHECKED_S:
                await executor._verify_live_target_unchanged(
                    session, item.bounds, item.point, width, height, baseline=item.frame, whole_box=whole_box
                )
        return
    last, executor._moved_target_refused = getattr(executor, "_moved_target_refused", None), None
    if not ordinary or not point or not isinstance(getattr(executor, "pre_screenshot_bytes", None), (bytes, bytearray)):
        return
    if last and all(abs(a - b) <= SAME_SPOT for a, b in zip(last, point)):
        return
    index = target if isinstance(target, int) and not isinstance(target, bool) else None
    seen = executor._index_elements(state, index_elements)
    el = executor._resolve_element_for_point(seen, point, width, height, target_index=index)
    bounds = robust_parse_bounds(el.get("bounds")) if isinstance(el, dict) else None
    try:
        await executor._verify_live_target_unchanged(session, bounds, point, width, height, whole_box=whole_box)
    except TargetMovedError:
        executor._moved_target_refused = list(point)
        raise
    except CommitmentBlockError as e:
        logger.debug(f"Target check before {raw_name} skipped: {e}")  # cannot compare: act as before


async def observe_after_move(executor: Any, session: Any, state: Any) -> tuple[Any, bytes | None]:
    """The screen as it is now, handed to ``state`` and the executor like any observation."""
    logger.info("The target moved before the action: nothing sent, the screen is observed again.")
    obs = await session.observe(settle_ms=600)
    shot = None
    if getattr(obs, "ok", False) and getattr(obs, "screenshot_path", None):
        try:
            shot = Path(obs.screenshot_path).read_bytes()
        except (OSError, TypeError):
            shot = None
    if getattr(obs, "ok", False) and getattr(obs, "hierarchy_ok", False):
        if state is not None:
            state.indexed_points = [e["center"] for e in obs.elements]
            state.indexed_elements = obs.elements
            state.screen_scrollable = obs.scrollable
            if getattr(obs, "screenshot_path", None):
                state.latest_screenshot = obs.screenshot_path
        executor.record_observation(obs.elements, shot)
    return obs, shot
