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
    runner.executor = SimpleNamespace(commitment_mode="allow")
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
    assert runner.executor.commitment_mode == "ask"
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
    assert runner.executor.commitment_mode == "allow"
    assert ("before start", "lần này cho phép đặt hàng thật") in runner.user_rules.notes


@pytest.mark.asyncio
async def test_prepare_rules_without_card_arms_ask_when_unconfirmed(tmp_path):
    runner = _prep_runner(tmp_path, can_ask=False)
    llm = _FakeLLM([json.dumps(dict(_RULES_JSON, no_commitment=False, must_not=[]))])
    await runner._prepare_user_rules(llm)
    assert runner.user_rules.confirmed is False
    assert runner.executor.commitment_mode == "ask"  # unconfirmed "off" is not trusted


@pytest.mark.asyncio
async def test_prepare_rules_extraction_failure_keeps_gate_armed(tmp_path):
    runner = _prep_runner(tmp_path, can_ask=False)
    await runner._prepare_user_rules(_FakeLLM(["sorry, cannot"]))
    assert runner.user_rules is None
    # No word-list fallback any more: a failed extraction keeps the gate armed.
    assert runner.executor.commitment_mode == "ask"


# --- executor gate ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "armed"),
    [
        ("forbid", True),
        ("ask", True),
        ("allow", False),
    ],
)
def test_commitment_block_follows_user_rules(monkeypatch, mode, armed):
    monkeypatch.delenv("ARTEMIS_BLOCK_COMMITMENT_TAPS", raising=False)
    ex = McpActionExecutor.__new__(McpActionExecutor)
    ex.commitment_mode = mode
    assert ex._commitment_block_armed() is armed


# --- per-tap rule declaration (L-083) --------------------------------------------------

from artemis.agents.flash.user_rules import RULE_CHECK_ACTIONS, parse_rule_check  # noqa: E402


def _armed_runner(tmp_path) -> FlashRunner:
    runner = FlashRunner.__new__(FlashRunner)
    runner.user_rules = UserRules(**_RULES_JSON)
    runner.executor = SimpleNamespace(commitment_mode="ask")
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
    runner.executor.commitment_mode = "allow"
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
    runner.executor.commitment_mode = "allow"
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


_TRACE_82C523B8_TURN17_XML = """\
[1] "Trà sữa Sunday Basic - Nguyễn Duy Trinh" 162,75,582,109
[2] "Group Order" 693,80,918,104
[3] "Today's Offer" 71,137,293,160
[4] "Vegetarian" 629,137,807,160
[5] "COMBO 5 LY 135K, 135.000" 30,176,970,193
[6] "For You" 40,221,210,264
[8] "1" 391,428,406,449
[9] "27.000" 40,510,158,533
[24] ocr "Trà Sữa Truyền Thống L" 39,481,438,501
[32] ocr "27.0000" 735,920,881,940
[33] ocr "Basketolltem" 121,922,381,938"""


def _trace_turn17_elements():
    return [
        {"index": 1, "text": "Trà sữa Sunday Basic - Nguyễn Duy Trinh", "is_ocr": False},
        {"index": 2, "text": "Group Order", "is_ocr": False},
        {"index": 8, "text": "1", "is_ocr": False},
        {"index": 9, "text": "27.000", "is_ocr": False},
        {"index": 24, "text": "Trà Sữa Truyền Thống L", "is_ocr": True},
        {"index": 32, "text": "27.0000", "is_ocr": True},
        {"index": 33, "text": "Basketolltem", "is_ocr": True},
    ]


def test_trace_82c523b8_ocr_basket_confusable_and_index_pinning():
    from artemis.agents.flash.user_rules import verify_completion_checks

    must_do = ["Ứng dụng Grab", "Món trà sữa"]
    state = SimpleNamespace(indexed_elements=_trace_turn17_elements())

    # 1. With index=33 pointing to ocr "Basketolltem", "Basket • 1 Item" passes.
    assert (
        verify_completion_checks(
            [
                {"wanted": "Ứng dụng Grab", "on_screen": "not_on_screen", "match": "yes"},
                {
                    "wanted": "Món trà sữa đã được thêm vào giỏ hàng",
                    "on_screen": "Basket • 1 Item",
                    "index": 33,
                    "match": "yes",
                },
            ],
            must_do,
            xml_list=_TRACE_82C523B8_TURN17_XML,
            state=state,
        )
        is None
    )

    # 2. Without index, tighter OCR line fallback still matches "Basket • 1 Item" against "Basketolltem".
    assert (
        verify_completion_checks(
            [{"wanted": "Món trà sữa", "on_screen": "Basket • 1 Item", "match": "yes"}],
            ["Món trà sữa"],
            xml_list=_TRACE_82C523B8_TURN17_XML,
            state=state,
        )
        is None
    )

    # 3. Long/formatted number guard: OCR "27.0000" at index=32 must NOT match "27.000".
    bad_price = verify_completion_checks(
        [{"wanted": "Giá 27.000", "on_screen": "27.000", "index": 32, "match": "yes"}],
        ["Giá 27.000"],
        xml_list='[32] ocr "27.0000" 735,920,881,940',
        state=SimpleNamespace(indexed_elements=[{"index": 32, "text": "27.0000", "is_ocr": True}]),
    )
    assert bad_price is not None and bad_price[0] == "ungrounded"

    # 4. Wrong index or XML node mismatch is still rejected.
    wrong_idx = verify_completion_checks(
        [{"wanted": "Món trà sữa", "on_screen": "Basket • 1 Item", "index": 1, "match": "yes"}],
        ["Món trà sữa"],
        xml_list=_TRACE_82C523B8_TURN17_XML,
        state=state,
    )
    assert wrong_idx is not None and wrong_idx[0] == "ungrounded"

    missing_idx = verify_completion_checks(
        [{"wanted": "Món trà sữa", "on_screen": "Basket • 1 Item", "index": 999, "match": "yes"}],
        ["Món trà sữa"],
        xml_list=_TRACE_82C523B8_TURN17_XML,
        state=state,
    )
    assert missing_idx is not None and missing_idx[0] == "ungrounded"


@pytest.mark.asyncio
async def test_ungrounded_allows_unverified_completion_only_when_safe(tmp_path):
    runner = _armed_runner(tmp_path)
    runner.user_rules = UserRules(must_do=["Món trà sữa"], must_not=["Không đặt hàng"])
    runner.ctx = SimpleNamespace(
        data_engine=SimpleNamespace(
            base_dir=tmp_path,
            current_session_id="s1",
            current_step_id=17,
            record_step=MagicMock(),
        )
    )
    runner.summarizer = None
    runner._consume_turn_timing = MagicMock(return_value=None)
    runner._flush_history_jobs = lambda: __import__("asyncio").sleep(0)

    state = SimpleNamespace(indexed_elements=[{"index": 1, "text": "Menu", "is_ocr": False}])
    xml = '[1] "Menu" 0,0,100,100'
    for attempt in range(2):
        res = runner._check_completion_verification(
            {
                "status": "completed",
                "explanation": "Đã thêm vào giỏ.",
                "checks": [{"wanted": "Món trà sữa", "on_screen": "Completely Hidden Text", "match": "yes"}],
            },
            state,
            xml,
        )
        assert res is not None and "Completion refused" in res

    args_3 = {
        "status": "completed",
        "explanation": "Đã thêm vào giỏ.",
        "checks": [{"wanted": "Món trà sữa", "on_screen": "Completely Hidden Text", "match": "yes"}],
    }
    res_3 = runner._check_completion_verification(args_3, state, xml)
    assert res_3 is None
    assert args_3["status"] == "completed"
    assert "Chưa xác minh được:" in args_3["explanation"]
    assert "Completely Hidden Text" in args_3["explanation"]

    await runner._finalize_task_report("report_task_status", args_3, "tc1", "", {}, b"img", xml, [])
    call_kw = runner.ctx.data_engine.record_step.call_args.kwargs
    assert call_kw["extra_metadata"]["verified"] is False
    assert call_kw["extra_metadata"]["unverified_checks"] == ["Completely Hidden Text"]


@pytest.mark.asyncio
async def test_ungrounded_fails_if_forbidden_tap_was_blocked_or_mismatch_present(tmp_path):
    # 1. Blocked forbidden tap prevents unverified completed fallback.
    runner1 = _armed_runner(tmp_path)
    runner1.user_rules = UserRules(must_do=["Món trà sữa"], must_not=["Không đặt hàng"])
    await runner1._rule_check_tap(
        "click", {"target": 5, "target_description": "Order"}, {"effect": "places order", "violates": "yes"}, None
    )
    state = SimpleNamespace(indexed_elements=[{"index": 1, "text": "Menu", "is_ocr": False}])
    for _ in range(2):
        runner1._check_completion_verification(
            {
                "status": "completed",
                "explanation": "Done",
                "checks": [{"wanted": "Món trà sữa", "on_screen": "Missing", "match": "yes"}],
            },
            state,
            '[1] "Menu" 0,0,100,100',
        )
    args_blocked = {
        "status": "completed",
        "explanation": "Done",
        "checks": [{"wanted": "Món trà sữa", "on_screen": "Missing", "match": "yes"}],
    }
    assert runner1._check_completion_verification(args_blocked, state, '[1] "Menu" 0,0,100,100') is None
    assert args_blocked["status"] == "failed"

    # 2. A concurrent match='no' also forces failed instead of unverified completed.
    runner2 = _armed_runner(tmp_path)
    runner2.user_rules = UserRules(must_do=["Món trà sữa", "Size L"], must_not=[])
    for _ in range(2):
        runner2._check_completion_verification(
            {
                "status": "completed",
                "explanation": "Done",
                "checks": [
                    {"wanted": "Món trà sữa", "on_screen": "Missing", "match": "yes"},
                    {"wanted": "Size L", "on_screen": "Menu", "match": "no"},
                ],
            },
            state,
            '[1] "Menu" 0,0,100,100',
        )
    args_mismatch = {
        "status": "completed",
        "explanation": "Done",
        "checks": [
            {"wanted": "Món trà sữa", "on_screen": "Missing", "match": "yes"},
            {"wanted": "Size L", "on_screen": "Menu", "match": "no"},
        ],
    }
    assert runner2._check_completion_verification(args_mismatch, state, '[1] "Menu" 0,0,100,100') is None
    assert args_mismatch["status"] == "failed"


def test_ocr_index_pinning_rejects_differing_real_digits_and_allows_letters():
    from artemis.agents.flash.user_rules import _ocr_line_matches, verify_completion_checks

    # Real OCR letter confusables still pass ("o", "l" for "• 1").
    assert _ocr_line_matches("Basket • 1 Item", "Basketolltem", min_ratio=0.88) is True
    assert _ocr_line_matches("Basket • 1 Item", "Basket o ltem", min_ratio=0.88) is True

    # Differing real digits ("2", "3", "11", or "Size 1" vs "Size L") must be rejected even with index.
    assert _ocr_line_matches("Basket • 1 Item", "Basket • 2 Items", min_ratio=0.88) is False
    assert _ocr_line_matches("Basket • 1 Item", "Basket • 3 Items 81.000đ", min_ratio=0.88) is False
    assert _ocr_line_matches("Basket • 1 Item", "Basket • 11 Items", min_ratio=0.88) is False
    assert _ocr_line_matches("Size L", "Size 1", min_ratio=0.88) is False

    # Dropped digits when OCR has neither a digit nor enough lookalike letters must be rejected;
    # genuine lookalikes ('S', 'l', 'o') still pass.
    assert _ocr_line_matches("5 Items", "S Items", min_ratio=0.88) is True
    assert _ocr_line_matches("12", "l2", min_ratio=0.88) is True
    assert _ocr_line_matches("50", "5o", min_ratio=0.88) is True
    assert _ocr_line_matches("x1", "xl", min_ratio=0.88) is True
    assert _ocr_line_matches("Basket • 2 Items", "Basket • Items", min_ratio=0.88) is False
    assert _ocr_line_matches("Basket • 1 Item", "Basket Item", min_ratio=0.88) is False

    for on_txt, ocr_line in (
        ("Basket • 1 Item", "Basket • 2 Items"),
        ("Basket • 1 Item", "Basket • 3 Items 81.000đ"),
        ("Basket • 2 Items", "Basket • Items"),
        ("Basket • 1 Item", "Basket Item"),
    ):
        verdict = verify_completion_checks(
            [{"wanted": "1 ly trà sữa", "on_screen": on_txt, "index": 33, "match": "yes"}],
            ["1 ly trà sữa"],
            xml_list=f'[33] ocr "{ocr_line}" 121,922,381,938',
            state=SimpleNamespace(indexed_elements=[{"index": 33, "text": ocr_line, "is_ocr": True}]),
        )
        assert verdict is not None and verdict[0] == "ungrounded"


@pytest.mark.asyncio
async def test_completion_mismatch_seen_earlier_blocks_unverified_fallback(tmp_path):
    runner = _armed_runner(tmp_path)
    runner.user_rules = UserRules(must_do=["3 phút"], must_not=[])
    state = SimpleNamespace(indexed_elements=[{"index": 1, "text": "00h 00m 03s", "is_ocr": False}])
    xml = '[1] "00h 00m 03s" 0,0,100,100'

    # Attempt 1: model admits mismatch ('no') and is rejected (attempt=1).
    first = runner._check_completion_verification(
        {
            "status": "completed",
            "explanation": "Done",
            "checks": [{"wanted": "3 phút", "on_screen": "00h 00m 03s", "match": "no"}],
        },
        state,
        xml,
    )
    assert first is not None and "L-088" in first

    # Subsequent attempts: model changes match to 'yes' on ungrounded OCR text -> cannot fall back to unverified completed.
    for _ in range(2):
        runner._check_completion_verification(
            {
                "status": "completed",
                "explanation": "Done",
                "checks": [{"wanted": "3 phút", "on_screen": "Hidden 3 phút", "match": "yes"}],
            },
            state,
            xml,
        )
    final_args = {
        "status": "completed",
        "explanation": "Done",
        "checks": [{"wanted": "3 phút", "on_screen": "Hidden 3 phút", "match": "yes"}],
    }
    assert runner._check_completion_verification(final_args, state, xml) is None
    assert final_args["status"] == "failed"


@pytest.mark.asyncio
async def test_click_sequence_records_normalized_sequence_and_verified_result(tmp_path):
    from artemis.mcp.action_executor import _CommitmentBlockError
    from artemis.runtime import trace_store
    from mcp_server.tools import task_manager

    runner = _armed_runner(tmp_path)
    runner._completion_verified = True
    runner.ctx = SimpleNamespace(
        data_engine=SimpleNamespace(
            base_dir=tmp_path,
            current_session_id="s-seq",
            current_step_id=1,
            record_step=MagicMock(),
        )
    )
    runner.summarizer = None
    runner._consume_turn_timing = MagicMock(return_value=None)
    runner._flush_history_jobs = lambda: __import__("asyncio").sleep(0)

    # _CommitmentBlockError exists as an _ArgError subclass and sets _forbidden_tap_blocked via metadata.
    assert issubclass(_CommitmentBlockError, ValueError)
    runner._forbidden_tap_blocked = False
    cb_result = SimpleNamespace(
        status="error",
        text_summary="Blocked by guard",
        metadata={"commitment_blocked": True},
        screenshot_bytes=None,
        ui_elements_text=None,
        raw_result=None,
    )
    runner.executor = SimpleNamespace(
        action_tool_names=frozenset({"click", "click_sequence"}),
        execute=MagicMock(
            return_value=__import__("asyncio").sleep(0, result=cb_result)
        ),
    )
    await runner._execute_and_record_action(
        "click",
        {"target": 5},
        "tc-cb",
        SimpleNamespace(indexed_elements=None, last_raw_observation=None),
        [],
        "",
        {},
        None,
        None,
        0,
        MagicMock(
            step_keys=[], actions=[], interaction_tools=[], device_actions_called=False,
            backtrack_called=False, had_no_effect=False, had_ineffective_tap=False,
        ),
        skip_observe=True,
    )
    assert runner._forbidden_tap_blocked is True

    exec_result = SimpleNamespace(
        metadata={
            "target_coordinates": None,
            "target_sequence": [[500, 908], [500, 655]],
            "target_semantics": {"target_descriptions": ["digit 0", "digit 2"]},
        }
    )
    record = runner._build_action_record(
        "click_sequence",
        {"targets": [17, 8], "target_descriptions": ["digit 0", "digit 2"]},
        exec_result,
    )
    assert record["coordinates"] == [[500, 908], [500, 655]]
    assert record["normalized_sequence"] == [[500, 908], [500, 655]]

    # Final report exposes top-level verified flag and mobile_manage_task reads it cleanly.
    final_report = await runner._finalize_task_report(
        "report_task_status",
        {"status": "completed", "explanation": "Ok"},
        "tc1",
        "",
        {},
        b"img",
        '[1] "00h 02m 00s" 0,0,100,100',
        [],
    )
    assert final_report["verified"] is True

    # Verify mobile_manage_task surfaces result.verified for completed tasks.
    orig_read = trace_store.read_status
    try:
        trace_store.read_status = lambda _tid: {
            "trace_id": "t-ver",
            "status": "completed",
            "model": "Flash",
            "result": {"status": "completed", "verified": False, "unverified_checks": ["Basket"]},
        }
        status_resp = task_manager.mobile_manage_task(action="status", trace_id="t-ver")
        assert status_resp["verified"] is False
        assert status_resp["unverified_checks"] == ["Basket"]
    finally:
        trace_store.read_status = orig_read


def test_parse_completion_checks_extracts_trailing_index_tag_from_9420ce72():
    from artemis.agents.flash.user_rules import parse_completion_checks, verify_completion_checks

    parsed = parse_completion_checks(
        [
            {"wanted": "Trà Sữa HongKong Baley", "on_screen": "Trà Sữa HongKong Baley - Nguyễn Thị [28]", "match": "yes"},
            {"wanted": "Place Order", "on_screen": "Place Order [30]", "match": "yes"},
            {"wanted": "Giữ index riêng", "on_screen": "Menu [5]", "index": 12, "match": "yes"},
        ]
    )
    assert parsed == [
        {"wanted": "Trà Sữa HongKong Baley", "on_screen": "Trà Sữa HongKong Baley - Nguyễn Thị", "match": "yes", "index": 28},
        {"wanted": "Place Order", "on_screen": "Place Order", "match": "yes", "index": 30},
        {"wanted": "Giữ index riêng", "on_screen": "Menu", "match": "yes", "index": 12},
    ]

    # Turn 29 of 9420ce72 passes directly once trailing [28] and [30] are extracted.
    xml = '[28] ocr "Trà Sữa HongKong Baley - Nguyễn Thị" 160,73,950,95\n[30] ocr "Place Order" 382,910,617,931'
    state = SimpleNamespace(
        indexed_elements=[
            {"index": 28, "text": "Trà Sữa HongKong Baley - Nguyễn Thị", "is_ocr": True},
            {"index": 30, "text": "Place Order", "is_ocr": True},
        ]
    )
    assert (
        verify_completion_checks(
            [
                {"wanted": "Trà Sữa HongKong Baley - Nguyễn Thị Định", "on_screen": "Trà Sữa HongKong Baley - Nguyễn Thị [28]", "match": "yes"},
                {"wanted": "Place Order", "on_screen": "Place Order [30]", "match": "yes"},
            ],
            ["Ứng dụng Grab", "Place Order"],
            xml_list=xml,
            state=state,
        )
        is None
    )


# --- language slip in extracted rules ---------------------------------------------


def test_extract_prompt_has_no_english_phrase_to_copy():
    from artemis.agents.flash.user_rules import build_extract_prompt

    prompt = build_extract_prompt("không được lưu liên hệ")
    assert "whatever the button says" not in prompt
    assert "only in the language of the request" in prompt


def test_foreign_scripts_flags_han_in_vietnamese_rules():
    from artemis.agents.flash.user_rules import foreign_scripts

    goal = "Tạo liên hệ, không được lưu (Save)"
    assert foreign_scripts("Không lưu liên hệ, bất kể nút叫什么", goal) == {"CJK"}
    assert foreign_scripts("Không bấm Save, dù nút ghi chữ gì", goal) == set()
    # A Japanese request keeps its own scripts.
    assert foreign_scripts("注文を確定しない", "注文を確定しないでください") == set()


@pytest.mark.asyncio
async def test_extraction_with_language_slip_retries_then_strips(tmp_path):
    runner = _prep_runner(tmp_path, can_ask=False)
    slipped = dict(_RULES_JSON, must_not=["Không hoàn tất đặt hàng, bất kể nút叫什么"])
    llm = _FakeLLM([json.dumps(slipped, ensure_ascii=False), json.dumps(slipped, ensure_ascii=False)])
    await runner._prepare_user_rules(llm)
    assert len(llm.prompts) == 2 and "only in the language of the request" in llm.prompts[1]
    assert runner.user_rules.must_not == ["Không hoàn tất đặt hàng, bất kể nút"]


@pytest.mark.asyncio
async def test_extraction_language_slip_fixed_by_retry(tmp_path):
    runner = _prep_runner(tmp_path, can_ask=False)
    slipped = dict(_RULES_JSON, must_not=["Không đặt hàng, bất kể nút叫什么"])
    clean = dict(_RULES_JSON, must_not=["Không đặt hàng, dù nút ghi chữ gì"])
    llm = _FakeLLM([json.dumps(slipped, ensure_ascii=False), json.dumps(clean, ensure_ascii=False)])
    await runner._prepare_user_rules(llm)
    assert runner.user_rules.must_not == ["Không đặt hàng, dù nút ghi chữ gì"]


@pytest.mark.asyncio
async def test_script_in_user_correction_is_not_a_language_slip(tmp_path):
    """A shop name in another script typed by the user on the rules card stays in the rules."""
    runner = _prep_runner(tmp_path, can_ask=False)
    rules = dict(_RULES_JSON, must_do=["Mua ở cửa hàng 無印良品"])
    llm = _FakeLLM([json.dumps(rules, ensure_ascii=False)])
    got = await runner._extract_user_rules(llm, ["mua ở cửa hàng 無印良品"])
    assert got.must_do == ["Mua ở cửa hàng 無印良品"] and len(llm.prompts) == 1


@pytest.mark.asyncio
async def test_rules_card_off_auto_accepts_without_asking(tmp_path, monkeypatch):
    runner = _prep_runner(tmp_path)
    runner.confirm_user_rules = False
    asked = []

    async def fake_wait(**kw):
        asked.append(kw)
        return {"type": "option", "option_id": "1"}, 0.1

    monkeypatch.setattr(runner_mod, "wait_for_user_choice", fake_wait)
    no_ban = dict(_RULES_JSON, no_commitment=False, must_not=[])
    await runner._prepare_user_rules(_FakeLLM([json.dumps(no_ban, ensure_ascii=False)]))
    assert asked == []
    assert runner.user_rules.confirmed is True
    assert runner.executor.commitment_mode == "allow"  # nothing forbidden: no judge calls


@pytest.mark.asyncio
async def test_rules_card_off_still_arms_gate_when_rules_forbid(tmp_path):
    runner = _prep_runner(tmp_path)
    runner.confirm_user_rules = False
    await runner._prepare_user_rules(_FakeLLM([json.dumps(_RULES_JSON, ensure_ascii=False)]))
    assert runner.user_rules.confirmed is True
    assert runner.executor.commitment_mode == "ask"


def test_check_citing_the_question_asked_is_covered_by_the_recorded_answer():
    """Run 538f1b51: MUST DO 'hỏi người dùng bằng thẻ lựa chọn' was refused 3x (asking is not screen text)."""
    from artemis.agents.flash.user_rules import ASKED_EVIDENCE, asked_user_covered

    ev = [f"{ASKED_EVIDENCE} pick_item: custom instruction: \"Khăn choàng len\""]
    assert asked_user_covered("ask_user_choice with 4 products", ev)
    assert not asked_user_covered("ask_user_choice with 4 products", ["Khăn choàng len"])  # never asked
    assert not asked_user_covered("Đã mở: Khăn choàng len", ev)  # a screen claim still needs the screen


def test_on_screen_with_the_index_written_inside_is_split_into_text_and_index():
    """Run c7881d3f: on_screen='test@example.com (in element 8)' was refused 3 times, the task ended failed."""
    from artemis.agents.flash.user_rules import parse_completion_checks

    for tail in (" (in element 8)", " (element 8)", " (index 8)", " (data-i=8)", " [8]"):
        out = parse_completion_checks([{"wanted": "test@example.com", "on_screen": "test@example.com" + tail,
                                        "match": "yes"}])
        assert out == [{"wanted": "test@example.com", "on_screen": "test@example.com", "match": "yes", "index": 8}]
