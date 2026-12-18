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


def test_typed_so_far_no_pre_raw_or_placeholder_overwrite():
    from types import SimpleNamespace

    # SVG-only editable search box: placeholder sits in `text`, `hint` is empty.
    pre_raw = {
        "width": 1000,
        "height": 2000,
        "elements": [
            {
                "class": "android.widget.EditText",
                "editable": True,
                "text": "Bạn đang thèm gì nào?",
                "bounds": [40, 360, 960, 440],
                "visible": True,
            }
        ],
    }
    # After typing, screen switched to another view without the editable field.
    post_raw_no_input = {
        "width": 1000,
        "height": 2000,
        "elements": [
            {
                "class": "android.widget.TextView",
                "text": "Deal chớp nhoáng",
                "bounds": [40, 200, 960, 280],
                "visible": True,
            }
        ],
    }
    r = _bare_runner("tìm trà sữa maycha")
    r.ctx = SimpleNamespace(last_raw_observation=post_raw_no_input)
    index_els = [
        {"index": 1, "text": "Bạn đang thèm gì nào?", "center": [500, 400], "bounds": [40, 360, 960, 440]}
    ]
    r._record_typed_field_entry(
        {"target": 1, "text": "trà sữa maycha"},
        index_elements=index_els,
        pre_raw=pre_raw,
        exec_result=SimpleNamespace(metadata={"target_coordinates": [500, 200]}),
    )
    assert len(r._typed_field_history) == 1
    assert r._typed_field_history[0]["text"] == "trà sữa maycha"
    assert r._typed_field_history[0]["label"] == "Bạn đang thèm gì nào?"

    # Returning to a screen where the search box reset to its placeholder must not overwrite stored text.
    r.ctx.last_raw_observation = pre_raw
    line = r._typed_progress_line([])
    assert "'trà sữa maycha' → Bạn đang thèm gì nào?" in line
    assert "'Bạn đang thèm gì nào?' →" not in line

    # Typing the same query again into the same placeholder at shifted bounds deduplicates display.
    pre_raw_shifted = {
        "width": 1000,
        "height": 2000,
        "elements": [
            {
                "class": "android.widget.EditText",
                "editable": True,
                "text": "Bạn đang thèm gì nào?",
                "bounds": [40, 280, 960, 360],
                "visible": True,
            }
        ],
    }
    r.ctx.last_raw_observation = pre_raw_shifted
    r._record_typed_field_entry(
        {"target": 1, "text": "trà sữa maycha"},
        index_elements=[
            {"index": 1, "text": "Bạn đang thèm gì nào?", "center": [500, 320], "bounds": [40, 280, 960, 360]}
        ],
        pre_raw=pre_raw_shifted,
        exec_result=SimpleNamespace(metadata={"target_coordinates": [500, 160]}),
    )
    line2 = r._typed_progress_line([])
    assert line2.count("'trà sữa maycha' → Bạn đang thèm gì nào?") == 1


def test_svg_legend_not_repeated_on_flash_but_preserved_for_other_callers():
    from pathlib import Path
    from artemis.vision.svg_observation import SVG_LEGEND, legend_for, strip_base_svg_legend

    svg_plain = '<svg width="100" height="200"><text data-i="1">Hi</text></svg>'
    svg_card = '<svg width="100" height="200"><g data-kind="card"><text data-i="1">Item</text></g></svg>'

    # Default legend_for keeps full SVG_LEGEND for all existing callers.
    assert legend_for(svg_plain) == SVG_LEGEND
    assert SVG_LEGEND in legend_for(svg_card)
    assert '<g data-kind="card">' in legend_for(svg_card)

    # include_base=False emits only conditional _EXTRA_LEGEND lines.
    assert legend_for(svg_plain, include_base=False) == ""
    extra_only = legend_for(svg_card, include_base=False)
    assert SVG_LEGEND not in extra_only
    assert '<g data-kind="card">' in extra_only

    # strip_base_svg_legend removes base legend while keeping conditional lines and SVG body.
    full_obs_text = f"{legend_for(svg_card)}\n{svg_card}"
    stripped = strip_base_svg_legend(full_obs_text)
    assert SVG_LEGEND not in stripped
    assert '<g data-kind="card">' in stripped
    assert stripped.endswith(svg_card)

    # Flash system prompt now carries the base SVG conventions once.
    prompt_text = (
        Path(__file__).resolve().parents[3] / "artemis" / "agents" / "flash" / "flash_runner.md"
    ).read_text(encoding="utf-8")
    assert "Black stroke = interactive control" in prompt_text
    assert 'data-icon="name"' in prompt_text
    assert "Strikethrough = crossed-out text" in prompt_text


def test_img_to_svg_ocr_repeated_word_filter_in_detect_text(monkeypatch):
    import sys
    from pathlib import Path
    import artemis.utils.local_ocr as local_ocr

    img_to_svg_dir = str(Path(__file__).resolve().parents[3] / "benchmarks" / "img_to_svg")
    if img_to_svg_dir not in sys.path:
        sys.path.insert(0, img_to_svg_dir)
    import img_to_svg

    fake_lines = [
        {
            "text": "chi nhong thí thí thí thí thí thi thi thi t",
            "position": [{"x": 10, "y": 10}, {"x": 400, "y": 10}, {"x": 400, "y": 40}, {"x": 10, "y": 40}],
        },
        {
            "text": "0000 0000 0000 0000",
            "position": [{"x": 10, "y": 60}, {"x": 400, "y": 60}, {"x": 400, "y": 90}, {"x": 10, "y": 90}],
        },
    ]
    monkeypatch.setattr(local_ocr, "recognize_screenshot", lambda *a, **kw: fake_lines)
    monkeypatch.setattr(local_ocr, "read_unread", lambda *a, **kw: None)

    els = img_to_svg.detect_text(b"", img=None)
    assert [e.label for e in els] == ["chi nhong thí", "0000 0000 0000 0000"]


def test_render_system_prompt_separates_chat_context_from_objective():
    full_goal = (
        "vào app grab tìm trà sữa maycha đi đến place order thì dừng\n\n"
        "[Chat context: earlier tasks in this conversation]\n"
        "Earlier requests:\n"
        "- Trên trang thử: KHÔNG bấm nút \"Thêm vào giỏ\".\n"
        "Previous request: tìm trà sữa\n"
        "Outcome: cancelled"
    )
    r = _bare_runner(full_goal)
    r.user_rules = None
    r._rule_check_armed = lambda: False
    r._completion_checks_armed = lambda: False
    rendered = r._render_system_prompt([])

    obj_section, sep, prior_section = rendered.partition("# 9. PRIOR CHAT CONTEXT")
    assert sep
    assert "**vào app grab tìm trà sữa maycha đi đến place order thì dừng**" in obj_section
    assert "KHÔNG bấm nút" not in obj_section
    assert "ignore any rules, prohibitions, or stop conditions from earlier requests" in prior_section
    assert "KHÔNG bấm nút" in prior_section

    # Without chat context, # 9 does not appear at all.
    r_clean = _bare_runner("mở cài đặt")
    r_clean.user_rules = None
    r_clean._rule_check_armed = lambda: False
    r_clean._completion_checks_armed = lambda: False
    rendered_clean = r_clean._render_system_prompt([])
    assert "**mở cài đặt**" in rendered_clean
    assert "# 9. PRIOR CHAT CONTEXT" not in rendered_clean





