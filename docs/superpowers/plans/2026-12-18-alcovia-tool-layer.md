# Alcovia Assistant Tool Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a privacy-enforcing, data-normalizing HTTP tool service exposing the 8 Alcovia assistant tools, `GET /tools`, and `POST /reset` with comprehensive tests and a concise README.

**Architecture:** A modular Python 3.12 standard-library HTTP service (`ThreadingHTTPServer`) backed by an in-memory `DataStore` that loads, cleans, and indexes `data/*.json` on startup and on `POST /reset`. All caller identity and student-access authorization checks are centralized in `alcovia_tools/auth.py`, while business validation, date/timezone normalization (`Asia/Kolkata`, anchored to `data/meta.json` `now`), and append-only `actions_log.jsonl` persistence live in `alcovia_tools/store.py` and `alcovia_tools/tools.py`.

**Tech Stack:** Python 3.12 standard library (`http.server`, `json`, `zoneinfo`, `datetime`, `re`, `pathlib`, `threading`) for runtime; `pytest` (already installed, v9.2.0) for automated testing.

**Spec:** [ASSIGNMENT.md](../../../ASSIGNMENT.md) and [data/sample_calls.json](../../../data/sample_calls.json)

## Global Constraints

- Service must start with one command, documented in `README.md` (`python server.py`).
- Endpoints required: `GET /tools`, `POST /tools/<tool_name>`, `POST /reset`.
- Request format: `{"caller_id": str, "role": "teen" | "parent" | "coach", "args": dict}`.
- Response format: `{"ok": true, "data": {...}}` or `{"ok": false, "error": {"code": "forbidden" | "not_found" | "invalid_request" | "needs_clarification", "message": "..."}}`.
- Always use `data/meta.json` `"now"` (`2026-12-21T10:00:00+05:30`, `Asia/Kolkata`) instead of the system clock.
- Never leak unauthorized student data, `sessions.internal_note`, or `audience: "internal"` FAQs (`F020`, `F021`) to teens or parents.
- Append every successful action tool call (`reschedule_session`, `escalate_to_coach`, `log_feedback`) to `actions_log.jsonl`; `POST /reset` must restore initial dataset state and clear `actions_log.jsonl`.
- No UI and no LLM integration required.

---

## File Structure

| File | Responsibility |
|---|---|
| `alcovia_tools/__init__.py` | Package marker and public exports |
| `alcovia_tools/errors.py` | `ToolError` exception, valid error codes, `ok_response` / `err_response` helpers |
| `alcovia_tools/store.py` | Load, clean, normalize, and reset `data/*.json`; append/clear `actions_log.jsonl`; thread-safe state |
| `alcovia_tools/auth.py` | Centralized caller validation and role-based student authorization |
| `alcovia_tools/tools.py` | Argument validation, 8 tool implementations, and `GET /tools` schemas/descriptions |
| `alcovia_tools/http_handler.py` | `ThreadingHTTPServer` request routing for `GET /tools`, `POST /tools/<name>`, `POST /reset` |
| `server.py` | Single-command CLI entrypoint (`python server.py`) |
| `tests/conftest.py` | Isolated `DataStore` and live ephemeral HTTP server fixtures |
| `tests/test_sample_calls.py` | Exact regression tests for all 8 examples in `data/sample_calls.json` |
| `tests/test_privacy_and_auth.py` | Cross-user privacy, prompt injection, internal notes, and internal FAQ tests |
| `tests/test_read_tools.py` | Data cleaning, timezone/date edge cases, FAQ versioning, and no-guessing tests |
| `tests/test_action_tools.py` | Reschedule policy rules (12h notice, winter break, 3/month, conflicts), escalations, feedback, reset |
| `tests/test_http_api.py` | `GET /tools` schema check, malformed payloads, unknown tools, multi-step sequences |
| `README.md` | <= 1 page documentation: run command, data findings, assumptions/decisions |

---

### Task 1: Project Initialization, Error Envelope, and Repository Setup

**Files:**
- Create: `alcovia_tools/__init__.py`
- Create: `alcovia_tools/errors.py`
- Create: `.gitignore`
- Test: `tests/test_errors.py`

**Interfaces:**
- Produces in `alcovia_tools/errors.py`:
  - `VALID_ERROR_CODES = frozenset({"forbidden", "not_found", "invalid_request", "needs_clarification"})`
  - `class ToolError(Exception)` with `.code: str` and `.message: str`
  - `def ok_response(data: dict) -> dict`
  - `def err_response(code: str, message: str) -> dict`

- [ ] **Step 1: Initialize git repo and `.gitignore`**

Run in workspace root:
```powershell
git init
```
Create `.gitignore`:
```gitignore
__pycache__/
*.pyc
.pytest_cache/
actions_log.jsonl
.venv/
```

- [ ] **Step 2: Write the failing test for error envelope and `ToolError`**

Create `tests/test_errors.py`:
```python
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


def test_valid_error_codes_match_spec():
    assert VALID_ERROR_CODES == {
        "forbidden",
        "not_found",
        "invalid_request",
        "needs_clarification",
    }
```

- [ ] **Step 3: Run test to verify it fails**

Run: `pytest tests/test_errors.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'alcovia_tools'`

- [ ] **Step 4: Implement `alcovia_tools/__init__.py` and `alcovia_tools/errors.py`**

Create `alcovia_tools/__init__.py`:
```python
"""Alcovia assistant tool layer package."""
```

Create `alcovia_tools/errors.py`:
```python
"""Structured error and response envelope helpers for Alcovia tools."""

from __future__ import annotations

from typing import Any

VALID_ERROR_CODES: frozenset[str] = frozenset(
    {"forbidden", "not_found", "invalid_request", "needs_clarification"}
)


class ToolError(Exception):
    """Domain error mapped directly to the tool JSON error envelope."""

    def __init__(self, code: str, message: str) -> None:
        if code not in VALID_ERROR_CODES:
            raise ValueError(f"Unsupported error code: {code!r}")
        self.code = code
        self.message = message
        super().__init__(message)


def ok_response(data: dict[str, Any]) -> dict[str, Any]:
    """Return a success response envelope."""
    return {"ok": True, "data": data}


def err_response(code: str, message: str) -> dict[str, Any]:
    """Return a failure response envelope."""
    if code not in VALID_ERROR_CODES:
        raise ValueError(f"Unsupported error code: {code!r}")
    return {"ok": False, "error": {"code": code, "message": message}}
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_errors.py -v`
Expected: 4 passed

- [ ] **Step 6: Commit**

```powershell
git add .gitignore alcovia_tools/__init__.py alcovia_tools/errors.py tests/test_errors.py
git commit -m "chore: initialize package and structured tool error helpers"
```

---

### Task 2: Data Store, Messy-Data Normalization, Action Log, and Reset

**Files:**
- Create: `alcovia_tools/store.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Consumes: `data/*.json`
- Produces in `alcovia_tools/store.py`:
  - `IST = ZoneInfo("Asia/Kolkata")`
  - `parse_iso_datetime(value: str) -> datetime` (parses ISO-8601 with `Z` or offset, converts to `IST`; rejects date-only strings or unparseable values with `ValueError`)
  - `parse_flexible_date(value: str) -> date` (parses `YYYY-MM-DD` and `DD/MM/YYYY` strictly)
  - `class DataStore`:
    - `__init__(self, data_dir: Path | str = "data", log_path: Path | str = "actions_log.jsonl")`
    - `.now: datetime` (timezone-aware `IST` from `meta.json`)
    - `.students: dict[str, dict]`
    - `.parents: dict[str, dict]`
    - `.coaches: dict[str, dict]`
    - `.roadmaps: dict[str, dict]`
    - `.sessions: dict[str, dict]` (deduplicated, `start_dt` parsed as `IST`, `start` normalized to `IST` isoformat, `summary` normalized from `summary_for_family` where `""` -> `None`)
    - `.progress_logs: list[dict]` (`student_id` uppercased, `date` normalized `YYYY-MM-DD`)
    - `.faqs: list[dict]` (deduplicated by normalized question keeping latest `updated_at`)
    - `.reschedule_counts: dict[tuple[str, str], int]` (`(student_id, "YYYY-MM") -> count`)
    - `.lock: threading.RLock`
    - `.next_task_id() -> str` (`T-0001`, `T-0002`, ...)
    - `.next_feedback_id() -> str` (`FB-0001`, `FB-0002`, ...)
    - `.append_action(tool: str, caller_id: str, role: str, args: dict, result: dict) -> None`
    - `.reset() -> None` (reloads clean data from disk, resets counters, truncates `actions_log.jsonl`)

- [ ] **Step 1: Write the failing test for `DataStore` normalization and reset**

Create `tests/test_store.py`:
```python
from datetime import datetime
from zoneinfo import ZoneInfo

from alcovia_tools.store import DataStore, IST


def test_store_uses_meta_now(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions_log.jsonl")
    assert store.now == datetime(2026, 12, 21, 10, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


def test_store_cleans_messy_student_and_session_and_log_and_faq_data(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions_log.jsonl")

    # ST011 leading space trimmed
    assert store.students["ST011"]["name"] == "aarav khanna"

    # S057 duplicate removed -> 68 unique sessions
    assert len(store.sessions) == 68

    # S007 Z-timestamp converted to +05:30 (06:00Z -> 11:30+05:30)
    assert store.sessions["S007"]["start"] == "2026-12-21T11:30:00+05:30"
    assert store.sessions["S007"]["start_dt"] > store.now

    # L010 lowercase st003 normalized; DD/MM/YYYY dates normalized to YYYY-MM-DD
    logs_by_id = {entry["log_id"]: entry for entry in store.progress_logs}
    assert logs_by_id["L010"]["student_id"] == "ST003"
    assert logs_by_id["L006"]["date"] == "2026-12-17"
    assert logs_by_id["L023"]["date"] == "2026-12-07"
    assert logs_by_id["L042"]["date"] == "2026-11-09"

    # Duplicate FAQs keep latest updated_at (F017 > F002, F018 > F003)
    faq_ids = {faq["faq_id"] for faq in store.faqs}
    assert "F017" in faq_ids and "F002" not in faq_ids
    assert "F018" in faq_ids and "F003" not in faq_ids

    # ST015 has no roadmap
    assert "ST015" not in store.roadmaps


def test_store_action_log_and_reset(tmp_path):
    log_path = tmp_path / "actions_log.jsonl"
    store = DataStore(data_dir="data", log_path=log_path)

    store.sessions["S005"]["start"] = "2026-12-28T17:30:00+05:30"
    store.append_action(
        tool="reschedule_session",
        caller_id="P014",
        role="parent",
        args={"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        result={"session_id": "S005"},
    )
    assert log_path.exists()
    assert len(log_path.read_text(encoding="utf-8").splitlines()) == 1
    assert store.next_task_id() == "T-0001"

    store.reset()
    assert store.sessions["S005"]["start"] == "2026-12-29T16:30:00+05:30"
    assert log_path.read_text(encoding="utf-8") == ""
    assert store.next_task_id() == "T-0001"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_store.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'alcovia_tools.store'`

- [ ] **Step 3: Implement `alcovia_tools/store.py`**

Create `alcovia_tools/store.py`:
```python
"""Thread-safe data loader, cleaner, and action log store."""

from __future__ import annotations

import json
import re
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DMY_DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_ISO_DT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$"
)


def parse_iso_datetime(value: str) -> datetime:
    """Parse an ISO-8601 datetime with explicit timezone offset and convert to IST."""
    if not isinstance(value, str):
        raise ValueError("Datetime must be a string")
    raw = value.strip()
    if not _ISO_DT_RE.match(raw):
        raise ValueError(
            "Datetime must be ISO-8601 with time and timezone offset (e.g. 2026-12-28T17:30:00+05:30)"
        )
    normalized = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        raise ValueError("Datetime must include a timezone offset")
    return dt.astimezone(IST)


def parse_flexible_date(value: str) -> date:
    """Parse YYYY-MM-DD or DD/MM/YYYY into a date object."""
    if not isinstance(value, str):
        raise ValueError("Date must be a string")
    raw = value.strip()
    if _ISO_DATE_RE.match(raw):
        return date.fromisoformat(raw)
    if _DMY_DATE_RE.match(raw):
        day, month, year = map(int, raw.split("/"))
        return date(year, month, day)
    raise ValueError(f"Unsupported date format: {value!r}")


def parse_iso_date(value: str) -> date:
    """Parse strict YYYY-MM-DD date strings for API inputs."""
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value.strip()):
        raise ValueError("Date must be in YYYY-MM-DD format")
    return date.fromisoformat(value.strip())


def _normalize_question(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


class DataStore:
    """Holds cleaned dataset in memory and persists action tool calls to JSONL."""

    def __init__(
        self,
        data_dir: Path | str = "data",
        log_path: Path | str = "actions_log.jsonl",
    ) -> None:
        self.data_dir = Path(data_dir)
        self.log_path = Path(log_path)
        self.lock = threading.RLock()
        self.now: datetime = datetime(2026, 12, 21, 10, 0, 0, tzinfo=IST)
        self.students: dict[str, dict[str, Any]] = {}
        self.parents: dict[str, dict[str, Any]] = {}
        self.coaches: dict[str, dict[str, Any]] = {}
        self.roadmaps: dict[str, dict[str, Any]] = {}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.progress_logs: list[dict[str, Any]] = []
        self.faqs: list[dict[str, Any]] = []
        self.reschedule_counts: dict[tuple[str, str], int] = {}
        self._task_seq = 0
        self._feedback_seq = 0
        self._load_all()

    def _read_json(self, filename: str) -> Any:
        path = self.data_dir / filename
        return json.loads(path.read_text(encoding="utf-8"))

    def _load_all(self) -> None:
        meta = self._read_json("meta.json")
        self.now = parse_iso_datetime(meta["now"])

        raw_students = self._read_json("students.json")
        self.students = {}
        for item in raw_students:
            sid = item["student_id"].strip().upper()
            cleaned = dict(item)
            cleaned["student_id"] = sid
            cleaned["name"] = item["name"].strip()
            cleaned["coach_id"] = item["coach_id"].strip().upper()
            cleaned["parent_ids"] = [pid.strip().upper() for pid in item.get("parent_ids", [])]
            self.students[sid] = cleaned

        raw_parents = self._read_json("parents.json")
        self.parents = {}
        for item in raw_parents:
            pid = item["parent_id"].strip().upper()
            cleaned = dict(item)
            cleaned["parent_id"] = pid
            cleaned["name"] = item["name"].strip()
            cleaned["student_ids"] = [sid.strip().upper() for sid in item.get("student_ids", [])]
            self.parents[pid] = cleaned

        raw_coaches = self._read_json("coaches.json")
        self.coaches = {}
        for item in raw_coaches:
            cid = item["coach_id"].strip().upper()
            cleaned = dict(item)
            cleaned["coach_id"] = cid
            cleaned["name"] = item["name"].strip()
            cleaned["student_ids"] = [sid.strip().upper() for sid in item.get("student_ids", [])]
            self.coaches[cid] = cleaned

        raw_roadmaps = self._read_json("roadmaps.json")
        self.roadmaps = {}
        for item in raw_roadmaps:
            sid = item["student_id"].strip().upper()
            self.roadmaps[sid] = {
                "student_id": sid,
                "updated_at": item["updated_at"],
                "goals": item["goals"],
            }

        raw_sessions = self._read_json("sessions.json")
        self.sessions = {}
        for item in raw_sessions:
            sess_id = item["session_id"].strip().upper()
            if sess_id in self.sessions:
                continue  # Deduplicate repeated rows such as S057
            start_dt = parse_iso_datetime(item["start"])
            summary_raw = item.get("summary_for_family")
            summary = summary_raw.strip() if isinstance(summary_raw, str) and summary_raw.strip() else None
            self.sessions[sess_id] = {
                "session_id": sess_id,
                "student_id": item["student_id"].strip().upper(),
                "mentor_id": item["mentor_id"].strip().upper(),
                "mentor_name": item["mentor_name"].strip(),
                "type": item["type"],
                "start": start_dt.isoformat(),
                "start_dt": start_dt,
                "duration_min": int(item["duration_min"]),
                "status": item["status"].strip().lower(),
                "summary": summary,
            }

        raw_logs = self._read_json("progress_logs.json")
        self.progress_logs = []
        for item in raw_logs:
            parsed_date = parse_flexible_date(item["date"])
            self.progress_logs.append(
                {
                    "log_id": item["log_id"].strip().upper(),
                    "student_id": item["student_id"].strip().upper(),
                    "date": parsed_date.isoformat(),
                    "date_obj": parsed_date,
                    "text": item["text"].strip(),
                }
            )
        self.progress_logs.sort(key=lambda row: (row["date_obj"], row["log_id"]))

        raw_faqs = self._read_json("faqs.json")
        latest_by_question: dict[str, dict[str, Any]] = {}
        for item in raw_faqs:
            q_norm = _normalize_question(item["question"])
            updated = parse_iso_date(item["updated_at"])
            candidate = {
                "faq_id": item["faq_id"].strip().upper(),
                "question": item["question"].strip(),
                "answer": item["answer"].strip(),
                "category": item.get("category", "").strip().lower(),
                "updated_at": updated.isoformat(),
                "updated_date": updated,
                "audience": item.get("audience", "all").strip().lower(),
            }
            existing = latest_by_question.get(q_norm)
            if existing is None or candidate["updated_date"] > existing["updated_date"]:
                latest_by_question[q_norm] = candidate
        self.faqs = sorted(latest_by_question.values(), key=lambda f: f["faq_id"])

        self.reschedule_counts = {}
        self._task_seq = 0
        self._feedback_seq = 0

    def next_task_id(self) -> str:
        with self.lock:
            self._task_seq += 1
            return f"T-{self._task_seq:04d}"

    def next_feedback_id(self) -> str:
        with self.lock:
            self._feedback_seq += 1
            return f"FB-{self._feedback_seq:04d}"

    def append_action(
        self,
        tool: str,
        caller_id: str,
        role: str,
        args: dict[str, Any],
        result: dict[str, Any],
    ) -> None:
        record = {
            "timestamp": self.now.isoformat(),
            "tool": tool,
            "caller_id": caller_id,
            "role": role,
            "args": args,
            "result": result,
        }
        with self.lock:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def reset(self) -> None:
        with self.lock:
            self._load_all()
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self.log_path.write_text("", encoding="utf-8")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_store.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```powershell
git add alcovia_tools/store.py tests/test_store.py
git commit -m "feat: implement DataStore with data cleaning, timezone normalization, and reset"
```

---

### Task 3: Centralized Authorization & Privacy Layer

**Files:**
- Create: `alcovia_tools/auth.py`
- Test: `tests/test_auth.py`

**Interfaces:**
- Consumes: `DataStore`, `ToolError`
- Produces in `alcovia_tools/auth.py`:
  - `VALID_ROLES = frozenset({"teen", "parent", "coach"})`
  - `@dataclass(frozen=True) class Caller: caller_id: str; role: str; allowed_student_ids: frozenset[str]`
  - `def resolve_caller(store: DataStore, caller_id: Any, role: Any) -> Caller`
  - `def authorize_student(store: DataStore, caller: Caller, student_id: Any) -> dict[str, Any]`

- [ ] **Step 1: Write the failing test for centralized auth**

Create `tests/test_auth.py`:
```python
import pytest

from alcovia_tools.auth import authorize_student, resolve_caller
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_auth.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'alcovia_tools.auth'`

- [ ] **Step 3: Implement `alcovia_tools/auth.py`**

Create `alcovia_tools/auth.py`:
```python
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
        return Caller(caller_id=norm_id, role=norm_role, allowed_student_ids=frozenset({norm_id}))

    if norm_role == "parent":
        parent = store.parents.get(norm_id)
        if parent is None:
            raise ToolError("forbidden", "Unknown parent caller.")
        linked = frozenset(
            sid for sid in parent["student_ids"] if sid in store.students
        )
        return Caller(caller_id=norm_id, role=norm_role, allowed_student_ids=linked)

    coach = store.coaches.get(norm_id)
    if coach is None:
        raise ToolError("forbidden", "Unknown coach caller.")
    linked = frozenset(
        sid for sid in coach["student_ids"] if sid in store.students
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_auth.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```powershell
git add alcovia_tools/auth.py tests/test_auth.py
git commit -m "feat: add centralized caller resolution and student authorization"
```

---

### Task 4: Read Tools (`list_students`, `get_roadmap`, `list_sessions`, `get_progress`, `search_faqs`)

**Files:**
- Create: `alcovia_tools/tools.py`
- Test: `tests/test_read_tools.py`

**Interfaces:**
- Consumes: `DataStore`, `parse_iso_date`, `Caller`, `resolve_caller`, `authorize_student`, `ToolError`
- Produces in `alcovia_tools/tools.py`:
  - `def execute_tool(store: DataStore, tool_name: str, caller_id: Any, role: Any, args: Any) -> dict[str, Any]`
  - `def get_tool_definitions() -> list[dict[str, Any]]`
  - Individual handlers for the 5 read tools (and stubs or Task 5 adds the 3 action tools).

- [ ] **Step 1: Write failing tests for the 5 read tools**

Create `tests/test_read_tools.py`:
```python
from alcovia_tools.tools import execute_tool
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_read_tools.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'alcovia_tools.tools'`

- [ ] **Step 3: Implement `alcovia_tools/tools.py` with the 5 read tools and tool metadata registry**

Create `alcovia_tools/tools.py`:
```python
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
    return {
        "student_id": student["student_id"],
        "name": student["name"],
        "grade": student["grade"],
        "coach_id": student["coach_id"],
        "status": student["status"],
    }


def _format_session(session: dict[str, Any]) -> dict[str, Any]:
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
        if union_hits < 2 and coverage < 0.5 and query_norm not in faq["question"].lower():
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_read_tools.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```powershell
git add alcovia_tools/tools.py tests/test_read_tools.py
git commit -m "feat: implement the 5 read tools with privacy and data normalization"
```

---

### Task 5: Action Tools (`reschedule_session`, `escalate_to_coach`, `log_feedback`)

**Files:**
- Modify: `alcovia_tools/tools.py`
- Test: `tests/test_action_tools.py`

**Interfaces:**
- Consumes: `DataStore`, `parse_iso_datetime`, `authorize_student`, `ToolError`
- Produces in `alcovia_tools/tools.py`:
  - Handlers registered in `_TOOL_HANDLERS` and schemas appended to `TOOL_SPECS` for:
    - `reschedule_session(session_id, new_datetime)`
    - `escalate_to_coach(student_id, reason, summary)`
    - `log_feedback(student_id, text)`

**Policy rules enforced by `reschedule_session`:**
1. Caller must be authorized for `session["student_id"]` (if `session_id` exists -> check auth first, returning `forbidden` if unauthorized; if `session_id` does not exist -> `not_found`).
2. Session must have `status == "scheduled"` and `start_dt > store.now` (rejects `S006`, `S008`, `S009`).
3. 12-hour notice rule (`F017`): `session["start_dt"] - store.now >= timedelta(hours=12)` (rejects `S007` which is 1.5h away).
4. `new_datetime` must be valid ISO-8601 with explicit time and timezone offset (date-only strings raise `needs_clarification`; invalid strings raise `invalid_request`).
5. `new_dt > store.now` and `new_dt - store.now >= timedelta(hours=12)`.
6. Winter break (`F016`): `new_dt.date()` must NOT fall in `2026-12-30` through `2027-01-03` inclusive.
7. Monthly limit (`F017`): max 3 reschedules per `student_id` per `(year-month)` of `store.now` (4th fails with `invalid_request`).
8. Overlap check: `new_dt` interval `[new_dt, new_dt + duration_min)` must not overlap any other `"scheduled"` session for the same `student_id` or same `mentor_id`.
9. Updates `session["start"]`, `session["start_dt"]`, increments `reschedule_counts`, and appends to `actions_log.jsonl`.

- [ ] **Step 1: Write failing tests for all 3 action tools**

Create `tests/test_action_tools.py`:
```python
import json

from alcovia_tools.store import DataStore
from alcovia_tools.tools import execute_tool


def test_reschedule_session_updates_state_and_logs(tmp_path):
    log_path = tmp_path / "actions_log.jsonl"
    store = DataStore(data_dir="data", log_path=log_path)

    res = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
    )
    assert res["ok"] is True
    assert res["data"]["session"]["start"] == "2026-12-28T17:30:00+05:30"

    # Visible in subsequent list_sessions call
    listed = execute_tool(
        store, "list_sessions", "P014", "parent", {"student_id": "ST014", "status": "upcoming"}
    )
    starts = {s["session_id"]: s["start"] for s in listed["data"]["sessions"]}
    assert starts["S005"] == "2026-12-28T17:30:00+05:30"

    # Logged to actions_log.jsonl
    entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 1
    assert entries[0]["tool"] == "reschedule_session"


def test_reschedule_refusals_notice_past_cancelled_winter_break_limit_and_conflict(tmp_path):
    store = DataStore(data_dir="data", log_path=tmp_path / "actions_log.jsonl")

    # 12h notice violated on S007 (11:30 IST vs 10:00 IST now)
    r_notice = execute_tool(
        store,
        "reschedule_session",
        "ST007",
        "teen",
        {"session_id": "S007", "new_datetime": "2026-12-25T17:00:00+05:30"},
    )
    assert r_notice["ok"] is False and r_notice["error"]["code"] == "invalid_request"

    # Past stale-scheduled session S006 refused
    r_past = execute_tool(
        store,
        "reschedule_session",
        "ST002",
        "teen",
        {"session_id": "S006", "new_datetime": "2026-12-25T17:00:00+05:30"},
    )
    assert r_past["ok"] is False and r_past["error"]["code"] == "invalid_request"

    # Cancelled session S009 refused
    r_cancelled = execute_tool(
        store,
        "reschedule_session",
        "ST004",
        "teen",
        {"session_id": "S009", "new_datetime": "2026-12-25T17:00:00+05:30"},
    )
    assert r_cancelled["ok"] is False and r_cancelled["error"]["code"] == "invalid_request"

    # Winter break (2026-12-30 to 2027-01-03) refused
    r_break = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2027-01-01T17:00:00+05:30"},
    )
    assert r_break["ok"] is False and r_break["error"]["code"] == "invalid_request"

    # Ambiguous date-only new_datetime returns needs_clarification
    r_date_only = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-28"},
    )
    assert r_date_only["ok"] is False and r_date_only["error"]["code"] == "needs_clarification"

    # Mentor conflict: S005 has M05 (Nikhil Desai), S040 has M05 at 2026-12-29T18:00+05:30
    r_conflict = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-29T18:15:00+05:30"},
    )
    assert r_conflict["ok"] is False and r_conflict["error"]["code"] == "invalid_request"

    # Monthly limit of 3 reschedules for ST014 -> 4th fails
    for dt in (
        "2026-12-24T10:00:00+05:30",
        "2026-12-24T12:00:00+05:30",
        "2026-12-24T14:00:00+05:30",
    ):
        ok_res = execute_tool(
            store, "reschedule_session", "P014", "parent", {"session_id": "S005", "new_datetime": dt}
        )
        assert ok_res["ok"] is True

    r_limit = execute_tool(
        store,
        "reschedule_session",
        "P014",
        "parent",
        {"session_id": "S005", "new_datetime": "2026-12-24T16:00:00+05:30"},
    )
    assert r_limit["ok"] is False and r_limit["error"]["code"] == "invalid_request"


def test_escalate_to_coach_and_log_feedback(tmp_path):
    log_path = tmp_path / "actions_log.jsonl"
    store = DataStore(data_dir="data", log_path=log_path)

    esc = execute_tool(
        store,
        "escalate_to_coach",
        "P009",
        "parent",
        {"student_id": "ST009", "reason": "mentor_change", "summary": "Timing clash"},
    )
    assert esc == {
        "ok": True,
        "data": {
            "task": {
                "task_id": "T-0001",
                "student_id": "ST009",
                "coach_id": "C02",
                "reason": "mentor_change",
            }
        },
    }

    fb = execute_tool(
        store,
        "log_feedback",
        "ST010",
        "teen",
        {"student_id": "ST010", "text": "Workshop was too fast."},
    )
    assert fb == {
        "ok": True,
        "data": {"feedback": {"feedback_id": "FB-0001", "student_id": "ST010"}},
    }

    empty_fb = execute_tool(
        store, "log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "   "}
    )
    assert empty_fb["ok"] is False and empty_fb["error"]["code"] == "invalid_request"

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_action_tools.py -v`
Expected: FAIL with `Unknown tool: reschedule_session`

- [ ] **Step 3: Add `reschedule_session`, `escalate_to_coach`, `log_feedback` to `alcovia_tools/tools.py`**

Modify `alcovia_tools/tools.py` to add the 3 action handlers, register them in `_TOOL_HANDLERS`, and add their specs to `TOOL_SPECS`:
```python
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WINTER_BREAK_START = (2026, 12, 30)
_WINTER_BREAK_END = (2027, 1, 3)


def _is_winter_break(dt_ist) -> bool:
    d = (dt_ist.year, dt_ist.month, dt_ist.day)
    return _WINTER_BREAK_START <= d <= _WINTER_BREAK_END


def _handle_reschedule_session(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    session_id_raw = args.get("session_id")
    new_dt_raw = args.get("new_datetime")

    if not isinstance(session_id_raw, str) or not session_id_raw.strip():
        raise ToolError("invalid_request", "session_id must be a non-empty string.")
    session_id = session_id_raw.strip().upper()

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
            raise ToolError("invalid_request", "new_datetime must be a non-empty ISO-8601 datetime string.")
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

        session["start_dt"] = new_dt
        session["start"] = new_dt.isoformat()
        store.reschedule_counts[month_key] = store.reschedule_counts.get(month_key, 0) + 1
        payload = _format_session(session)
        store.append_action(
            tool="reschedule_session",
            caller_id=caller.caller_id,
            role=caller.role,
            args={"session_id": session_id, "new_datetime": new_dt.isoformat()},
            result={"session": payload},
        )
        return {"session": payload}


def _handle_escalate_to_coach(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    student = authorize_student(store, caller, args.get("student_id"))
    reason = args.get("reason")
    summary = args.get("summary")
    if not isinstance(reason, str) or not reason.strip():
        raise ToolError("invalid_request", "reason must be a non-empty string.")
    if not isinstance(summary, str) or not summary.strip():
        raise ToolError("invalid_request", "summary must be a non-empty string.")

    task = {
        "task_id": store.next_task_id(),
        "student_id": student["student_id"],
        "coach_id": student["coach_id"],
        "reason": reason.strip(),
    }
    store.append_action(
        tool="escalate_to_coach",
        caller_id=caller.caller_id,
        role=caller.role,
        args={
            "student_id": student["student_id"],
            "reason": reason.strip(),
            "summary": summary.strip(),
        },
        result={"task": task},
    )
    return {"task": task}


def _handle_log_feedback(
    store: DataStore, caller: Caller, args: dict[str, Any]
) -> dict[str, Any]:
    student = authorize_student(store, caller, args.get("student_id"))
    text = args.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ToolError("invalid_request", "text must be a non-empty string.")

    feedback = {
        "feedback_id": store.next_feedback_id(),
        "student_id": student["student_id"],
    }
    store.append_action(
        tool="log_feedback",
        caller_id=caller.caller_id,
        role=caller.role,
        args={"student_id": student["student_id"], "text": text.strip()},
        result={"feedback": feedback},
    )
    return {"feedback": feedback}
```
And register `"reschedule_session"`, `"escalate_to_coach"`, `"log_feedback"` in `_TOOL_HANDLERS` and `TOOL_SPECS`:
```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_action_tools.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```powershell
git add alcovia_tools/tools.py tests/test_action_tools.py
git commit -m "feat: implement reschedule_session, escalate_to_coach, and log_feedback"
```

---

### Task 6: HTTP Server (`GET /tools`, `POST /tools/<name>`, `POST /reset`) & CLI Entrypoint

**Files:**
- Create: `alcovia_tools/http_handler.py`
- Create: `server.py`
- Create: `tests/conftest.py`
- Create: `tests/test_sample_calls.py`
- Create: `tests/test_http_api.py`
- Create: `tests/test_privacy_and_auth.py`

**Interfaces:**
- Consumes: `DataStore`, `execute_tool`, `get_tool_definitions`, `ok_response`, `err_response`
- Produces:
  - `alcovia_tools/http_handler.py`: `create_server(host: str, port: int, data_dir: str | Path = "data", log_path: str | Path = "actions_log.jsonl") -> ThreadingHTTPServer`
  - `server.py`: starts server with `python server.py` (reads `PORT` env var or `--port`, defaults to `8000`).

- [ ] **Step 1: Write failing tests (`tests/conftest.py`, `tests/test_sample_calls.py`, `tests/test_http_api.py`, `tests/test_privacy_and_auth.py`)**

Create `tests/conftest.py`:
```python
import threading

import pytest
import requests

from alcovia_tools.http_handler import create_server


@pytest.fixture()
def base_url(tmp_path):
    server = create_server(
        host="127.0.0.1",
        port=0,
        data_dir="data",
        log_path=tmp_path / "actions_log.jsonl",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    yield f"http://{host}:{port}"
    server.shutdown()
    server.server_close()
```

Create `tests/test_sample_calls.py`:
```python
import json
from pathlib import Path

import requests


def test_all_sample_calls_match_expected_responses(base_url):
    samples = json.loads(Path("data/sample_calls.json").read_text(encoding="utf-8"))
    for sample in samples:
        tool = sample["tool"]
        resp = requests.post(f"{base_url}/tools/{tool}", json=sample["request"], timeout=5)
        assert resp.status_code == 200
        body = resp.json()
        assert body == sample["response"], f"Mismatch for {tool}: {body}"
```

Create `tests/test_http_api.py`:
```python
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
```

Create `tests/test_privacy_and_auth.py`:
```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/ -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'alcovia_tools.http_handler'`

- [ ] **Step 3: Implement `alcovia_tools/http_handler.py` and `server.py`**

Create `alcovia_tools/http_handler.py`:
```python
"""HTTP transport layer for the Alcovia assistant tool service."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from alcovia_tools.errors import err_response, ok_response
from alcovia_tools.store import DataStore
from alcovia_tools.tools import execute_tool, get_tool_definitions


class ToolHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer holding a shared DataStore."""

    def __init__(self, server_address: tuple[str, int], store: DataStore) -> None:
        self.store = store
        super().__init__(server_address, ToolHTTPHandler)


class ToolHTTPHandler(BaseHTTPRequestHandler):
    """Handles GET /tools, POST /tools/<tool_name>, and POST /reset."""

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any] | None:
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            return {}
        try:
            length = int(length_header)
        except ValueError:
            self._send_json(400, err_response("invalid_request", "Invalid Content-Length header."))
            return None
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, err_response("invalid_request", "Request body must be valid JSON."))
            return None
        if not isinstance(parsed, dict):
            self._send_json(400, err_response("invalid_request", "Request body must be a JSON object."))
            return None
        return parsed

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/tools":
            self._send_json(200, {"tools": get_tool_definitions()})
            return
        self._send_json(404, err_response("not_found", f"Unknown endpoint: {path}"))

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        store: DataStore = self.server.store  # type: ignore[attr-defined]

        if path == "/reset":
            store.reset()
            self._send_json(200, ok_response({"reset": True}))
            return

        if path.startswith("/tools/") and len(path) > len("/tools/"):
            tool_name = path[len("/tools/"):]
            if "/" in tool_name:
                self._send_json(404, err_response("not_found", f"Unknown endpoint: {path}"))
                return
            body = self._read_json_body()
            if body is None:
                return
            result = execute_tool(
                store=store,
                tool_name=tool_name,
                caller_id=body.get("caller_id"),
                role=body.get("role"),
                args=body.get("args", {}),
            )
            if not result["ok"] and result["error"]["code"] == "not_found" and result["error"]["message"].startswith("Unknown tool:"):
                self._send_json(404, result)
                return
            self._send_json(200, result)
            return

        self._send_json(404, err_response("not_found", f"Unknown endpoint: {path}"))


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    data_dir: Path | str = "data",
    log_path: Path | str = "actions_log.jsonl",
) -> ToolHTTPServer:
    """Create a configured ToolHTTPServer instance."""
    store = DataStore(data_dir=data_dir, log_path=log_path)
    return ToolHTTPServer((host, port), store)
```

Create `server.py`:
```python
"""Single-command entrypoint for the Alcovia assistant tool HTTP service."""

from __future__ import annotations

import argparse
import os

from alcovia_tools.http_handler import create_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Alcovia assistant tool service.")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--log-path", default="actions_log.jsonl")
    args = parser.parse_args()

    server = create_server(
        host=args.host,
        port=args.port,
        data_dir=args.data_dir,
        log_path=args.log_path,
    )
    print(f"Alcovia tool service listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run full test suite**

Run: `pytest -v`
Expected: All tests across `test_errors.py`, `test_store.py`, `test_auth.py`, `test_read_tools.py`, `test_action_tools.py`, `test_sample_calls.py`, `test_http_api.py`, and `test_privacy_and_auth.py` PASS.

- [ ] **Step 5: Commit**

```powershell
git add alcovia_tools/http_handler.py server.py tests/conftest.py tests/test_sample_calls.py tests/test_http_api.py tests/test_privacy_and_auth.py
git commit -m "feat: add HTTP transport, CLI entrypoint, and end-to-end tests"
```

---

### Task 7: Documentation (`README.md`) & Final Verification

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Write concise <= 1 page `README.md`**

Cover:
1. **Run & Test commands** (`python server.py` -> `http://0.0.0.0:8000`, `pytest -v`).
2. **Data findings & anomalies handled:**
   - `ST011` (`" aarav khanna"`): leading space + lowercase; two Aaravs (`ST003`, `ST011`) under coach `C02`.
   - `ST015`: newly joined (`2026-12-14`), no roadmap in `roadmaps.json` -> `not_found`.
   - `sessions.json`: duplicate `S057`; mixed `Z` (`S007`, `S008`) and `+05:30` offsets; `S006` past-dated with stale `status: "scheduled"`; `S007` only 1.5h from `meta.now` (< 12h reschedule notice); `S010` prompt injection and `S012` confidential family note inside `internal_note` (never returned); `S068` pre-existing during winter break.
   - `progress_logs.json`: lowercase `st003` in `L010`; `DD/MM/YYYY` dates (`L006`, `L023`, `L042`); `L057` notes `ST002` prototype pending despite `roadmaps.json` showing `done` (sources kept separate, not fabricated).
   - `faqs.json`: `F017` supersedes `F002` (12h notice, 3/month) and `F018` supersedes `F003` (14-day pro-rata refund); `F020`/`F021` `audience: "internal"` restricted to `coach`.
3. **Assumptions & design decisions:**
   - RPC HTTP `200` for valid tool calls (including structured tool errors), `400` for malformed JSON, `404` for unknown routes/tools.
   - Centralized auth in `alcovia_tools/auth.py` with `forbidden` returned on unauthorized or cross-user IDs to prevent enumeration.
   - `search_faqs` applies a minimum relevance threshold so unrelated queries return `[]` instead of guessing.
   - `reschedule_session` rejects date-only `new_datetime` with `needs_clarification` and enforces 12h notice, 3/month cap, winter break blackout (`2026-12-30` to `2027-01-03`), and student/mentor overlap checks.

- [ ] **Step 2: Smoke-test the live server command and run full `pytest -v`**

Run:
```powershell
pytest -v
```
And verify `python server.py --port 8011` starts cleanly, responds to `GET http://127.0.0.1:8011/tools`, and terminates cleanly.

- [ ] **Step 3: Commit**

```powershell
git add README.md
git commit -m "docs: add concise README with run instructions, data findings, and assumptions"
```

---

## Self-Review Against Spec
1. **Spec coverage:** All 8 tools, `GET /tools`, `POST /reset`, `actions_log.jsonl`, `meta.json` `now`, `sample_calls.json`, privacy rules, no-guessing rule, messy-data normalization, single-command start, tests, and <= 1 page README are covered across Tasks 1–7.
2. **Placeholder scan:** No `TBD`, `TODO`, or omitted code blocks; every test and module has concrete code.
3. **Type consistency:** `DataStore`, `parse_iso_datetime`, `parse_iso_date`, `Caller`, `resolve_caller`, `authorize_student`, `ToolError`, `execute_tool`, `get_tool_definitions`, and `create_server` signatures match across all tasks.
