import pytest

from alcovia_tools.errors import ToolError, VALID_ERROR_CODES, err_response, ok_response


def test_ok_response_shape():
    assert ok_response({"students": []}) == {"ok": True, "data": {"students": []}}


def test_err_response_shape():
    assert err_response("forbidden", "Access denied") == {
        "ok": False,
        "error": {"code": "forbidden", "message": "Access denied"},
    }


def test_tool_error_rejects_unknown_code():
    with pytest.raises(ValueError):
        ToolError("server_error", "bad")


def test_tool_error_stores_code_and_message():
    err = ToolError("not_found", "Student not found")
    assert err.code == "not_found"
    assert err.message == "Student not found"
    assert str(err) == "Student not found"


def test_err_response_rejects_unknown_code():
    with pytest.raises(ValueError):
        err_response("server_error", "bad")


def test_valid_error_codes_match_spec():
    assert VALID_ERROR_CODES == {
        "forbidden",
        "not_found",
        "invalid_request",
        "needs_clarification",
    }
