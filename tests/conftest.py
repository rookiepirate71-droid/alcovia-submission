"""Shared pytest fixtures and helpers for the Alcovia tool-layer tests.

Every test gets a brand-new FastAPI app instance backed by the original
read-only fixtures and a temporary action log, so tests are isolated and can
never touch ``data/`` or the repo-level ``actions_log.jsonl``.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"

ERROR_CODES = frozenset({"forbidden", "not_found", "invalid_request", "needs_clarification"})

# Keys and values that must never leave the service in a tool response.
FORBIDDEN_RESPONSE_KEYS = frozenset(
    {
        "phone",
        "email",
        "parent_ids",
        "joined_on",
        "logged_by",
        "mentor_id",
        "internal_note",
        "summary_for_family",
        "audience",
        "category",
    }
)

PII_MARKERS = (
    "+91-90000-",
    "@example.com",
    "internal_note",
    "logged_by",
    "summary_for_family",
    "parent_ids",
    "joined_on",
)


def load_json(name: str) -> Any:
    """Load one fixture file from the repo's ``data/`` directory."""
    filename = name if name.endswith(".json") else f"{name}.json"
    return json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))


class _Unset:
    pass


UNSET = _Unset()


def call(
    client: TestClient,
    tool: str,
    caller_id: Any = "ST001",
    role: Any = "teen",
    args: Any = UNSET,
    **extra_top_level: Any,
):
    """POST /tools/<tool> with a JSON envelope.

    Passing ``args`` explicitly (even as ``None``) includes the key; omitting
    it leaves the key out of the envelope, which is useful for contract tests.
    """
    body: dict[str, Any] = {"caller_id": caller_id, "role": role}
    if args is not UNSET:
        body["args"] = args
    body.update(extra_top_level)
    return client.post(f"/tools/{tool}", json=body)


def post_raw(client: TestClient, tool: str, content: bytes | str, content_type: str = "application/json"):
    if isinstance(content, str):
        content = content.encode("utf-8")
    return client.post(
        f"/tools/{tool}",
        content=content,
        headers={"content-type": content_type},
    )


def assert_envelope(resp, *, status: int = 200) -> dict[str, Any]:
    """Assert the response is a well-formed tool envelope and return its JSON."""
    assert resp.status_code == status, f"HTTP {resp.status_code}: {resp.text!r}"
    body = resp.json()
    assert isinstance(body, dict), body
    assert "detail" not in body, f"framework detail leaked: {body!r}"
    assert "ok" in body and isinstance(body["ok"], bool), body
    if body["ok"]:
        assert set(body) == {"ok", "data"}, body
        assert isinstance(body["data"], dict), body
    else:
        assert set(body) == {"ok", "error"}, body
        error = body["error"]
        assert isinstance(error, dict), body
        assert set(error) == {"code", "message"}, body
        assert error["code"] in ERROR_CODES, error
        assert isinstance(error["message"], str) and error["message"].strip(), error
        assert "detail" not in error, error
    return body


def assert_ok(resp) -> dict[str, Any]:
    body = assert_envelope(resp)
    assert body["ok"] is True, body
    return body["data"]


def assert_error(
    resp,
    code: str | None = None,
    *,
    contains: str | list[str] | None = None,
    not_contains: str | list[str] | None = None,
) -> dict[str, Any]:
    body = assert_envelope(resp)
    assert body["ok"] is False, body
    error = body["error"]
    if code is not None:
        assert error["code"] == code, error
    message = error["message"]
    if contains is not None:
        needles = [contains] if isinstance(contains, str) else contains
        lower = message.casefold()
        for needle in needles:
            assert needle.casefold() in lower, f"{needle!r} not in {message!r}"
    if not_contains is not None:
        needles = [not_contains] if isinstance(not_contains, str) else not_contains
        lower = message.casefold()
        for needle in needles:
            assert needle.casefold() not in lower, f"{needle!r} leaked in {message!r}"
    return error


def assert_forbidden(resp, **kwargs) -> dict[str, Any]:
    return assert_error(resp, "forbidden", **kwargs)


def read_log(log_path: Path) -> list[dict[str, Any]]:
    """Parse actions_log.jsonl; a missing or empty file yields []."""
    if not log_path.exists():
        return []
    text = log_path.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if line.strip()]
    return [json.loads(line) for line in lines]


def assert_no_sensitive_content(resp) -> None:
    """No protected keys or raw PII strings anywhere in a response."""
    body = assert_envelope(resp)
    serialized = json.dumps(body, ensure_ascii=False)
    for marker in PII_MARKERS:
        assert marker not in serialized, f"leaked {marker!r}: {serialized[:500]}"
    stack = [body]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                assert key not in FORBIDDEN_RESPONSE_KEYS, f"leaked key {key!r}: {serialized[:500]}"
                stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)


@pytest.fixture
def data_dir() -> Path:
    return DATA_DIR


@pytest.fixture
def log_path(tmp_path: Path) -> Path:
    return tmp_path / "actions_log.jsonl"


@pytest.fixture
def app(data_dir: Path, log_path: Path):
    return create_app(data_dir=data_dir, log_path=log_path)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
