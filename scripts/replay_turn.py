"""Ask the model a recorded turn again, N times, as recorded and with today's rules and tools.

    uv run python scripts/replay_turn.py 8e3f3281:2 1a916c5c:4 -n 10

Calls the default Google model of ``config/artemis.jsonc``; nothing is sent to a phone. The recorded screen is sent to
that model again. Runs that have ``requests/`` are replayed exactly as sent ("exact"). Older runs are rebuilt from
``ai_io.log`` ("rebuilt"): same words, roles and calls, but today's tool declarations and no pictures. Only the first
decision is replayed: what the phone would have shown after a different one is unknown.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
import logging
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_RULES = re.compile(r"# 1\. EACH TURN.*?(?=\n# 8\. OBJECTIVE)", re.S)
_COLOR = re.compile(r"\x1b\[[0-9;]*m")


def recorded_input(log: str, turn: int) -> tuple[list[str], list[tuple[str, str]]]:
    """Tool names and ``(role, text)`` messages of one turn."""
    log = _COLOR.sub("", log)
    head = re.search(rf"INPUT ĐƯA VÀO AI[^\n]*\| Turn {turn}\b[^\n]*\n", log)
    if not head:
        raise SystemExit(f"turn {turn} is not in this log")
    end = log.find("\n" + "=" * 80 + "\n", head.end())
    block = log[head.end(): end if end >= 0 else None]
    tools = re.search(r"Tools khả dụng \(\d+\): ([^\n]*)", block)
    parts = re.split(r"\n\[Message \d+ \| (\w+)\]:\n", block)
    messages = [(role, re.sub(r"\n-{40}\s*$", "", text)) for role, text in zip(parts[1::2], parts[2::2])]
    return (tools.group(1).split(", ") if tools else []), messages


def rebuilt_messages(recorded: list[tuple[str, str]]) -> list[Any]:
    """The logged messages with their real roles: calls keep their ids, each result answers the next open call."""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

    out: list[Any] = []
    waiting: list[dict[str, Any]] = []
    for role, text in recorded:
        if role == "system":
            out.append(SystemMessage(text))
        elif role.lower().startswith("ai"):
            said, _, calls = text.partition("\n  Tool Calls: ")
            waiting = json.loads(calls) if calls else []
            out.append(AIMessage(content=said.strip(), tool_calls=list(waiting)))
        elif role == "tool" and waiting:
            call = waiting.pop(0)
            out.append(ToolMessage(content=text, tool_call_id=call["id"], name=call["name"]))
        else:
            out.append(HumanMessage(text))
    return out


def options_of(system: str) -> dict[str, Any]:
    """How a logged prompt was built, read back from its own words."""
    return {
        "has_step_note": 'Fill the "note" argument' in system,
        "has_rule_check": "carries rule_check" in system,
        "has_completion_checks": "fill the checks list" in system,
        "history_mode": "frozen" if "# STEP n" in system else "scrub",
        "situational_hints_in_tail": "7. **Chat**" not in system,
    }


def current_rules(tools: list[str], options: dict[str, Any]) -> str:
    """Today's rules sections, rendered with the options the recorded prompt was made with."""
    from jinja2 import Template

    text = Template((ROOT / "artemis/agents/flash/flash_runner.md").read_text(encoding="utf-8")).render(
        available_tools=tools, goal="", **options)
    return _RULES.search(text).group(0)


def current_tools(names: list[str], options: dict[str, Any]) -> list[dict[str, Any]]:
    """Today's declarations of the tools a turn had; a tool that no longer exists stops the replay."""
    from artemis.agents.flash.runner import FlashRunner

    class Declared(FlashRunner):
        def __init__(self) -> None:
            self.ctx = SimpleNamespace(actuator=None, execution_setup=SimpleNamespace(video_recording_tools_enabled=True),
                                       data_engine=SimpleNamespace(current_session_id="replay"))
            self.user_choice_enabled = self.image_on_demand = True

        def _step_note_armed(self) -> bool:
            return bool(options.get("has_step_note"))

        def _rule_check_armed(self) -> bool:
            return bool(options.get("has_rule_check"))

        def _completion_checks_armed(self) -> bool:
            return bool(options.get("has_completion_checks"))

    declared = {t.name: dict(t) for t in Declared()._get_tools()}
    gone = [n for n in names if n not in declared]
    if gone:
        raise SystemExit(f"no declaration today for: {', '.join(gone)}")
    return [declared[n] for n in names]


def load_turn(run: Path, turn: int) -> dict[str, Any]:
    """``how`` ("exact" or "rebuilt"), ``messages``, ``tools`` and ``options`` of one recorded turn."""
    from artemis.utils.turn_capture import load_request, request_path

    if request_path(run, turn).is_file():
        return {"how": "exact", **load_request(request_path(run, turn))}
    names, recorded = recorded_input((run / "ai_io.log").read_text(encoding="utf-8"), turn)
    options = options_of(recorded[0][1])
    return {"how": "rebuilt", "messages": rebuilt_messages(recorded), "tools": current_tools(names, options),
            "options": options}


def as_of_today(turn: dict[str, Any]) -> dict[str, Any]:
    """The same turn with today's rules and declarations."""
    names = [t["function"]["name"] for t in turn["tools"]]
    system = turn["messages"][0]
    if system.type != "system" or not _RULES.search(system.content):
        raise SystemExit("the recorded prompt has no rules section to replace")
    rules = current_rules(names, turn["options"])
    return {**turn, "messages": [type(system)(_RULES.sub(lambda _: rules, system.content)), *turn["messages"][1:]],
            "tools": current_tools(names, turn["options"])}


def named(target: Any, screen: str) -> str:
    """The words the screen draws for element ``target``."""
    at = screen.rfind(f'data-i="{target}"')
    tag = screen[screen.rfind("<", 0, at): at + 300] if at >= 0 else ""
    hit = re.match(r'<[^>]*data-label="([^"]*)"', tag) or re.match(r"<text[^>]*>([^<]*)", tag)
    return hit.group(1) if hit else ""


async def call_model(model: str, turn: dict[str, Any], temperature: float, tries: int = 14) -> Any:
    """One answer; a key that is refused or out of quota is left for the next one, as in a real run."""
    from artemis.llm.google.key_pool import classify_google_key_rotation, get_key_pool
    from artemis.llm.reliability import classify_failure
    from artemis.llm.router import ModelEndpoint, ModelFactory

    pool = get_key_pool()
    for attempt in range(1, tries + 1):
        key = pool.get_active_key()
        llm = ModelFactory.create_model(ModelEndpoint(provider="google", model_name=model, api_key=key, temperature=temperature))
        try:
            return await (llm.bind_tools(turn["tools"]) if turn["tools"] else llm).ainvoke(turn["messages"])
        except Exception as exc:  # pylint: disable=broad-exception-caught
            failure = classify_failure(exc)
            rotate, permanent = classify_google_key_rotation(failure)
            if attempt == tries or not (rotate or failure.retryable):
                raise
            if rotate and key:
                pool.rotate_key(current_key=key, reason=failure.category.value, permanent=permanent)
            await asyncio.sleep(0 if permanent else min(2 * attempt, 10))
    return None


def decision(reply: Any, turn: dict[str, Any]) -> str:
    """The calls of one answer in a line, with the words the screen draws for each target."""
    noted = {t["function"]["name"] for t in turn["tools"]
             if "note" in (t["function"].get("parameters") or {}).get("required", [])}
    screen = next((str(m.text if isinstance(m.text, str) else m.text()) for m in reversed(turn["messages"])
                   if "data-i=" in str(m.content)), "")
    parts = []
    for call in reply.tool_calls:
        args = call["args"]
        part = call["name"]
        if args.get("target") is not None:
            part += f" [{args['target']}] {named(args['target'], screen)}".rstrip()
        elif isinstance(args.get("targets"), list):
            part += " " + json.dumps(args["targets"], ensure_ascii=False)[:120]
        for key in ("text", "key", "direction", "kind", "status"):
            if args.get(key):
                part += f" {key}={str(args[key])[:40]}"
        parts.append(part + (" (no note)" if call["name"] in noted and not args.get("note") else ""))
    return " + ".join(parts) or "(no action)"


async def ask(turn: dict[str, Any], n: int, model: str, temperature: float) -> Counter:
    gate = asyncio.Semaphore(2)

    async def once() -> str:
        async with gate:
            return decision(await call_model(model, turn, temperature), turn)

    return Counter(await asyncio.gather(*(once() for _ in range(n))))


def default_model() -> str:
    found = re.search(r'"model":\s*"(gemini[^"]+)"', (ROOT / "config/artemis.jsonc").read_text(encoding="utf-8"))
    return found.group(1) if found else "gemini-3.1-flash-lite"


async def run(opt: argparse.Namespace) -> None:
    logging.getLogger("artemis").setLevel(logging.ERROR)
    for spec in opt.turns:
        rid, _, number = spec.partition(":")
        runs = [p.parent for p in (ROOT / "traces").glob(f"{rid}*/ai_io.log") if number.isdigit()]
        if len(runs) != 1:
            raise SystemExit(f"'{spec}': write it as run:turn; {len(runs)} runs match")
        recorded = load_turn(runs[0], int(number))
        today = as_of_today(recorded)
        print(f"\n{spec}  ({recorded['how']}, {len(recorded['tools'])} tools)")
        versions = [("recorded", recorded), ("now", today)]
        if (recorded["messages"], recorded["tools"]) == (today["messages"], today["tools"]):
            versions = [("same", recorded)]
        for name, turn in versions:
            try:
                answers = await ask(turn, opt.n, opt.model, opt.temperature)
            except Exception as exc:  # pylint: disable=broad-exception-caught
                raise SystemExit(f"model call failed: {str(exc)[:300]}") from exc
            for what, times in answers.most_common():
                print(f"  {name:>8}  {times:>3}/{opt.n}  {what}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("turns", nargs="+", metavar="run:turn")
    ap.add_argument("-n", type=int, default=5, help="answers per prompt")
    ap.add_argument("--model", default=default_model())
    ap.add_argument("--temperature", type=float, default=0.7,
                    help="above 0 so the N answers differ; at 0 they are one sample repeated")
    asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    main()
