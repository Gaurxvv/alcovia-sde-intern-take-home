"""Tool implementations, argument validation, and LLM-facing schemas."""

from __future__ import annotations

import re
from typing import Any, Callable

from alcovia_tools.auth import Caller, authorize_student, resolve_caller
from alcovia_tools.errors import ToolError, err_response, ok_response
from alcovia_tools.store import DataStore, parse_iso_date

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


_TOOL_HANDLERS: dict[str, Callable[[DataStore, Caller, dict[str, Any]], dict[str, Any]]] = {
    "list_students": _handle_list_students,
    "get_roadmap": _handle_get_roadmap,
    "list_sessions": _handle_list_sessions,
    "get_progress": _handle_get_progress,
    "search_faqs": _handle_search_faqs,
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
]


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
        data = handler(store, caller, args)
        return ok_response(data)
    except ToolError as exc:
        return err_response(exc.code, exc.message)
