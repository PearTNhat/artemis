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

"""What the logged ticks of a form card prove (``form_apply/*.json``), apart from what the run reported."""

from __future__ import annotations

from typing import Any


def form_evidence(applies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What proves that the picks of each form card are on the phone, whatever the run said about them.

    ``VERIFIED``: every pick was read as ticked, and every box the user unticked (``off``) as empty. ``CONTRADICTED``:
    a box was read as the opposite after its last tap. ``UNKNOWN``: anything else, such as a button without a tick or a
    pick that was never reached. Runs before L-337 did not log ``off``: an unticked box of theirs counts as a pick."""
    out = []
    for summary in applies:
        last: dict[tuple[str, str], str] = {}
        off: set[tuple[str, str]] = set()
        tapped = 0
        for e in summary.get("events") or []:
            pick = (str(e.get("group") or ""), str(e.get("label") or ""))
            if e.get("event") == "already_selected":
                last[pick] = "ticked"
            elif e.get("event") == "already_clear":
                last[pick] = "empty"
                off.add(pick)
            elif e.get("event") == "tapped":
                tapped += 1
                box = e.get("kind") in ("checkbox", "radio", "switch")
                (off.add if e.get("off") else off.discard)(pick)
                last[pick] = {"filled": "ticked", "cleared": "empty"}.get(str(e.get("tick")), "unread") if box else "unread"
        chosen = int(summary.get("total_count") or 0)
        if not chosen:
            continue
        ticked = sum(v == "ticked" for p, v in last.items() if p not in off)
        empty = [p[1] for p, v in last.items() if v == "empty" and p not in off]
        still_on = [p[1] for p, v in last.items() if v == "ticked" and p in off]
        cleared = all(last[p] == "empty" for p in off)
        level = "CONTRADICTED" if empty or still_on else "VERIFIED" if ticked >= chosen and cleared else "UNKNOWN"
        out.append({"level": level, "chosen": chosen, "tapped": tapped, "ticked": min(ticked, chosen), "empty": empty,
                    "still_on": still_on,
                    "unread": [label for (_, label), v in last.items() if v == "unread"]})
    return out
