"""Score recorded Flash runs from their traces (read only, no phone, no model call).

    uv run python scripts/score_runs.py                 # the 10 latest runs
    uv run python scripts/score_runs.py 8e3f3281 -v     # one run in detail
    uv run python scripts/score_runs.py --goal grab -n 30

"claimed" is what the run reported about itself. The FORM lines are what the screen proved about the picks of each form
card. The CHECK lines are leads to look at, not verdicts.
"""

from __future__ import annotations

import argparse
from collections import Counter
from difflib import SequenceMatcher
import html
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from artemis.utils.form_evidence import form_evidence  # noqa: E402

TRACES = ROOT / "traces"
_LOOP = 3  # refusals by the same guard with no action sent in between


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def fold(text: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFD", text.lower().replace("đ", "d")) if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", plain))


def shown(label: str, texts: list[str]) -> bool:
    """The label is on the screen, OCR slips and cut-off ends allowed."""
    want = fold(label)
    for text in map(fold, texts):
        if want in text or (len(text) >= 8 and want.startswith(text)):
            return True
        if SequenceMatcher(None, want, text).ratio() >= 0.88:
            return True
    return False


def svg_texts(svg: str) -> list[str]:
    body = re.sub(r"<style>.*?</style>", "", svg, flags=re.S)
    return [html.unescape(t) for t in re.findall(r">([^<>]*\w[^<>]*)<", body) + re.findall(r'data-label="([^"]+)"', body)]


def guard_report(turns: list[dict[str, Any]]) -> tuple[Counter, list[str]]:
    """How often each guard refused, and the streaks where one kept refusing with nothing sent in between."""
    counts: Counter = Counter()
    loops: list[str] = []
    streak: Counter = Counter()

    def close() -> None:
        loops.extend(f"{g} x{n}" for g, n in streak.items() if n >= _LOOP)
        streak.clear()

    for turn in turns:
        for action in turn.get("actions") or []:
            guard = (action.get("guard") or {}).get("guard")
            if guard:
                counts[guard] += 1
                streak[guard] += 1
            elif action.get("status") == "success":
                close()
    close()
    return counts, loops


def missing_picks(choices: list[dict[str, Any]], texts: list[str]) -> list[str]:
    """Form picks absent from a screen that shows most of the same card's picks (a summary of that item)."""
    missing: list[str] = []
    for card in choices:
        answer = card.get("answer") or {}
        if card.get("kind") != "form_options" or answer.get("type") not in ("option", "options"):
            continue
        picks = [str(x) for x in answer.get("labels") or [answer.get("label")] if x]
        absent = [p for p in picks if not shown(p, texts)]
        if 2 * len(absent) < len(picks):
            missing += absent
    return list(dict.fromkeys(missing))


def false_applied(applies: list[dict[str, Any]]) -> list[str]:
    """Picks the system reported as applied although no tick was read after the tap (L-268)."""
    out = []
    for summary in applies:
        applied = " ".join(summary.get("applied") or [])
        out += [
            e["label"] for e in summary.get("events") or []
            if e.get("event") == "tapped" and e.get("kind") in ("checkbox", "switch")
            and e.get("tick") != "filled" and f"'{e.get('label')}'" in applied
        ]
    return list(dict.fromkeys(out))


def cut_short(events: list[dict[str, Any]]) -> list[str]:
    """Turns that began and never finished, with the last thing that happened in them."""
    last = {e.get("turn"): str(e.get("event")) for e in events}
    return [f"turn {turn} stopped after {event}" for turn, event in last.items() if event != "turn_finished"]


def score(run: Path, status: str, last_texts: list[str] | None,
          screens: dict[tuple[str, str], list[list[str]]]) -> dict[str, Any]:
    turns = read_jsonl(run / "turns.jsonl")
    choices = read_jsonl(run / "user_choices.jsonl")
    applies = [json.loads(p.read_text(encoding="utf-8")) for p in
               sorted((run / "form_apply").glob("*.json"), key=lambda p: p.stat().st_mtime)]
    guards, loops = guard_report(turns)
    actions = [a for t in turns for a in t.get("actions") or []]
    waited = sum(float(t.get("user_wait_s") or 0) for t in turns)
    checks = [f"guard loop: {x}" for x in loops]
    checks += cut_short(read_jsonl(run / "events.jsonl"))
    checks += [f"reported applied without a tick: {x}" for x in false_applied(applies)]
    if last_texts:
        checks += [f"user's pick not on the last screen: {x}" for x in missing_picks(choices, last_texts)]
    return {
        "run": run.name[:8],
        "claimed": status,
        "turns": len(turns),
        "sent": sum(a.get("status") == "success" for a in actions),
        "refused": sum(guards.values()),
        "errors": sum(a.get("status") == "error" and not a.get("guard") for a in actions),
        "cards": len(choices),
        "work_s": round(sum(float(t.get("total_s") or 0) for t in turns) - waited),
        "user_s": round(waited),
        "k_tok": round(sum(int(t.get("in_tok") or 0) + int(t.get("out_tok") or 0) for t in turns) / 1000),
        "guards": dict(guards.most_common()),
        "forms": form_evidence(applies),
        "checks": checks,
        "first_taps": first_taps(run, turns, screens),
    }


def first_taps(run: Path, turns: list[dict[str, Any]], screens: dict[tuple[str, str], list[list[str]]],
               limit: int = 3) -> list[str]:
    """What the model wanted, whether the tap was sent, and what the screen showed after it. The first alone is only
    what the model believes (run 8e3f3281: "opens the food section" about a search box, and never sent)."""
    said = [r for r in read_jsonl(run / "rule_checks.jsonl") if r.get("action") in ("click", "input_text")]
    lines = []
    for act in (a for t in turns for a in t.get("actions") or [] if a.get("tool") in ("click", "input_text")):
        args = act.get("args") or {}
        # both logs are in order, but a tap may be missing from the rule log: match by target
        n = next((i for i, r in enumerate(said) if str(r.get("target")) == str(args.get("target"))), None)
        wanted = said[n].get("effect") if n is not None else args.get("target_description")
        if n is not None:
            del said[: n + 1]
        line = f"[{args.get('target')}] wanted: {wanted or '?'}"
        if act.get("status") != "success":
            guard = (act.get("guard") or {}).get("guard")
            lines.append(f"{line} | NOT SENT ({guard or act.get('code') or 'error'})")
        else:
            after = screens.get((str(act.get("tool")), str(args.get("target"))))
            shows = ", ".join(after.pop(0)[:4]) if after else "not recorded"
            lines.append(f"{line} | sent | then on screen: {shows}")
        if len(lines) >= limit:
            break
    return lines


def screens_after(db: sqlite3.Connection, session_id: str) -> dict[tuple[str, str], list[list[str]]]:
    """Texts of the screen after each sent tap, in order, by tool and target."""
    out: dict[tuple[str, str], list[list[str]]] = {}
    for raw, result, image in db.execute(
            "select action_taken, last_execution_result, post_image_name from steps where session_id=? "
            "order by step_number", (session_id,)):
        try:
            act, status = json.loads(raw or "{}"), json.loads(result or "{}").get("status")
        except (ValueError, AttributeError):
            continue
        if act.get("action") not in ("click", "input_text") or status != "dispatched" \
                or (act.get("args") or {}).get("phase"):
            continue
        svg = TRACES / "images" / f"{Path(image).stem}.full.svg" if image else None
        texts = svg_texts(svg.read_text(encoding="utf-8")) if svg and svg.is_file() else []
        words = [t for t in texts if len(fold(t)) >= 4 and not re.fullmatch(r"[\d\s:.,%]+", t)]
        out.setdefault((act["action"], str((act.get("args") or {}).get("target"))), []).append(words)
    return out


def last_screen_texts(db: sqlite3.Connection, session_id: str) -> list[str] | None:
    row = db.execute(
        "select post_image_name from steps where session_id=? and post_image_name is not null "
        "order by step_number desc limit 1", (session_id,)).fetchone()
    svg = TRACES / "images" / f"{Path(row[0]).stem}.full.svg" if row else None
    return svg_texts(svg.read_text(encoding="utf-8")) if svg and svg.is_file() else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="*", help="run ids (first characters are enough)")
    ap.add_argument("-n", type=int, default=10, help="how many of the latest runs")
    ap.add_argument("--goal", default="", help="only runs whose goal contains this text")
    ap.add_argument("-v", action="store_true", help="also show guards and first taps")
    ap.add_argument("--json", action="store_true")
    opt = ap.parse_args()

    db = sqlite3.connect(f"file:{TRACES / 'data_engine.db'}?mode=ro", uri=True)
    rows = []
    for sid, goal, status in db.execute("select session_id, initial_goal, status from sessions order by start_time desc"):
        run = TRACES / sid
        if not (run / "turns.jsonl").is_file() or fold(opt.goal) not in fold(goal or ""):
            continue
        if opt.runs and not any(sid.startswith(r) for r in opt.runs):
            continue
        rows.append(score(run, status, last_screen_texts(db, sid), screens_after(db, sid)))
        if not opt.runs and len(rows) >= opt.n:
            break
    if opt.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    cols = ("run", "claimed", "turns", "sent", "refused", "errors", "cards", "work_s", "user_s", "k_tok")
    print("  ".join(f"{c:>9}" for c in cols))
    total: Counter = Counter()
    for r in rows:
        print("  ".join(f"{r[c]!s:>9}" for c in cols))
        total.update(r["guards"])
        for line in r["checks"]:
            print(f"{'':>11}CHECK {line}")
        for f in r["forms"]:
            left = "".join(f"; {word}: {', '.join(f[key])}" for key, word in (("empty", "read as empty"), ("still_on", "still ticked"), ("unread", "not read")) if f[key])
            print(f"{'':>11}FORM  {f['level']}: {f['chosen']} chosen, {f['tapped']} tapped, {f['ticked']} seen ticked{left}")
        if opt.v:
            print(f"{'':>11}guards {r['guards']}")
            for line in r["first_taps"]:
                print(f"{'':>11}tap    {line}")
    print(f"\nguard refusals over {len(rows)} runs: {dict(total.most_common())}")


if __name__ == "__main__":
    main()
