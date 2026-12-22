"""A tap sequence sent one tap at a time while a rule against a final step is armed (L-256).

The points of a sequence are judged on the screen before the first tap, then went out 50 ms apart: when the first tap
opened another page, the next one could land on its order button. What a point was before says nothing about what is
there now, so every tap after the first is checked, also one on a harmless control. Without a rule the sequence stays
one call: it is what catches controls that hide by themselves.
"""

from __future__ import annotations

import asyncio
from typing import Any

from artemis.mcp.commitment_gate import CommitmentBlockError, TargetMovedError, robust_parse_bounds
from artemis.mcp.stale_field_guard import PAGE_MOVED_SHARE, page_moved_share

_SETTLE_MS = 600


class SequenceStoppedError(TargetMovedError):
    """Some taps of the sequence were sent, the rest not."""

    def __init__(self, sent: int, total: int, point: Any, why: str) -> None:
        CommitmentBlockError.__init__(
            self,
            f"Tapped {sent} of {total} points, then stopped before {list(point)}: {why}. The current screen follows: "
            "read it, and tap what is still needed there. Do not repeat the taps already sent.",
            hard=False,
        )


async def tap_checked_sequence(
    executor: Any, session: Any, wire_name: str, wire_args: dict[str, Any], state: Any,
    index_elements: list[dict[str, Any]] | None,
) -> Any:
    """The result of the last tap. Raises ``SequenceStoppedError`` before a tap whose target or page has changed."""
    points = list(wire_args["sequence"])
    width, height = executor._screen_size()
    listed = executor._index_elements(state, index_elements)
    seen = getattr(executor, "pre_screenshot_bytes", None)
    if not isinstance(seen, (bytes, bytearray)):
        seen = await executor._capture_live_bytes(session)
    res = None
    for sent, point in enumerate(points):
        if sent:
            # an app needs time to open the next page: right after the tap the old one is still shown
            if await executor._wait_screen_settled(session, "click", {}, _SETTLE_MS) is None:
                await asyncio.sleep(_SETTLE_MS / 1000)
            element = executor._resolve_element_for_point(listed, point, width, height, target_index=None)
            bounds = robust_parse_bounds(element.get("bounds")) if isinstance(element, dict) else None
            try:
                live = await executor._verify_live_target_unchanged(
                    session, bounds, point, width, height, baseline=bytes(seen))
            except TargetMovedError as err:
                raise SequenceStoppedError(sent, len(points), point, "the screen there changed") from err
            except CommitmentBlockError as err:
                raise SequenceStoppedError(sent, len(points), point, "the screen could not be read") from err
            share = page_moved_share(bytes(seen), live)
            if share is None or share >= PAGE_MOVED_SHARE:
                raise SequenceStoppedError(sent, len(points), point, "another page is shown")
        res = await session.call(wire_name, {**wire_args, "sequence": [point]})
        if not res.ok:
            return res
    return res.model_copy(update={"message": f"Tapped in sequence at {'; '.join(str(list(p)) for p in points)} (normalized)."})
