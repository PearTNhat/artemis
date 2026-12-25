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

"""What answers each item a form marks as required, written on the card once (L-315).

The card in the browser and the check of the answer each had their own rule, so one let through what the other refused:
text typed into a box under another name than its group. Both read this list now.
"""

from __future__ import annotations

from typing import Any


def required_answers(card: dict[str, Any]) -> list[dict[str, Any]]:
    """One of ``option_ids`` or text in one of ``field_ids`` answers the item. ``may_stay_empty``: a box with no known
    switch; the form may still take it empty, or have a switch that was not recognised (L-189), so it is said once."""
    from artemis.agents.flash.user_choice import fold_choice_label

    fields = [f for f in (card.get("extras") or {}).get("fields") or [] if isinstance(f, dict) and f.get("id")]
    groups = [g for g in card.get("groups") or [] if isinstance(g, dict)]
    usable = {str(o.get("id")) for o in card.get("options") or []
              if isinstance(o, dict) and "kind" not in o and not o.get("unavailable")}
    name = lambda x: fold_choice_label(str(x or ""))  # noqa: E731
    out = []
    for g in groups:
        ids = [str(i) for i in g.get("option_ids") or []]
        if g.get("required") and usable & set(ids):
            boxes = [str(f["id"]) for f in fields if str(f.get("or_option") or "") in ids or name(f.get("label")) == name(g.get("title"))]
            out.append({"label": str(g.get("title") or ""), "option_ids": ids, "field_ids": boxes})
    covered = {i for item in out for i in item["field_ids"]}
    for f in fields:
        if not f.get("required") or str(f["id"]) in covered:
            continue
        ids = [str(f["or_option"])] if f.get("or_option") else [
            str(i) for g in groups if name(g.get("title")) == name(f.get("label")) for i in g.get("option_ids") or []]
        item = {"label": str(f.get("label") or ""), "option_ids": ids, "field_ids": [str(f["id"])]}
        out.append(item if f.get("or_option") else {**item, "may_stay_empty": True})
    return out


def open_required(card: dict[str, Any], ids: list[str], answer: dict[str, Any], unticked: set[str]) -> list[str]:
    """Labels of the required items this answer leaves open. A star on a parent heading ("Delivery *" over two ways of
    delivery) asks for one choice in all, so its sub-groups are not marked (L-252)."""
    typed = {str(v.get("id")) for v in answer.get("field_values") or [] if isinstance(v, dict) and str(v.get("text") or "").strip()}
    chosen = set(ids) | {str(o.get("id")) for o in card.get("options") or [] if isinstance(o, dict)
                         and "already selected" in str(o.get("detail") or "") and str(o.get("id")) not in unticked}
    return [item["label"] for item in required_answers(card)
            if not item.get("may_stay_empty") and not chosen & set(item["option_ids"]) and not typed & set(item["field_ids"])]
