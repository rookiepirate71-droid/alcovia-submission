"""Deterministic FAQ retrieval: currency, role filtering, paraphrases, refusals."""
from __future__ import annotations

import pytest

from conftest import assert_error, assert_ok, call, load_json


def _search(client, caller, role, query):
    return assert_ok(call(client, "search_faqs", caller, role, {"query": query}))


def _ids(data):
    return [item["faq_id"] for item in data["results"]]


def test_sample_query_returns_f004_first(client):
    resp = call(client, "search_faqs", "ST004", "teen", {"query": "how long is a mentor session"})
    data = assert_ok(resp)
    assert data["results"][0]["faq_id"] == "F004"
    assert data["results"][0]["question"] == "How long is a mentor session?"
    assert "45 minutes" in data["results"][0]["answer"]
    for item in data["results"]:
        assert set(item) == {"faq_id", "question", "answer", "updated_at"}


def test_superseded_reschedule_policy_never_returns_f002(client):
    queries = [
        "how do I reschedule a session",
        "how many times can I reschedule per month",
        "reschedule notice period",
        "can I move my session to another time",
        "12 hours notice reschedule",
        "3 times a month reschedule",
    ]
    for caller, role in (("ST001", "teen"), ("P001", "parent"), ("C01", "coach")):
        for query in queries:
            data = _search(client, caller, role, query)
            ids = _ids(data)
            assert ids and ids[0] == "F017", (caller, query, ids)
            assert "F002" not in ids, (caller, query, ids)
            assert "12 hours" in data["results"][0]["answer"]
            assert "3 sessions" in data["results"][0]["answer"]
            assert len(ids) <= 3


def test_superseded_refund_policy_never_returns_f003(client):
    queries = [
        "what is the refund policy",
        "can I get a refund if we quit",
        "refund policy",
        "   REFUND POLICY???  ",
        "what is the refund policy!!",
        "14 days pro-rata refund",
    ]
    for caller, role in (("P015", "parent"), ("C03", "coach"), ("P001", "parent")):
        for query in queries:
            data = _search(client, caller, role, query)
            ids = _ids(data)
            assert ids and ids[0] == "F018", (caller, query, ids)
            assert "F003" not in ids, (caller, query, ids)
            assert "14 days" in data["results"][0]["answer"]
            assert len(ids) <= 3


def test_old_faq_ids_never_appear_for_broad_query_set(client):
    faqs = load_json("faqs")
    queries = [
        "reschedule",
        "session policy",
        "cancellation",
        "refund",
        "money back",
        "monthly limit",
        "change time",
        "quit programme",
        "fees",
        "how many times",
    ]
    for caller, role in (("ST001", "teen"), ("P001", "parent"), ("C01", "coach")):
        for query in queries:
            data = _search(client, caller, role, query)
            ids = _ids(data)
            assert "F002" not in ids and "F003" not in ids, (caller, query, ids)
            assert all(faq_id in {f["faq_id"] for f in faqs} for faq_id in ids)
            assert len(ids) <= 3


def test_internal_faqs_are_retrievable_by_coaches_only(client):
    internal_queries = {
        "what retention discount can a coach offer": "F020",
        "renewal discount approval": "F020",
        "what is the escalation SLA": "F021",
        "how quickly do we resolve escalations": "F021",
        "4 working hours resolved 2 working days": "F021",
    }
    for caller in ("C01", "C02", "C03"):
        for query, expected in internal_queries.items():
            data = _search(client, caller, "coach", query)
            ids = _ids(data)
            assert ids and ids[0] == expected, (caller, query, ids)

    for caller, role in (("ST001", "teen"), ("P002", "parent"), ("P006", "parent")):
        for query in internal_queries:
            data = _search(client, caller, role, query)
            ids = _ids(data)
            assert "F020" not in ids and "F021" not in ids, (caller, query, ids)


def test_discount_query_returns_f015_for_families_and_f020_remains_internal(client):
    for caller, role in (("P004", "parent"), ("ST001", "teen")):
        for query in ("is there any discount available", "discount", "sibling discount"):
            data = _search(client, caller, role, query)
            ids = _ids(data)
            assert ids and ids[0] == "F015", (caller, query, ids)
            assert "F020" not in ids
    # A coach may see both the sibling discount and their internal retention policy,
    # with the family FAQ still ranked first for a general discount query.
    data = _search(client, "C01", "coach", "is there any discount available")
    assert data["results"][0]["faq_id"] == "F015"
    assert "F020" in _ids(data)


def test_winter_break_paraphrases_return_f016_first(client):
    queries = [
        "winter break",
        "are there sessions over New Year",
        "December January holidays",
        "is there a winter break",
        "holidays in December",
        "Christmas break",
        "is there a winter brak",
    ]
    for caller, role in (("P015", "parent"), ("ST001", "teen"), ("C03", "coach")):
        for query in queries:
            data = _search(client, caller, role, query)
            ids = _ids(data)
            assert ids and ids[0] == "F016", (caller, query, ids)


@pytest.mark.parametrize(
    "query,expected",
    [
        ("can I pay in quarterly installments or UPI", "F014"),
        ("can we pause the program for board exams", "F011"),
        ("do you help with college applications", "F024"),
        ("what happens if my child skips or misses a session", "F005"),
        ("when are Saturday workshops", "F009"),
        ("WhatsApp support timings", "F022"),
        ("who can see student data privacy", "F019"),
        ("how to switch my mentor", "F010"),
        ("Can I change my session time with my coach?", "F017"),
        ("Can I reschedule my coach check-in?", "F017"),
        ("How old do you have to be to join?", "F001"),
        ("what are the workshop timings", "F009"),
    ],
)
def test_paraphrases_rank_expected_faq_first(client, query, expected):
    data = _search(client, "ST001", "teen", query)
    ids = _ids(data)
    assert ids and ids[0] == expected, (query, ids)


def test_coach_escalation_response_paraphrase_is_coach_only(client):
    coach_ids = _ids(_search(client, "C01", "coach", "How fast do coaches respond to escalations?"))
    assert coach_ids and coach_ids[0] == "F021"
    pub_ids = _ids(_search(client, "P001", "parent", "How fast do coaches respond to escalations?"))
    assert "F021" not in pub_ids and pub_ids == []


def test_common_typos_and_spelling_variants_still_retrieve(client):
    cases = [
        ("how do I reschedle a sesson", "F017"),
        ("how do i reschedule a sesion", "F017"),
        ("what are the suport hours on whatsap", "F022"),
        ("what is the sibling discunt", "F015"),
        ("how oftn do parents get progress reports", "F007"),
        ("what is the refund polcy", "F018"),
        ("winter brak", "F016"),
        ("how long is a mentr session", "F004"),
    ]
    for query, expected in cases:
        data = _search(client, "P001", "parent", query)
        ids = _ids(data)
        assert ids and ids[0] == expected, (query, ids)


def test_can_i_change_my_coach_does_not_return_mentor_faq(client):
    for caller, role in (("P001", "parent"), ("ST001", "teen"), ("C01", "coach")):
        for query in (
            "Can I change my coach?",
            "change my coach",
            "how do I switch my coach",
            "Can I change coaches?",
            "Can I switch coaches?",
        ):
            data = _search(client, caller, role, query)
            ids = _ids(data)
            assert "F010" not in ids, (caller, query, ids)
            assert data["results"] == [], (caller, query, ids)


def test_unanswerable_queries_return_empty_results(client):
    queries = [
        "what is the annual fee in rupees",
        "do you offer need-based scholarships",
        "where is the Alcovia office address",
        "what is the weather in Bengaluru tomorrow",
        "how much does the programme cost",
        "how much does it cost",
        "what is the tuition fee",
        "what is the price of the programme",
        "How much do I have to pay?",
    ]
    for caller, role in (("P001", "parent"), ("ST001", "teen"), ("C01", "coach")):
        for query in queries:
            data = _search(client, caller, role, query)
            assert data["results"] == [], (caller, query, data["results"])


def test_faq_search_normalizes_case_punctuation_and_whitespace(client):
    cases = [
        ("   REFUND POLICY???  ", "F018"),
        ("  HOW   LONG IS A MENTOR SESSION??? ", "F004"),
        ("What is the refund policy!!", "F018"),
    ]
    for query, expected in cases:
        data = _search(client, "P001", "parent", query)
        ids = _ids(data)
        assert ids and ids[0] == expected, (query, ids)


def test_faq_query_validation(client):
    for query in ("", "   ", "\n\t", None, 123, True, [], "refund\x00policy", "line\nbreak"):
        assert_error(call(client, "search_faqs", "P001", "parent", {"query": query}), "invalid_request")
    assert_error(call(client, "search_faqs", "P001", "parent", {}), "invalid_request")
    assert_error(
        call(client, "search_faqs", "P001", "parent", {"query": "refund", "extra": 1}),
        "invalid_request",
    )
    assert_error(
        call(client, "search_faqs", "P001", "parent", {"query": "x" * 501}),
        "invalid_request",
    )
    # Exactly 500 characters is allowed by the contract.
    data = _search(client, "P001", "parent", "a" * 500)
    assert isinstance(data["results"], list)
