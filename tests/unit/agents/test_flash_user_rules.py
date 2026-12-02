"""User rules pinned to every Flash turn (L-082)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.user_rules
from langchain_core.messages import AIMessage

from artemis.agents.flash import runner as runner_mod
from artemis.agents.flash.runner import FlashRunner
from artemis.agents.flash.user_choice import build_pending_choice_payload
from artemis.agents.flash.user_rules import (
    USER_RULES_MARKER,
    UserRules,
    build_extract_prompt,
    parse_rules,
    render_rules_block,
    render_rules_for_user,
)
from artemis.mcp.action_executor import McpActionExecutor

_RULES_JSON = {
    "must_do": ["Mở app giao đồ ăn, thêm 1 trà sữa size M vào giỏ"],
    "must_not": ["Bấm nút chốt cuối cùng đặt hàng, đặt xe, thanh toán, dù nút ghi gì"],
    "stop_when": ["Màn hình có thể đặt hàng"],
    "no_commitment": True,
}


# --- parsing / rendering ------------------------------------------------------


def test_parse_rules_reads_fenced_json_after_prose():
    text = "Here you go:\n```json\n" + json.dumps(_RULES_JSON, ensure_ascii=False) + "\n```"
    rules = parse_rules(text)
    assert rules is not None
    assert rules.no_commitment is True
    assert rules.must_not == _RULES_JSON["must_not"]


def test_parse_rules_skips_unrelated_objects_and_coerces_types():
    text = '{"note": 1} then {"must_do": "one item", "no_commitment": "true", "must_not": null}'
    rules = parse_rules(text)
    assert rules is not None
    assert rules.must_do == ["one item"]
    assert rules.no_commitment is True
    assert len(rules.must_not) == 1  # flagged but unlisted: the generic rule is added


@pytest.mark.parametrize("text", ["", "no json here", "{broken", '{"x": 1}'])
def test_parse_rules_returns_none_without_rules(text):
    assert parse_rules(text) is None


def test_extract_prompt_carries_goal_and_corrections():
    prompt = build_extract_prompt("Đặt 1 trà sữa nhưng không thanh toán", ["cho phép thêm topping"])
    assert "Đặt 1 trà sữa nhưng không thanh toán" in prompt
    assert "cho phép thêm topping" in prompt
    assert "EFFECT" in prompt


def test_rules_block_lists_rules_and_latest_user_notes():
    rules = UserRules(**_RULES_JSON)
    for i in range(10):
        rules.add_note(f"note {i}", f"T+00:{i:02d}")
    rules.add_note("note 9", "T+00:59")  # a repeat of the latest is not stacked
    block = render_rules_block(rules)
    assert block.startswith(USER_RULES_MARKER)
    assert "MUST NOT" in block and _RULES_JSON["must_not"][0] in block
    assert '"note 9"' in block and '"note 3"' not in block  # only the latest notes stay
    assert block.count('"note 9"') == 1


def test_rules_block_empty_without_rules():
    assert render_rules_block(None) == ""
    assert render_rules_block(UserRules(no_commitment=True)) == ""


def test_rules_for_user_shows_gate_state():
    text = render_rules_for_user(UserRules(**_RULES_JSON))
    assert "KHÔNG ĐƯỢC LÀM" in text and "BẬT" in text


def test_confirm_card_offers_only_accept_and_correct():
    payload = build_pending_choice_payload(
        choice_id="c1",
        session_id="s",
        kind="confirm_rules",
        question="q",
        options=[{"id": "1", "label": "ok"}],
    )
    kinds = [o.get("kind") for o in payload["options"]]
    assert kinds == [None, "custom"]


# --- tail ----------------------------------------------------------------------


def _tail_texts(runner: FlashRunner) -> list[str]:
    ledger = MagicMock()
    ledger.elapsed_label.return_value = "T+00:05"
    tail = runner._build_tail(ledger, 3, None, "[1] \"OK\" 0,0,10,10")
    return [b["text"] for b in tail.content if b.get("type") == "text"]


def test_tail_carries_rules_block_every_turn():
    runner = FlashRunner.__new__(FlashRunner)
    runner.user_rules = UserRules(**_RULES_JSON)
    texts = _tail_texts(runner)
    assert any(t.startswith(USER_RULES_MARKER) for t in texts)
    # After the element list, i.e. next to the screen the model acts on.
    list_pos = next(i for i, t in enumerate(texts) if '"OK"' in t)
    rules_pos = next(i for i, t in enumerate(texts) if t.startswith(USER_RULES_MARKER))
    assert rules_pos > list_pos


def test_tail_without_rules_has_no_block():
    runner = FlashRunner.__new__(FlashRunner)
    assert not any(USER_RULES_MARKER in t for t in _tail_texts(runner))


def test_custom_answer_and_injected_text_become_notes():
    runner = FlashRunner.__new__(FlashRunner)
    runner._note_user_instruction("quay lại, chọn Food", "T+02:15")
    assert runner.user_rules is not None
    assert runner.user_rules.notes == [("T+02:15", "quay lại, chọn Food")]


# --- preparation and confirmation ------------------------------------------------


class _FakeLLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    async def ainvoke(self, messages):
        self.prompts.append(messages[0].content)
        return AIMessage(content=self.replies.pop(0))


def _prep_runner(tmp_path, *, can_ask=True) -> FlashRunner:
    runner = FlashRunner.__new__(FlashRunner)
    runner.goal = "Mở app đặt 1 trà sữa size M, không được ấn nút đặt hàng"
    runner.ctx = SimpleNamespace(
        data_engine=SimpleNamespace(base_dir=tmp_path if can_ask else None, current_session_id="s1")
    )
    runner.user_rules_enabled = True
    runner.confirm_user_rules = True
    runner.user_choice_enabled = True
    runner._user_choice_poll_interval_s = 0.01
    runner.executor = SimpleNamespace(forbid_commitment=None)
    return runner


@pytest.mark.asyncio
async def test_prepare_rules_confirmed_arms_gate_and_saves(tmp_path, monkeypatch):
    runner = _prep_runner(tmp_path)
    llm = _FakeLLM([json.dumps(_RULES_JSON, ensure_ascii=False)])
    asked = []

    async def fake_wait(**kw):
        asked.append(kw)
        return {"type": "option", "option_id": "1"}, 0.1

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    await runner._prepare_user_rules(llm)
    assert asked and asked[0]["kind"] == "confirm_rules"
    assert "KHÔNG ĐƯỢC LÀM" in asked[0]["reason"]
    assert runner.user_rules.confirmed is True
    assert runner.executor.forbid_commitment is True
    saved = json.loads((tmp_path / "user_rules.json").read_text(encoding="utf-8"))
    assert saved["no_commitment"] is True


@pytest.mark.asyncio
async def test_prepare_rules_correction_reextracts_and_is_pinned(tmp_path, monkeypatch):
    runner = _prep_runner(tmp_path)
    second = dict(_RULES_JSON, no_commitment=False, must_not=[], stop_when=[])
    llm = _FakeLLM([json.dumps(_RULES_JSON), json.dumps(second)])
    answers = [
        {"type": "custom", "text": "lần này cho phép đặt hàng thật"},
        {"type": "option", "option_id": "1"},
    ]

    async def fake_wait(**kw):
        return answers.pop(0), 0.1

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    await runner._prepare_user_rules(llm)
    assert "lần này cho phép đặt hàng thật" in llm.prompts[1]
    assert runner.user_rules.confirmed is True
    # The user confirmed the gate off: trusted, no fallback to reading the goal.
    assert runner.executor.forbid_commitment is False
    assert ("before start", "lần này cho phép đặt hàng thật") in runner.user_rules.notes


@pytest.mark.asyncio
async def test_prepare_rules_without_card_keeps_goal_fallback_when_off(tmp_path):
    runner = _prep_runner(tmp_path, can_ask=False)
    llm = _FakeLLM([json.dumps(dict(_RULES_JSON, no_commitment=False))])
    await runner._prepare_user_rules(llm)
    assert runner.user_rules.confirmed is False
    assert runner.executor.forbid_commitment is None  # unconfirmed "off" is not trusted


@pytest.mark.asyncio
async def test_prepare_rules_extraction_failure_leaves_fallback(tmp_path):
    runner = _prep_runner(tmp_path, can_ask=False)
    await runner._prepare_user_rules(_FakeLLM(["sorry, cannot"]))
    assert runner.user_rules is None
    assert runner.executor.forbid_commitment is None


# --- executor gate ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("forbid", "goal", "armed"),
    [
        (True, "mở app", True),
        (False, "không được đặt hàng", False),
        (None, "không được đặt hàng", True),
        (None, "mở app", False),
    ],
)
def test_commitment_block_follows_user_rules(monkeypatch, forbid, goal, armed):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    ex = McpActionExecutor.__new__(McpActionExecutor)
    ex.task_goal = goal
    ex.forbid_commitment = forbid
    assert ex._commitment_block_armed() is armed


# --- per-tap rule declaration (L-083) --------------------------------------------------

from artemis.agents.flash.user_rules import RULE_CHECK_ACTIONS, parse_rule_check  # noqa: E402


def _armed_runner(tmp_path) -> FlashRunner:
    runner = FlashRunner.__new__(FlashRunner)
    runner.user_rules = UserRules(**_RULES_JSON)
    runner.executor = SimpleNamespace(forbid_commitment=True)
    runner.ctx = SimpleNamespace(data_engine=SimpleNamespace(base_dir=tmp_path, current_session_id="s1"))
    runner.user_choice_enabled = True
    runner._user_choice_poll_interval_s = 0.01
    return runner


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"effect": "books the ride", "violates": "yes"}, ("books the ride", "yes")),
        ('{"effect": "opens cart", "violates": "NO"}', ("opens cart", "no")),
        ({"effect": "x", "violates": "maybe"}, ("x", "unsure")),
        ({"violates": "no"}, None),
        ({"effect": "x", "violates": "perhaps"}, None),
        (None, None),
    ],
)
def test_parse_rule_check(raw, expected):
    assert parse_rule_check(raw) == expected


def test_tap_tools_require_rule_check_only_when_armed(tmp_path):
    runner = _armed_runner(tmp_path)
    decl = runner._with_rule_check(
        __import__("artemis.agents.validator.tool_declarations", fromlist=["CLICK_TOOL"]).CLICK_TOOL
    )
    params = decl["function"]["parameters"]
    assert "rule_check" in params["properties"] and "rule_check" in params["required"]
    assert runner._rule_check_armed() is True
    runner.executor.forbid_commitment = None
    assert runner._rule_check_armed() is False


@pytest.mark.asyncio
async def test_rule_check_yes_cancels_no_passes(tmp_path):
    runner = _armed_runner(tmp_path)
    args = {"target": 5, "target_description": "Book"}
    note = await runner._rule_check_tap("click", args, {"effect": "books the ride", "violates": "yes"}, None)
    assert note and "Tap not sent" in note and "books the ride" in note
    assert await runner._rule_check_tap("click", args, {"effect": "opens menu", "violates": "no"}, None) is None
    # Non-tap actions and an unarmed run never need a declaration.
    assert await runner._rule_check_tap("swipe", {}, None, None) is None
    lines = (tmp_path / "rule_checks.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(l)["violates"] for l in lines] == ["yes", "no"]


@pytest.mark.asyncio
async def test_rule_check_missing_is_refused(tmp_path):
    runner = _armed_runner(tmp_path)
    note = await runner._rule_check_tap("click", {"target": 5}, None, None)
    assert note and "rule_check" in note


@pytest.mark.asyncio
async def test_rule_check_unsure_asks_user_once_per_target(tmp_path, monkeypatch):
    runner = _armed_runner(tmp_path)
    asked = []

    async def fake_wait(**kw):
        asked.append(kw)
        return {"type": "option", "option_id": "1"}, 0.1

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    args = {"target": 7, "target_description": "Tiếp tục"}
    rc = {"effect": "goes to next step", "violates": "unsure"}
    assert await runner._rule_check_tap("click", args, rc, None) is None
    assert await runner._rule_check_tap("click", args, rc, None) is None
    assert len(asked) == 1 and asked[0]["kind"] == "confirm_tap"


@pytest.mark.asyncio
async def test_rule_check_unsure_refused_by_user(tmp_path, monkeypatch):
    runner = _armed_runner(tmp_path)

    async def fake_wait(**kw):
        return {"type": "option", "option_id": "2"}, 0.1

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    args = {"target": 7, "target_description": "Đặt xe"}
    rc = {"effect": "confirms booking", "violates": "unsure"}
    note = await runner._rule_check_tap("click", args, rc, None)
    assert note and "refused" in note
    note2 = await runner._rule_check_tap("click", args, rc, None)
    assert note2 and "already refused" in note2


def test_tap_card_offers_listed_options_and_custom_only():
    payload = build_pending_choice_payload(
        choice_id="c2", session_id="s", kind="confirm_tap", question="q",
        options=[{"id": "1", "label": "Cho bấm"}, {"id": "2", "label": "Không bấm"}],
    )
    assert [o.get("kind") for o in payload["options"]] == [None, None, "custom"]


def test_rule_check_actions_cover_taps():
    assert {"click", "long_press", "click_sequence"} <= RULE_CHECK_ACTIONS


@pytest.mark.asyncio
async def test_repeated_forbidden_tap_asks_user_instead_of_looping(tmp_path, monkeypatch):
    runner = _armed_runner(tmp_path)
    asked = []

    async def fake_wait(**kw):
        asked.append(kw)
        return {"type": "option", "option_id": "1"}, 0.1

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    args = {"target": 8, "target_description": "Save button"}
    rc = {"effect": "taps the Save button", "violates": "yes"}
    first = await runner._rule_check_tap("click", args, rc, None)
    assert first and "Tap not sent" in first and not asked
    assert await runner._rule_check_tap("click", args, rc, None) is None  # user allowed
    assert len(asked) == 1 and "vi phạm" in asked[0]["question"]
    assert await runner._rule_check_tap("click", args, rc, None) is None  # remembered


def test_no_commitment_without_must_not_gets_a_visible_rule():
    raw = '{"must_do": ["điền tên"], "must_not": [], "stop_when": "xong", "no_commitment": true}'
    rules = parse_rules(raw)
    assert rules is not None and rules.must_not and rules.stop_when == ["xong"]
    assert "KHÔNG ĐƯỢC LÀM" in render_rules_for_user(rules)


def test_plan_is_parsed_shown_on_card_and_pinned():
    raw = json.dumps(
        {
            "plan": ["mở app", "vào mục giao đồ ăn (không phải đặt xe)", "tìm 'trà sữa'"],
            "must_do": ["chọn 1 ly trà sữa"],
            "must_not": ["bấm bước chốt cuối"],
            "stop_when": ["màn có nút đặt"],
            "no_commitment": True,
        },
        ensure_ascii=False,
    )
    rules = parse_rules(raw)
    assert rules.plan[1].startswith("vào mục giao đồ ăn")
    card = render_rules_for_user(rules)
    assert "KẾ HOẠCH:" in card and "2. vào mục giao đồ ăn" in card
    rules.confirmed = True
    block = render_rules_block(rules)
    assert "PLAN" in block and "do not switch to a different service" in block
    assert "skip steps" in block
    rules.confirmed = False
    soft = render_rules_block(rules)
    assert "suggested route" in soft and "do not switch" not in soft
    assert "2. vào mục giao đồ ăn" in block


def test_plan_only_rules_are_not_empty():
    assert not UserRules(plan=["a"]).is_empty()


def test_extract_prompt_asks_for_a_section_aware_plan():
    prompt = build_extract_prompt("x")
    assert '"plan"' in prompt and "section" in prompt and "PURPOSE" in prompt


def test_completion_checks_schema_armed_only_with_must_do(tmp_path):
    from artemis.agents.flash.user_rules import verify_completion_checks

    runner = _armed_runner(tmp_path)
    runner.user_rules = UserRules(must_do=["nhập 3 phút"], must_not=[])
    runner.executor.forbid_commitment = False
    tools = {t.name: t for t in runner._get_tools()}
    assert "checks" in tools["report_task_status"]["function"]["parameters"]["properties"]

    runner.user_rules = UserRules(must_do=[], must_not=["bấm Bắt đầu"])
    tools_no_must = {t.name: t for t in runner._get_tools()}
    assert "checks" not in tools_no_must["report_task_status"]["function"]["parameters"]["properties"]

    # Sanity import usage
    assert verify_completion_checks is not None


def test_verify_completion_checks_grounding_and_not_on_screen_guards():
    from artemis.agents.flash.user_rules import verify_completion_checks

    must_do = ["mở app Đồng hồ", "nhập 3 phút"]
    xml_wrong_time = '[1] "00h 00m 03s" 40,225,959,387\n[6] "Start" 40,500,959,612'

    # 1. Hallucinated on_screen ("00h 03m 00s") rejected against real screen ("00h 00m 03s")
    res = verify_completion_checks(
        [
            {"wanted": "mở app Đồng hồ", "on_screen": "not_on_screen", "match": "yes"},
            {"wanted": "nhập 3 phút", "on_screen": "00h 03m 00s", "match": "yes"},
        ],
        must_do,
        xml_list=xml_wrong_time,
    )
    assert res is not None and res[0] == "ungrounded"

    # 2. Concrete item (has digit '3') cannot hide behind 'not_on_screen'
    res_hide = verify_completion_checks(
        [
            {"wanted": "mở app Đồng hồ", "on_screen": "not_on_screen", "match": "yes"},
            {"wanted": "nhập 3 phút", "on_screen": "not_on_screen", "match": "yes"},
        ],
        must_do,
        xml_list=xml_wrong_time,
    )
    assert res_hide is not None and res_hide[0] == "ungrounded"

    # 3. Omitting concrete item from checks is rejected
    res_omit = verify_completion_checks(
        [{"wanted": "mở app Đồng hồ", "on_screen": "not_on_screen", "match": "yes"}],
        must_do,
        xml_list=xml_wrong_time,
    )
    assert res_omit is not None and res_omit[0] == "missing_schema"

    # 4. Split XML nodes ("00h", "03m", "00s") and typed-so-far values count as grounded
    res_split = verify_completion_checks(
        [
            {"wanted": "mở app Đồng hồ", "on_screen": "not_on_screen", "match": "yes"},
            {"wanted": "nhập 3 phút", "on_screen": "00h 03m 00s", "match": "yes"},
        ],
        must_do,
        xml_list='[1] "00h"\n[2] "03m"\n[3] "00s"',
    )
    assert res_split is None

    res_typed = verify_completion_checks(
        [{"wanted": 'nhập tên "Test Qwen"', "on_screen": "Test Qwen", "match": "yes"}],
        ['nhập tên "Test Qwen"'],
        xml_list='[1] "Phone"',
        typed_history=[{"field": "Name", "text": "Test Qwen"}],
    )
    assert res_typed is None


def test_runner_completion_checks_two_strike_mismatch_fails_instead_of_completing(tmp_path):
    runner = _armed_runner(tmp_path)
    runner.user_rules = UserRules(must_do=["mở app Đồng hồ", "nhập 3 phút"], must_not=["bấm Bắt đầu"])
    state = MagicMock(indexed_elements=[{"index": 1, "text": "00h 00m 03s"}])
    xml = '[1] "00h 00m 03s" 40,225,959,387'

    args_1 = {
        "status": "completed",
        "explanation": "Timer set.",
        "checks": [
            {"wanted": "mở app Đồng hồ", "on_screen": "not_on_screen", "match": "yes"},
            {"wanted": "nhập 3 phút", "on_screen": "00h 00m 03s", "match": "no"},
        ],
    }
    first = runner._check_completion_verification(args_1, state, xml)
    assert first is not None and "00h 00m 03s" in first
    assert args_1["status"] == "completed"

    # Second attempt still claiming completed with match='no' converts to failed.
    args_2 = {
        "status": "completed",
        "explanation": "Cannot set further.",
        "checks": [
            {"wanted": "mở app Đồng hồ", "on_screen": "not_on_screen", "match": "yes"},
            {"wanted": "nhập 3 phút", "on_screen": "00h 00m 03s", "match": "no"},
        ],
    }
    second = runner._check_completion_verification(args_2, state, xml)
    assert second is None
    assert args_2["status"] == "failed"
    assert "00h 00m 03s" in args_2["explanation"]
