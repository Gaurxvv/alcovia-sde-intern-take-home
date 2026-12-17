import pytest

from alcovia_tools.auth import VALID_ROLES, Caller, authorize_student, resolve_caller
from alcovia_tools.errors import ToolError
from alcovia_tools.store import DataStore


def test_resolve_caller_teen_parent_coach(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")

    teen = resolve_caller(store, "ST001", "teen")
    assert teen.allowed_student_ids == frozenset({"ST001"})

    parent_two_kids = resolve_caller(store, "P004", "parent")
    assert parent_two_kids.allowed_student_ids == frozenset({"ST005", "ST006"})

    coach = resolve_caller(store, "C02", "coach")
    assert coach.allowed_student_ids == frozenset({"ST003", "ST006", "ST009", "ST011", "ST014"})


def test_resolve_caller_rejects_invalid_role_or_unknown_caller(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")

    with pytest.raises(ToolError) as exc:
        resolve_caller(store, "ST001", "admin")
    assert exc.value.code == "invalid_request"

    with pytest.raises(ToolError) as exc:
        resolve_caller(store, "ST999", "teen")
    assert exc.value.code == "forbidden"

    # Cross-role ID spoofing (parent ID claiming role teen)
    with pytest.raises(ToolError) as exc:
        resolve_caller(store, "P001", "teen")
    assert exc.value.code == "forbidden"


def test_authorize_student_blocks_cross_user_and_prevents_enumeration(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")
    teen = resolve_caller(store, "ST001", "teen")

    assert authorize_student(store, teen, "ST001")["name"] == "Ishaan Verma"

    with pytest.raises(ToolError) as exc_other:
        authorize_student(store, teen, "ST002")
    assert exc_other.value.code == "forbidden"

    # Unknown student_id for a teen/parent still returns forbidden (no existence leak)
    with pytest.raises(ToolError) as exc_missing:
        authorize_student(store, teen, "ST999")
    assert exc_missing.value.code == "forbidden"


def test_resolve_caller_normalizes_case_and_whitespace(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")

    caller = resolve_caller(store, "  st001 ", " TEEN ")
    assert caller == Caller(
        caller_id="ST001",
        role="teen",
        allowed_student_ids=frozenset({"ST001"}),
    )
    assert VALID_ROLES == frozenset({"teen", "parent", "coach"})


def test_resolve_caller_rejects_bad_caller_id_and_unknown_parent_or_coach(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")

    for bad_id in ("", "   ", None, 123):
        with pytest.raises(ToolError) as exc:
            resolve_caller(store, bad_id, "teen")
        assert exc.value.code == "invalid_request"

    with pytest.raises(ToolError) as exc_role:
        resolve_caller(store, "ST001", None)
    assert exc_role.value.code == "invalid_request"

    with pytest.raises(ToolError) as exc_parent:
        resolve_caller(store, "P999", "parent")
    assert exc_parent.value.code == "forbidden"

    with pytest.raises(ToolError) as exc_coach:
        resolve_caller(store, "C99", "coach")
    assert exc_coach.value.code == "forbidden"


def test_authorize_student_handles_missing_invalid_and_normalized_student_id(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions.jsonl")
    teen = resolve_caller(store, "ST001", "teen")
    parent_two_kids = resolve_caller(store, "P004", "parent")
    coach = resolve_caller(store, "C02", "coach")

    # Multi-student callers get needs_clarification when student_id is omitted/blank
    for caller in (parent_two_kids, coach):
        for missing_sid in (None, "", "   "):
            with pytest.raises(ToolError) as exc:
                authorize_student(store, caller, missing_sid)
            assert exc.value.code == "needs_clarification"

    # Single-student caller gets invalid_request when student_id is omitted/blank
    for missing_sid in (None, "", "   "):
        with pytest.raises(ToolError) as exc:
            authorize_student(store, teen, missing_sid)
        assert exc.value.code == "invalid_request"

    # Non-string student_id is invalid_request
    with pytest.raises(ToolError) as exc_type:
        authorize_student(store, teen, 123)
    assert exc_type.value.code == "invalid_request"

    # Case/whitespace normalization works on authorized student_id
    assert authorize_student(store, parent_two_kids, " st005 ")["student_id"] == "ST005"

    # Defensive not_found if a Caller object carries an ID absent from store.students
    stale_caller = Caller(
        caller_id="C99",
        role="coach",
        allowed_student_ids=frozenset({"ST999"}),
    )
    with pytest.raises(ToolError) as exc_not_found:
        authorize_student(store, stale_caller, "ST999")
    assert exc_not_found.value.code == "not_found"
