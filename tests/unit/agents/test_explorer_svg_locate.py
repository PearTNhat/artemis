"""ask_explorer in SVG mode answers from the SVG text with the screen's own data-i numbers (no image)."""

import asyncio

from artemis.agents.explorer.svg_locate import build_messages, locate_in_svg, parse_matches

ELS = [
    {"index": 20, "data_kind": "input", "text": "Email", "bounds": [31, 357, 690, 447]},
    {"index": 21, "data_kind": "input", "text": "Mật khẩu", "bounds": [31, 516, 690, 606]},
]
OBS = {"text": '<svg><rect data-i="20" data-kind="input" data-label="Email"/></svg>', "elements": ELS,
       "w": 720, "h": 1280}


class _LLM:
    def __init__(self, reply):
        self.reply, self.msgs = reply, None

    async def ainvoke(self, msgs):
        self.msgs = msgs

        class R:
            content = self.reply
        return R()


def test_matches_keep_only_real_elements_and_take_their_centres():
    m, note = parse_matches('```json\n{"matches":[{"i":21,"why":"under Mật khẩu"},{"i":99},{"i":21}],'
                            '"note":""}\n```', ELS, 720, 1280)
    assert [x["index"] for x in m] == [21]
    assert m[0]["coords"] == [501, 438]


def test_no_image_goes_to_the_model_and_the_answer_names_the_index():
    llm = _LLM('{"matches":[{"i":21,"why":"password field"}],"note":""}')
    text, ok = asyncio.run(locate_in_svg(llm, "password input field", "", OBS))
    assert ok and "[21]" in text and "target=N" in text
    for msg in llm.msgs:
        assert isinstance(msg.content, str)  # text only, no image block


def test_not_found_is_an_answer_not_a_failure():
    text, ok = asyncio.run(locate_in_svg(_LLM('{"matches":[],"note":"scroll down"}'), "Ghi chú", "", OBS))
    assert ok and "could not locate" in text and "scroll down" in text


def test_unreadable_reply_is_not_found_and_no_model_is_a_failure():
    text, ok = asyncio.run(locate_in_svg(_LLM("I think it is the first box"), "Email", "", OBS))
    assert ok and "could not locate" in text
    _, ok = asyncio.run(locate_in_svg(None, "Email", "", OBS))
    assert not ok


def test_prompt_carries_query_context_and_svg():
    msgs = build_messages("Email field", "form page", OBS["text"])
    assert "Email field" in msgs[1].content and "form page" in msgs[1].content and "<svg>" in msgs[1].content


def test_executor_ask_explorer_without_an_observation_sends_nothing():
    """No SVG observed yet: no model call and no screenshot fallback (L-151)."""
    import asyncio
    from unittest.mock import Mock

    from artemis.mcp.action_executor import McpActionExecutor

    ctx = Mock(spec=[])
    ex = McpActionExecutor.__new__(McpActionExecutor)
    ex.ctx = ctx
    text, ok = asyncio.run(ex._ask_explorer("Save button", None, Mock()))
    assert ok is False and "observe the screen first" in text
