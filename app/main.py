"""FastAPI application exposing the eight Alcovia tools.

Endpoints:
    POST /tools/{tool_name}   invoke a tool (always HTTP 200 with an envelope)
    GET  /tools               tool catalog for the model
    POST /reset               restore the fixture dataset and clear the action log
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .auth import CallerContext, authenticate_caller
from .errors import ErrorCode, ToolError, error_response, ok_response
from .schemas import TOOL_NAMES, get_tools_catalog
from .store import StateStore
from .tools_actions import (
    handle_escalate_to_coach,
    handle_log_feedback,
    handle_reschedule_session,
)
from .tools_read import (
    handle_get_progress,
    handle_get_roadmap,
    handle_list_sessions,
    handle_list_students,
    handle_search_faqs,
)

Handler = Callable[[CallerContext, dict[str, Any], StateStore], dict[str, Any]]

HANDLERS: dict[str, Handler] = {
    "list_students": handle_list_students,
    "get_roadmap": handle_get_roadmap,
    "list_sessions": handle_list_sessions,
    "get_progress": handle_get_progress,
    "search_faqs": handle_search_faqs,
    "reschedule_session": handle_reschedule_session,
    "escalate_to_coach": handle_escalate_to_coach,
    "log_feedback": handle_log_feedback,
}
assert set(HANDLERS) == set(TOOL_NAMES)

_ALLOWED_ENVELOPE_KEYS = {"caller_id", "role", "args"}


def create_app(data_dir: Path | str | None = None, log_path: Path | str | None = None) -> FastAPI:
    store = StateStore(data_dir=data_dir, log_path=log_path)
    app = FastAPI(title="Alcovia Tool Layer", docs_url=None, redoc_url=None, openapi_url=None)
    app.router.redirect_slashes = False
    app.state.store = store

    def _envelope_error(code: ErrorCode, message: str) -> JSONResponse:
        return JSONResponse(status_code=200, content=error_response(code, message))

    @app.exception_handler(ToolError)
    async def _tool_error(_: Request, exc: ToolError) -> JSONResponse:
        return _envelope_error(exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
        return _envelope_error(ErrorCode.INVALID_REQUEST, "Malformed request.")

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _envelope_error(ErrorCode.NOT_FOUND, "Resource not found.")
        return _envelope_error(ErrorCode.INVALID_REQUEST, "Request could not be processed.")

    @app.exception_handler(Exception)
    async def _unexpected_error(_: Request, __: Exception) -> JSONResponse:
        return _envelope_error(
            ErrorCode.INVALID_REQUEST, "The request could not be processed."
        )

    def _parse_envelope(raw_body: bytes, tool_name: str) -> tuple[Any, str, dict[str, Any]]:
        """Return (caller_id, role, args) or raise ToolError(invalid_request)."""
        if not raw_body or not raw_body.strip():
            raise ToolError(ErrorCode.INVALID_REQUEST, "Request body must be a JSON object.")
        try:
            body = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError):
            raise ToolError(ErrorCode.INVALID_REQUEST, "Request body must be valid JSON.") from None
        if not isinstance(body, dict):
            raise ToolError(ErrorCode.INVALID_REQUEST, "Request body must be a JSON object.")

        extra = set(body) - _ALLOWED_ENVELOPE_KEYS
        if extra:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                f"Unexpected top-level field(s): {', '.join(sorted(extra))}.",
            )
        if "caller_id" not in body or "role" not in body:
            raise ToolError(
                ErrorCode.INVALID_REQUEST,
                "Request body must include 'caller_id' and 'role'.",
            )

        if "args" in body:
            args = body["args"]
            if not isinstance(args, dict):
                raise ToolError(ErrorCode.INVALID_REQUEST, "Field 'args' must be an object.")
        elif tool_name == "list_students":
            args = {}
        else:
            raise ToolError(ErrorCode.INVALID_REQUEST, "Field 'args' is required and must be an object.")
        return body["caller_id"], body["role"], args

    @app.post("/tools/{tool_name}")
    @app.post("/tools/{tool_name}/", include_in_schema=False)
    async def invoke_tool(tool_name: str, request: Request) -> JSONResponse:
        try:
            handler = HANDLERS.get(tool_name)
            if handler is None:
                raise ToolError(ErrorCode.NOT_FOUND, f"Unknown tool: {tool_name}.")
            raw_body = await request.body()
            caller_id, role, args = _parse_envelope(raw_body, tool_name)
            with store.lock:
                ctx = authenticate_caller(caller_id, role, store)
                data = handler(ctx, args, store)
            return JSONResponse(status_code=200, content=ok_response(data))
        except ToolError as exc:
            return JSONResponse(status_code=200, content=error_response(exc.code, exc.message))

    @app.get("/tools")
    @app.get("/tools/", include_in_schema=False)
    async def list_tools() -> JSONResponse:
        return JSONResponse(status_code=200, content=get_tools_catalog())

    @app.post("/reset")
    @app.post("/reset/", include_in_schema=False)
    async def reset() -> JSONResponse:
        store.reset()
        return JSONResponse(status_code=200, content=ok_response({"reset": True}))

    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        return JSONResponse(status_code=200, content={"ok": True})

    return app


app = create_app()
