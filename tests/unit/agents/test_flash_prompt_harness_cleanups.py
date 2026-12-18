"""Unit tests for Flash prompt & state cleanups (KE_HOACH_TOI_UU_PROMPT_VA_HARNESS_FLASH Group A)."""

from __future__ import annotations

import pytest

from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.typed_source_guard import user_requests
from artemis.workflow.targets import (
    extract_requested_literals,
    normalize_field_value,
    split_goal_and_chat_context,
)


def _bare_runner(goal: str = "") -> FlashRunner:
    r = object.__new__(FlashRunner)
    r.goal = goal
    r._typed_field_history = []
    r.ctx = None
    return r


def test_extract_requested_literals_thousands_dot_and_currency():
    assert extract_requested_literals("1.250.000") == ["1.250.000"]
    assert extract_requested_literals("120.000đ") == ["120.000"]
    assert extract_requested_literals("120.000d") == ["120.000"]
    assert extract_requested_literals("120.000₫") == ["120.000"]
    assert extract_requested_literals("137.000") == ["137.000"]
    assert extract_requested_literals("giá dưới 120.000đ, giao tới 137 Lê Lợi") == ["120.000", "137"]
    assert extract_requested_literals("1,250,000") == ["1,250,000"]
    # IP addresses and version strings must not be fragmented or merged into thousands.
    assert extract_requested_literals("kết nối 192.168.1.120 bản v1.2.300") == []
    # Duration/size/percent units stay excluded.
    assert extract_requested_literals("chờ 300ms, 120s, 500px và 100%") == []
    assert normalize_field_value("120.000") == normalize_field_value("120000")
    assert normalize_field_value("1.250.000") == normalize_field_value("1,250,000")


def test_split_goal_and_chat_context_no_literal_leak():
    full_goal = (
        "vào app grab chọn đồ ăn tìm kiếm món trà sữa maycha dừng ở place order\n\n"
        "[Chat context: earlier tasks in this conversation]\n"
        "Earlier requests:\n"
        "- Trên trang thử giá 50.000đ\n"
        "Previous request: tìm trà sữa\n"
        "Outcome: completed — Tổng cộng: 137.000. Thêm vào giỏ hàng - 120.000."
    )
    raw, ctx = split_goal_and_chat_context(full_goal)
    assert raw == "vào app grab chọn đồ ăn tìm kiếm món trà sữa maycha dừng ở place order"
    assert ctx.startswith("[Chat context")
    assert extract_requested_literals(full_goal) == []

    r = _bare_runner(full_goal)
    assert r._typed_progress_line([]) == ""

    # typed_source_guard still extracts user's own earlier/previous requests without agent outcome.
    reqs = [s.strip() for s in user_requests(full_goal)]
    assert raw in reqs
    assert "tìm trà sữa" in reqs
    assert all("137.000" not in s and "120.000" not in s for s in reqs)


@pytest.mark.asyncio
async def test_extract_user_rules_reads_only_current_goal():
    captured: list[str] = []

    class FakeLLM:
        async def ainvoke(self, messages):
            captured.append(messages[0].content)

            class Resp:
                content = '{"plan": ["Mở Grab"], "must_do": ["trà sữa"], "must_not": [], "stop_when": [], "no_commitment": false}'

            return Resp()

    full_goal = (
        "tìm trà sữa maycha\n\n"
        "[Chat context: earlier tasks in this conversation]\n"
        "Previous request: mở trang thử Chrome\n"
        "Outcome: completed — Tổng cộng 137.000."
    )
    r = _bare_runner(full_goal)
    rules = await r._extract_user_rules(FakeLLM(), [])
    assert rules is not None
    assert captured
    assert "tìm trà sữa maycha" in captured[0]
    assert "137.000" not in captured[0]
    assert "trang thử Chrome" not in captured[0]

