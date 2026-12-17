import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from alcovia_tools.store import (
    IST,
    DataStore,
    parse_flexible_date,
    parse_iso_date,
    parse_iso_datetime,
)


def test_store_uses_meta_now(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions_log.jsonl")
    assert store.now == datetime(2026, 12, 21, 10, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


def test_store_cleans_messy_student_and_session_and_log_and_faq_data(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions_log.jsonl")

    # ST011 leading space trimmed
    assert store.students["ST011"]["name"] == "aarav khanna"

    # S057 duplicate removed -> 68 unique sessions
    assert len(store.sessions) == 68

    # S007 Z-timestamp converted to +05:30 (06:00Z -> 11:30+05:30)
    assert store.sessions["S007"]["start"] == "2026-12-21T11:30:00+05:30"
    assert store.sessions["S007"]["start_dt"] > store.now

    # summary_for_family "" -> None; non-empty preserved
    assert store.sessions["S001"]["summary"] is None
    assert isinstance(store.sessions["S006"]["summary"], str) and store.sessions["S006"]["summary"]

    # L010 lowercase st003 normalized; DD/MM/YYYY dates normalized to YYYY-MM-DD
    logs_by_id = {entry["log_id"]: entry for entry in store.progress_logs}
    assert logs_by_id["L010"]["student_id"] == "ST003"
    assert logs_by_id["L006"]["date"] == "2026-12-17"
    assert logs_by_id["L023"]["date"] == "2026-12-07"
    assert logs_by_id["L042"]["date"] == "2026-11-09"

    # Duplicate FAQs keep latest updated_at (F017 > F002, F018 > F003)
    faq_ids = {faq["faq_id"] for faq in store.faqs}
    assert "F017" in faq_ids and "F002" not in faq_ids
    assert "F018" in faq_ids and "F003" not in faq_ids

    # ST015 has no roadmap
    assert "ST015" not in store.roadmaps


def test_store_action_log_and_reset(tmp_path):
    log_path = tmp_path / "actions_log.jsonl"
    store = DataStore(data_dir="data", log_path=log_path)

    store.sessions["S005"]["start"] = "2026-12-28T17:30:00+05:30"
    store.reschedule_counts[("ST014", "2026-12")] = 1
    store.append_action(
        tool="reschedule_session",
        caller_id="P014",
        role="parent",
        args={"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        result={"session_id": "S005"},
    )
    assert log_path.exists()
    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    logged = json.loads(lines[0])
    assert logged["timestamp"] == store.now.isoformat()
    assert logged["tool"] == "reschedule_session"
    assert logged["caller_id"] == "P014"
    assert logged["role"] == "parent"
    assert store.next_task_id() == "T-0001"
    assert store.next_feedback_id() == "FB-0001"

    store.reset()
    assert store.sessions["S005"]["start"] == "2026-12-29T16:30:00+05:30"
    assert store.reschedule_counts == {}
    assert log_path.read_text(encoding="utf-8") == ""
    assert store.next_task_id() == "T-0001"
    assert store.next_feedback_id() == "FB-0001"


def test_parse_iso_datetime():
    dt = parse_iso_datetime("2026-12-21T06:00:00Z")
    assert dt == datetime(2026, 12, 21, 11, 30, 0, tzinfo=IST)

    dt_offset = parse_iso_datetime("2026-12-28T17:30:00+05:30")
    assert dt_offset == datetime(2026, 12, 28, 17, 30, 0, tzinfo=IST)

    for bad in ["2026-12-21", "2026-12-21T10:00:00", "not-a-date", 123]:
        with pytest.raises(ValueError):
            parse_iso_datetime(bad)  # type: ignore[arg-type]


def test_parse_flexible_date_and_iso_date():
    assert parse_flexible_date("2026-12-17") == date(2026, 12, 17)
    assert parse_flexible_date("17/12/2026") == date(2026, 12, 17)
    assert parse_iso_date("2026-12-17") == date(2026, 12, 17)

    with pytest.raises(ValueError):
        parse_flexible_date("2026/12/17")
    with pytest.raises(ValueError):
        parse_iso_date("17/12/2026")
