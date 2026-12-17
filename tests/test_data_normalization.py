"""Data-messiness normalization tests (names, dates, casing, duplicates, sorting)."""
from __future__ import annotations

from conftest import (
    assert_error,
    assert_forbidden,
    assert_ok,
    call,
    load_json,
)


def _entries(data):
    return [(e["log_id"], e["date"]) for e in data["entries"]]


def test_st011_name_is_trimmed_and_title_cased(client):
    data = assert_ok(call(client, "list_students", "P011", "parent", {}))
    assert [s["student_id"] for s in data["students"]] == ["ST011"]
    assert data["students"][0]["name"] == "Aarav Khanna"

    data = assert_ok(call(client, "list_students", "C02", "coach", {}))
    names = {s["student_id"]: s["name"] for s in data["students"]}
    assert names["ST011"] == "Aarav Khanna"
    for name in names.values():
        assert name == name.strip()
        assert "  " not in name

    for query in ("Aarav", "Aarav Khanna", "Khanna", "aarav"):
        data = assert_ok(call(client, "list_students", "P011", "parent", {"name": query}))
        assert [s["student_id"] for s in data["students"]] == ["ST011"], query
    data = assert_ok(call(client, "list_students", "C02", "coach", {"name": "Khanna"}))
    assert [s["student_id"] for s in data["students"]] == ["ST011"]


def test_aarav_name_collision_stays_scoped(client):
    for caller, role, expected in (
        ("P003", "parent", ["ST003"]),
        ("P011", "parent", ["ST011"]),
        ("ST003", "teen", ["ST003"]),
        ("C01", "coach", []),
        ("C02", "coach", ["ST003", "ST011"]),
    ):
        data = assert_ok(call(client, "list_students", caller, role, {"name": "Aarav"}))
        assert [s["student_id"] for s in data["students"]] == expected, caller


def test_p004_multi_child_listing_and_filtering(client):
    data = assert_ok(call(client, "list_students", "P004", "parent", {}))
    assert [(s["student_id"], s["name"]) for s in data["students"]] == [
        ("ST005", "Kabir Sethi"),
        ("ST006", "Anaya Sethi"),
    ]
    for name, expected in (
        ("Sethi", ["ST005", "ST006"]),
        ("Kabir", ["ST005"]),
        ("Anaya", ["ST006"]),
        ("Nonexistent", []),
    ):
        data = assert_ok(call(client, "list_students", "P004", "parent", {"name": name}))
        assert [s["student_id"] for s in data["students"]] == expected, name
    for sid in ("ST005", "ST006"):
        roadmap = assert_ok(call(client, "get_roadmap", "P004", "parent", {"student_id": sid}))
        assert roadmap["student_id"] == sid


def test_dsouza_apostrophe_name(client):
    data = assert_ok(call(client, "list_students", "ST014", "teen", {}))
    assert data["students"][0]["name"] == "Kiara D'Souza"
    for query in ("D'Souza", "Kiara", "kiara d'souza"):
        data = assert_ok(call(client, "list_students", "C02", "coach", {"name": query}))
        assert [s["student_id"] for s in data["students"]] == ["ST014"], query


def test_l010_lowercase_student_id_is_recovered_and_sorted(client):
    data = assert_ok(call(client, "get_progress", "P003", "parent", {"student_id": "ST003"}))
    assert _entries(data) == [
        ("L010", "2026-11-02"),
        ("L009", "2026-11-06"),
        ("L011", "2026-11-07"),
        ("L012", "2026-11-26"),
    ]
    assert all(e["student_id"] == "ST003" for e in data["entries"])

    data = assert_ok(
        call(client, "get_progress", "P003", "parent", {"student_id": "ST003", "from": "2026-11-01", "to": "2026-11-05"})
    )
    assert [e["log_id"] for e in data["entries"]] == ["L010"]
    # The lowercase row must also be visible to the student and their coach.
    for caller, role in (("ST003", "teen"), ("C02", "coach")):
        data = assert_ok(call(client, "get_progress", caller, role, {"student_id": "ST003"}))
        assert [e["log_id"] for e in data["entries"]] == ["L010", "L009", "L011", "L012"]


def test_l006_dd_mm_yyyy_normalized_and_sorted(client):
    data = assert_ok(call(client, "get_progress", "P002", "parent", {"student_id": "ST002"}))
    assert _entries(data) == [
        ("L008", "2026-11-16"),
        ("L007", "2026-11-22"),
        ("L005", "2026-12-07"),
        ("L006", "2026-12-17"),
        ("L057", "2026-12-18"),
    ]
    data = assert_ok(
        call(client, "get_progress", "P002", "parent", {"student_id": "ST002", "from": "2026-12-01", "to": "2026-12-21"})
    )
    assert [e["log_id"] for e in data["entries"]] == ["L005", "L006", "L057"]
    data = assert_ok(
        call(client, "get_progress", "P002", "parent", {"student_id": "ST002", "from": "2026-12-17", "to": "2026-12-17"})
    )
    assert [e["log_id"] for e in data["entries"]] == ["L006"]
    assert data["entries"][0]["date"] == "2026-12-17"


def test_l023_ambiguous_dmy_is_december_not_july(client):
    data = assert_ok(call(client, "get_progress", "P004", "parent", {"student_id": "ST006"}))
    assert _entries(data) == [
        ("L021", "2026-11-05"),
        ("L024", "2026-11-07"),
        ("L022", "2026-11-14"),
        ("L023", "2026-12-07"),
    ]
    data = assert_ok(
        call(client, "get_progress", "P004", "parent", {"student_id": "ST006", "from": "2026-12-01", "to": "2026-12-21"})
    )
    assert [(e["log_id"], e["date"]) for e in data["entries"]] == [("L023", "2026-12-07")]
    data = assert_ok(
        call(client, "get_progress", "P004", "parent", {"student_id": "ST006", "from": "2026-07-01", "to": "2026-07-31"})
    )
    assert data["entries"] == []


def test_l042_ambiguous_dmy_is_november_not_september(client):
    data = assert_ok(call(client, "get_progress", "P011", "parent", {"student_id": "ST011"}))
    assert _entries(data) == [
        ("L044", "2026-10-28"),
        ("L042", "2026-11-09"),
        ("L041", "2026-11-17"),
        ("L043", "2026-11-28"),
    ]
    data = assert_ok(
        call(client, "get_progress", "P011", "parent", {"student_id": "ST011", "from": "2026-11-01", "to": "2026-11-30"})
    )
    assert [e["log_id"] for e in data["entries"]] == ["L042", "L041", "L043"]
    data = assert_ok(
        call(client, "get_progress", "P011", "parent", {"student_id": "ST011", "from": "2026-09-01", "to": "2026-09-30"})
    )
    assert data["entries"] == []


def test_duplicate_session_s057_appears_once(client):
    data = assert_ok(call(client, "list_sessions", "P012", "parent", {"student_id": "ST012"}))
    ids = [s["session_id"] for s in data["sessions"]]
    assert ids == ["S058", "S059", "S057", "S060"]
    assert ids.count("S057") == 1
    data = assert_ok(call(client, "list_sessions", "P012", "parent", {"student_id": "ST012", "status": "past"}))
    ids = [s["session_id"] for s in data["sessions"]]
    assert ids == ["S058", "S059", "S057"]
    assert ids.count("S057") == 1


def test_raw_unsorted_progress_and_sessions_are_sorted_earliest_first(client):
    data = assert_ok(call(client, "get_progress", "ST001", "teen", {"student_id": "ST001"}))
    assert [e["log_id"] for e in data["entries"]] == ["L001", "L003", "L002", "L004"]
    data = assert_ok(call(client, "list_sessions", "ST001", "teen", {"student_id": "ST001"}))
    assert [s["session_id"] for s in data["sessions"]] == ["S015", "S014", "S013", "S001", "S016"]
    data = assert_ok(call(client, "list_sessions", "ST004", "teen", {"student_id": "ST004"}))
    assert [s["session_id"] for s in data["sessions"]] == ["S025", "S026", "S027", "S009", "S028"]


def test_get_progress_inclusive_and_one_sided_bounds(client):
    base = {"student_id": "ST012"}
    data = assert_ok(call(client, "get_progress", "P012", "parent", {**base, "from": "2026-11-06", "to": "2026-11-06"}))
    assert [e["log_id"] for e in data["entries"]] == ["L045"]
    data = assert_ok(call(client, "get_progress", "P012", "parent", {**base, "from": "2026-12-10"}))
    assert [e["log_id"] for e in data["entries"]] == ["L047", "L048"]
    data = assert_ok(call(client, "get_progress", "P012", "parent", {**base, "to": "2026-12-05"}))
    assert [e["log_id"] for e in data["entries"]] == ["L045", "L046"]
    data = assert_ok(call(client, "get_progress", "P012", "parent", {**base, "from": "2026-01-01", "to": "2026-01-31"}))
    assert data["entries"] == []
    data = assert_ok(call(client, "get_progress", "P012", "parent", {**base, "from": None, "to": None}))
    assert [e["log_id"] for e in data["entries"]] == ["L045", "L046", "L047", "L048"]


def test_get_progress_rejects_invalid_and_inverted_dates(client):
    bad_ranges = [
        {"from": "2026-12-20", "to": "2026-11-01"},
        {"from": "2026-13-45"},
        {"from": "last week"},
        {"to": "2026-02-30"},
        {"from": ""},
        {"to": "  "},
        {"from": 123},
        {"to": True},
        {"from": "2026-12-01T00:00:00"},
        {"to": "01/12/2026"},
    ]
    for bounds in bad_ranges:
        assert_error(
            call(client, "get_progress", "P012", "parent", {"student_id": "ST012", **bounds}),
            "invalid_request",
        )
    assert_error(
        call(client, "get_progress", "P012", "parent", {"student_id": "ST012", "extra": 1}),
        "invalid_request",
    )


def test_st015_missing_roadmap_and_empty_progress_for_authorized_callers(client):
    for caller, role in (("ST015", "teen"), ("P015", "parent"), ("C03", "coach")):
        resp = call(client, "get_roadmap", caller, role, {"student_id": "ST015"})
        assert_error(resp, "not_found", contains=["No roadmap", "ST015"])
        data = assert_ok(call(client, "get_progress", caller, role, {"student_id": "ST015"}))
        assert data == {"entries": []}
        sessions = assert_ok(call(client, "list_sessions", caller, role, {"student_id": "ST015"}))
        assert [s["session_id"] for s in sessions["sessions"]] == ["S068"]
        students = assert_ok(call(client, "list_students", caller, role, {}))
        assert "ST015" in [s["student_id"] for s in students["students"]]
    # Unauthorized callers see forbidden, never not_found (which would leak ST015 exists).
    for caller, role in (("ST001", "teen"), ("P001", "parent"), ("C01", "coach")):
        assert_forbidden(call(client, "get_roadmap", caller, role, {"student_id": "ST015"}))


def test_paused_student_reads_work_normally(client):
    for caller, role in (("ST013", "teen"), ("P013", "parent"), ("C03", "coach")):
        data = assert_ok(call(client, "list_students", caller, role, {}))
        row = [s for s in data["students"] if s["student_id"] == "ST013"]
        assert row and row[0]["status"] == "paused"
        roadmap = assert_ok(call(client, "get_roadmap", caller, role, {"student_id": "ST013"}))
        assert roadmap["student_id"] == "ST013"
        progress = assert_ok(call(client, "get_progress", caller, role, {"student_id": "ST013"}))
        assert [e["log_id"] for e in progress["entries"]] == ["L052", "L050", "L049", "L051"]
        upcoming = assert_ok(call(client, "list_sessions", caller, role, {"student_id": "ST013", "status": "upcoming"}))
        assert upcoming == {"sessions": []}
        past = assert_ok(call(client, "list_sessions", caller, role, {"student_id": "ST013", "status": "past"}))
        assert [s["session_id"] for s in past["sessions"]] == ["S062", "S061", "S063"]


def test_roadmap_preserves_st002_plan_snapshot_and_l057_is_visible(client):
    roadmap = assert_ok(call(client, "get_roadmap", "P002", "parent", {"student_id": "ST002"}))
    assert set(roadmap) == {"student_id", "updated_at", "goals"}
    milestone = next(
        m for goal in roadmap["goals"] for m in goal["milestones"] if m["milestone_id"] == "ST002-G1-M2"
    )
    assert milestone["status"] == "done"
    progress = assert_ok(call(client, "get_progress", "P002", "parent", {"student_id": "ST002"}))
    last = progress["entries"][-1]
    assert last["log_id"] == "L057"
    assert last["date"] == "2026-12-18"
    assert "pending" in last["text"].lower()


def test_all_fixture_students_load_with_fifteen_unique_ids(client):
    raw = load_json("students")
    assert len(raw) == 15
    data = assert_ok(call(client, "list_students", "C01", "coach", {}))
    assert len(data["students"]) == 5
    data = assert_ok(call(client, "list_students", "C02", "coach", {}))
    assert len(data["students"]) == 5
    data = assert_ok(call(client, "list_students", "C03", "coach", {}))
    assert len(data["students"]) == 5
