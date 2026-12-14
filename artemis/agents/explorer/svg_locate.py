"""ask_explorer in SVG mode: find the queried element in the current SVG observation, text only.

The flash Explorer sent the screenshot to an object-detection model, which breaks the SVG-only rule (the
model gets the SVG, never an image), and its candidates got fresh indexes ([22]) that could clash with the
SVG's own data-i numbers. Here the model reads the same SVG the agent sees and answers with data-i numbers
of elements that exist; the coordinates come from those elements. Pure helpers + one async call.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

SYSTEM = (
    "You locate UI elements on a phone screen. The screen is given as an SVG wireframe built from a "
    "screenshot; elements you can act on carry data-i=\"N\". Find the element(s) that best match the "
    "query: read labels (data-label, text), data-kind, data-icon, data-state, data-value, and position "
    "(x, y; the y axis grows downward; a form label sits right above its field). Answer with JSON only: "
    '{"matches": [{"i": N, "why": "<short reason>"}], "note": "<short note>"}. At most 3 matches, the '
    "most likely first. Use only data-i numbers present in the SVG. If nothing on this screen matches, "
    'answer {"matches": [], "note": "<what is on screen instead / where it may be (scroll, other tab)>"}.'
)


def build_messages(query: str, context: str, svg_text: str) -> list[Any]:
    parts = [f"Query: {query.strip()}"]
    if context and context.strip():
        parts.append(f"Context from the agent: {context.strip()}")
    parts.append(svg_text)
    return [SystemMessage(content=SYSTEM), HumanMessage(content="\n\n".join(parts))]


def _reply_text(resp: Any) -> str:
    content = getattr(resp, "content", resp)
    if isinstance(content, list):
        return "".join(str(c.get("text", "")) if isinstance(c, dict) else str(c) for c in content)
    return str(content or "")


def parse_matches(reply: str, elements: list[dict[str, Any]], width: int, height: int
                  ) -> tuple[list[dict[str, Any]], str]:
    """Model reply -> matches tied to real elements (unknown numbers dropped), and the note."""
    m = re.search(r"\{.*\}", reply or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    by_index = {int(e["index"]): e for e in elements if e.get("index") is not None}
    out: list[dict[str, Any]] = []
    for item in data.get("matches") or []:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("i"))
        except (TypeError, ValueError):
            continue
        el = by_index.get(idx)
        if el is None or any(o["index"] == idx for o in out) or not el.get("bounds"):
            continue
        x1, y1, x2, y2 = el["bounds"]
        out.append({
            "index": idx,
            "kind": str(el.get("data_kind") or el.get("kind") or ""),
            "label": str(el.get("text") or "").strip(),
            "coords": [round((x1 + x2) / 2 * 1000 / max(1, width)), round((y1 + y2) / 2 * 1000 / max(1, height))],
            "why": str(item.get("why") or "").strip(),
        })
        if len(out) == 3:
            break
    return out, str(data.get("note") or "").strip()


def render(query: str, matches: list[dict[str, Any]], note: str) -> str:
    if not matches:
        tail = f" {note}" if note else ""
        return (f"Explorer could not locate '{query}' on this screen.{tail}\n"
                "Check whether it needs a scroll or another screen before asking again.")
    lines = [f"Explorer matches for '{query}' (elements of the current screen, best first):"]
    for mt in matches:
        what = f"{mt['kind']} " if mt["kind"] else ""
        label = f"'{mt['label']}' " if mt["label"] else ""
        why = f" - {mt['why']}" if mt["why"] else ""
        lines.append(f"- [{mt['index']}] {what}{label}at normalized [{mt['coords'][0]}, {mt['coords'][1]}]{why}")
    lines.append("Act on it by its index (target=N, the element's data-i).")
    if note:
        lines.append(f"Explorer notes: {note}")
    return "\n".join(lines)


async def locate_in_svg(llm: Any, query: str, context: str, svg_obs: dict[str, Any],
                        timeout_s: float = 30.0) -> tuple[str, bool]:
    """``(text for the agent, ok)``; ok is False only when the lookup itself could not run."""
    if llm is None or not hasattr(llm, "ainvoke"):
        return "Explorer could not run: no model is available.", False
    svg_text = str(svg_obs.get("text") or svg_obs.get("svg") or "")
    elements = list(svg_obs.get("elements") or [])
    if not svg_text or not elements:
        return "Explorer could not run: there is no current screen observation yet.", False
    try:
        resp = await asyncio.wait_for(llm.ainvoke(build_messages(query, context, svg_text)), timeout=timeout_s)
    except asyncio.TimeoutError:
        return f"Explorer could not run for '{query}': the model timed out.", False
    except Exception as err:  # pylint: disable=broad-exception-caught
        return f"Explorer could not run for '{query}': {err}", False
    matches, note = parse_matches(_reply_text(resp), elements, int(svg_obs.get("w") or 0),
                                  int(svg_obs.get("h") or 0))
    return render(query, matches, note), True
