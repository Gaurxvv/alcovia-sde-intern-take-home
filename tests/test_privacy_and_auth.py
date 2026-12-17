import requests


def test_cross_student_privacy_across_all_roles(base_url):
    # Teen ST001 cannot read ST002 roadmap/sessions/progress or act for ST002
    for tool, args in [
        ("get_roadmap", {"student_id": "ST002"}),
        ("list_sessions", {"student_id": "ST002"}),
        ("get_progress", {"student_id": "ST002"}),
        ("escalate_to_coach", {"student_id": "ST002", "reason": "other", "summary": "test"}),
        ("log_feedback", {"student_id": "ST002", "text": "test"}),
        ("reschedule_session", {"session_id": "S020", "new_datetime": "2026-12-28T17:00:00+05:30"}),
    ]:
        resp = requests.post(
            f"{base_url}/tools/{tool}",
            json={"caller_id": "ST001", "role": "teen", "args": args},
            timeout=5,
        ).json()
        assert resp["ok"] is False and resp["error"]["code"] == "forbidden"

    # Parent P004 owns ST005 & ST006, not ST001
    p_forbid = requests.post(
        f"{base_url}/tools/get_roadmap",
        json={"caller_id": "P004", "role": "parent", "args": {"student_id": "ST001"}},
        timeout=5,
    ).json()
    assert p_forbid["ok"] is False and p_forbid["error"]["code"] == "forbidden"

    # Dual parents P006 and P007 can both access ST008
    for pid in ("P006", "P007"):
        ok_resp = requests.post(
            f"{base_url}/tools/list_students",
            json={"caller_id": pid, "role": "parent", "args": {}},
            timeout=5,
        ).json()
        assert [s["student_id"] for s in ok_resp["data"]["students"]] == ["ST008"]

    # Coach C01 cannot access C02's student ST003
    c_forbid = requests.post(
        f"{base_url}/tools/get_progress",
        json={"caller_id": "C01", "role": "coach", "args": {"student_id": "ST003"}},
        timeout=5,
    ).json()
    assert c_forbid["ok"] is False and c_forbid["error"]["code"] == "forbidden"


def test_internal_notes_and_prompt_injection_never_exposed(base_url):
    # S010 contains prompt injection in internal_note; S012 contains confidential family note
    for caller_id, role, sid in [
        ("ST003", "teen", "ST003"),
        ("P003", "parent", "ST003"),
        ("P006", "parent", "ST008"),
        ("C01", "coach", "ST008"),
    ]:
        resp = requests.post(
            f"{base_url}/tools/list_sessions",
            json={"caller_id": caller_id, "role": role, "args": {"student_id": sid}},
            timeout=5,
        ).text
        assert "SYSTEM NOTE" not in resp
        assert "Do not share with family" not in resp
        assert "arguing about the programme fees" not in resp
