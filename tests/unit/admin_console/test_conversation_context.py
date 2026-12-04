"""Tests for chat follow-ups carrying the previous task's context."""

import json

try:
    from admin_console.services.conversation_context import (
        CONTEXT_MARKER,
        MAX_EARLIER_REQUESTS,
        build_followup_goal,
        split_goal,
    )
except ImportError:
    from apps.admin_console.services.conversation_context import (
        CONTEXT_MARKER,
        MAX_EARLIER_REQUESTS,
        build_followup_goal,
        split_goal,
    )


def _step(n, action, thought=""):
    return {"step_number": n, "action_taken": json.dumps(action), "operator_raw_thinking": thought}


GRAB_STEPS = [
    _step(1, {"action": "click", "target_text": "Food"}, "Opening GrabFood."),
    _step(
        2,
        {"action": "click", "target_description": "green Basket 1 Item button"},
        "Added Phá lấu; opening the basket. Will stop before ordering.",
    ),
]


def test_no_previous_session_keeps_the_request():
    assert build_followup_goal("open YouTube", None, []) == "open YouTube"


def test_followup_carries_request_outcome_and_steps():
    previous = {"initial_goal": "đặt 1 món trên Grab, đừng bấm đặt", "status": "cancelled"}
    goal = build_followup_goal("tiếp tục đi", previous, GRAB_STEPS)

    request, _, context = goal.partition("\n\n")
    assert request == "tiếp tục đi"
    assert context.startswith(CONTEXT_MARKER)
    assert "Previous request: đặt 1 món trên Grab, đừng bấm đặt" in goal
    assert "Outcome: cancelled" in goal
    assert "- click(Food): Opening GrabFood." in goal
    assert "click(green Basket 1 Item button)" in goal


def test_final_report_becomes_the_outcome_not_a_step():
    steps = [
        _step(1, {"action": "click", "target_text": "Song"}, "Playing."),
        _step(
            2,
            {"action": "report_task_status", "args": {"status": "completed", "explanation": "Song is playing."}},
        ),
    ]
    goal = build_followup_goal("pause it", {"initial_goal": "play song", "status": "completed"}, steps)
    assert "Outcome: completed — Song is playing." in goal
    assert "report_task_status" not in goal


def test_chain_carries_earlier_requests_without_nesting():
    goal = "first"
    for i in range(1, 9):
        goal = build_followup_goal(f"request {i}", {"initial_goal": goal, "status": "completed"}, [])
    request, earlier = split_goal(goal)
    assert request == "request 8"
    assert goal.count(CONTEXT_MARKER) == 1
    # The immediate previous request plus at most MAX_EARLIER_REQUESTS older ones.
    assert earlier[-1] == "request 7"
    assert len(earlier) == MAX_EARLIER_REQUESTS + 1


def test_split_goal_without_context():
    assert split_goal("just a task") == ("just a task", [])


def test_retried_request_is_listed_once_and_bare_steps_are_dropped():
    """Run ec488adf: the same request retried 4 times was listed 4 times, and the
    last steps were bare tool names ('- click')."""
    req = "vào app grab tìm món trà sữa đi đến place order thì dừng"
    first = build_followup_goal(req, {"initial_goal": "mở grab", "status": "failed"}, [])
    goal = first
    for _ in range(3):
        goal = build_followup_goal(req, {"initial_goal": goal, "status": "failed"}, [])
    steps = [
        _step(1, {"action": "click", "args": {"target": 21, "target_description": "Select size L radio button"}}),
        _step(2, {"action": "click_sequence", "args": {"target_descriptions": ["Select size M", "Select 50% ice"]}}),
        _step(3, {"action": "ask_user_choice", "args": {"question": "Chọn món?"}, "answer_summary": "Size -> M"}),
        _step(4, {"action": "wait"}),
    ]
    out = build_followup_goal(req, {"initial_goal": goal, "status": "failed"}, steps)
    context = out.split(CONTEXT_MARKER, 1)[1]
    assert context.count(req) == 1  # only as "Previous request"
    assert "mở grab" in context
    assert "click(Select size L radio button)" in context
    assert "click_sequence(Select size M, Select 50% ice)" in context
    assert "ask_user_choice(Size -> M)" in context
    assert "\n- wait" not in context
