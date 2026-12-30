"""AIG-04 validation rules and generation helpers."""
from __future__ import annotations

from apps.ai.services import allocate, content_hash, validate_mcq


def _q(qtype="mcq_single", correct=(0,), n=4, texts=None, explanation="Why."):
    texts = texts or [f"Option {i}" for i in range(n)]
    return {"type": qtype, "text": "What is X?", "explanation": explanation,
            "options": [{"text": t, "is_correct": i in correct} for i, t in enumerate(texts)]}


def test_valid_questions():
    assert validate_mcq(_q()) == []
    assert validate_mcq(_q("mcq_multi", correct=(0, 2), n=5)) == []
    assert validate_mcq(_q("true_false", correct=(1,), n=2, texts=["True", "False"])) == []


def test_issue_codes():
    assert "option_count" in validate_mcq(_q(n=3))
    assert "option_count" in validate_mcq(_q("true_false", n=4))
    assert "no_correct" in validate_mcq(_q(correct=()))
    assert "too_many_correct" in validate_mcq(_q(correct=(0, 1)))
    assert "multi_too_few_correct" in validate_mcq(_q("mcq_multi", correct=(0,)))
    assert "all_correct" in validate_mcq(_q("mcq_multi", correct=(0, 1, 2, 3)))
    assert "duplicate_options" in validate_mcq(_q(texts=["A", "B", "a", "C"]))
    assert "missing_explanation" in validate_mcq(_q(explanation=" "))
    assert "empty_option" in validate_mcq(_q(texts=["A", "", "B", "C"]))
    assert "bad_type" in validate_mcq(_q("essay"))
    assert "missing_text" in validate_mcq({**_q(), "text": ""})


def test_content_hash_normalises():
    assert content_hash("What is  X?", ["A"]) == content_hash("what is x", ["a"])
    assert content_hash("What is X?", ["A"]) != content_hash("What is X?", ["B"])


def test_allocate_profiles():
    assert allocate(20, {"easy": 30, "medium": 50, "hard": 20}) == {"easy": 6, "medium": 10, "hard": 4}
    assert allocate(7, {"easy": 60, "medium": 30, "hard": 10}) == {"easy": 4, "medium": 2, "hard": 1}
    assert sum(allocate(13, {"easy": 10, "medium": 50, "hard": 40}).values()) == 13
