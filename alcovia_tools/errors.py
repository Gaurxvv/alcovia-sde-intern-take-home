"""Structured error and response envelope helpers for Alcovia tools."""

from __future__ import annotations

from typing import Any

VALID_ERROR_CODES: frozenset[str] = frozenset(
    {"forbidden", "not_found", "invalid_request", "needs_clarification"}
)


def _validate_error_code(code: str) -> str:
    """Validate that an error code belongs to the supported envelope codes."""
    if code not in VALID_ERROR_CODES:
        raise ValueError(f"Unsupported error code: {code!r}")
    return code


class ToolError(Exception):
    """Domain error mapped directly to the tool JSON error envelope."""

    def __init__(self, code: str, message: str) -> None:
        self.code = _validate_error_code(code)
        self.message = message
        super().__init__(message)


def ok_response(data: dict[str, Any]) -> dict[str, Any]:
    """Return a success response envelope."""
    return {"ok": True, "data": data}


def err_response(code: str, message: str) -> dict[str, Any]:
    """Return a failure response envelope."""
    _validate_error_code(code)
    return {"ok": False, "error": {"code": code, "message": message}}
