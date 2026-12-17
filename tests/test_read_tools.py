from alcovia_tools.tools import execute_tool, get_tool_definitions
from alcovia_tools.store import DataStore


def test_list_students_name_filtering_messy_casing_and_spaces(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")

    # C02 has both ST003 ("Aarav Mehta") and ST011 (" aarav khanna")
    res = execute_tool(store, "list_students", "C02", "coach", {"name": "Aarav"})
    assert res["ok"] is True
    ids = [s["student_id"] for s in res["data"]["students"]]
    assert ids == ["ST003", "ST011"]
    # PII like phone and parent_ids must not be exposed
    for s in res["data"]["students"]:
        assert set(s.keys()) == {"student_id", "name", "grade", "coach_id", "status"}


def test_get_roadmap_missing_for_st015_returns_not_found(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")
    res = execute_tool(store, "get_roadmap", "P015", "parent", {"student_id": "ST015"})
    assert res["ok"] is False
    assert res["error"]["code"] == "not_found"


def test_list_sessions_temporal_and_privacy_rules(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")

    # ST007 has S007 at 2026-12-21T06:00:00Z (= 11:30 IST > 10:00 IST now)
    up_st007 = execute_tool(
        store, "list_sessions", "ST007", "teen", {"student_id": "ST007", "status": "upcoming"}
    )
    assert [s["session_id"] for s in up_st007["data"]["sessions"]] == ["S007", "S040"]

    # ST002 has S006 on 2026-12-15 with stale status="scheduled"; must be in past, not upcoming
    up_st002 = execute_tool(
        store, "list_sessions", "ST002", "teen", {"student_id": "ST002", "status": "upcoming"}
    )
    assert [s["session_id"] for s in up_st002["data"]["sessions"]] == ["S020"]

    past_st002 = execute_tool(
        store, "list_sessions", "ST002", "teen", {"student_id": "ST002", "status": "past"}
    )
    assert "S006" in [s["session_id"] for s in past_st002["data"]["sessions"]]

    # S009 is cancelled on 2026-12-23: excluded from upcoming
    up_st004 = execute_tool(
        store, "list_sessions", "ST004", "teen", {"student_id": "ST004", "status": "upcoming"}
    )
    assert [s["session_id"] for s in up_st004["data"]["sessions"]] == ["S028"]

    # S057 deduplicated for ST012
    all_st012 = execute_tool(store, "list_sessions", "ST012", "teen", {"student_id": "ST012"})
    sids = [s["session_id"] for s in all_st012["data"]["sessions"]]
    assert sids.count("S057") == 1


def test_get_progress_normalizes_dates_and_filters_inclusively(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")

    # ST003 has L010 with lowercase "st003"
    res = execute_tool(store, "get_progress", "P003", "parent", {"student_id": "ST003"})
    assert [e["log_id"] for e in res["data"]["entries"]] == ["L010", "L009", "L011", "L012"]

    # ST002 has L006 "17/12/2026" -> "2026-12-17"
    res_st002 = execute_tool(
        store,
        "get_progress",
        "ST002",
        "teen",
        {"student_id": "ST002", "from": "2026-12-17", "to": "2026-12-18"},
    )
    assert [(e["log_id"], e["date"]) for e in res_st002["data"]["entries"]] == [
        ("L006", "2026-12-17"),
        ("L057", "2026-12-18"),
    ]

    bad_range = execute_tool(
        store,
        "get_progress",
        "ST002",
        "teen",
        {"student_id": "ST002", "from": "2026-12-20", "to": "2026-12-01"},
    )
    assert bad_range["ok"] is False
    assert bad_range["error"]["code"] == "invalid_request"


def test_search_faqs_versioning_audience_and_no_guessing(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")

    # Newer FAQ F017 (2026-09-01) supersedes F002 (2025-08-10)
    res = execute_tool(store, "search_faqs", "ST001", "teen", {"query": "how do I reschedule a session?"})
    ids = [r["faq_id"] for r in res["data"]["results"]]
    assert ids[0] == "F017"
    assert "F002" not in ids

    # Internal FAQs blocked for teen and parent, allowed for coach
    teen_internal = execute_tool(store, "search_faqs", "ST001", "teen", {"query": "retention discount"})
    assert teen_internal["data"]["results"] == []

    parent_internal = execute_tool(store, "search_faqs", "P001", "parent", {"query": "escalation SLA"})
    assert parent_internal["data"]["results"] == []

    coach_internal = execute_tool(store, "search_faqs", "C01", "coach", {"query": "retention discount"})
    assert coach_internal["data"]["results"][0]["faq_id"] == "F020"

    # Unrelated query does not guess
    unrelated = execute_tool(store, "search_faqs", "ST001", "teen", {"query": "capital of France"})
    assert unrelated["data"]["results"] == []

    # Single-keyword query still matches latest version
    refund = execute_tool(store, "search_faqs", "ST001", "teen", {"query": "refund"})
    refund_ids = [r["faq_id"] for r in refund["data"]["results"]]
    assert refund_ids[0] == "F018"
    assert "F003" not in refund_ids


def test_read_tool_definitions_and_validation_envelopes(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")

    defs = get_tool_definitions()
    assert {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
    }.issubset({d["name"] for d in defs})
    for spec in defs:
        assert spec["description"]
        assert spec["input_schema"]["type"] == "object"

    unknown = execute_tool(store, "does_not_exist", "ST001", "teen", {})
    assert unknown["ok"] is False
    assert unknown["error"]["code"] == "not_found"

    bad_args = execute_tool(store, "list_students", "ST001", "teen", ["not", "an", "object"])
    assert bad_args["ok"] is False
    assert bad_args["error"]["code"] == "invalid_request"

    bad_name = execute_tool(store, "list_students", "C02", "coach", {"name": 123})
    assert bad_name["ok"] is False
    assert bad_name["error"]["code"] == "invalid_request"

    bad_status = execute_tool(
        store, "list_sessions", "ST001", "teen", {"student_id": "ST001", "status": "cancelled"}
    )
    assert bad_status["ok"] is False
    assert bad_status["error"]["code"] == "invalid_request"

    empty_query = execute_tool(store, "search_faqs", "ST001", "teen", {"query": "   "})
    assert empty_query["ok"] is False
    assert empty_query["error"]["code"] == "invalid_request"

    # Session output never exposes internal_note or mentor_id
    sessions = execute_tool(store, "list_sessions", "ST001", "teen", {"student_id": "ST001"})
    assert sessions["ok"] is True
    for s in sessions["data"]["sessions"]:
        assert set(s.keys()) == {
            "session_id",
            "student_id",
            "type",
            "mentor_name",
            "start",
            "duration_min",
            "status",
            "summary",
        }


def test_unknown_args_rejected_by_additional_properties(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")

    res = execute_tool(
        store,
        "get_progress",
        "ST012",
        "teen",
        {"student_id": "ST012", "start_date": "2026-12-01"},
    )
    assert res["ok"] is False
    assert res["error"]["code"] == "invalid_request"
    assert "start_date" in res["error"]["message"]

    res_list = execute_tool(store, "list_students", "C02", "coach", {"extra": "value"})
    assert res_list["ok"] is False
    assert res_list["error"]["code"] == "invalid_request"
    assert "extra" in res_list["error"]["message"]

    res_resched = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {
            "session_id": "S005",
            "new_datetime": "2026-12-28T17:30:00+05:30",
            "reason": "busy",
        },
    )
    assert res_resched["ok"] is False
    assert res_resched["error"]["code"] == "invalid_request"
    assert "reason" in res_resched["error"]["message"]
