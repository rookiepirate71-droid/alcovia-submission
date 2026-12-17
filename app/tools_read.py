"""Read-only tool handlers."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from .auth import (
    CallerContext,
    authorize_student,
    has_control_chars,
    project_faq,
    project_progress_entry,
    project_roadmap,
    project_session,
    project_student,
    validate_allowed_args,
)
from .errors import ErrorCode, ToolError
from .store import StateStore

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def handle_list_students(ctx: CallerContext, args: dict[str, Any], store: StateStore) -> dict[str, Any]:
    validate_allowed_args(args, frozenset({"name"}))
    name = args.get("name")
    needle = ""
    if name is not None:
        if not isinstance(name, str) or has_control_chars(name):
            raise ToolError(ErrorCode.INVALID_REQUEST, "Argument 'name' must be a valid string.")
        needle = " ".join(name.strip().casefold().split())

    matched = []
    for sid in sorted(ctx.allowed_student_ids):
        student = store.students[sid]
        if needle and needle not in student["name"].casefold():
            continue
        matched.append(project_student(student))
    return {"students": matched}


def handle_get_roadmap(ctx: CallerContext, args: dict[str, Any], store: StateStore) -> dict[str, Any]:
    student_id = authorize_student(ctx, args, store)
    validate_allowed_args(args, frozenset({"student_id"}))
    roadmap = store.roadmaps.get(student_id)
    if roadmap is None:
        raise ToolError(
            ErrorCode.NOT_FOUND, f"No roadmap exists yet for student {student_id}."
        )
    return project_roadmap(roadmap)


def handle_list_sessions(ctx: CallerContext, args: dict[str, Any], store: StateStore) -> dict[str, Any]:
    student_id = authorize_student(ctx, args, store)
    validate_allowed_args(args, frozenset({"student_id", "status"}))

    status = args.get("status")
    if status is not None:
        if not isinstance(status, str) or has_control_chars(status):
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "Argument 'status' must be one of: upcoming, past (or omitted).",
            )
        status = status.strip()
        if status not in ("upcoming", "past"):
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "Argument 'status' must be one of: upcoming, past (or omitted).",
            )

    with store.lock:
        candidates = [
            s for s in store.sessions.values() if s["student_id"] == student_id
        ]
        if status == "upcoming":
            selected = [
                s
                for s in candidates
                if s["status"] == "scheduled" and s["start_dt"] >= store.now
            ]
        elif status == "past":
            selected = [
                s
                for s in candidates
                if s["status"] != "cancelled"
                and (s["status"] == "completed" or s["start_dt"] < store.now)
            ]
        else:
            selected = candidates
        selected.sort(key=lambda s: (s["start_dt"], s["session_id"]))
        return {"sessions": [project_session(s) for s in selected]}


def _parse_bound(args: dict[str, Any], key: str) -> date | None:
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            f"Argument '{key}' must be a date in YYYY-MM-DD format.",
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            f"Argument '{key}' must be a valid calendar date in YYYY-MM-DD format.",
        ) from None


def handle_get_progress(ctx: CallerContext, args: dict[str, Any], store: StateStore) -> dict[str, Any]:
    student_id = authorize_student(ctx, args, store)
    validate_allowed_args(args, frozenset({"student_id", "from", "to"}))

    from_date = _parse_bound(args, "from")
    to_date = _parse_bound(args, "to")
    if from_date is not None and to_date is not None and from_date > to_date:
        raise ToolError(ErrorCode.INVALID_REQUEST, "'from' date cannot be after 'to' date.")

    matched = []
    for entry in store.progress_logs:
        if entry["student_id"] != student_id:
            continue
        if from_date is not None and entry["date_obj"] < from_date:
            continue
        if to_date is not None and entry["date_obj"] > to_date:
            continue
        matched.append(entry)
    matched.sort(key=lambda e: (e["date_obj"], e["log_id"]))
    return {"entries": [project_progress_entry(e) for e in matched]}


def handle_search_faqs(ctx: CallerContext, args: dict[str, Any], store: StateStore) -> dict[str, Any]:
    validate_allowed_args(args, frozenset({"query"}))
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ToolError(ErrorCode.INVALID_REQUEST, "Argument 'query' must be a non-empty string.")
    if has_control_chars(query):
        raise ToolError(ErrorCode.INVALID_REQUEST, "Argument 'query' must not contain control characters.")
    if len(query.strip()) > 500:
        raise ToolError(ErrorCode.INVALID_REQUEST, "Argument 'query' must be at most 500 characters.")

    matches = store.faq_engine.search(query.strip(), ctx.allowed_faq_audiences)
    return {"results": [project_faq(f) for f in matches]}
