import requests


def test_get_tools_returns_all_eight_with_schemas(base_url):
    resp = requests.get(f"{base_url}/tools", timeout=5)
    assert resp.status_code == 200
    tools = resp.json()["tools"]
    names = {t["name"] for t in tools}
    assert names == {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    }
    for t in tools:
        assert isinstance(t["description"], str) and len(t["description"]) > 20
        assert "input_schema" in t and t["input_schema"]["type"] == "object"


def test_post_reset_restores_rescheduled_session(base_url):
    r1 = requests.post(
        f"{base_url}/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        },
        timeout=5,
    )
    assert r1.json()["ok"] is True

    reset_resp = requests.post(f"{base_url}/reset", timeout=5)
    assert reset_resp.status_code == 200
    assert reset_resp.json()["ok"] is True

    r2 = requests.post(
        f"{base_url}/tools/list_sessions",
        json={"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
        timeout=5,
    )
    s005 = next(s for s in r2.json()["data"]["sessions"] if s["session_id"] == "S005")
    assert s005["start"] == "2026-12-29T16:30:00+05:30"


def test_malformed_json_and_unknown_tool(base_url):
    bad = requests.post(
        f"{base_url}/tools/list_students",
        data="{not-json",
        headers={"Content-Type": "application/json"},
        timeout=5,
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "invalid_request"

    unknown = requests.post(
        f"{base_url}/tools/delete_everything",
        json={"caller_id": "C01", "role": "coach", "args": {}},
        timeout=5,
    )
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "not_found"


def test_http_error_edges(base_url):
    non_obj = requests.post(
        f"{base_url}/tools/list_students",
        json=["not", "an", "object"],
        timeout=5,
    )
    assert non_obj.status_code == 400
    assert non_obj.json()["error"]["code"] == "invalid_request"

    bad_get = requests.get(f"{base_url}/nonexistent", timeout=5)
    assert bad_get.status_code == 404
    assert bad_get.json()["error"]["code"] == "not_found"

    nested_post = requests.post(
        f"{base_url}/tools/a/b",
        json={"caller_id": "C01", "role": "coach", "args": {}},
        timeout=5,
    )
    assert nested_post.status_code == 404
    assert nested_post.json()["error"]["code"] == "not_found"
