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

"""A panel the app slid over the page to promote something is not the list the user asked to choose from (L-322).

Only a grab bar on the screen makes the system ask what the panel is, and only when a pick card is about to open: a panel
can also be a step of the task (an address, a branch, a size). The model closes it; the system never does.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.svg_choice import _letters, _text
from artemis.agents.flash.user_rules import unpack_note

OFFER_PANEL_PROMPT = """A phone app shows a panel that slid up over the page the user was on. Decide what the panel is.

USER'S GOAL: {goal}
USER'S LATER INSTRUCTIONS: {notes}

TEXT ON THE PANEL, top to bottom:
{screen}

- "offer": the app put it there by itself to promote something: a sale, a deal, a recommendation, a new feature. Its entries may look like what the goal wants, but the user's own way there (a search, a section, a form) is on the page under it.
- "step": it asks for something needed to go on: an address, a branch, a time, a size, options, a sorting, a permission.
"goal_names_it": true only when the words of the goal or of an instruction ask for this offer itself (this sale, these deals), not when they only name the kind of thing sold in it.

Return ONLY one JSON object: {{"panel": "offer" | "step", "goal_names_it": true | false}}"""


def panel_on(elements: Any) -> tuple[int, list[str]] | None:
    """The index of the grab bar and the texts under it."""
    listed = [e for e in elements or [] if isinstance(e, dict) and e.get("bounds")]
    bar = next((e for e in listed if e.get("data_kind") == "drag-handle" and isinstance(e.get("index"), int)), None)
    if bar is None:
        return None
    return bar["index"], [_text(e)[:80] for e in listed
                          if e is not bar and e["bounds"][1] >= bar["bounds"][1] and _letters(_text(e)) >= 2]


class OfferPanelMixin:
    async def _offer_panel_note(self, elements: Any) -> str | None:
        """Said once per panel: this list is an offer the goal does not ask for. Sent again, the user is asked."""
        panel = panel_on(elements)
        if panel is None or not panel[1]:
            return None
        bar, texts = panel
        known = getattr(self, "_told_panels", None)
        if not isinstance(known, list):
            known = self._told_panels = []
        seen = {self._label_fold(t) for t in texts}
        if any(len(seen & old) * 2 >= len(seen) for old in known):
            return None
        known.append(seen)
        notes = [unpack_note(str(n))[1] for n in getattr(getattr(self, "user_rules", None), "notes", None) or []]
        data = await self._ask_pick_model(OFFER_PANEL_PROMPT.format(
            goal=str(getattr(self, "goal", "") or "")[:600], notes="; ".join(notes[-5:]) or "(none)",
            screen="\n".join(texts[:40])))
        if not data or data.get("panel") != "offer" or data.get("goal_names_it") is not False:
            return None
        self._last_guard_event = {"guard": "offer_panel", "target": bar}
        return (
            "Not sent: this list is in a panel the app slid over the page to promote something, which the goal does not "
            f"ask for. Close it (swipe target=[{bar}] direction='down', or press_key BACK) and go on with the goal on "
            "the page under it. If the user does need this panel, send the same action again."
        )
