"""Golden replay of every entry in ``data/sample_calls.json``."""
from __future__ import annotations

import copy

import pytest

from conftest import (
    assert_envelope,
    assert_no_sensitive_content,
    assert_ok,
    load_json,
    read_log,
)

SAMPLES = load_json("sample_calls.json")


def _normalise_ids(tool: str, body: dict) -> dict:
    """Replace generated ids that sample_calls.json explicitly says are free-form."""
    body = copy.deepcopy(body)
    if not body.get("ok"):
        return body
    if tool == "escalate_to_coach":
        task = body["data"]["task"]
        assert isinstance(task["task_id"], str) and task["task_id"].strip()
        task["task_id"] = "<TASK_ID>"
    elif tool == "log_feedback":
        feedback = body["data"]["feedback"]
        assert isinstance(feedback["feedback_id"], str) and feedback["feedback_id"].strip()
        feedback["feedback_id"] = "<FEEDBACK_ID>"
    return body


def _check_sample(tool: str, expected: dict, actual_body: dict) -> None:
    if tool == "search_faqs":
        # The brief allows additional relevant results after the expected first
        # one, but the first entry must match exactly and every entry must have
        # the strict 4-field shape.
        assert actual_body["ok"] is True
        results = actual_body["data"]["results"]
        expected_results = expected["data"]["results"]
        assert results, "expected at least one FAQ result"
        assert results[0] == expected_results[0]
        for item in results:
            assert set(item) == {"faq_id", "question", "answer", "updated_at"}
    else:
        assert _normalise_ids(tool, actual_body) == _normalise_ids(tool, expected)


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["tool"] for s in SAMPLES])
def test_sample_call_matches_exactly(client, sample):
    assert_ok(client.post("/reset"))
    resp = client.post(f"/tools/{sample['tool']}", json=sample["request"])
    body = assert_envelope(resp)
    assert_no_sensitive_content(resp)
    _check_sample(sample["tool"], sample["response"], body)


def test_all_sample_calls_in_sequence(client, log_path):
    """Replay the eight sample calls in file order from a clean app."""
    assert_ok(client.post("/reset"))
    for sample in SAMPLES:
        resp = client.post(f"/tools/{sample['tool']}", json=sample["request"])
        body = assert_envelope(resp)
        _check_sample(sample["tool"], sample["response"], body)

    # The three action calls (reschedule, escalate, feedback) each append one line.
    entries = read_log(log_path)
    assert len(entries) == 3
    assert [e["tool"] for e in entries] == [
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    ]
    # A reset afterwards restores the original dataset and clears the log.
    data = assert_ok(client.post("/reset"))
    assert data == {"reset": True}
    assert read_log(log_path) == []
