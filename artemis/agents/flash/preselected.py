"""Options the app had chosen before the card was shown: the card shows them ticked, and one the user unticks there is
cleared on the phone (L-302)."""

from __future__ import annotations

from typing import Any


def unticked_options(answer: dict[str, Any], pending: dict[str, Any], kept: list[str]) -> list[dict[str, str]]:
    """What the user unticked on the card. Only an answer that says so counts: the command line and older cards list
    the picks alone. One of a choose-one group is replaced by another pick, never cleared."""
    asked = {str(i) for i in answer.get("unselected_ids") or []} - set(kept)
    options = {str(o.get("id")): o for o in pending.get("options") or [] if isinstance(o, dict)}
    out = []
    for g in pending.get("groups") or [{"option_ids": list(options), "multi_select": pending.get("multi_select")}]:
        for oid in map(str, g.get("option_ids") or []):
            if oid in asked and g.get("multi_select") and options.get(oid, {}).get("selected"):
                out.append({"id": oid, "group": str(g.get("title") or ""), "label": str(options[oid].get("label") or "")})
    return out


def picks_to_clear(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """The unticked options as work for the form applier."""
    return [
        {"group": u["group"], "label": u["label"], "off": True, "verified": False, "seen": False,
         "no_effect_near_bottom": False}
        for u in answer.get("unselected") or []
    ]


def cleared_note(picks: list[dict[str, Any]]) -> str:
    cleared, left = ([f"'{p['label']}'" for p in picks if p.get("off") and bool(p.get("verified")) is ok] for ok in (True, False))
    note = f" The system also cleared {', '.join(cleared)}, which the user unticked." if cleared else ""
    if left:
        note += (f" The user unticked {', '.join(left)}, chosen beforehand by the app: find the row and tap it once if "
                 "it still shows as selected.")
    return note
