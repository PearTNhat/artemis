"""Runs the regression suite in parallel processes: every test, none skipped.

    uv run python scripts/test_fast.py                 # the suite of AGENTS.md section 3
    uv run python scripts/test_fast.py tests/unit/mcp  # any folders or files
    uv run python scripts/test_fast.py -j 3            # fewer processes

Files are spread by how long they took last time. Each process gets few OCR and math threads (see
``_limit_native_threads`` in tests/conftest.py): otherwise they overload the CPU and timing tests fail.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUITE = ["tests/unit/mcp", "tests/unit/agents", "tests/unit/llm"]
TIMES = ROOT / ".pytest_cache" / "test_fast_times.json"
MB_PER_PART, MB_KEPT_FREE = 1700, 3000  # measured peak per process; the rest is for the IDE and browser
NO_TESTS = 5


def parts_that_fit() -> int:
    by_cpu = max(1, (os.cpu_count() or 2) // 2)
    try:
        info = Path("/proc/meminfo").read_text()
        free = int(info.split("MemAvailable:")[1].split()[0]) // 1024
    except (OSError, IndexError, ValueError):
        return min(by_cpu, 2)
    return max(1, min(by_cpu, (free - MB_KEPT_FREE) // MB_PER_PART))


def test_files(paths: list[str]) -> list[str]:
    found: set[Path] = set()
    for raw in paths:
        p = (ROOT / raw).resolve()
        if not p.exists():
            sys.exit(f"not found: {raw}")
        found |= {p} if p.is_file() else {*p.rglob("test_*.py"), *p.rglob("*_test.py")}
    return sorted(str(p.relative_to(ROOT)) for p in found)


def split(files: list[str], n: int, times: dict[str, float]) -> list[list[str]]:
    parts: list[tuple[float, list[str]]] = [(0.0, []) for _ in range(n)]
    for f in sorted(files, key=lambda f: -times.get(f, 1.0)):
        i = min(range(n), key=lambda i: parts[i][0])
        parts[i] = (parts[i][0] + times.get(f, 1.0), [*parts[i][1], f])
    return [sorted(fs) for _, fs in parts if fs]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", default=SUITE)
    ap.add_argument("-j", type=int, default=0, help="processes (default: from CPU and free memory)")
    a = ap.parse_args()
    try:
        times = json.loads(TIMES.read_text())
    except (OSError, ValueError):
        times = {}
    parts = split(test_files(a.paths), a.j or parts_that_fit(), times)
    env = {**os.environ, "ARTEMIS_TEST_THREADS": "2",
           **{k: "1" for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")}}
    start, bad = time.time(), 0
    count = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    with tempfile.TemporaryDirectory() as tmp:
        procs = []
        for i, files in enumerate(parts):
            log = open(f"{tmp}/{i}.log", "w+", encoding="utf-8")
            cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit1",
                   f"--junitxml={tmp}/{i}.xml", *files]
            procs.append((subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT), log))
        for i, (proc, log) in enumerate(procs):
            code = proc.wait()
            log.seek(0)
            if code not in (0, NO_TESTS):
                bad += 1
                print(log.read())
            log.close()
            if not Path(f"{tmp}/{i}.xml").exists():
                continue
            root = ET.parse(f"{tmp}/{i}.xml").getroot()
            for suite in root.iter("testsuite"):
                for k in count:
                    count[k] += int(suite.get(k) or 0)
            spent: dict[str, float] = {}
            for case in root.iter("testcase"):
                if f := case.get("file"):
                    spent[f] = spent.get(f, 0.0) + float(case.get("time") or 0)
            times.update({f: round(t, 2) for f, t in spent.items()})
    TIMES.parent.mkdir(exist_ok=True)
    TIMES.write_text(json.dumps(times, indent=0, sort_keys=True))
    failed = count["failures"] + count["errors"]
    passed = count["tests"] - failed - count["skipped"]
    print(f"{passed} passed, {failed} failed, {count['skipped']} skipped in {time.time() - start:.0f}s "
          f"({len(parts)} processes)" + (f"; {bad} process(es) did not end cleanly" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
