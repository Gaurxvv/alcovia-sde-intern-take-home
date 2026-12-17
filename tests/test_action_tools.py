import json

import pytest

from alcovia_tools.store import DataStore
from alcovia_tools.tools import execute_tool


def test_reschedule_session_updates_state_and_logs(tmp_path):
    log_path = tmp_path / "actions_log.jsonl"
    store = DataStore(data_dir="data", log_path=log_path)

    res = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
    )
    assert res["ok"] is True
    assert res["data"]["session"]["start"] == "2026-12-28T17:30:00+05:30"

    # Visible in subsequent list_sessions call
    listed = execute_tool(
        store, "list_sessions", "P014", "parent", {"student_id": "ST014", "status": "upcoming"}
    )
    starts = {s["session_id"]: s["start"] for s in listed["data"]["sessions"]}
    assert starts["S005"] == "2026-12-28T17:30:00+05:30"

    # Logged to actions_log.jsonl
    entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 1
    assert entries[0]["tool"] == "reschedule_session"


def test_reschedule_refusals_notice_past_cancelled_winter_break_limit_and_conflict(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions_log.jsonl")

    # 12h notice violated on S007 (11:30 IST vs 10:00 IST now)
    r_notice = execute_tool(
        store,
        "reschedule_session",
        "ST007",
        "teen",
        {"session_id": "S007", "new_datetime": "2026-12-25T17:00:00+05:30"},
    )
    assert r_notice["ok"] is False and r_notice["error"]["code"] == "invalid_request"

    # Past stale-scheduled session S006 refused
    r_past = execute_tool(
        store,
        "reschedule_session",
        "ST002",
        "teen",
        {"session_id": "S006", "new_datetime": "2026-12-25T17:00:00+05:30"},
    )
    assert r_past["ok"] is False and r_past["error"]["code"] == "invalid_request"

    # Cancelled session S009 refused
    r_cancelled = execute_tool(
        store,
        "reschedule_session",
        "ST004",
        "teen",
        {"session_id": "S009", "new_datetime": "2026-12-25T17:00:00+05:30"},
    )
    assert r_cancelled["ok"] is False and r_cancelled["error"]["code"] == "invalid_request"

    # Winter break (2026-12-30 to 2027-01-03) refused
    r_break = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2027-01-01T17:00:00+05:30"},
    )
    assert r_break["ok"] is False and r_break["error"]["code"] == "invalid_request"

    # Ambiguous date-only new_datetime returns needs_clarification
    r_date_only = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-28"},
    )
    assert r_date_only["ok"] is False and r_date_only["error"]["code"] == "needs_clarification"

    # Mentor conflict: S005 has M05 (Nikhil Desai), S040 has M05 at 2026-12-29T18:00+05:30
    r_conflict = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-29T18:15:00+05:30"},
    )
    assert r_conflict["ok"] is False and r_conflict["error"]["code"] == "invalid_request"

    # Monthly limit of 3 reschedules for ST014 -> 4th fails
    for dt in (
        "2026-12-24T10:00:00+05:30",
        "2026-12-24T12:00:00+05:30",
        "2026-12-24T14:00:00+05:30",
    ):
        ok_res = execute_tool(
            store, "reschedule_session", "P014", "parent", {"session_id": "S005", "new_datetime": dt}
        )
        assert ok_res["ok"] is True

    r_limit = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-24T16:00:00+05:30"},
    )
    assert r_limit["ok"] is False and r_limit["error"]["code"] == "invalid_request"


def test_escalate_to_coach_and_log_feedback(tmp_path):
    log_path = tmp_path / "actions_log.jsonl"
    store = DataStore(data_dir="data", log_path=log_path)

    esc = execute_tool(
        store,
        "escalate_to_coach",
        "P009",
        "parent",
        {"student_id": "ST009", "reason": "mentor_change", "summary": "Timing clash"},
    )
    assert esc == {
        "ok": True,
        "data": {
            "task": {
                "task_id": "T-0001",
                "student_id": "ST009",
                "coach_id": "C02",
                "reason": "mentor_change",
            }
        },
    }

    fb = execute_tool(
        store,
        "log_feedback",
        "ST010",
        "teen",
        {"student_id": "ST010", "text": "Workshop was too fast."},
    )
    assert fb == {
        "ok": True,
        "data": {"feedback": {"feedback_id": "FB-0001", "student_id": "ST010"}},
    }

    empty_fb = execute_tool(
        store, "log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "   "}
    )
    assert empty_fb["ok"] is False and empty_fb["error"]["code"] == "invalid_request"

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2


def test_action_tools_auth_not_found_and_validation_edges(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions_log.jsonl")

    # Unknown session -> not_found
    r_missing = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S999", "new_datetime": "2026-12-28T17:30:00+05:30"},
    )
    assert r_missing["ok"] is False and r_missing["error"]["code"] == "not_found"

    # Unauthorized caller for S005 (belongs to ST014) -> forbidden
    r_forbidden = execute_tool(
        store,
        "reschedule_session",
        "ST001",
        "teen",
        {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
    )
    assert r_forbidden["ok"] is False and r_forbidden["error"]["code"] == "forbidden"

    # Invalid datetime string -> invalid_request
    r_bad_dt = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "not-a-datetime"},
    )
    assert r_bad_dt["ok"] is False and r_bad_dt["error"]["code"] == "invalid_request"

    # New datetime < 12 hours from now (2026-12-21T10:00+05:30) -> invalid_request
    r_too_soon = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-21T18:00:00+05:30"},
    )
    assert r_too_soon["ok"] is False and r_too_soon["error"]["code"] == "invalid_request"

    # escalate_to_coach rejects blank reason / summary
    r_bad_reason = execute_tool(
        store,
        "escalate_to_coach",
        "P009",
        "parent",
        {"student_id": "ST009", "reason": "  ", "summary": "Timing clash"},
    )
    assert r_bad_reason["ok"] is False and r_bad_reason["error"]["code"] == "invalid_request"

    r_bad_summary = execute_tool(
        store,
        "escalate_to_coach",
        "P009",
        "parent",
        {"student_id": "ST009", "reason": "mentor_change", "summary": ""},
    )
    assert r_bad_summary["ok"] is False and r_bad_summary["error"]["code"] == "invalid_request"


def test_reschedule_session_does_not_mutate_state_if_append_action_fails(tmp_path, monkeypatch):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions_log.jsonl")
    orig_start = store.sessions["S005"]["start"]
    orig_start_dt = store.sessions["S005"]["start_dt"]
    orig_counts = dict(store.reschedule_counts)

    def fail_append(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(store, "append_action", fail_append)

    with pytest.raises(OSError, match="disk full"):
        execute_tool(
            store,
            "reschedule_session",
            "P014",
            "parent",
            {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        )

    assert store.sessions["S005"]["start"] == orig_start
    assert store.sessions["S005"]["start_dt"] == orig_start_dt
    assert store.reschedule_counts == orig_counts
