"""Tool implementations, argument validation, and LLM-facing schemas."""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Callable

from alcovia_tools.auth import Caller, authorize_student, resolve_caller
from alcovia_tools.errors import ToolError, err_response, ok_response
from alcovia_tools.store import DataStore, parse_iso_date, parse_iso_datetime

_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
        "for", "from", "get", "how", "i", "if", "in", "is", "it", "my", "of",
        "on", "or", "the", "there", "to", "what", "when", "where", "which",
        "who", "will", "with",
    }
)


def _tokenize(text: str) -> list[str]:
    """Tokenize text into normalized lowercase keywords without stopwords."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    tokens: list[str] = []
    for w in words:
        if w in _STOPWORDS:
            continue
        if len(w) > 4 and w.endswith("ing"):
            w = w[:-3]
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        tokens.append(w)
    return tokens


def _format_student(student: dict[str, Any]) -> dict[str, Any]:
    """Return non-PII public fields for a student record."""
    return {
        "student_id": student["student_id"],
        "name": student["name"],
        "grade": student["grade"],
        "coach_id": student["coach_id"],
        "status": student["status"],
    }


def _format_session(session: dict[str, Any]) -> dict[str, Any]:
    """Return family-safe fields for a mentor session."""
    return {
        "session_id": session["session_id"],
        "student_id": session["student_id"],
        "type": session["type"],
        "mentor_name": session["mentor_name"],
        "start": session["start"],
        "duration_min": session["duration_min"],
        "status": session["status"],
        "summary": session["summary"],
    }


def _handle_list_students(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    """List authorized students, optionally filtered by case-insensitive name substring."""
    name_filter = args.get("name")
    if name_filter is not None and not isinstance(name_filter, str):
        raise ToolError("invalid_request", "name must be a string.")
    needle = name_filter.strip().lower() if isinstance(name_filter, str) else ""

    students = [
        _format_student(store.students[sid])
        for sid in sorted(caller.allowed_student_ids)
        if sid in store.students
    ]
    if needle:
        students = [s for s in students if needle in s["name"].lower()]
    return {"students": students}


def _handle_get_roadmap(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    """Return a student's roadmap or raise not_found if none exists."""
    student = authorize_student(store, caller, args.get("student_id"))
    sid = student["student_id"]
    roadmap = store.roadmaps.get(sid)
    if roadmap is None:
        raise ToolError("not_found", f"No roadmap has been created yet for student {sid}.")
    return {
        "student_id": roadmap["student_id"],
        "updated_at": roadmap["updated_at"],
        "goals": roadmap["goals"],
    }


def _handle_list_sessions(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    """List sessions for an authorized student with optional upcoming/past filtering."""
    student = authorize_student(store, caller, args.get("student_id"))
    sid = student["student_id"]

    status_filter = args.get("status")
    if status_filter is not None:
        if not isinstance(status_filter, str) or status_filter not in ("upcoming", "past"):
            raise ToolError("invalid_request", "status must be 'upcoming', 'past', or omitted.")

    with store.lock:
        sessions = [s for s in store.sessions.values() if s["student_id"] == sid]
        if status_filter == "upcoming":
            sessions = [
                s for s in sessions if s["status"] == "scheduled" and s["start_dt"] > store.now
            ]
        elif status_filter == "past":
            sessions = [
                s for s in sessions if s["start_dt"] <= store.now or s["status"] == "completed"
            ]
        sessions.sort(key=lambda s: (s["start_dt"], s["session_id"]))
        return {"sessions": [_format_session(s) for s in sessions]}


def _handle_get_progress(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    """Retrieve dated progress log entries for a student within optional inclusive bounds."""
    student = authorize_student(store, caller, args.get("student_id"))
    sid = student["student_id"]

    from_raw = args.get("from")
    to_raw = args.get("to")
    from_date = None
    to_date = None
    try:
        if from_raw is not None:
            from_date = parse_iso_date(from_raw)
        if to_raw is not None:
            to_date = parse_iso_date(to_raw)
    except ValueError as exc:
        raise ToolError("invalid_request", str(exc)) from exc

    if from_date is not None and to_date is not None and from_date > to_date:
        raise ToolError("invalid_request", "'from' date cannot be after 'to' date.")

    entries = []
    for row in store.progress_logs:
        if row["student_id"] != sid:
            continue
        if from_date is not None and row["date_obj"] < from_date:
            continue
        if to_date is not None and row["date_obj"] > to_date:
            continue
        entries.append(
            {
                "log_id": row["log_id"],
                "student_id": row["student_id"],
                "date": row["date"],
                "text": row["text"],
            }
        )
    return {"entries": entries}


def _handle_search_faqs(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    """Search FAQs by keyword overlap, respecting audience visibility and recency."""
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ToolError("invalid_request", "query must be a non-empty string.")

    query_tokens = set(_tokenize(query))
    if not query_tokens:
        return {"results": []}

    query_norm = re.sub(r"\s+", " ", query.strip().lower())
    scored: list[tuple[float, dict[str, Any]]] = []

    for faq in store.faqs:
        if faq["audience"] == "internal" and caller.role != "coach":
            continue

        q_tokens = set(_tokenize(faq["question"]))
        a_tokens = set(_tokenize(faq["answer"]))
        c_tokens = set(_tokenize(faq["category"]))

        q_hits = len(query_tokens & q_tokens)
        a_hits = len(query_tokens & a_tokens)
        c_hits = len(query_tokens & c_tokens)

        if q_hits == 0 and a_hits == 0:
            continue

        union_hits = len(query_tokens & (q_tokens | a_tokens | c_tokens))
        coverage = union_hits / len(query_tokens)
        if union_hits < 2 and coverage <= 0.5 and query_norm not in faq["question"].lower():
            continue

        score = q_hits * 3.0 + a_hits * 1.0 + c_hits * 0.5 + coverage * 2.0
        if query_norm in faq["question"].lower():
            score += 5.0
        scored.append((score, faq))

    scored.sort(key=lambda item: (-item[0], -item[1]["updated_date"].toordinal(), item[1]["faq_id"]))
    results = [
        {
            "faq_id": faq["faq_id"],
            "question": faq["question"],
            "answer": faq["answer"],
            "updated_at": faq["updated_at"],
        }
        for _, faq in scored
    ]
    return {"results": results}


_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WINTER_BREAK_START = (2026, 12, 30)
_WINTER_BREAK_END = (2027, 1, 3)


def _is_winter_break(dt_ist: Any) -> bool:
    """Return True if dt_ist falls within the inclusive winter break blackout."""
    d = (dt_ist.year, dt_ist.month, dt_ist.day)
    return _WINTER_BREAK_START <= d <= _WINTER_BREAK_END


def _require_non_empty_str(value: Any, field_name: str) -> str:
    """Validate that an argument is a non-empty string and return it stripped."""
    if not isinstance(value, str) or not value.strip():
        raise ToolError("invalid_request", f"{field_name} must be a non-empty string.")
    return value.strip()


def _handle_reschedule_session(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    """Reschedule an upcoming session while enforcing notice, blackout, limit, and conflict rules."""
    session_id = _require_non_empty_str(args.get("session_id"), "session_id").upper()
    new_dt_raw = args.get("new_datetime")

    with store.lock:
        session = store.sessions.get(session_id)
        if session is None:
            raise ToolError("not_found", f"Session {session_id} was not found.")

        authorize_student(store, caller, session["student_id"])
        sid = session["student_id"]

        if session["status"] != "scheduled" or session["start_dt"] <= store.now:
            raise ToolError(
                "invalid_request",
                f"Session {session_id} cannot be rescheduled because it is {session['status']} or already in the past.",
            )

        if session["start_dt"] - store.now < timedelta(hours=12):
            raise ToolError(
                "invalid_request",
                "Sessions can only be rescheduled with at least 12 hours' notice.",
            )

        if not isinstance(new_dt_raw, str) or not new_dt_raw.strip():
            raise ToolError(
                "invalid_request",
                "new_datetime must be a non-empty ISO-8601 datetime string.",
            )
        if _DATE_ONLY_RE.match(new_dt_raw.strip()):
            raise ToolError(
                "needs_clarification",
                "new_datetime includes a date without a time or timezone; please specify the exact time.",
            )
        try:
            new_dt = parse_iso_datetime(new_dt_raw)
        except ValueError as exc:
            raise ToolError("invalid_request", str(exc)) from exc

        if new_dt <= store.now:
            raise ToolError("invalid_request", "new_datetime must be in the future.")
        if new_dt - store.now < timedelta(hours=12):
            raise ToolError(
                "invalid_request",
                "New session time must be at least 12 hours from now.",
            )
        if _is_winter_break(new_dt):
            raise ToolError(
                "invalid_request",
                "No sessions can be scheduled during the winter break (30 December to 3 January).",
            )

        month_key = (sid, store.now.strftime("%Y-%m"))
        if store.reschedule_counts.get(month_key, 0) >= 3:
            raise ToolError(
                "invalid_request",
                "Monthly reschedule limit (3 per month) has been reached for this student.",
            )

        new_end = new_dt + timedelta(minutes=session["duration_min"])
        for other in store.sessions.values():
            if other["session_id"] == session_id or other["status"] != "scheduled":
                continue
            if other["student_id"] != sid and other["mentor_id"] != session["mentor_id"]:
                continue
            other_start = other["start_dt"]
            other_end = other_start + timedelta(minutes=other["duration_min"])
            if new_dt < other_end and other_start < new_end:
                raise ToolError(
                    "invalid_request",
                    f"Requested time conflicts with existing session {other['session_id']}.",
                )

        candidate = dict(session)
        candidate["start_dt"] = new_dt
        candidate["start"] = new_dt.isoformat()
        payload = _format_session(candidate)
        store.append_action(
            tool="reschedule_session",
            caller_id=caller.caller_id,
            role=caller.role,
            args={"session_id": session_id, "new_datetime": new_dt.isoformat()},
            result={"session": payload},
        )
        session["start_dt"] = new_dt
        session["start"] = new_dt.isoformat()
        store.reschedule_counts[month_key] = store.reschedule_counts.get(month_key, 0) + 1
        return {"session": payload}


def _handle_escalate_to_coach(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    """Create and log an internal follow-up task for the student's assigned coach."""
    student = authorize_student(store, caller, args.get("student_id"))
    reason = _require_non_empty_str(args.get("reason"), "reason")
    summary = _require_non_empty_str(args.get("summary"), "summary")

    with store.lock:
        task = {
            "task_id": store.next_task_id(),
            "student_id": student["student_id"],
            "coach_id": student["coach_id"],
            "reason": reason,
        }
        store.append_action(
            tool="escalate_to_coach",
            caller_id=caller.caller_id,
            role=caller.role,
            args={
                "student_id": student["student_id"],
                "reason": reason,
                "summary": summary,
            },
            result={"task": task},
        )
        return {"task": task}


def _handle_log_feedback(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    """Validate and persist feedback or a complaint for an authorized student."""
    student = authorize_student(store, caller, args.get("student_id"))
    text = _require_non_empty_str(args.get("text"), "text")

    with store.lock:
        feedback = {
            "feedback_id": store.next_feedback_id(),
            "student_id": student["student_id"],
        }
        store.append_action(
            tool="log_feedback",
            caller_id=caller.caller_id,
            role=caller.role,
            args={"student_id": student["student_id"], "text": text},
            result={"feedback": feedback},
        )
        return {"feedback": feedback}


_TOOL_HANDLERS: dict[str, Callable[[DataStore, Caller, dict[str, Any]], dict[str, Any]]] = {
    "list_students": _handle_list_students,
    "get_roadmap": _handle_get_roadmap,
    "list_sessions": _handle_list_sessions,
    "get_progress": _handle_get_progress,
    "search_faqs": _handle_search_faqs,
    "reschedule_session": _handle_reschedule_session,
    "escalate_to_coach": _handle_escalate_to_coach,
    "log_feedback": _handle_log_feedback,
}

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "list_students",
        "description": (
            "Return the students the authenticated caller is allowed to view or act for, "
            "optionally filtered by a case-insensitive substring match on student name. "
            "Call this first when a parent with multiple children or a coach refers to a student by name."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Optional partial or full student name to filter by (case-insensitive).",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_roadmap",
        "description": (
            "Fetch a student's personal roadmap of goals, milestones, statuses, and due dates. "
            "Returns not_found if the student does not yet have a roadmap."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": {"type": "string", "description": "Student ID such as 'ST001'."}
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_sessions",
        "description": (
            "List mentor sessions for a student sorted earliest first. "
            "Filter with status='upcoming' for future scheduled sessions or status='past' for completed/elapsed sessions; "
            "omit status to return all sessions. Family-safe summaries are included; internal notes are never exposed."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": {"type": "string", "description": "Student ID such as 'ST001'."},
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "past"],
                    "description": "Optional filter: 'upcoming' or 'past'.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_progress",
        "description": (
            "Retrieve dated progress log entries for a student sorted earliest first. "
            "Optional 'from' and 'to' YYYY-MM-DD bounds are inclusive."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": {"type": "string", "description": "Student ID such as 'ST001'."},
                "from": {"type": "string", "description": "Optional inclusive start date (YYYY-MM-DD)."},
                "to": {"type": "string", "description": "Optional inclusive end date (YYYY-MM-DD)."},
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_faqs",
        "description": (
            "Search Alcovia program FAQs using natural-language keywords. "
            "Returns the most recent applicable policy first, excludes internal coach-only FAQs for teens and parents, "
            "and returns an empty list when no FAQ answers the query."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Natural-language question or keywords."}
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reschedule_session",
        "description": (
            "Move an upcoming scheduled session to a new ISO-8601 datetime with timezone offset. "
            "Enforces 12-hour notice, up to 3 reschedules per student per month, winter break blackout (30 Dec - 3 Jan), "
            "and mentor/student schedule conflict checks. Refuses past or cancelled sessions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID such as 'S005'."},
                "new_datetime": {
                    "type": "string",
                    "description": "New ISO-8601 datetime with timezone offset, e.g. '2026-12-28T17:30:00+05:30'.",
                },
            },
            "required": ["session_id", "new_datetime"],
            "additionalProperties": False,
        },
    },
    {
        "name": "escalate_to_coach",
        "description": (
            "Create an internal follow-up task for the student's assigned guidance coach "
            "(for example mentor changes, programme pauses, billing issues, or sensitive concerns)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": {"type": "string", "description": "Student ID such as 'ST009'."},
                "reason": {"type": "string", "description": "Short category/reason such as 'mentor_change'."},
                "summary": {"type": "string", "description": "Clear summary of the issue for the coach."},
            },
            "required": ["student_id", "reason", "summary"],
            "additionalProperties": False,
        },
    },
    {
        "name": "log_feedback",
        "description": (
            "Record feedback or a complaint from a teen, parent, or coach for a specific student."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "student_id": {"type": "string", "description": "Student ID such as 'ST010'."},
                "text": {"type": "string", "description": "Feedback or complaint text."},
            },
            "required": ["student_id", "text"],
            "additionalProperties": False,
        },
    },
]


_ALLOWED_ARGS: dict[str, frozenset[str]] = {
    spec["name"]: frozenset(spec["input_schema"]["properties"].keys())
    for spec in TOOL_SPECS
}


def get_tool_definitions() -> list[dict[str, Any]]:
    """Return the tool catalog for GET /tools."""
    return TOOL_SPECS


def execute_tool(
    store: DataStore,
    tool_name: str,
    caller_id: Any,
    role: Any,
    args: Any,
) -> dict[str, Any]:
    """Dispatch a single tool call and return the standard ok/error envelope."""
    handler = _TOOL_HANDLERS.get(tool_name)
    if handler is None:
        return err_response("not_found", f"Unknown tool: {tool_name}")

    if args is None:
        args = {}
    if not isinstance(args, dict):
        return err_response("invalid_request", "args must be a JSON object.")

    try:
        caller = resolve_caller(store, caller_id, role)
        unexpected = sorted(str(key) for key in (set(args.keys()) - _ALLOWED_ARGS[tool_name]))
        if unexpected:
            raise ToolError(
                "invalid_request",
                f"Unexpected argument(s) for {tool_name}: {', '.join(unexpected)}",
            )
        data = handler(store, caller, args)
        return ok_response(data)
    except ToolError as exc:
        return err_response(exc.code, exc.message)
