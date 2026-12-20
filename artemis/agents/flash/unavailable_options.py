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

"""Carry the SVG ``unavailable`` flag of a screen's option groups onto the card options.

The flag itself comes from the SVG reader (``choice_controls.mark_disabled`` measures the real text pixels of
each row, L-163/L-203); nothing is measured here (L-214 retired the XML-era ``dimmed_options`` scanner).
"""

from typing import Any

from artemis.agents.flash.user_choice import UNAVAILABLE_NOTE, normalize_choice_label


def unavailable_pairs(groups: list[dict[str, Any]] | None) -> list[tuple[str, str]]:
    """``(group title, option label)`` of every option the screen's groups flag as unavailable."""
    return [
        (str(g.get("title") or ""), str(o.get("label") or ""))
        for g in groups or []
        for o in g.get("options") or []
        if isinstance(o, dict) and o.get("unavailable") and o.get("label")
    ]


def set_unavailable(opt: dict[str, Any]) -> None:
    """Flag one card option as not selectable and add the note the user reads."""
    opt["unavailable"] = True
    detail = str(opt.get("detail") or "").strip()
    if UNAVAILABLE_NOTE not in detail:
        opt["detail"] = f"{detail}, {UNAVAILABLE_NOTE}" if detail else UNAVAILABLE_NOTE


def apply_unavailable_to_options(options: list[dict[str, Any]], flagged: list[tuple[str, str]]) -> int:
    """Flag card options (flat ``ask_user_choice`` list) matching ``flagged`` ``(group, label)`` pairs.

    A pair with a group title matches only an option of that group; options the model gave without a group
    match on the label alone.
    """
    keys = {(normalize_choice_label(t), normalize_choice_label(lab)) for t, lab in flagged}
    labels = {k[1] for k in keys}
    n = 0
    for opt in options:
        if not isinstance(opt, dict) or "kind" in opt or opt.get("unavailable"):
            continue
        nl = normalize_choice_label(str(opt.get("label") or ""))
        ng = normalize_choice_label(str(opt.get("group") or ""))
        if (ng, nl) in keys or (not ng and nl in labels):
            set_unavailable(opt)
            n += 1
    return n
