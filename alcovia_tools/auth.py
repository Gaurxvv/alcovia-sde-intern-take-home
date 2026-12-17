"""Centralized caller identity and authorization checks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from alcovia_tools.errors import ToolError
from alcovia_tools.store import DataStore

VALID_ROLES: frozenset[str] = frozenset({"teen", "parent", "coach"})


@dataclass(frozen=True)
class Caller:
    """Authenticated caller identity and the student IDs they may access."""

    caller_id: str
    role: str
    allowed_student_ids: frozenset[str]


def resolve_caller(store: DataStore, caller_id: Any, role: Any) -> Caller:
    """Validate caller_id and role against the dataset and compute allowed students."""
    if not isinstance(role, str) or role.strip().lower() not in VALID_ROLES:
        raise ToolError("invalid_request", "role must be one of: teen, parent, coach.")
    if not isinstance(caller_id, str) or not caller_id.strip():
        raise ToolError("invalid_request", "caller_id must be a non-empty string.")

    norm_role = role.strip().lower()
    norm_id = caller_id.strip().upper()

    if norm_role == "teen":
        if norm_id not in store.students:
            raise ToolError("forbidden", "Unknown teen caller.")
        return Caller(
            caller_id=norm_id,
            role=norm_role,
            allowed_student_ids=frozenset({norm_id}),
        )

    role_records = store.parents if norm_role == "parent" else store.coaches
    record = role_records.get(norm_id)
    if record is None:
        raise ToolError("forbidden", f"Unknown {norm_role} caller.")
    linked = frozenset(
        sid for sid in record["student_ids"] if sid in store.students
    )
    return Caller(caller_id=norm_id, role=norm_role, allowed_student_ids=linked)


def authorize_student(
    store: DataStore,
    caller: Caller,
    student_id: Any,
) -> dict[str, Any]:
    """Ensure caller is authorized for student_id, returning the student record."""
    if student_id is None or (isinstance(student_id, str) and not student_id.strip()):
        if len(caller.allowed_student_ids) > 1:
            raise ToolError(
                "needs_clarification",
                "Multiple students are linked to this account; please specify student_id.",
            )
        raise ToolError("invalid_request", "student_id is required.")

    if not isinstance(student_id, str):
        raise ToolError("invalid_request", "student_id must be a string.")

    norm_sid = student_id.strip().upper()
    if norm_sid not in caller.allowed_student_ids:
        raise ToolError(
            "forbidden",
            f"Caller {caller.caller_id} ({caller.role}) is not authorized to access student {norm_sid}.",
        )

    student = store.students.get(norm_sid)
    if student is None:
        raise ToolError("not_found", f"Student {norm_sid} was not found.")
    return student
