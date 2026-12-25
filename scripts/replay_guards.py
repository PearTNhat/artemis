"""Run the tap guards again on every recorded tap and show which decisions changed (no phone, no model call).

    uv run python scripts/replay_guards.py --save before.json       # before an edit
    uv run python scripts/replay_guards.py --against before.json     # after it
    uv run python scripts/replay_guards.py --against HEAD            # or against the code of a commit
    uv run python scripts/replay_guards.py b221a7f3 -v               # one run, with every note

A changed decision is a lead, not a verdict: the cases with a known answer are in ``tests/fixtures/guard_cases``.
Runs recorded before the screen was kept (``requests/turn_NNN.json``) are read back from their SVG: text widths and
what the guards remembered are estimates there. A step whose tap is not on the element it names there is left out.
Guards that cannot be replayed are named, never counted as passed.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import html
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TRACES = ROOT / "traces"
CASES = ROOT / "tests/fixtures/guard_cases/cases.json"
_TAPS = ("click", "long_press", "click_sequence", "input_text")
_LETTER = 0.6  # width of a letter against its font size


def svg_elements(tree: str) -> tuple[list[dict[str, Any]], int, int]:
    """The numbered elements of a logged screen, with the screen's size."""
    size = re.search(r'<svg[^>]*width="(\d+)" height="(\d+)"', tree)
    out = []
    tree = re.sub(r"<tspan\b([^>]*)>([^<]*)</tspan>", _line_of_text, tree)
    for m in re.finditer(r"<(text|rect|path|g)\b([^>]*?)/?>(?:([^<]*)</text>)?", tree):
        at = dict(re.findall(r'([\w-]+)="([^"]*)"', m[2]))
        if not at.get("data-i", "").isdigit():
            continue
        text = html.unescape(m[3] or at.get("data-label") or "")
        kind = at.get("data-kind") or ("text" if m[1] == "text" else "block")
        if m[1] == "text":
            if not at.get("x"):
                found = [_text_box(*line) for line in _LINE.findall(text)]
                if not found:
                    continue
                box = [f(v) for f, v in zip((min, min, max, max), zip(*found))]
                text = _LINE.sub(lambda line: line[4] + " ", text).strip()
                out.append({"index": int(at["data-i"]), "text": text, "bounds": [round(v) for v in box], "data_kind": kind,
                            "icon": "", "data_state": at.get("data-state") or "", "editable": False})
                continue
            x, y, tall = float(at["x"].split()[0]), float(at["y"].split()[0]), float(at.get("font-size") or 40)
            box = _text_box(x, y, tall, text)
            if at.get("text-anchor") == "middle":
                half = (box[2] - box[0]) / 2
                box = [x - half, box[1], x + half, box[3]]
        elif m[1] == "rect":
            x, y, w, h = (float(at.get(k) or 0) for k in ("x", "y", "width", "height"))
            box = [x, y, x + w, y + h]
        elif m[1] == "path" and (start := re.match(r"M\s*(-?[\d.]+)[ ,](-?[\d.]+)", at.get("d", ""))):
            box = _path_box(at["d"], float(start[1]), float(start[2]))
        else:
            continue
        if kind == "icon" and not text:
            text = f"({at['data-icon']} icon)" if at.get("data-icon") else ""
        out.append({"index": int(at["data-i"]), "text": text, "bounds": [round(v) for v in box], "data_kind": kind,
                    "icon": at.get("data-icon") or "", "data_state": at.get("data-state") or "",
                    "editable": kind == "input"})
    return out, *((int(size[1]), int(size[2])) if size else (0, 0))


_LINE = re.compile(r"\x01([\d.-]+)\x02([\d.-]+)\x02([\d.]+)\x02([^\x01\x03]*)\x03")


def _line_of_text(m: re.Match) -> str:
    """One line of a text of several lines, as ``x, y, font size, words`` between marks a screen cannot hold."""
    at = dict(re.findall(r'([\w-]+)="([^"]*)"', m[1]))
    return f"\x01{at.get('x', '0').split()[0]}\x02{at.get('y', '0').split()[0]}\x02{at.get('font-size', '40')}\x02{m[2]}\x03"


def _text_box(x: Any, y: Any, tall: Any, text: str) -> list[float]:
    x, y, tall = float(x), float(y), float(tall)
    return [x, y - tall, x + _LETTER * tall * len(text), y + 0.2 * tall]


def _path_box(d: str, x: float, y: float) -> list[float]:
    """The box of a path of relative steps (``l``, implicit after ``m``), which is how icons are written."""
    xs, ys = [x], [y]
    steps = re.split(r"[A-Zz]", re.sub(r"^M\s*-?[\d.]+[ ,]-?[\d.]+", "", d))[0]
    numbers = [float(n) for n in re.findall(r"-?\d+\.?\d*", steps)]
    for dx, dy in zip(numbers[::2], numbers[1::2]):
        x, y = x + dx, y + dy
        xs.append(x)
        ys.append(y)
    return [min(xs), min(ys), max(xs), max(ys)]


def _loads(text: str | None) -> dict[str, Any]:
    try:
        value = json.loads(text or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


class KeptScreens:
    """The screens as the guards got them, by turn: two turns may show the same picture while the user has answered in
    between, so a picture alone does not name one (L-339)."""

    def __init__(self, run: Path) -> None:
        from artemis.utils.turn_debug import read_logs  # not at the top: a copy of an old commit may lack it

        self._turns, self._events = read_logs(run)
        self._screens: dict[tuple[int, str], dict[str, Any]] = {}
        for path in sorted((run / "requests").glob("turn_*.json")):
            body = json.loads(path.read_text(encoding="utf-8"))
            screen = body.get("screen") or {}
            if screen.get("image") and screen.get("elements"):
                self._screens[body.get("turn"), screen["image"]] = screen

    def of(self, step_id: str, at: float | None, image: str) -> dict[str, Any] | None:
        from artemis.utils.turn_debug import turn_of_step

        return self._screens.get((turn_of_step(step_id, at, self._turns, self._events), image))


def _refused(result: str | None) -> bool:
    text = str(_loads(result).get("result") or result or "")
    return "not sent" in text[:40] or text.startswith("Not typed")


def _aimed_here(act: dict[str, Any], elements: list[dict[str, Any]], memory: dict[str, Any]) -> bool:
    """The point that was tapped is on the element the index names. Old steps may be stored with a later screen, where
    the same number is another element."""
    index, point = (act.get("args") or {}).get("target"), act.get("coordinates")
    if not isinstance(index, int):
        return True
    box = next((e["bounds"] for e in elements if e["index"] == index), None)
    if box is None or not (isinstance(point, list) and len(point) == 2):
        return False
    x, y = point[0] * memory["width"] / 1000, point[1] * memory["height"] / 1000
    slack = 0.02 * memory["width"]
    return box[0] - slack <= x <= box[2] + slack and box[1] - slack <= y <= box[3] + slack


def recorded_taps(prefixes: list[str]) -> list[dict[str, Any]]:
    """Every tap of the model with the screen it was aimed at."""
    db = sqlite3.connect(f"file:{TRACES / 'data_engine.db'}?mode=ro", uri=True)
    goals = {sid: goal or "" for sid, goal in db.execute("select session_id, initial_goal from sessions")}
    rows = db.execute(
        "select s.step_id, s.timestamp, s.session_id, s.step_number, s.action_taken, s.pre_image_name, i.ui_tree, s.last_execution_result from steps s "
        "join images i on i.image_name = s.pre_image_name order by s.session_id, s.step_number")
    taps, typed, kept = [], defaultdict(list), {}
    for step_id, at, sid, step, action, image, tree, result in rows:
        if prefixes and not any(sid.startswith(p) for p in prefixes):
            continue
        act = _loads(action)
        name, args = act.get("action"), dict(act.get("args") or {})
        before = list(typed[sid])
        if name == "input_text" and args.get("text"):
            typed[sid].append(str(args["text"]).casefold())
        if name not in _TAPS or args.get("phase") or not tree or "<svg" not in tree:
            continue
        if sid not in kept:
            kept[sid] = KeptScreens(TRACES / sid)
        screen = kept[sid].of(step_id, at, image)
        if screen:
            elements, memory = screen["elements"], screen["memory"]
        else:
            elements, width, height = svg_elements(json.loads(tree) if tree.startswith('"') else tree)
            memory = {"width": width, "height": height, "scrollable": True, "typed": before, "user_words": [goals[sid]]}
        known = bool(screen) or _refused(result) or _aimed_here(act, elements, memory)
        if known and elements and memory.get("width"):
            taps.append({"id": f"{sid[:8]}:{step}", "name": name, "args": args, "elements": elements, "memory": memory,
                         "kept": bool(screen)})
    return taps


def _decide(tap: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    from artemis.agents.flash.guard_replay import decide

    try:
        return tap["id"], decide(tap["name"], tap["args"], tap["elements"], tap["memory"])
    except Exception as e:  # pylint: disable=broad-exception-caught
        return tap["id"], {"outcome": "error", "note": f"{type(e).__name__}: {e}"}


def _quiet() -> None:
    logging.disable(logging.CRITICAL)


def decisions(taps: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    if len(taps) < 100:
        _quiet()
        return dict(map(_decide, taps))
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1), initializer=_quiet) as pool:
        return dict(pool.map(_decide, taps, chunksize=25))


def compare(old: dict[str, dict[str, Any]], new: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Every tap once. A tap of only one side was never compared, and one that failed was not decided (L-338)."""
    failed = [k for k in new if "error" in (new[k]["outcome"], old.get(k, {}).get("outcome"))]
    differs = changed(old, new)
    return {
        "unchanged": [k for k in new if k in old and k not in differs and k not in failed],
        "changed": [k for k in differs if k not in failed],
        "added": [k for k in new if k not in old and k not in failed],
        "removed": [k for k in old if k not in new],
        "error": failed,
    }


def changed(old: dict[str, dict[str, Any]], new: dict[str, dict[str, Any]]) -> list[str]:
    """Taps decided in both whose outcome, target or guard differs."""
    def key(d: dict[str, Any]) -> tuple[Any, ...]:
        return d["outcome"], d.get("to"), d.get("guard")

    return [k for k in new if k in old and key(old[k]) != key(new[k])]


def short(d: dict[str, Any]) -> str:
    where = f" to [{d['to']}]" if d["outcome"] == "moved" else ""
    return f"{d['outcome']}{where}" + (f" by {d['guard']}" if d.get("guard") else "")


def score_cases() -> tuple[dict[str, list[str]], int]:
    """Cases with a known answer, by how the guards of today do on them."""
    from artemis.agents.flash.guard_replay import decide

    book = json.loads(CASES.read_text(encoding="utf-8"))
    out: dict[str, list[str]] = {"wrongly stopped": [], "let through": [], "moved elsewhere": []}
    for c in book["cases"]:
        screen = book["screens"][c["screen"]]
        got = decide(c["name"], c["args"], screen["elements"], screen["memory"])
        if (got["outcome"], got.get("to")) == (c["expect"], c.get("to")):
            continue
        how = {"stopped": "wrongly stopped", "sent": "let through"}.get(got["outcome"], "moved elsewhere")
        out[how].append(f"{c['id']} '{c['args'].get('target_description')}': {c['why']}")
    return out, len(book["cases"])


def _of_commit(ref: str, taps: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The decisions of the code at ``ref``, made in a separate process from a copy of it."""
    with tempfile.TemporaryDirectory() as tmp:
        code = subprocess.run(["git", "archive", ref, "artemis", "config"], cwd=ROOT, check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", tmp], input=code, check=True)
        replay = Path(tmp) / "artemis/agents/flash/guard_replay.py"
        if not replay.exists():
            raise SystemExit(f"{ref} is older than this replay: compare with a later commit, or with a file from --save")
        todo, done = Path(tmp) / "taps.json", Path(tmp) / "decisions.json"
        todo.write_text(json.dumps(taps), encoding="utf-8")
        subprocess.run([sys.executable, str(Path(__file__).resolve()), "--taps", str(todo), "--save", str(done)],
                       cwd=tmp, env={**os.environ, "PYTHONPATH": tmp}, check=True, stdout=subprocess.DEVNULL)
        return json.loads(done.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("runs", nargs="*", help="start of a run id; every run when left out")
    parser.add_argument("--save", type=Path)
    parser.add_argument("--against", help="a file written by --save, or a commit")
    parser.add_argument("--taps", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("-v", "--verbose", action="store_true")
    a = parser.parse_args()
    if str(ROOT) not in sys.path and not a.taps:
        sys.path.insert(0, str(ROOT))
    taps = json.loads(a.taps.read_text(encoding="utf-8")) if a.taps else recorded_taps(a.runs)
    new = decisions(taps)
    if a.save:
        a.save.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
    by_id = {t["id"]: t for t in taps}
    print(f"{len(taps)} recorded taps, {sum(t['kept'] for t in taps)} with the screen kept as it was")
    for what, n in Counter(short({**d, "to": "…"}) for d in new.values()).most_common():
        print(f"  {n:5}  {what}")
    from artemis.agents.flash.guard_replay import SUPPORTED, UNSUPPORTED

    print(f"'sent' means: let through by the {len(SUPPORTED)} replayed guards. Nothing was sent to a phone.")
    print(f"NOT replayed ({len(UNSUPPORTED)} guards, any of them may stop it): {', '.join(UNSUPPORTED)}")

    def line(k: str) -> str:
        return f"{k:14} {by_id[k]['name']} {by_id[k]['args'].get('target')} '{by_id[k]['args'].get('target_description') or ''}'"

    if not a.taps:
        wrong, total = score_cases()
        print(f"Cases with a known answer: {total - sum(map(len, wrong.values()))} of {total} right")
        for how, cases in wrong.items():
            for case in cases:
                print(f"  {how}: {case}")

    if a.verbose:
        for k, d in new.items():
            if d["outcome"] != "sent":
                print(f"{line(k)}\n    {short(d)}: {d.get('note')}")
    if a.against:
        old = (json.loads(Path(a.against).read_text(encoding="utf-8")) if Path(a.against).is_file()
               else _of_commit(a.against, taps))
        found = compare(old, new)
        print("\nAgainst before: " + ", ".join(f"{len(ids)} {what}" for what, ids in found.items()))
        for k in [*found["changed"], *found["error"]]:
            print(f"{line(k)}\n    before: {short(old[k]) if k in old else '-'}\n    now:    {short(new[k])}")


if __name__ == "__main__":
    main()
