"""Action tools: reschedule_session, escalate_to_coach, log_feedback.

Every handler runs validation, policy checks, mutation and audit logging inside
one ``with store.lock:`` block. If any check fails, nothing is changed, no
counter is consumed and no log line is written.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any

from .auth import (
    CallerContext,
    authorize_session,
    authorize_student,
    has_control_chars,
    has_disallowed_multiline_control_chars,
    project_session,
    validate_allowed_args,
)
from .errors import ErrorCode, ToolError
from .store import StateStore, parse_iso_to_ist

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|z|[+-]\d{2}:?\d{2})?$"
)

# Policy values, all taken from the current (superseding) FAQ entries:
# F017: at least 12 hours' notice; at most 3 reschedules per student per month.
# F016: no sessions from 30 December to 3 January (IST).
MIN_NOTICE = timedelta(hours=12)
MAX_RESCHEDULES_PER_MONTH = 3


def _is_winter_break(d) -> bool:
    return (d.month == 12 and d.day >= 30) or (d.month == 1 and d.day <= 3)


def _parse_new_datetime(raw: Any, store: StateStore) -> datetime | None:
    """Validate ``new_datetime`` syntax.

    Returns an IST ``datetime`` for a valid ISO-8601 datetime, returns ``None``
    when ``raw`` is a valid calendar date missing a time of day (so caller can
    check target-independent preconditions before asking for clarification), or
    raises ``ToolError(INVALID_REQUEST)`` for malformed/out-of-range inputs.
    """
    if not isinstance(raw, str) or not raw.strip() or has_control_chars(raw):
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Argument 'new_datetime' must be a valid ISO-8601 datetime string with time "
            "and timezone, for example '2026-12-28T17:30:00+05:30'.",
        )
    text = raw.strip()
    if _DATE_ONLY_RE.match(text):
        try:
            date.fromisoformat(text)
        except ValueError:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "Argument 'new_datetime' is not a valid calendar date.",
            ) from None
        return None
    if not _ISO_DATETIME_RE.match(text):
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Argument 'new_datetime' must be a valid ISO-8601 datetime string with time "
            "and timezone, for example '2026-12-28T17:30:00+05:30'.",
        )
    try:
        return parse_iso_to_ist(text, store.tz)
    except (ValueError, OverflowError):
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            "Argument 'new_datetime' must be a valid ISO-8601 datetime string with time "
            "and timezone, for example '2026-12-28T17:30:00+05:30'.",
        ) from None


def handle_reschedule_session(ctx: CallerContext, args: dict[str, Any], store: StateStore) -> dict[str, Any]:
    with store.lock:
        # Authorization first: unauthorized callers cannot probe validity/status.
        session = authorize_session(ctx, args, store)
        validate_allowed_args(args, frozenset({"session_id", "new_datetime"}))
        new_start_ist = _parse_new_datetime(args.get("new_datetime"), store)

        student = store.students[session["student_id"]]

        # 1. Paused students cannot have sessions rescheduled.
        if student["status"] != "active":
            raise ToolError(
                ErrorCode.INVALID_REQUEST, "Cannot reschedule sessions for a paused student."
            )

        # 2. Only scheduled sessions can be rescheduled.
        if session["status"] != "scheduled":
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                f"Only scheduled sessions can be rescheduled; this session is {session['status']}.",
            )

        # 3. The original session must still be ahead of us.
        if session["start_dt"] <= store.now:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "Cannot reschedule a session that has already started or passed.",
            )

        # 4. The original session needs at least 12 hours' notice.
        if session["start_dt"] - store.now < MIN_NOTICE:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "Sessions require at least 12 hours' notice to reschedule.",
            )

        # Only ask for a time of day once we know the session itself can move.
        if new_start_ist is None:
            raise ToolError(
                ErrorCode.NEEDS_CLARIFICATION,
                "The requested date is missing a time of day. Please provide a full ISO-8601 "
                "datetime with time and timezone (for example, '2026-12-28T17:30:00+05:30').",
            )

        # 5. Moving a session to the time it already has is not an action.
        if new_start_ist == session["start_dt"]:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "This session is already scheduled at the requested time.",
            )

        # 6. The new time must be in the future.
        if new_start_ist <= store.now:
            raise ToolError(ErrorCode.INVALID_REQUEST, "New session time must be in the future.")

        # 7. The new time also respects the 12-hour notice window.
        if new_start_ist - store.now < MIN_NOTICE:
            raise ToolError(
                ErrorCode.INVALID_REQUEST, "New session time must be at least 12 hours from now."
            )

        # 8. Winter break blackout (30 December - 3 January IST, inclusive).
        try:
            new_end_ist = new_start_ist + timedelta(minutes=session["duration_min"])
        except OverflowError:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "Argument 'new_datetime' is out of supported date range.",
            ) from None
        last_moment = (
            new_end_ist - timedelta(microseconds=1)
            if session["duration_min"] > 0
            else new_start_ist
        )
        if _is_winter_break(new_start_ist.date()) or _is_winter_break(last_moment.date()):
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "No sessions can be scheduled during the winter break (30 December to 3 January IST).",
            )

        # 9. Monthly reschedule cap, per student, counted in the current month.
        month_key = (session["student_id"], store.now.strftime("%Y-%m"))
        if store.reschedule_counts.get(month_key, 0) >= MAX_RESCHEDULES_PER_MONTH:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "This student has reached the maximum of 3 reschedules for this month.",
            )

        # 10. The student cannot be double-booked.
        for other in store.sessions.values():
            if other["session_id"] == session["session_id"]:
                continue
            if other["student_id"] != session["student_id"] or other["status"] != "scheduled":
                continue
            other_end = other["start_dt"] + timedelta(minutes=other["duration_min"])
            if new_start_ist < other_end and other["start_dt"] < new_end_ist:
                raise ToolError(
                    ErrorCode.INVALID_REQUEST,
                    "The student already has another session scheduled during the requested time.",
                )

        # 11. The mentor cannot be double-booked. The message is deliberately
        #     privacy-safe: it never names the other student or session.
        for other in store.sessions.values():
            if other["session_id"] == session["session_id"]:
                continue
            if other["mentor_id"] != session["mentor_id"] or other["status"] != "scheduled":
                continue
            other_end = other["start_dt"] + timedelta(minutes=other["duration_min"])
            if new_start_ist < other_end and other["start_dt"] < new_end_ist:
                raise ToolError(
                    ErrorCode.INVALID_REQUEST,
                    f"Mentor {session['mentor_name']} is not available at the requested time. "
                    "Please choose another time slot.",
                )

        # Commit atomically: if the audit write fails, roll the state back too.
        previous_start = session["start"]
        previous_dt = session["start_dt"]
        previous_count = store.reschedule_counts.get(month_key, 0)
        session["start_dt"] = new_start_ist
        session["start"] = new_start_ist.isoformat()
        store.reschedule_counts[month_key] = previous_count + 1
        try:
            store.append_action_log(
                {
                    "timestamp": store.now.isoformat(),
                    "tool": "reschedule_session",
                    "caller_id": ctx.caller_id,
                    "role": ctx.role,
                    "student_id": session["student_id"],
                    "session_id": session["session_id"],
                    "previous_start": previous_start,
                    "new_start": session["start"],
                }
            )
        except Exception:
            session["start_dt"] = previous_dt
            session["start"] = previous_start
            if previous_count == 0:
                store.reschedule_counts.pop(month_key, None)
            else:
                store.reschedule_counts[month_key] = previous_count
            raise
        return {"session": project_session(session)}


def _is_utf8_text(value: str) -> bool:
    try:
        value.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def _validate_short_text(value: Any, field: str, max_len: int) -> str:
    if not isinstance(value, str) or not value.strip() or has_control_chars(value) or not _is_utf8_text(value):
        raise ToolError(
            ErrorCode.INVALID_REQUEST, f"Argument '{field}' must be a non-empty single-line string."
        )
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ToolError(
            ErrorCode.INVALID_REQUEST, f"Argument '{field}' must be at most {max_len} characters."
        )
    return cleaned


def _validate_multiline_text(value: Any, field: str, max_len: int) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or has_disallowed_multiline_control_chars(value)
        or not _is_utf8_text(value)
    ):
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            f"Argument '{field}' must be a non-empty string without NUL or control characters.",
        )
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ToolError(
            ErrorCode.INVALID_REQUEST, f"Argument '{field}' must be at most {max_len} characters."
        )
    return cleaned


def handle_escalate_to_coach(ctx: CallerContext, args: dict[str, Any], store: StateStore) -> dict[str, Any]:
    with store.lock:
        student_id = authorize_student(ctx, args, store)
        validate_allowed_args(args, frozenset({"student_id", "reason", "summary"}))
        reason = _validate_short_text(args.get("reason"), "reason", 200)
        summary = _validate_multiline_text(args.get("summary"), "summary", 5000)

        coach_id = store.students[student_id]["coach_id"]
        # Reserve the next id, but only commit the counter after the log write
        # succeeds so a failed call never consumes an id.
        task_id = f"T-{store.task_counter + 1:04d}"
        task = {
            "task_id": task_id,
            "student_id": student_id,
            "coach_id": coach_id,
            "reason": reason,
        }
        store.append_action_log(
            {
                "timestamp": store.now.isoformat(),
                "tool": "escalate_to_coach",
                "caller_id": ctx.caller_id,
                "role": ctx.role,
                "student_id": student_id,
                "coach_id": coach_id,
                "task_id": task_id,
                "reason": reason,
                "summary": summary,
            }
        )
        store.task_counter += 1
        return {"task": task}


def handle_log_feedback(ctx: CallerContext, args: dict[str, Any], store: StateStore) -> dict[str, Any]:
    with store.lock:
        student_id = authorize_student(ctx, args, store)
        validate_allowed_args(args, frozenset({"student_id", "text"}))
        text = _validate_multiline_text(args.get("text"), "text", 5000)

        feedback_id = f"FB-{store.feedback_counter + 1:04d}"
        feedback = {"feedback_id": feedback_id, "student_id": student_id}
        store.append_action_log(
            {
                "timestamp": store.now.isoformat(),
                "tool": "log_feedback",
                "caller_id": ctx.caller_id,
                "role": ctx.role,
                "student_id": student_id,
                "feedback_id": feedback_id,
                "text": text,
            }
        )
        store.feedback_counter += 1
        return {"feedback": feedback}
