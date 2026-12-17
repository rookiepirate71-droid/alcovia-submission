"""Caller authentication, authorization (closed student scopes) and projection.

Two rules drive this module:

* Zero existence oracle. A caller learns nothing about whether a student or
  session they cannot access exists: unauthorized and non-existent targets get
  the same ``forbidden`` response and message.
* Allow-list projection. Handlers never return fixture dicts directly; every
  response is rebuilt through a projector that copies only the documented keys.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .errors import ErrorCode, ToolError
from .store import StateStore

VALID_ROLES: frozenset[str] = frozenset({"teen", "parent", "coach"})

_FORBIDDEN_ROLE_MESSAGE = "Caller is not authorized for the specified role."
_FORBIDDEN_STUDENT_MESSAGE = "You are not authorized to access this student."
_FORBIDDEN_SESSION_MESSAGE = "You are not authorized to access this session."


def has_control_chars(value: str) -> bool:
    """True if ``value`` contains any ASCII control character (including \\n)."""
    return any(ord(c) < 32 or ord(c) == 127 for c in value)


def has_disallowed_multiline_control_chars(value: str) -> bool:
    """For free-text fields: NUL and control chars are rejected, except \\n \\r \\t."""
    for c in value:
        if c in ("\n", "\r", "\t"):
            continue
        if ord(c) < 32 or ord(c) == 127:
            return True
    return False


@dataclass(frozen=True)
class CallerContext:
    caller_id: str
    role: str
    allowed_student_ids: frozenset[str]
    allowed_session_ids: frozenset[str]
    allowed_faq_audiences: frozenset[str]


def authenticate_caller(raw_caller_id: Any, raw_role: Any, store: StateStore) -> CallerContext:
    # Stage 1: envelope syntax -> invalid_request
    if not isinstance(raw_caller_id, str) or not raw_caller_id.strip() or has_control_chars(raw_caller_id):
        raise ToolError(ErrorCode.INVALID_REQUEST, "Field 'caller_id' must be a non-empty string.")
    if not isinstance(raw_role, str) or has_control_chars(raw_role):
        raise ToolError(ErrorCode.INVALID_REQUEST, "Field 'role' must be one of: teen, parent, coach.")
    norm_role = raw_role.strip().lower()
    if norm_role not in VALID_ROLES:
        raise ToolError(ErrorCode.INVALID_REQUEST, "Field 'role' must be one of: teen, parent, coach.")
    norm_id = raw_caller_id.strip().upper()

    # Stage 2: role-matched lookup -> forbidden (identical message for every miss)
    if norm_role == "teen":
        if norm_id not in store.students:
            raise ToolError(ErrorCode.FORBIDDEN, _FORBIDDEN_ROLE_MESSAGE)
        allowed_students = frozenset({norm_id})
    elif norm_role == "parent":
        if norm_id not in store.parents:
            raise ToolError(ErrorCode.FORBIDDEN, _FORBIDDEN_ROLE_MESSAGE)
        allowed_students = frozenset(
            s for s in store.parents[norm_id]["student_ids"] if s in store.students
        )
    else:
        if norm_id not in store.coaches:
            raise ToolError(ErrorCode.FORBIDDEN, _FORBIDDEN_ROLE_MESSAGE)
        allowed_students = frozenset(
            s for s in store.coaches[norm_id]["student_ids"] if s in store.students
        )

    # Stage 3: scope derivation
    allowed_sessions = frozenset(
        sid for sid, sess in store.sessions.items() if sess["student_id"] in allowed_students
    )
    allowed_audiences = (
        frozenset({"all", "internal"}) if norm_role == "coach" else frozenset({"all"})
    )
    return CallerContext(
        caller_id=norm_id,
        role=norm_role,
        allowed_student_ids=allowed_students,
        allowed_session_ids=allowed_sessions,
        allowed_faq_audiences=allowed_audiences,
    )


def _matches_student_name(student_name: str, needle: str) -> bool:
    """Match an exact full name or exact whitespace-delimited name token.

    Avoids matching arbitrary substrings such as single letters ("a", "k") or
    word fragments ("me", "al") on single-student reads and mutating actions.
    """
    full = student_name.casefold()
    return needle == full or needle in full.split()


def authorize_student(ctx: CallerContext, args: dict[str, Any], store: StateStore) -> str:
    """Resolve ``args['student_id']`` to an authorized canonical id, or refuse.

    Runs before secondary argument validation and before any sub-resource
    existence check, so probes cannot use error differences as an oracle.
    An exact full, first, or last name is accepted only when it matches
    exactly one of the caller's own students; several matches yield
    ``needs_clarification``.
    """
    raw = args.get("student_id")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if len(ctx.allowed_student_ids) > 1:
            options = [
                f"{sid} ({store.students[sid]['name']})"
                for sid in sorted(ctx.allowed_student_ids)
            ]
            raise ToolError(
                ErrorCode.NEEDS_CLARIFICATION,
                "Multiple students are accessible to your account: "
                f"{', '.join(options)}. Please specify student_id.",
            )
        raise ToolError(ErrorCode.INVALID_REQUEST, "Missing required argument 'student_id'.")
    if not isinstance(raw, str) or has_control_chars(raw):
        raise ToolError(ErrorCode.INVALID_REQUEST, "Argument 'student_id' must be a valid string.")

    norm_sid = raw.strip().upper()
    if norm_sid in ctx.allowed_student_ids:
        return norm_sid

    needle = " ".join(raw.strip().casefold().split())
    name_matches = [
        sid
        for sid in sorted(ctx.allowed_student_ids)
        if needle and _matches_student_name(store.students[sid]["name"], needle)
    ]
    if len(name_matches) > 1:
        options = [f"{sid} ({store.students[sid]['name']})" for sid in name_matches]
        raise ToolError(
            ErrorCode.NEEDS_CLARIFICATION,
            "The student reference is ambiguous across multiple students on your account: "
            f"{', '.join(options)}. Please specify the exact student_id.",
        )
    if len(name_matches) == 1:
        return name_matches[0]
    raise ToolError(ErrorCode.FORBIDDEN, _FORBIDDEN_STUDENT_MESSAGE)


def authorize_session(ctx: CallerContext, args: dict[str, Any], store: StateStore) -> dict[str, Any]:
    raw = args.get("session_id")
    if not isinstance(raw, str) or not raw.strip() or has_control_chars(raw):
        raise ToolError(
            ErrorCode.INVALID_REQUEST, "Missing or invalid required argument 'session_id'."
        )
    norm_sess_id = raw.strip().upper()
    if norm_sess_id not in ctx.allowed_session_ids:
        raise ToolError(ErrorCode.FORBIDDEN, _FORBIDDEN_SESSION_MESSAGE)
    return store.sessions[norm_sess_id]


def validate_allowed_args(args: dict[str, Any], allowed_keys: frozenset[str]) -> None:
    extra = set(args) - set(allowed_keys)
    if extra:
        raise ToolError(
            ErrorCode.INVALID_REQUEST,
            f"Unexpected argument(s): {', '.join(sorted(extra))}.",
        )


# --------------------------------------------------------------------------
# Strict allow-list projectors (sample_calls.json shapes)
# --------------------------------------------------------------------------

def project_student(student: dict[str, Any]) -> dict[str, Any]:
    return {
        "student_id": student["student_id"],
        "name": student["name"],
        "grade": student["grade"],
        "coach_id": student["coach_id"],
        "status": student["status"],
    }


def project_roadmap(roadmap: dict[str, Any]) -> dict[str, Any]:
    return {
        "student_id": roadmap["student_id"],
        "updated_at": roadmap["updated_at"],
        "goals": [
            {
                "goal_id": goal["goal_id"],
                "title": goal["title"],
                "milestones": [
                    {
                        "milestone_id": m["milestone_id"],
                        "title": m["title"],
                        "status": m["status"],
                        "due_date": m["due_date"],
                    }
                    for m in goal.get("milestones", [])
                ],
            }
            for goal in roadmap.get("goals", [])
        ],
    }


def project_session(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_id": session["session_id"],
        "student_id": session["student_id"],
        "type": session["type"],
        "mentor_name": session["mentor_name"],
        "start": session["start"],
        "duration_min": session["duration_min"],
        "status": session["status"],
        "summary": session["summary_for_family"],
    }


def project_progress_entry(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "log_id": entry["log_id"],
        "student_id": entry["student_id"],
        "date": entry["date"],
        "text": entry["text"],
    }


def project_faq(faq: dict[str, Any]) -> dict[str, Any]:
    return {
        "faq_id": faq["faq_id"],
        "question": faq["question"],
        "answer": faq["answer"],
        "updated_at": faq["updated_at"],
    }
