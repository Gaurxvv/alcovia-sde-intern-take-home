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
    """Normalize FAQ question text for case- and whitespace-insensitive deduplication."""
    return re.sub(r"\s+", " ", text.strip().lower())


class DataStore:
    """Holds cleaned dataset in memory and persists action tool calls to JSONL."""

    def __init__(
        self,
        data_dir: Path | str = "data",
        log_path: Path | str = "actions_log.jsonl",
    ) -> None:
        """Initialize the store paths, lock, and load normalized dataset state."""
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
        """Read and parse a JSON file from ``self.data_dir``."""
        path = self.data_dir / filename
        return json.loads(path.read_text(encoding="utf-8"))

    def _load_people(
        self,
        filename: str,
        id_field: str,
        list_field: str,
        scalar_id_field: str | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Load and normalize person records (students, parents, or coaches)."""
        result: dict[str, dict[str, Any]] = {}
        for item in self._read_json(filename):
            record_id = item[id_field].strip().upper()
            cleaned = dict(item)
            cleaned[id_field] = record_id
            cleaned["name"] = item["name"].strip()
            cleaned[list_field] = [
                rel_id.strip().upper() for rel_id in item.get(list_field, [])
            ]
            if scalar_id_field is not None:
                cleaned[scalar_id_field] = item[scalar_id_field].strip().upper()
            result[record_id] = cleaned
        return result

    def _load_roadmaps(self) -> dict[str, dict[str, Any]]:
        """Load roadmaps keyed by normalized student ID."""
        roadmaps: dict[str, dict[str, Any]] = {}
        for item in self._read_json("roadmaps.json"):
            sid = item["student_id"].strip().upper()
            roadmaps[sid] = {
                "student_id": sid,
                "updated_at": item["updated_at"],
                "goals": item["goals"],
            }
        return roadmaps

    def _load_sessions(self) -> dict[str, dict[str, Any]]:
        """Load deduplicated sessions with timestamps normalized to IST."""
        sessions: dict[str, dict[str, Any]] = {}
        for item in self._read_json("sessions.json"):
            sess_id = item["session_id"].strip().upper()
            if sess_id in sessions:
                # Keep the first row when duplicate session IDs appear (e.g. S057).
                continue
            start_dt = parse_iso_datetime(item["start"])
            summary_raw = item.get("summary_for_family")
            summary = (
                summary_raw.strip()
                if isinstance(summary_raw, str) and summary_raw.strip()
                else None
            )
            sessions[sess_id] = {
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
        return sessions

    def _load_progress_logs(self) -> list[dict[str, Any]]:
        """Load progress logs with normalized student IDs and ISO dates, sorted chronologically."""
        logs: list[dict[str, Any]] = []
        for item in self._read_json("progress_logs.json"):
            parsed_date = parse_flexible_date(item["date"])
            logs.append(
                {
                    "log_id": item["log_id"].strip().upper(),
                    "student_id": item["student_id"].strip().upper(),
                    "date": parsed_date.isoformat(),
                    "date_obj": parsed_date,
                    "text": item["text"].strip(),
                }
            )
        logs.sort(key=lambda row: (row["date_obj"], row["log_id"]))
        return logs

    def _load_faqs(self) -> list[dict[str, Any]]:
        """Load FAQs, deduplicating by normalized question and keeping latest updated_at."""
        latest_by_question: dict[str, dict[str, Any]] = {}
        for item in self._read_json("faqs.json"):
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
        return sorted(latest_by_question.values(), key=lambda faq: faq["faq_id"])

    def _load_all(self) -> None:
        """Reload and normalize all datasets and reset mutable counters."""
        meta = self._read_json("meta.json")
        self.now = parse_iso_datetime(meta["now"])
        self.students = self._load_people(
            "students.json", "student_id", "parent_ids", scalar_id_field="coach_id"
        )
        self.parents = self._load_people("parents.json", "parent_id", "student_ids")
        self.coaches = self._load_people("coaches.json", "coach_id", "student_ids")
        self.roadmaps = self._load_roadmaps()
        self.sessions = self._load_sessions()
        self.progress_logs = self._load_progress_logs()
        self.faqs = self._load_faqs()
        self.reschedule_counts = {}
        self._task_seq = 0
        self._feedback_seq = 0

    def next_task_id(self) -> str:
        """Return the next sequential task ID (e.g. ``T-0001``)."""
        with self.lock:
            self._task_seq += 1
            return f"T-{self._task_seq:04d}"

    def next_feedback_id(self) -> str:
        """Return the next sequential feedback ID (e.g. ``FB-0001``)."""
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
        """Append an executed action record as a JSON line to ``actions_log.jsonl``."""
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
        """Reload initial clean data from disk, reset counters, and truncate the action log."""
        with self.lock:
            self._load_all()
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self.log_path.write_text("", encoding="utf-8")
