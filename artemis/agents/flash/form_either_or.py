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

"""A text box and the switch under it that leaves the box out: one choice on the card, not two (L-251).

Run 1a916c5c: a required box with a "does not apply" switch under it. Turning the switch on locks the box, so an answer
with both cannot be applied. Position alone does not tell this switch from "save this address" (L-196), so the model
reads the two names; without its answer both stay independent.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.form_extras import _matches, is_text_box
from artemis.agents.flash.svg_choice import _box, _kind, _text, without_overlay

EITHER_RULE = "Chỉ chọn một: nhập chữ hoặc bật mục này"

REPLACES_BOX_PROMPT = """On a form of a phone app, a switch sits right under a text box. Decide whether turning the switch on says that the box is not needed (it does not apply, there is none). A switch that saves, shares, subscribes or sets something else does not. If you are not sure, answer false.

TEXT BOX: {box}
SWITCH: {switch}

Return ONLY one JSON object: {{"replaces_box": true|false}}"""


def switches_under_boxes(elements: Any) -> list[tuple[str, str]]:
    """``(box name, switch name)`` where the switch is the first control under the box, within one box height."""
    els = [(e, b) for e in without_overlay(elements) if (b := _box(e)) and _text(e)]
    out = []
    for box_el, bb in els:
        if not is_text_box(box_el):
            continue
        below = [(b[1], e) for e, b in els if b[1] >= bb[3] - 4
                 and (is_text_box(e) or _kind(e) in ("switch", "checkbox", "radio", "block", "outline"))]
        if not below:
            continue
        top, first = min(below, key=lambda x: x[0])
        if _kind(first) in ("switch", "checkbox") and top - bb[3] <= bb[3] - bb[1]:
            out.append((_text(box_el), _text(first)))
    return out


def both_given(field: dict[str, Any], text: str, chosen: set[str], options: list[dict[str, Any]]) -> str | None:
    """The message to the user when a box has text and the option that leaves it out is chosen too."""
    oid = str(field.get("or_option") or "")
    if not text or not oid or oid not in chosen:
        return None
    label = next((str(o.get("label") or "") for o in options if str(o.get("id")) == oid), "")
    return f"'{field['label']}': chỉ chọn một, nhập chữ hoặc chọn '{label}'."


class FormEitherOrMixin:
    async def _mark_box_alternatives(self, norm_args: dict[str, Any], state: Any) -> None:
        fields = (norm_args.get("extras") or {}).get("fields") or []
        options = [o for o in norm_args.get("options") or [] if isinstance(o, dict)]
        if not fields or not options:
            return
        probe = getattr(self, "_form_probe_map", None) or {}
        pages = [s.get("els") for s in probe.get("screens") or [] if isinstance(s, dict)]
        pages.append(getattr(state, "indexed_elements", None))
        for box, switch in dict.fromkeys(p for page in pages for p in switches_under_boxes(page)):
            field = next((f for f in fields if not f.get("or_option") and _matches(str(f.get("label") or ""), box)), None)
            hits = [o for o in options if self._label_fold(o.get("label")) == self._label_fold(switch)]
            if field is None or len(hits) != 1:
                continue
            reply = await self._ask_pick_model(REPLACES_BOX_PROMPT.format(box=box, switch=switch))
            if not isinstance(reply, dict) or reply.get("replaces_box") is not True:
                continue
            oid = field["or_option"] = str(hits[0].get("id"))
            for g in norm_args.get("groups") or []:
                if isinstance(g, dict) and [str(i) for i in g.get("option_ids") or []] == [oid]:
                    g["rule"] = EITHER_RULE
