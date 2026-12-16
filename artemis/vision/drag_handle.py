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

"""The grab bar of a bottom sheet (L-168).

A bottom sheet (often a promo / ad panel with no close button) shows a short, thin,
horizontally centred bar at its top edge. The converter draws it as an unnumbered
``<rect data-kind="block">``, so the model did not know it was there and scrolled
the list inside the sheet instead (run a3447c12: the sheet stayed open). Pure
geometry: a bar this shape, centred on the screen, is a grab bar on any app.
"""

from __future__ import annotations

import re
from typing import Any

# Written on the bar itself: a small model reads the element, not the legend, and took the sheet's list for
# the page it was asked to work on (device_pages promo_form, run 8cd89bc0: it tapped the address bar).
HANDLE_LABEL = "grab bar of a sheet covering the page: swipe with this target closes the sheet"

_BLOCK = re.compile(
    r'<rect data-kind="block"(?![^>]*\bdata-i=)( x="(\d+)" y="(\d+)" width="(\d+)" height="(\d+)")'
)


def is_drag_handle(box: tuple[int, int, int, int], width: int, height: int) -> bool:
    """Short thin bar centred horizontally, above the bottom fifth of the screen."""
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    if bh <= 0 or bw <= 0:
        return False
    return (
        bh <= max(6, 0.012 * height)
        and 0.04 * width <= bw <= 0.2 * width
        and bw >= 4 * bh
        and abs((x1 + x2) / 2 - width / 2) <= 0.04 * width
        and y1 < 0.8 * height
    )


def _label_right_above(box: tuple[int, int, int, int], els: list[dict[str, Any]], height: int) -> bool:
    x1, y1, x2, _ = box
    for e in els:
        b = e.get("bounds")
        if not b or not str(e.get("label") or "").strip():
            continue
        if b[2] > x1 and b[0] < x2 and y1 - 0.02 * height <= b[3] <= y1 + 2:
            return True
    return False


def mark_drag_handles(
    svgs: tuple[str, str], els: list[dict[str, Any]], width: int, height: int
) -> tuple[str, str]:
    """Number each grab bar as ``data-kind="drag-handle"`` (appended to ``els`` after the
    last index, so data-i stays dense) in both SVGs. At most one: the topmost bar."""
    trimmed, full = svgs
    for m in _BLOCK.finditer(trimmed):
        x, y, bw, bh = (int(m.group(i)) for i in range(2, 6))
        if not is_drag_handle((x, y, x + bw, y + bh), width, height):
            continue
        if _label_right_above((x, y, x + bw, y + bh), els, height):
            continue  # an underline under a centred tab / heading, not a grab bar
        n = max((int(e["index"]) for e in els), default=0) + 1
        old = f'<rect data-kind="block"{m.group(1)}'
        new = f'<rect data-kind="drag-handle" data-i="{n}" data-label="{HANDLE_LABEL}"{m.group(1)}'
        trimmed = trimmed.replace(old, new, 1)
        full = full.replace(old, new, 1)
        els.append({"index": n, "kind": "drag-handle", "label": HANDLE_LABEL, "bounds": [x, y, x + bw, y + bh], "state": ""})
        break
    return trimmed, full
