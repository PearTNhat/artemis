"""Tests for the per-step timing report."""

import json
import sqlite3

from artemis.utils.timing_report import build_timing_report, format_timing_report


def _db(tmp_path):
    path = tmp_path / "engine.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE sessions (session_id TEXT, initial_goal TEXT, start_time REAL, status TEXT);
        CREATE TABLE steps (session_id TEXT, step_number INT, timestamp REAL, action_taken TEXT, extra_metadata TEXT);
        CREATE TABLE traces (session_id TEXT, type TEXT, name TEXT, duration REAL);
        """
    )
    conn.execute("INSERT INTO sessions VALUES ('abc123', 'chat with Phuc', 100.0, 'completed')")
    steps = [
        (1, 110.0, {"action": "manage_app", "args": {"app_name": "Telegram"}},
         {"llm_s": 6.0, "prep_s": 0.1, "action_s": 3.0, "observe_s": 0.5}),
        (2, 120.0, {"action": "input_text", "args": {"text": "hi"}},
         {"llm_s": 8.0, "prep_s": 0.2, "action_s": 1.0, "observe_s": 0.4,
          "agy": {"model_calls": 1, "opened_screenshot": False}}),
        (3, 121.5, {"action": "click", "target_text": "Send"},
         {"action_s": 1.0, "observe_s": 0.4, "shared_model_call": True}),
    ]
    for n, ts, action, timing in steps:
        meta = {"timing": timing, "token_usage": {"prompt_tokens": 1000, "completion_tokens": 20}}
        conn.execute(
            "INSERT INTO steps VALUES ('abc123', ?, ?, ?, ?)",
            (n, ts, json.dumps(action), json.dumps(meta)),
        )
    conn.execute("INSERT INTO traces VALUES ('abc123', 'agent', 'hopper', 2.5)")
    conn.commit()
    conn.close()
    return path


def test_report_splits_wall_time(tmp_path):
    report = build_timing_report(_db(tmp_path), "abc")
    assert report["session_id"] == "abc123"
    assert [s["wall_s"] for s in report["steps"]] == [10.0, 10.0, 1.5]
    t = report["totals"]
    assert t["wall_s"] == 21.5
    assert t["llm_s"] == 14.0  # the shared-call step adds no model time
    assert t["action_s"] == 5.0
    assert t["observe_s"] == 1.3
    assert t["other_s"] == round(21.5 - 14.0 - 5.0 - 1.3 - 0.3, 2)
    assert report["agents"][0]["name"] == "hopper"


def test_format_mentions_agy_and_shared_calls(tmp_path):
    text = format_timing_report(build_timing_report(_db(tmp_path), "latest"))
    assert "[agy 1 calls, screenshot no]" in text
    assert "(same)" in text
    assert "model wait" in text and "hopper" in text


def test_unknown_session(tmp_path):
    assert build_timing_report(_db(tmp_path), "zzz") is None


def test_silent_turns_and_user_wait_reduce_other_time(tmp_path):
    path = tmp_path / "silent.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE sessions (session_id TEXT, initial_goal TEXT, start_time REAL, status TEXT);
        CREATE TABLE steps (session_id TEXT, step_number INT, timestamp REAL, action_taken TEXT, extra_metadata TEXT);
        CREATE TABLE traces (session_id TEXT, type TEXT, name TEXT, duration REAL);
        """
    )
    conn.execute("INSERT INTO sessions VALUES ('s1', 'set timeout', 100.0, 'completed')")
    steps = [
        (1, 122.5, {"action": "click", "target_text": "10 minutes"},
         {"llm_s": 11.2, "silent_llm_s": 10.8, "silent_turns": 1, "silent_prep_s": 0.2,
          "prep_s": 0.1, "action_s": 0.1, "observe_s": 0.1}),
        (2, 138.0, {"action": "ask_user_choice", "args": {"question": "Pick"}},
         {"llm_s": 5.0, "prep_s": 0.1, "user_wait_s": 10.0}),
        (3, 148.0, {"action": "report_task_status", "args": {"status": "completed"}},
         {"llm_s": 9.8, "prep_s": 0.1}),
    ]
    for n, ts, action, timing in steps:
        meta = {"timing": timing, "token_usage": {"prompt_tokens": 500, "completion_tokens": 10}}
        conn.execute(
            "INSERT INTO steps VALUES ('s1', ?, ?, ?, ?)",
            (n, ts, json.dumps(action), json.dumps(meta)),
        )
    conn.commit()
    conn.close()

    report = build_timing_report(path, "s1")
    t = report["totals"]
    assert t["wall_s"] == 48.0
    assert t["llm_s"] == 26.0
    assert t["silent_llm_s"] == 10.8
    assert t["silent_turns"] == 1
    assert t["prep_s"] == 0.5
    assert t["user_wait_s"] == 10.0
    assert t["other_s"] == 0.5
    assert report["steps"][0]["silent_llm_s"] == 10.8

    text = format_timing_report(report)
    assert "empty" in text
    assert "model (empty)" in text
    assert "user wait" in text


def test_report_tracks_silent_turns_and_user_wait(tmp_path):
    path = tmp_path / "engine.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE sessions (session_id TEXT, initial_goal TEXT, start_time REAL, status TEXT);
        CREATE TABLE steps (session_id TEXT, step_number INT, timestamp REAL, action_taken TEXT, extra_metadata TEXT);
        CREATE TABLE traces (session_id TEXT, type TEXT, name TEXT, duration REAL);
        """
    )
    conn.execute("INSERT INTO sessions VALUES ('s1', 'change timeout', 100.0, 'completed')")
    steps = [
        (1, 122.3, {"action": "click", "target_text": "10 minutes"},
         {"llm_s": 11.2, "silent_llm_s": 11.0, "silent_turns": 1, "silent_prep_s": 0.1,
          "prep_s": 0.1, "action_s": 0.5, "observe_s": 0.3}),
        (2, 138.0, {"action": "ask_user_choice", "args": {"question": "Pick"}},
         {"llm_s": 5.0, "prep_s": 0.1, "user_wait_s": 10.0}),
        (3, 149.0, {"action": "report_task_status", "args": {"status": "completed"}},
         {"llm_s": 10.5, "prep_s": 0.2}),
    ]
    for n, ts, action, timing in steps:
        meta = {"timing": timing, "token_usage": {"prompt_tokens": 500, "completion_tokens": 10}}
        conn.execute(
            "INSERT INTO steps VALUES ('s1', ?, ?, ?, ?)",
            (n, ts, json.dumps(action), json.dumps(meta)),
        )
    conn.commit()
    conn.close()

    report = build_timing_report(path, "s1")
    t = report["totals"]
    assert t["wall_s"] == 49.0
    assert t["llm_s"] == 26.7
    assert t["silent_llm_s"] == 11.0
    assert t["silent_turns"] == 1
    assert t["prep_s"] == 0.5
    assert t["user_wait_s"] == 10.0
    assert t["other_s"] == 0.0
    assert report["steps"][0]["silent_llm_s"] == 11.0

    text = format_timing_report(report)
    assert "empty" in text
    assert "model (empty)" in text
    assert "user wait" in text


def test_phases_of_ai_and_system_steps_are_reported(tmp_path):
    path = _db(tmp_path)
    conn = sqlite3.connect(path)
    meta = {"internal_phase": "form_apply",
            "phases": {"total_s": 6.0, "seconds": {"read": 4.0, "capture": 1.0, "other": 1.0}, "counts": {"capture": 3}}}
    conn.execute("INSERT INTO steps VALUES ('abc123', 4, 127.5, ?, ?)", (json.dumps({"action": "swipe"}), json.dumps(meta)))
    conn.commit()
    conn.close()
    report = build_timing_report(path, "abc")
    step = report["steps"][-1]
    assert step["by_system"] and step["phases"]["seconds"]["read"] == 4.0
    assert report["phase_totals"]["seconds"]["read"] == 4.0 and report["phase_totals"]["counts"]["capture"] == 3
    assert not report["steps"][0]["by_system"] and report["steps"][0]["phases"] is None
    assert "read" in format_timing_report(report)


def test_a_recorded_step_carries_its_phases(tmp_path):
    from types import SimpleNamespace

    from artemis.data_engine.engine import DataEngine
    from artemis.utils.step_clock import timed_phase

    engine = DataEngine(SimpleNamespace(execution_setup=SimpleNamespace(traces_path=tmp_path)))
    engine.start_session("goal")
    with timed_phase("read"):
        pass
    seen = []
    engine.storage.create_step = seen.append
    engine._run_in_background = lambda fn: fn()
    engine.record_step(action_taken={"action": "click"})
    assert seen[0].extra_metadata["phases"]["counts"] == {"read": 1}
