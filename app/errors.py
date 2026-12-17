"""Error taxonomy and response envelopes for the Alcovia tool layer.

Every tool response is one of two shapes:

    {"ok": true,  "data": {...}}
    {"ok": false, "error": {"code": "...", "message": "..."}}

``error.code`` is a closed set of four values. Nothing else is ever emitted.
"""
from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    INVALID_REQUEST = "invalid_request"
    NEEDS_CLARIFICATION = "needs_clarification"


class ToolError(Exception):
    """A refusal the model is expected to read and act on."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = ErrorCode(code)
        self.message = message


def ok_response(data: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "data": data}


def error_response(code: ErrorCode, message: str) -> dict[str, Any]:
    # Messages can quote caller-supplied text (e.g. unknown argument names).
    # Replace any unpaired surrogate so the response is always valid UTF-8 JSON.
    safe_message = message.encode("utf-8", errors="replace").decode("utf-8")
    return {"ok": False, "error": {"code": str(code), "message": safe_message}}
