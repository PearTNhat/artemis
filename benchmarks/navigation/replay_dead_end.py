"""Offline replay of the dead-end guard (L-222) over runs stored in traces/data_engine.db.

For every run: the model's actions (system actions with a ``phase`` are skipped, the runner never shows them to
the guard), each with the SVG before and after, go through ``DeadEndGuardMixin`` in ``block`` mode. Prints, per run,
the routes that came back unchanged and the taps that would have been refused, for a person to judge.

    uv run python benchmarks/navigation/replay_dead_end.py [--limit N] [--session PREFIX]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from pathlib import Path

from artemis.agents.flash.dead_end_guard import DeadEndGuardMixin

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "traces" / "data_engine.db"
IMAGES = ROOT / "traces" / "images"


class _Guard(DeadEndGuardMixin):
    def __init__(self, folder: str):
        self.dead_end_mode = "block"
        self._folder = folder

    def _user_choice_trace_dir(self) -> str:
        return self._folder


def _svg(name: str | None) -> str | None:
    if not name:
        return None
    p = IMAGES / f"{name}.svg"
    return p.read_text(encoding="utf-8") if p.exists() else None


def replay(session: str, rows: list[tuple]) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        g = _Guard(tmp)
        refusals = []
        n = 0
        for step, pre, post, act, res in rows:
            try:
                a = json.loads(act or "{}")
            except json.JSONDecodeError:
                continue
            if not isinstance(a, dict):
                continue  # a burst of several actions in one step: not replayed
            name, args = a.get("action"), a.get("args") or {}
            if not name or not isinstance(args, dict) or args.get("phase"):
                continue
            pre_svg, post_svg = _svg(pre), _svg(post)
            if pre_svg is None:
                continue
            n += 1
            label = a.get("target_text") or ""
            els = [{"index": args.get("target"), "text": label}] if label else []
            g._dead_end_follow(name, args, els)
            note = g._dead_end_tap(name, args, els, pre_svg)
            if note:
                refusals.append((int(step), label))
                break  # subsequent recorded screens depend on the refused tap
            if '"status": "failed"' in (res or "") and name != "ask_user_choice":
                continue  # the runner records only actions that ran
            g._dead_end_after(name, args, els, pre_svg, post_svg, [])
        log = Path(tmp) / "dead_end.jsonl"
        events = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    routes = [(e["label"], e["level"], e["steps"]) for e in events if e["event"] == "route_back"]
    return {"session": session, "actions": n, "routes": routes, "refusals": refusals}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=300)
    ap.add_argument("--session", default="")
    opt = ap.parse_args()
    db = sqlite3.connect(DB)
    sessions = [r[0] for r in db.execute(
        "select session_id from sessions where session_id like ? order by start_time desc limit ?",
        (f"{opt.session}%", opt.limit))]
    totals = {"runs": 0, "actions": 0, "runs_with_routes": 0, "routes": 0, "refusals": 0}
    for sid in sessions:
        rows = list(db.execute(
            "select step_number, pre_image_name, post_image_name, action_taken, last_execution_result from steps "
            "where session_id = ? order by step_number + 0", (sid,)))
        res = replay(sid, rows)
        if not res["actions"]:
            continue
        totals["runs"] += 1
        totals["actions"] += res["actions"]
        if res["routes"]:
            totals["runs_with_routes"] += 1
            totals["routes"] += len(res["routes"])
            totals["refusals"] += len(res["refusals"])
            print(json.dumps(res, ensure_ascii=False))
    print(json.dumps(totals))


if __name__ == "__main__":
    main()
