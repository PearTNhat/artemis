"""Ask the model a recorded turn again, N times, with the prompt as recorded and as it is now.

    uv run python scripts/replay_turn.py 8e3f3281:2 1a916c5c:4 -n 10

Reads ``ai_io.log`` of the run (needs AI I/O logging on) and calls the default Google model of
``config/artemis.jsonc``; nothing is sent to a phone. The action tools are simplified copies and pictures are not
replayed, so compare the two columns with each other, not with the original run.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import logging
from pathlib import Path
import re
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


def current_rules(tools: list[str], system: str) -> str:
    """Today's rules sections, rendered with the options the recorded prompt was made with."""
    from jinja2 import Template

    text = Template((ROOT / "artemis/agents/flash/flash_runner.md").read_text(encoding="utf-8")).render(
        available_tools=tools, goal="", history_mode="frozen" if "# STEP n" in system else "scrub",
        situational_hints_in_tail="7. **Chat**" not in system,
    )
    return _RULES.search(text).group(0)


def with_current_rules(tools: list[str], messages: list[tuple[str, str]]) -> list[tuple[str, str]]:
    role, system = messages[0]
    if role != "system" or not _RULES.search(system):
        raise SystemExit("the recorded prompt has no rules section to replace")
    rules = current_rules(tools, system)
    return [(role, _RULES.sub(lambda _: rules, system)), *messages[1:]]


def named(target: Any, screen: str) -> str:
    """The words the screen draws for element ``target``."""
    at = screen.rfind(f'data-i="{target}"')
    tag = screen[screen.rfind("<", 0, at): at + 300] if at >= 0 else ""
    hit = re.match(r'<[^>]*data-label="([^"]*)"', tag) or re.match(r"<text[^>]*>([^<]*)", tag)
    return hit.group(1) if hit else ""


def _tools() -> list[Any]:
    from langchain_core.tools import tool

    @tool
    def click(target: int, target_description: str = "") -> str:
        """Tap the element with this data-i index."""

    @tool
    def input_text(target: int, text: str, target_description: str = "") -> str:
        """Type text into the field with this data-i index."""

    @tool
    def swipe(direction: str) -> str:
        """Scroll the page up or down."""

    @tool
    def press_key(key: str) -> str:
        """Press BACK, HOME or ENTER."""

    @tool
    def ask_user_choice(kind: str, question: str, options: list[str]) -> str:
        """Ask the user to choose."""

    @tool
    def report_task_status(status: str, explanation: str) -> str:
        """Finish the task."""

    return [click, input_text, swipe, press_key, ask_user_choice, report_task_status]


async def call_model(model: str, prompt: list[Any], temperature: float, tries: int = 14) -> Any:
    """One answer; a key that is refused or out of quota is left for the next one, as in a real run."""
    from artemis.llm.google.key_pool import classify_google_key_rotation, get_key_pool
    from artemis.llm.reliability import classify_failure
    from artemis.llm.router import ModelEndpoint, ModelFactory

    pool = get_key_pool()
    for attempt in range(1, tries + 1):
        key = pool.get_active_key()
        llm = ModelFactory.create_model(ModelEndpoint(provider="google", model_name=model, api_key=key, temperature=temperature))
        try:
            return await llm.bind_tools(_tools()).ainvoke(prompt)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            failure = classify_failure(exc)
            rotate, permanent = classify_google_key_rotation(failure)
            if attempt == tries or not (rotate or failure.retryable):
                raise
            if rotate and key:
                pool.rotate_key(current_key=key, reason=failure.category.value, permanent=permanent)
            await asyncio.sleep(0 if permanent else min(2 * attempt, 10))
    return None


async def ask(messages: list[tuple[str, str]], n: int, model: str, temperature: float) -> Counter:
    from langchain_core.messages import HumanMessage, SystemMessage

    # an earlier AI turn is replayed as text: its signed tool call is not in the log
    prompt = [SystemMessage(t) if r == "system" else HumanMessage(t if r == "human" else f"[{r}]\n{t}")
              for r, t in messages]
    gate = asyncio.Semaphore(2)

    async def once() -> str:
        async with gate:
            reply = await call_model(model, prompt, temperature)
        if not reply.tool_calls:
            return "(no action)"
        call = reply.tool_calls[0]
        target = call["args"].get("target")
        return f"{call['name']} [{target}] {named(target, messages[-1][1])}" if target is not None else call["name"]

    return Counter(await asyncio.gather(*(once() for _ in range(n))))


def default_model() -> str:
    found = re.search(r'"model":\s*"(gemini[^"]+)"', (ROOT / "config/artemis.jsonc").read_text(encoding="utf-8"))
    return found.group(1) if found else "gemini-3.1-flash-lite"


async def run(opt: argparse.Namespace) -> None:
    logging.getLogger("artemis").setLevel(logging.ERROR)
    for spec in opt.turns:
        rid, _, turn = spec.partition(":")
        logs = [p for p in (ROOT / "traces").glob(f"{rid}*/ai_io.log") if turn.isdigit()]
        if len(logs) != 1:
            raise SystemExit(f"'{spec}': write it as run:turn; {len(logs)} logs match")
        tools, recorded = recorded_input(logs[0].read_text(encoding="utf-8"), int(turn))
        print(f"\n{spec}")
        for name, messages in (("recorded", recorded), ("now", with_current_rules(tools, recorded))):
            try:
                answers = await ask(messages, opt.n, opt.model, opt.temperature)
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
