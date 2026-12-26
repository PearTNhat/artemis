"""Keeps a form card to what the user still has to give (L-259).

Run 2755d873: the app rejected a form over one text box. The card showed the option group the user had answered a
minute before, and the box twice: once to write in and once as an option to tick. The ticked "option" was then
searched for on the page for a minute, since no such control exists.
"""

from __future__ import annotations

from collections.abc import Iterable
from difflib import SequenceMatcher
from typing import Any

from artemis.agents.flash.svg_choice import _flag, _kind, _text
from artemis.agents.flash.user_choice import fold_choice_label

_CONTROLS = ("radio", "checkbox", "switch")


def _name(text: Any) -> str:
    return fold_choice_label(str(text or "").rstrip(" *"))


def _same_title(a: Any, b: Any) -> bool:
    """One title read twice: a letter or two may differ inside a word ("dẫn" / "oan" in run 2755d873), a number or a
    single letter may not ("Size 1" / "Size 2")."""
    one, two = _name(a).split(), _name(b).split()
    return bool(one) and len(one) == len(two) and all(
        x == y or (len(x) >= 3 and x.isalpha() and y.isalpha() and SequenceMatcher(None, x, y).ratio() >= 0.6)
        for x, y in zip(one, two)) and 2 * sum(x == y for x, y in zip(one, two)) >= len(one)


def groups_from_memory(groups: list[dict[str, Any]], known: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The groups of a page read from its middle, with the title and the options they had when the form was read whole
    (L-342). Only a group whose every option is in exactly one known group: a new group stays as it was read."""
    out: list[dict[str, Any]] = []
    for g in groups:
        options = [o for o in g.get("options") or [] if isinstance(o, dict)]
        names = {_name(o.get("label")) for o in options} - {""}
        fits = [k for k in known if names and names <= {_name(x) for x in k.get("options") or []}]
        if len(names) < 2 or len(fits) != 1 or not fits[0].get("title"):
            out.append(g)
            continue
        here = {_name(o.get("label")): o for o in options}
        if (same := next((o for o in out if o.get("title") == fits[0]["title"]), None)) is not None:
            same["options"] = [here.get(_name(o.get("label")), o) for o in same["options"]]
            continue
        gone = {_name(x) for x in fits[0].get("unavailable") or []}
        out.append({**g, "title": fits[0]["title"], "options": [
            here.get(_name(x)) or {"label": x, **({"unavailable": True} if _name(x) in gone else {})}
            for x in fits[0]["options"]]})
    return out


def _controls(pages: Iterable[Any]) -> list[dict[str, Any]]:
    return [e for page in pages for e in page or [] if isinstance(e, dict) and _kind(e) in _CONTROLS]


def _keep(card: dict[str, Any], gone: set[str]) -> None:
    card["options"] = [o for o in card["options"] if str(o.get("id")) not in gone]
    groups = [{**g, "option_ids": [i for i in g.get("option_ids") or [] if str(i) not in gone]}
              for g in card.get("groups") or []]
    if card.get("groups"):
        card["groups"] = [g for g in groups if g["option_ids"]]


def without_box_options(card: dict[str, Any], boxes: Iterable[Any], pages: list[Any]) -> None:
    """Drops options that are only the name of a text box. A switch or tick box of that name is a real option."""
    names = {_name(b) for b in boxes} - {""}
    names -= {_name(_text(e)) for e in _controls(pages)}
    _keep(card, {str(o.get("id")) for o in card.get("options") or [] if _name(o.get("label")) in names})


def without_answered_groups(
    card: dict[str, Any], asked: Iterable[Any], answered: list[dict[str, Any]], pages: list[Any]
) -> None:
    """Drops groups the user answered before whose choice is still ticked, unless the model asks about them
    (``asked``: the labels of its own options) or nothing else would be left to ask. What was dropped stays under
    ``answered_groups``: it is still part of this form. Another group can have the same options, so the title and the
    ticks of the group itself must fit (L-260)."""
    asked_names = {_name(a) for a in asked}
    on_page = {_name(_text(e)) for e in _controls(pages)
               if _flag(e, "checked") or {"checked", "selected", "on"} & set(str(e.get("data_state") or "").split())}
    by_title: dict[str, list[dict[str, Any]]] = {}
    for o in card.get("options") or []:
        by_title.setdefault(str(o.get("group") or ""), []).append(o)
    gone: set[str] = set()
    dropped = []
    for title, options in by_title.items():
        names = {_name(o.get("label")) for o in options}
        known = [g for g in answered if _same_title(title, g.get("title"))
                 and names <= {_name(x) for x in g.get("options") or []} and g.get("chosen")]
        if len(known) != 1 or len(names) < len(options) or names & asked_names:
            continue
        ticked = {_name(o.get("label")) for o in options if "already selected" in str(o.get("detail") or "")}
        if ticked == {_name(c) for c in known[0]["chosen"]} and ticked <= on_page:
            gone |= {str(o.get("id")) for o in options}
            dropped.append(known[0])
    extras = card.get("extras") or {}
    if gone and (len(gone) < len(card["options"]) or extras.get("note") or extras.get("fields")):
        _keep(card, gone)
        card["answered_groups"] = dropped
