import socket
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


def test_keep_alive_session_after_reset_and_post_errors(base_url, tmp_path):
    log_file = tmp_path / "actions_log.jsonl"
    with requests.Session() as sess:
        act = sess.post(
            f"{base_url}/tools/log_feedback",
            json={
                "caller_id": "ST010",
                "role": "teen",
                "args": {"student_id": "ST010", "text": "Great mentor"},
            },
            timeout=5,
        )
        assert act.status_code == 200
        assert act.json()["ok"] is True
        assert log_file.read_text(encoding="utf-8").strip() != ""

        reset_resp = sess.post(f"{base_url}/reset", json={}, timeout=5)
        assert reset_resp.status_code == 200
        assert reset_resp.json() == {"ok": True, "data": {"reset": True}}
        assert log_file.read_text(encoding="utf-8") == ""

        listed = sess.post(
            f"{base_url}/tools/list_sessions",
            json={"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014"}},
            timeout=5,
        )
        assert listed.status_code == 200
        assert listed.json()["ok"] is True

        unknown_tool = sess.post(
            f"{base_url}/tools/unknown",
            json={"caller_id": "C01", "role": "coach", "args": {}},
            timeout=5,
        )
        assert unknown_tool.status_code == 404
        assert unknown_tool.json()["error"]["code"] == "not_found"

        tools = sess.get(f"{base_url}/tools", timeout=5)
        assert tools.status_code == 200
        assert len(tools.json()["tools"]) == 8

        nested = sess.post(
            f"{base_url}/tools/a/b",
            json={"caller_id": "C01", "role": "coach", "args": {}},
            timeout=5,
        )
        assert nested.status_code == 404
        assert nested.json()["error"]["code"] == "not_found"

        tools_after_nested = sess.get(f"{base_url}/tools", timeout=5)
        assert tools_after_nested.status_code == 200
        assert len(tools_after_nested.json()["tools"]) == 8

        unknown_ep = sess.post(f"{base_url}/unknown_endpoint", json={"a": 1}, timeout=5)
        assert unknown_ep.status_code == 404

        tools_after_unknown_ep = sess.get(f"{base_url}/tools", timeout=5)
        assert tools_after_unknown_ep.status_code == 200
        assert len(tools_after_unknown_ep.json()["tools"]) == 8


def test_reset_rejects_invalid_and_negative_content_length(base_url):
    host_port = base_url.split("://", 1)[1]
    host, port_str = host_port.split(":", 1)
    port = int(port_str)

    for bad_len in ("-5", "not-an-int"):
        with socket.create_connection((host, port), timeout=5) as sock:
            req = (
                f"POST /reset HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                f"Content-Length: {bad_len}\r\n"
                f"\r\n"
            ).encode("ascii")
            sock.sendall(req)
            raw = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                raw += chunk
        header_text, _, body_text = raw.decode("utf-8").partition("\r\n\r\n")
        assert header_text.startswith("HTTP/1.1 400")
        assert "invalid_request" in body_text
