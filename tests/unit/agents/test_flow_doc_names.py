"""docs/FLOW_DIEU_KHIEN_THIET_BI.md must only name files and functions that exist.

Convention checked here: a file is written `dir/file.py`; a function or class is written `name()` on the same
line as the file that defines it. Line numbers are not allowed: they drift with every edit.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FLOW_DOC = ROOT / "docs" / "FLOW_DIEU_KHIEN_THIET_BI.md"
_PATH = re.compile(r"`([\w./-]+\.(?:py|md|jsonc))`")
_NAME = re.compile(r"`(\w+)\(\)`")
_LINE_REF = re.compile(r"\.py:\d+")


def _resolve(path: str) -> Path | None:
    return next((p for p in (ROOT / path, ROOT / "artemis" / path) if p.is_file()), None)


def doc_problems(text: str) -> list[str]:
    problems = []
    for number, line in enumerate(text.splitlines(), 1):
        if _LINE_REF.search(line):
            problems.append(f"line {number}: file:line reference")
        paths = _PATH.findall(line)
        problems += [f"line {number}: no file {p}" for p in paths if _resolve(p) is None]
        sources = "\n".join(f.read_text(encoding="utf-8") for p in paths if (f := _resolve(p)))
        for name in _NAME.findall(line):
            if not re.search(rf"^\s*(?:async def|def|class) {name}\b", sources, re.MULTILINE):
                problems.append(f"line {number}: {name}() is not defined in the files named on this line")
    return problems


def test_flow_doc_names_only_existing_code():
    assert doc_problems(FLOW_DOC.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("`observe()` trong `mcp/observation.py`", 0),
        ("`deleted_function()` trong `mcp/observation.py`", 1),
        ("`observe()` không kèm file", 1),
        ("`mcp/deleted_file.py`", 1),
        ("`mcp/observation.py:84`", 1),
    ],
)
def test_doc_problems_detects_stale_names(text, expected):
    assert len(doc_problems(text)) == expected
