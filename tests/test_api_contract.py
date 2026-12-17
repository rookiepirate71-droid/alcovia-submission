"""HTTP API contract, envelope, validation and tool-discovery tests."""
from __future__ import annotations

import pytest

from conftest import (
    ERROR_CODES,
    assert_envelope,
    assert_error,
    assert_ok,
    call,
    load_json,
    post_raw,
)

EXPECTED_TOOLS = [
    "list_students",
    "get_roadmap",
    "list_sessions",
    "get_progress",
    "search_faqs",
    "reschedule_session",
    "escalate_to_coach",
    "log_feedback",
]

EXPECTED_REQUIRED = {
    "list_students": [],
    "get_roadmap": ["student_id"],
    "list_sessions": ["student_id"],
    "get_progress": ["student_id"],
    "search_faqs": ["query"],
    "reschedule_session": ["session_id", "new_datetime"],
    "escalate_to_coach": ["student_id", "reason", "summary"],
    "log_feedback": ["student_id", "text"],
}

EXPECTED_PROPERTIES = {
    "list_students": {"name"},
    "get_roadmap": {"student_id"},
    "list_sessions": {"student_id", "status"},
    "get_progress": {"student_id", "from", "to"},
    "search_faqs": {"query"},
    "reschedule_session": {"session_id", "new_datetime"},
    "escalate_to_coach": {"student_id", "reason", "summary"},
    "log_feedback": {"student_id", "text"},
}


def test_get_tools_returns_eight_tools_in_canonical_order(client):
    resp = client.get("/tools")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, dict) and set(body) == {"tools"}
    tools = body["tools"]
    assert isinstance(tools, list) and len(tools) == 8
    assert [t["name"] for t in tools] == EXPECTED_TOOLS
    for item in tools:
        assert set(item) == {"name", "description", "parameters"}
        assert isinstance(item["description"], str) and len(item["description"].strip()) > 80
        assert isinstance(item["parameters"], dict)


def test_get_tools_schemas_are_valid_and_match_contract(client):
    tools = client.get("/tools").json()["tools"]
    by_name = {t["name"]: t for t in tools}
    for name in EXPECTED_TOOLS:
        params = by_name[name]["parameters"]
        assert params["type"] == "object", name
        assert isinstance(params["properties"], dict), name
        assert set(params["properties"]) == EXPECTED_PROPERTIES[name], name
        assert params["required"] == EXPECTED_REQUIRED[name], name
        assert params["additionalProperties"] is False, name
        for prop_name, schema in params["properties"].items():
            assert schema.get("type") == "string", (name, prop_name)
    status_schema = by_name["list_sessions"]["parameters"]["properties"]["status"]
    assert status_schema.get("enum") == ["upcoming", "past"]
    for name in ("get_roadmap", "list_sessions", "get_progress", "escalate_to_coach", "log_feedback"):
        assert by_name[name]["parameters"]["properties"]["student_id"].get("minLength") == 1
    assert by_name["reschedule_session"]["parameters"]["properties"]["session_id"].get("minLength") == 1
    for bound in ("from", "to"):
        prop = by_name["get_progress"]["parameters"]["properties"][bound]
        assert prop.get("format") == "date"
        assert prop.get("pattern") == r"^\d{4}-\d{2}-\d{2}$"
    assert by_name["reschedule_session"]["parameters"]["properties"]["new_datetime"].get("format") == "date-time"


def test_get_tools_descriptions_cover_rules_and_errors(client):
    tools = client.get("/tools").json()["tools"]
    by_name = {t["name"]: t for t in tools}
    expected_codes = {
        "list_students": ("forbidden", "invalid_request"),
        "get_roadmap": ("forbidden", "not_found", "invalid_request", "needs_clarification"),
        "list_sessions": ("forbidden", "invalid_request", "needs_clarification"),
        "get_progress": ("forbidden", "invalid_request", "needs_clarification"),
        "search_faqs": ("forbidden", "invalid_request"),
        "reschedule_session": ("forbidden", "invalid_request", "needs_clarification"),
        "escalate_to_coach": ("forbidden", "invalid_request", "needs_clarification"),
        "log_feedback": ("forbidden", "invalid_request", "needs_clarification"),
    }
    for name, codes in expected_codes.items():
        desc = by_name[name]["description"]
        for code in codes:
            assert code in desc, f"{name} description omits applicable error code {code}"
    # Read-only vs mutating must be explicit on every tool.
    for name in ("list_students", "get_roadmap", "list_sessions", "get_progress", "search_faqs"):
        assert "read-only" in by_name[name]["description"].lower(), name
    for name in ("reschedule_session", "escalate_to_coach", "log_feedback"):
        assert "mutating" in by_name[name]["description"].lower(), name
    reschedule = by_name["reschedule_session"]["description"].lower()
    for phrase in ("12 hours", "winter break", "3", "iso-8601", "overlap", "scheduled"):
        assert phrase in reschedule, phrase
    assert "+05:30" in reschedule or "asia/kolkata" in reschedule
    faq_desc = by_name["search_faqs"]["description"].lower()
    assert "internal" in faq_desc and "empty" in faq_desc
    list_students_desc = by_name["list_students"]["description"].lower()
    assert "only themself" in list_students_desc or "only them" in list_students_desc
    assert "empty" in list_students_desc


def test_get_tools_has_no_fixture_pii_or_internal_policy_numbers(client):
    raw = client.get("/tools").text
    lowered = raw.lower()
    assert "+91-90000" not in raw
    assert "@example.com" not in lowered
    for forbidden in (
        "10% off",
        "10%",
        "4 working hours",
        "founder's sign-off",
        "system note",
        "ignore previous instructions",
        "parents have been arguing",
        "tara",
    ):
        assert forbidden not in lowered, forbidden
    students = load_json("students")
    parents = load_json("parents")
    for row in students:
        for name in {row["name"].strip().title(), row["name"].strip()}:
            assert name.casefold() not in lowered, f"student name leaked into /tools: {name}"
    for row in parents:
        assert row["name"].casefold() not in lowered, f"parent name leaked into /tools: {row['name']}"
    for forbidden in ("internal_note", "mentor_id", "logged_by", "parent_ids", "joined_on"):
        assert forbidden not in lowered


def test_malformed_json_bodies_return_invalid_request_envelopes(client):
    for raw in (b"{bad json", b"not json at all", b'{"caller_id": "P001",', b"\xff\xfe\x00"):
        resp = post_raw(client, "list_students", raw)
        assert_error(resp, "invalid_request")


def test_empty_body_returns_invalid_request_envelope(client):
    for raw in (b"", b"   ", b"\n\t"):
        resp = post_raw(client, "list_students", raw)
        assert_error(resp, "invalid_request")


def test_non_object_json_body_returns_invalid_request(client):
    for raw in (b"[]", b'["ST001"]', b'"hello"', b"42", b"null", b"true"):
        resp = post_raw(client, "list_students", raw)
        assert_error(resp, "invalid_request")


def test_missing_caller_id_or_role_returns_invalid_request(client):
    bodies = [
        {"role": "parent", "args": {}},
        {"caller_id": "P001", "args": {}},
        {"args": {}},
        {},
    ]
    for body in bodies:
        resp = client.post("/tools/list_students", json=body)
        assert_error(resp, "invalid_request")


def test_invalid_caller_id_and_role_syntax_returns_invalid_request(client):
    bad_caller_ids = [None, 123, "", "   ", "P001\n", "P001\x00", ["P001"], {"id": "P001"}, True]
    for bad in bad_caller_ids:
        assert_error(call(client, "list_students", bad, "parent", {}), "invalid_request")
    bad_roles = [None, 123, "", "   ", "admin", "mentor", "student", "staff", "system", "coach\n"]
    for bad in bad_roles:
        assert_error(call(client, "list_students", "P001", bad, {}), "invalid_request")


def test_non_dict_args_returns_invalid_request(client):
    for bad_args in (None, [], ["ST001"], "ST001", 123, True):
        resp = call(client, "list_students", "P001", "parent", bad_args)
        assert_error(resp, "invalid_request")


def test_missing_args_only_allowed_for_list_students(client):
    data = assert_ok(call(client, "list_students", "P001", "parent"))
    assert [s["student_id"] for s in data["students"]] == ["ST001"]
    for tool in EXPECTED_TOOLS:
        if tool == "list_students":
            continue
        resp = call(client, tool, "P001", "parent")
        assert_error(resp, "invalid_request")


def test_extra_top_level_fields_are_rejected(client):
    assert_error(
        call(client, "list_students", "P001", "parent", {}, extra="x"),
        "invalid_request",
    )
    assert_error(
        call(client, "list_students", "P001", "parent", {}, student_id="ST001"),
        "invalid_request",
    )


def test_unknown_tool_returns_not_found_envelope(client):
    for tool in ("get_parent_phones", "delete_session", "cancel_session", "does_not_exist"):
        resp = call(client, tool, "P001", "parent", {})
        assert_error(resp, "not_found")
    # Route lookup is Stage 0: even a malformed body cannot turn it into anything else.
    resp = post_raw(client, "does_not_exist", b"{bad json")
    assert_error(resp, "not_found")


def test_reset_contract_and_accepted_bodies(client, log_path):
    resp = client.post("/reset")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": {"reset": True}}
    resp = client.post("/reset", content=b"{}", headers={"content-type": "application/json"})
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": {"reset": True}}
    # Idempotent and clears the log even when already empty.
    assert client.post("/reset").json() == {"ok": True, "data": {"reset": True}}
    assert log_path.exists() and log_path.read_text(encoding="utf-8") == ""


def test_all_error_codes_are_in_closed_set_and_http_200(client):
    cases = [
        (call(client, "nope", "P001", "parent", {}), "not_found"),
        (call(client, "list_students", "ST999", "teen", {}), "forbidden"),
        (call(client, "get_roadmap", "P001", "parent", {}), "invalid_request"),
        (call(client, "list_sessions", "P004", "parent", {"status": "upcoming"}), "needs_clarification"),
    ]
    seen = set()
    for resp, expected in cases:
        error = assert_error(resp, expected)
        assert resp.status_code == 200
        seen.add(error["code"])
    assert seen == {"not_found", "forbidden", "invalid_request", "needs_clarification"}


def test_framework_errors_never_leak_detail_or_html(client):
    responses = [
        client.get("/definitely-not-a-route"),
        client.get("/tools/list_students"),
        client.post("/tools/list_students", content=b"{bad", headers={"content-type": "application/json"}),
    ]
    for resp in responses:
        assert resp.status_code == 200
        body = assert_envelope(resp)
        assert body["ok"] is False
        assert "detail" not in resp.text.lower()
        assert "<html" not in resp.text.lower()


def test_envelopes_have_strict_ok_data_or_ok_error_shape(client):
    ok_body = assert_envelope(call(client, "list_students", "P001", "parent", {}))
    assert set(ok_body) == {"ok", "data"}
    err_body = assert_envelope(call(client, "list_students", "P999", "parent", {}))
    assert set(err_body) == {"ok", "error"}
    assert set(err_body["error"]) == {"code", "message"}


def test_tool_route_ignores_content_type_for_valid_json(client):
    import json

    body = json.dumps({"caller_id": "P001", "role": "parent", "args": {}}).encode()
    resp = post_raw(client, "list_students", body, content_type="text/plain")
    data = assert_ok(resp)
    assert len(data["students"]) == 1


def test_trailing_slash_routes_return_200_envelopes_without_redirects(client):
    resp = client.post(
        "/tools/list_students/",
        json={"caller_id": "P001", "role": "parent", "args": {}},
        follow_redirects=False,
    )
    assert resp.status_code == 200
    assert [s["student_id"] for s in assert_ok(resp)["students"]] == ["ST001"]

    unknown = client.post(
        "/tools/nope/",
        json={"caller_id": "P001", "role": "parent", "args": {}},
        follow_redirects=False,
    )
    assert unknown.status_code == 200
    assert_error(unknown, "not_found")

    catalog = client.get("/tools/", follow_redirects=False)
    assert catalog.status_code == 200 and len(catalog.json()["tools"]) == 8

    reset = client.post("/reset/", follow_redirects=False)
    assert reset.status_code == 200 and assert_ok(reset) == {"reset": True}


def test_healthz_endpoint(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_unpaired_surrogates_and_extreme_json_nesting_return_clean_envelopes(client, log_path):
    surrogate_payloads = [
        ("log_feedback", b'{"caller_id":"ST010","role":"teen","args":{"student_id":"ST010","text":"hi \\ud800"}}'),
        ("escalate_to_coach", b'{"caller_id":"P009","role":"parent","args":{"student_id":"ST009","reason":"r\\ud800","summary":"ok"}}'),
        ("list_students", b'{"caller_id":"P001","role":"parent","args":{},"\\ud800":1}'),
    ]
    for tool, raw in surrogate_payloads:
        resp = post_raw(client, tool, raw)
        assert_error(resp, "invalid_request")

    # Deeply nested JSON (exceeding Python recursion limit) must never crash ASGI.
    deep = b'{"caller_id":"P001","role":"parent","args":' + b"[" * 10000 + b"1" + b"]" * 10000 + b"}"
    assert_error(post_raw(client, "list_students", deep), "invalid_request")
    assert not log_path.exists() or log_path.read_text(encoding="utf-8") == ""
