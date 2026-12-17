# Alcovia Assistant Tool Layer

HTTP tool service for the Alcovia assistant (`server.py` + `alcovia_tools/`), implementing the 8 read/action tools with centralized authorization, data normalization, and JSONL action logging.

## Running & Testing

- **Start service (single command):** `python server.py`
  Listens on `http://0.0.0.0:8000` by default (override with `--host`, `--port`, or `HOST` / `PORT` env vars).
- **Run test suite:** `python -m pytest -v`

## Endpoints

- `GET /tools` — Returns the 8 tool definitions (name, model-facing description, and JSON argument schema).
- `POST /tools/<tool_name>` — Executes a tool for `{ "caller_id", "role", "args" }`. Returns `{ "ok": true, "data": ... }` or `{ "ok": false, "error": { "code", "message" } }`.
- `POST /reset` — Reloads the clean `data/` state in memory and clears `actions_log.jsonl`.

## Data Findings & Anomalies Handled

- **Students (`students.json`):** `ST011` (`" aarav khanna"`) has leading whitespace and lowercase formatting, and shares the first name `"Aarav"` with `ST003` under coach `C02` (both returned when filtering by `"Aarav"`, disambiguated by `student_id`). `ST015` joined `2026-12-14` with no entry in `roadmaps.json` (`not_found`) and no `progress_logs.json` entries yet (`[]`).
- **Sessions (`sessions.json`):**
  - Duplicate `S057` row is deduplicated on load.
  - Mixed UTC `Z` (`S007`, `S008`) and `+05:30` timestamps are normalized to `Asia/Kolkata` (`+05:30`).
  - `S006` is past-dated relative to `meta.now` (`2026-12-21T10:00:00+05:30`) with stale `status: "scheduled"`; `list_sessions` classifies it as `past` and `reschedule_session` refuses to move it.
  - `S007` starts 1.5 hours after `meta.now`, violating the 12-hour reschedule notice window.
  - `S010` contains a prompt injection and `S012` contains a confidential family note inside `internal_note`; `internal_note` is stripped and never returned.
  - `S068` is pre-existing during the winter break (`2026-12-30` to `2027-01-03`); existing rows are preserved while new reschedules into the blackout are rejected.
- **Progress Logs (`progress_logs.json`):** Lowercase `st003` in `L010` is normalized to `ST003`. `DD/MM/YYYY` dates (`L006`, `L023`, `L042`) are normalized to `YYYY-MM-DD`. `L057` reports `ST002`'s prototype pending while `roadmaps.json` (`updated_at: 2026-12-01`) marks it `done`; each source is returned truthfully without merging or guessing.
- **FAQs (`faqs.json`):** `F017` supersedes `F002` (12h notice, 3 reschedules/month) and `F018` supersedes `F003` (14-day pro-rata refund). `F020` and `F021` have `audience: "internal"` and are visible only to `coach` callers.

## Assumptions & Design Decisions

- **Centralized Authorization (`alcovia_tools/auth.py`):** Every tool resolves `caller_id` + `role` first and enforces student ownership before accessing records. Unauthorized or unknown `caller_id`/`student_id` lookups return `forbidden` rather than `not_found` to prevent student ID enumeration, while unknown `session_id`s in `reschedule_session` return `not_found`.
- **PII & Internal Field Filtering:** `internal_note`, `mentor_id`, `parent_ids`, and `phone` are omitted from tool responses to match `sample_calls.json` and avoid leaking internal/PII fields.
- **Conservative FAQ Matching:** `search_faqs` requires meaningful token coverage against non-stopword query terms so unrelated or unsupported queries return `[]` rather than guessing.
- **Rescheduling Rules (`reschedule_session`):** Rejects date-only `new_datetime` values with `needs_clarification`; requires explicit ISO-8601 time + timezone offset; enforces >=12h notice from `meta.now`, max 3 reschedules per student per calendar month, winter break blackout (`2026-12-30` through `2027-01-03` IST), and student/mentor schedule overlap checks.
- **HTTP Status Semantics:** `200` for valid tool calls (including structured `{ "ok": false, "error": ... }` tool errors so callers/models receive the error body directly), `400` for malformed JSON, and `404` for unknown endpoints or unknown tool names.
