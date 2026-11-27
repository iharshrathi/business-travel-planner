"""RAG: retrieval quality, filters, and separation from live data."""
import pytest

from app.tools.catalogue import supported_cities

# (question, destination filter, section we expect at the top)
QUESTIONS = [
    ("how much is the nightly hotel limit", None, ["Hotels"]),
    ("can I fly business class?", None, ["Flights"]),
    ("meal allowance per day", None, ["Daily allowances"]),
    ("when do I need manager approval", None, ["Approvals"]),
    ("what plug adapter do I need", "London", ["Power and connectivity"]),
    ("how should I tip", "New York", ["Tipping and payments"]),
    ("is it safe", "Berlin", ["Safety and health"]),
    ("how to get from the airport", "Singapore", ["Getting around"]),
    ("how do I claim expenses", None, ["Expense claims"]),
    ("do I need a visa", None, ["Visas and entry rules"]),
    ("what is the hotel allowance", None, ["Hotels", "Daily allowances"]),
]


def test_retrieval_finds_the_right_section(knowledge):
    hits = 0
    for question, destination, expected in QUESTIONS:
        results = knowledge.search(question, top_k=1, destination=destination)
        hits += bool(results) and results[0].section in expected
    assert hits / len(QUESTIONS) >= 0.85, f"only {hits}/{len(QUESTIONS)} questions found the right section"


def test_every_result_is_labelled_knowledge_base(knowledge):
    results = knowledge.search("hotel", top_k=5)
    assert results and all(r.source == "knowledge_base" for r in results)


def test_destination_filter_only_returns_that_city(knowledge):
    results = knowledge.search("tipping and payments", top_k=5, destination="Paris")
    assert results and all(r.destination == "Paris" for r in results)


def test_kind_filter_separates_policy_from_guides(knowledge):
    assert all(r.kind == "policy" for r in knowledge.search("hotel rate", top_k=5, kind="policy"))
    assert all(r.kind == "destination_guide" for r in knowledge.search("tipping", top_k=5, kind="destination_guide"))


def test_unrelated_question_returns_nothing_relevant(knowledge):
    assert knowledge.search("quantum chromodynamics lagrangian", top_k=3) == []


def test_every_sample_city_has_a_guide(knowledge):
    guided = {c["destination"] for c in knowledge.chunks if c["kind"] == "destination_guide"}
    assert set(supported_cities()) <= guided


def test_numpy_fallback_matches_faiss(knowledge):
    """The app still works without faiss installed, with the same answers."""
    saved, knowledge.index = knowledge.index, None
    try:
        results = knowledge.search("how do I claim expenses", top_k=1)
    finally:
        knowledge.index = saved
    assert results[0].section == "Expense claims"


def test_assistant_answers_questions_from_the_knowledge_base(db, services, planned):
    from app.workflow import service
    result = service.chat(db, services, planned, "How should I tip in London?")
    assert "Source:" in result.reply and "not live data" in result.reply
    assert result.agents_rerun == []  # a question never triggers replanning
