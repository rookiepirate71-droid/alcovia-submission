"""Temporal classification, timezone conversion, sorting and status filtering."""
from __future__ import annotations

from datetime import datetime

from conftest import assert_error, assert_forbidden, assert_ok, call, load_json


def _ids(data):
    return [s["session_id"] for s in data["sessions"]]


def test_s007_utc_0600z_is_1130_ist_and_upcoming(client):
    upcoming = assert_ok(
        call(client, "list_sessions", "P008", "parent", {"student_id": "ST007", "status": "upcoming"})
    )
    assert _ids(upcoming) == ["S007", "S040"]
    s007 = upcoming["sessions"][0]
    assert s007["start"] == "2026-12-21T11:30:00+05:30"
    assert s007["status"] == "scheduled"
    past = assert_ok(
        call(client, "list_sessions", "P008", "parent", {"student_id": "ST007", "status": "past"})
    )
    assert _ids(past) == ["S037", "S038", "S039"]
    assert "S007" not in _ids(past)


def test_s008_utc_timestamp_is_past_and_ist_normalized(client):
    past = assert_ok(
        call(client, "list_sessions", "P010", "parent", {"student_id": "ST010", "status": "past"})
    )
    assert _ids(past) == ["S049", "S050", "S051", "S008"]
    s008 = past["sessions"][-1]
    assert s008["start"] == "2026-12-20T18:00:00+05:30"
    assert s008["status"] == "completed"
    upcoming = assert_ok(
        call(client, "list_sessions", "P010", "parent", {"student_id": "ST010", "status": "upcoming"})
    )
    assert _ids(upcoming) == ["S052"]


def test_s006_is_past_despite_scheduled_status_and_status_is_preserved(client):
    upcoming = assert_ok(
        call(client, "list_sessions", "P002", "parent", {"student_id": "ST002", "status": "upcoming"})
    )
    assert _ids(upcoming) == ["S020"]
    past = assert_ok(
        call(client, "list_sessions", "P002", "parent", {"student_id": "ST002", "status": "past"})
    )
    assert _ids(past) == ["S019", "S006", "S017", "S018"]
    s006 = next(s for s in past["sessions"] if s["session_id"] == "S006")
    assert s006["start"] == "2026-12-15T17:00:00+05:30"
    assert s006["status"] == "scheduled"
    assert s006["summary"] == "Worked on talk structure."
    all_sessions = assert_ok(call(client, "list_sessions", "P002", "parent", {"student_id": "ST002"}))
    assert _ids(all_sessions) == ["S019", "S006", "S017", "S018", "S020"]


def test_s011_null_notes_and_summary_project_cleanly_as_null(client):
    past = assert_ok(
        call(client, "list_sessions", "P009", "parent", {"student_id": "ST009", "status": "past"})
    )
    assert _ids(past) == ["S045", "S046", "S011", "S047"]
    s011 = next(s for s in past["sessions"] if s["session_id"] == "S011")
    assert s011["status"] == "completed"
    assert s011["summary"] is None
    assert "internal_note" not in s011


def test_s009_cancelled_excluded_from_both_filters_but_present_when_omitted(client):
    upcoming = assert_ok(
        call(client, "list_sessions", "P005", "parent", {"student_id": "ST004", "status": "upcoming"})
    )
    assert _ids(upcoming) == ["S028"]
    past = assert_ok(
        call(client, "list_sessions", "P005", "parent", {"student_id": "ST004", "status": "past"})
    )
    assert _ids(past) == ["S025", "S026", "S027"]
    every = assert_ok(call(client, "list_sessions", "P005", "parent", {"student_id": "ST004"}))
    assert _ids(every) == ["S025", "S026", "S027", "S009", "S028"]
    s009 = every["sessions"][3]
    assert s009["status"] == "cancelled"
    assert s009["start"] == "2026-12-23T18:00:00+05:30"


def test_s068_jan_3_is_still_listed_as_upcoming(client):
    upcoming = assert_ok(
        call(client, "list_sessions", "P015", "parent", {"student_id": "ST015", "status": "upcoming"})
    )
    assert _ids(upcoming) == ["S068"]
    assert upcoming["sessions"][0]["start"] == "2027-01-03T18:30:00+05:30"
    past = assert_ok(
        call(client, "list_sessions", "P015", "parent", {"student_id": "ST015", "status": "past"})
    )
    assert past == {"sessions": []}


def test_invalid_status_values_are_rejected(client):
    bad_values = [
        "cancelled",
        "completed",
        "scheduled",
        "future",
        "all",
        "",
        "Upcoming",
        "PAST",
        123,
        True,
        [],
        {},
    ]
    for bad in bad_values:
        assert_error(
            call(client, "list_sessions", "ST001", "teen", {"student_id": "ST001", "status": bad}),
            "invalid_request",
        )
    assert_error(
        call(client, "list_sessions", "ST001", "teen", {"student_id": "ST001", "status": "upcoming", "extra": 1}),
        "invalid_request",
    )


def test_status_omitted_and_null_both_return_all_sessions(client):
    omitted = assert_ok(call(client, "list_sessions", "ST001", "teen", {"student_id": "ST001"}))
    explicit_null = assert_ok(
        call(client, "list_sessions", "ST001", "teen", {"student_id": "ST001", "status": None})
    )
    assert _ids(omitted) == ["S015", "S014", "S013", "S001", "S016"]
    assert explicit_null == omitted


def test_list_sessions_missing_or_malformed_student_id(client):
    for args in ({}, {"student_id": None}, {"student_id": ""}, {"student_id": "   "}, {"student_id": 123}, {"student_id": "ST007\n"}):
        assert_error(call(client, "list_sessions", "P008", "parent", args), "invalid_request")
    assert_forbidden(
        call(client, "list_sessions", "P008", "parent", {"student_id": "ST999", "status": "bogus"})
    )


def test_every_session_start_is_ist_and_every_listing_is_chronological(client):
    for student in load_json("students"):
        sid = student["student_id"]
        data = assert_ok(call(client, "list_sessions", sid, "teen", {"student_id": sid}))
        starts = [s["start"] for s in data["sessions"]]
        for start in starts:
            assert start.endswith("+05:30"), start
            assert "Z" not in start
        parsed = [datetime.fromisoformat(start) for start in starts]
        assert parsed == sorted(parsed), sid
        assert len({s["session_id"] for s in data["sessions"]}) == len(data["sessions"])


def test_upcoming_and_past_are_disjoint_subsets_of_all_sessions(client):
    for student in load_json("students"):
        sid = student["student_id"]
        every = assert_ok(call(client, "list_sessions", sid, "teen", {"student_id": sid}))
        upcoming = assert_ok(
            call(client, "list_sessions", sid, "teen", {"student_id": sid, "status": "upcoming"})
        )
        past = assert_ok(
            call(client, "list_sessions", sid, "teen", {"student_id": sid, "status": "past"})
        )
        all_ids = {s["session_id"] for s in every["sessions"]}
        up_ids = {s["session_id"] for s in upcoming["sessions"]}
        past_ids = {s["session_id"] for s in past["sessions"]}
        assert up_ids.isdisjoint(past_ids), sid
        assert up_ids <= all_ids and past_ids <= all_ids
        assert all(s["status"] == "scheduled" for s in upcoming["sessions"])
        assert all(s["status"] != "cancelled" for s in past["sessions"])
