"""Turns the model got wrong, asked again with the old and the new wording: what got better, what broke.

    uv run python scripts/ai_cases.py                       # recorded prompt against today's
    uv run python scripts/ai_cases.py --hints hints.json    # today's prompt against itself plus each hint
    uv run python scripts/ai_cases.py -g offer,item -n 20

The cases and their right answers are in ``tests/fixtures/ai_cases/turns.json`` (``control``: the model is right there and
must stay right; ``goal``: [old, new] words of the goal, to put another request on the same screen). The turns themselves are read from ``traces/`` on this computer; a case without its trace is skipped.
A hints file is ``{"name": {"text": ..., "when": regex on the screen}}``; a hint is put after the last observation and
is only tried where ``when`` matches. Nothing is sent to a phone. The recorded screens are sent to the model.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
import logging
from math import comb
from pathlib import Path
import re
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay_turn as rt  # noqa: E402  pylint: disable=wrong-import-position

CASES = rt.ROOT / "tests/fixtures/ai_cases/turns.json"
_SURE = 0.05


def chance(right_a: int, n_a: int, right_b: int, n_b: int) -> float:
    """How likely a difference this large is when nothing changed (Fisher's exact test, both sides)."""
    total, right = n_a + n_b, right_a + right_b
    ways = [comb(n_a, k) * comb(n_b, right - k) if 0 <= right - k <= n_b else 0 for k in range(min(n_a, right) + 1)]
    return min(1.0, sum(w for w in ways if w <= ways[right_a]) / comb(total, right))


def verdict(before: tuple[int, int], after: tuple[int, int]) -> str:
    if chance(*before, *after) > _SURE:
        return "same"
    return "BETTER" if after[0] * before[1] > before[0] * after[1] else "WORSE"


def with_hint(turn: dict[str, Any], hint: dict[str, str]) -> dict[str, Any] | None:
    """The turn with the hint after its last message; None where the hint does not apply."""
    last = turn["messages"][-1]
    parts = [last.content] if isinstance(last.content, str) else [p.get("text", "") for p in last.content if isinstance(p, dict)]
    if hint.get("when") and not re.search(hint["when"], "\n".join(parts)):
        return None
    content = f"{last.content}\n\n{hint['text']}" if isinstance(last.content, str) \
        else [*last.content, {"type": "text", "text": hint["text"]}]
    return {**turn, "messages": [*turn["messages"][:-1], last.model_copy(update={"content": content})]}


def with_goal(turn: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    """The same screen under another goal, for a control no run has recorded."""
    text = json.dumps([m.content for m in turn["messages"]], ensure_ascii=False)
    if json.dumps(old, ensure_ascii=False)[1:-1] not in text:
        raise SystemExit(f"the goal to replace is not in the turn: {old}")
    changed = json.loads(text.replace(json.dumps(old, ensure_ascii=False)[1:-1], json.dumps(new, ensure_ascii=False)[1:-1]))
    return {**turn, "messages": [m.model_copy(update={"content": c}) for m, c in zip(turn["messages"], changed)]}


def versions_of(case: dict[str, Any], hints: dict[str, dict[str, str]]) -> dict[str, dict[str, Any]]:
    rid, _, number = case["case"].partition(":")
    runs = [p.parent for p in (rt.ROOT / "traces").glob(f"{rid}*/ai_io.log")]
    if len(runs) != 1:
        return {}
    recorded = rt.load_turn(runs[0], int(number))
    if case.get("goal"):
        recorded = with_goal(recorded, *case["goal"])
    today = rt.as_of_today(recorded)
    if not hints:
        return {"recorded": recorded, "now": today}
    more = {name: turn for name, hint in hints.items() if (turn := with_hint(today, hint)) is not None}
    return {"now": today, **more} if more else {}


async def answers(turn: dict[str, Any], n: int, opt: argparse.Namespace, gate: asyncio.Semaphore) -> Counter:
    async def once() -> str | None:
        async with gate:
            try:
                return rt.decision(await rt.call_model(opt.model, turn, opt.temperature), turn).replace(" (no note)", "")
            except Exception as exc:  # pylint: disable=broad-exception-caught
                print(f"  no answer: {str(exc)[:120]}", file=sys.stderr)
                return None

    return Counter(a for a in await asyncio.gather(*(once() for _ in range(n))) if a is not None)


def score(said: Counter, good: str) -> tuple[int, int]:
    return sum(k for a, k in said.items() if re.search(good, a, re.I)), sum(said.values())


def report(rows: list[tuple[dict[str, Any], dict[str, Counter]]]) -> str:
    """One line per case and version, then the sums; the first version is what the others are held against."""
    out, sums, changed = [], {}, Counter()
    for case, said in rows:
        kind = "control" if case.get("control") else "wrong before"
        out.append(f"\n{case['case']}  {case['group']}, {kind}: {case['why']}")
        base = None
        for name, found in said.items():
            right = score(found, case["good"])
            mark = "" if base is None else verdict(base, right)
            base = base or right
            if mark:
                changed[name, kind, mark] += 1
            old = sums.setdefault((kind, name), [0, 0])
            old[0], old[1] = old[0] + right[0], old[1] + right[1]
            top = "; ".join(f"{k}x {a[:70]}" for a, k in found.most_common(2))
            out.append(f"  {name:>9} {right[0]:>3}/{right[1]:<3} {mark:<7} {top}")
    out.append("\nSUM")
    for (kind, name), (right, n) in sorted(sums.items()):
        moved = ", ".join(f"{changed[name, kind, m]} {m}" for m in ("BETTER", "WORSE") if changed[name, kind, m])
        out.append(f"  {kind:<13} {name:>9}  {right}/{n} right ({100 * right / max(1, n):.0f}%)  {moved}")
    return "\n".join(out)


async def run(opt: argparse.Namespace) -> None:
    logging.getLogger("artemis").setLevel(logging.ERROR)
    hints = json.loads(Path(opt.hints).read_text(encoding="utf-8")) if opt.hints else {}
    groups = set(filter(None, (opt.groups or "").split(",")))
    cases = [c for c in json.loads(CASES.read_text(encoding="utf-8")) if not groups or c["group"] in groups]
    gate, todo, skipped = asyncio.Semaphore(opt.at_once), [], []
    for case in cases:
        found = versions_of(case, hints)
        (todo if found else skipped).append((case, found))
    print(f"{len(todo)} cases, {sum(len(v) for _, v in todo) * opt.n} questions to {opt.model}; {len(skipped)} not applicable")

    async def ask_all(case: dict[str, Any], found: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Counter]]:
        said = await asyncio.gather(*(answers(t, opt.n, opt, gate) for t in found.values()))
        return case, dict(zip(found, said))

    print(report(await asyncio.gather(*(ask_all(c, f) for c, f in todo))))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-n", type=int, default=8, help="answers per case and version; 20 or more before a decision")
    ap.add_argument("-g", "--groups", help="only these groups, comma separated")
    ap.add_argument("--hints", help="JSON file of texts to try")
    ap.add_argument("--at-once", type=int, default=6)
    ap.add_argument("--model", default=rt.default_model())
    ap.add_argument("--temperature", type=float, default=0.7)
    asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    main()
