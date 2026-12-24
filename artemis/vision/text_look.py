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

"""How a line of text is printed: colour of the letters, colour behind them, height of one line (L-303).

The colours tell a name from a tag printed beside it (white letters on a filled label), which no wording can."""

from __future__ import annotations

from typing import Any


def _center(b: Any) -> tuple[float, float]:
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def add_text_look(els: list[dict[str, Any]], raws: list[dict[str, Any]]) -> None:
    """Copies ``ink``, ``paper`` and ``line_h`` from the converter's own text items onto the numbered elements."""
    texts = [r for r in raws if r.get("kind") == "text" and r.get("color") and r.get("bg")]
    for e in els:
        b = e.get("bounds")
        if e.get("kind") != "text" or not b:
            continue
        x, y = _center(b)
        own = [r for r in texts if r["box"][0] <= x <= r["box"][2] and r["box"][1] <= y <= r["box"][3]]
        if not own:
            continue
        r = min(own, key=lambda r: abs(_center(r["box"])[0] - x) + abs(_center(r["box"])[1] - y))
        heights = sorted(line[0][3] - line[0][1] for line in r.get("lines") or []) or [r["box"][3] - r["box"][1]]
        e.update(ink=r["color"], paper=r["bg"], line_h=int(heights[len(heights) // 2]))
