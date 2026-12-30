"""generate_paper: counts, difficulty mix, bank mix, 90-day exclusion, coding, regenerate, failure (AIG-03..10)."""
from __future__ import annotations

from collections import Counter

import pytest

from apps.ai import provider, services
from apps.ai.provider import AiError
from apps.core.security import decrypt, encrypt

pytestmark = pytest.mark.django_db


def test_generates_requested_counts_and_mix(catalog, make_assessment):
    a = make_assessment(skills=[{"name": "Python", "count": 10, "type": "mcq"},
                                {"name": "SQL", "count": 10, "type": "mcq"}], question_count=20)
    services.generate_paper(a)
    a.refresh_from_db()
    assert a.status == "review" and a.generation_progress == 100 and a.generation_error == ""
    items = list(a.items.select_related("question"))
    assert len(items) == 20
    assert Counter(i.question.skill_name for i in items) == {"Python": 10, "SQL": 10}
    assert Counter(i.question.difficulty for i in items) == {"easy": 6, "medium": 10, "hard": 4}
    assert all(i.source == "ai" and i.question.status == "draft" and i.points == 1 for i in items)
    assert sorted(i.sequence for i in items) == list(range(1, 21))
    for i in items:
        opts = list(i.question.options.all())
        assert services.validate_mcq({"type": i.question.type, "text": i.question.text,
                                      "explanation": i.question.explanation,
                                      "options": [{"text": o.text, "is_correct": o.is_correct} for o in opts]}) == []
    assert len({i.question.content_hash for i in items}) == 20


def test_bank_mix_prefers_p_value_range(catalog, make_assessment, make_bank_question):
    a = make_assessment(skills=[{"name": "Python", "count": 4, "type": "mcq", "question_type": "mcq_single"}],
                        question_count=5, bank_mix_pct=50, difficulty_mix={"easy": 0, "medium": 100, "hard": 0},
                        difficulty_profile="custom")
    good = make_bank_question(served=10, correct=5)      # p = 0.5 preferred
    unknown = make_bank_question(served=0)               # p unknown, second choice
    make_bank_question(served=10, correct=10)            # p = 1.0 least preferred
    make_bank_question(difficulty="hard")                # other difficulty: not used
    services.generate_paper(a)
    bank = {i.question_id for i in a.items.filter(source="bank")}
    assert bank == {good.pk, unknown.pk}
    assert a.items.filter(source="ai").count() == 2


def test_bank_question_not_repeated_within_90_days(catalog, make_assessment, make_bank_question, org_candidate,
                                                   serve_to):
    recent = make_bank_question(served=10, correct=5)
    old = make_bank_question(served=10, correct=6)
    serve_to(org_candidate, recent, days_ago=20)
    serve_to(org_candidate, old, days_ago=120)
    a = make_assessment(skills=[{"name": "Python", "count": 2, "type": "mcq", "question_type": "mcq_single"}],
                        question_count=5, bank_mix_pct=100, org_candidate=org_candidate,
                        difficulty_profile="custom", difficulty_mix={"medium": 100})
    services.generate_paper(a)
    ids = set(a.items.values_list("question_id", flat=True))
    assert recent.pk not in ids and old.pk in ids
    assert services.recently_served_question_ids(a) == {recent.pk}


def test_bank_only_fallback(catalog, make_assessment, make_bank_question):
    for _ in range(6):
        make_bank_question(difficulty="easy")
    a = make_assessment(question_count=8, skills=[{"name": "Python", "count": 8, "type": "mcq"}])
    services.generate_paper(a, bank_only=True)
    a.refresh_from_db()
    assert a.items.count() == 6 and a.items.filter(source="bank").count() == 6
    assert a.status == "review" and "6" in a.generation_error


def test_ai_failure_keeps_partial_and_sets_draft(catalog, make_assessment, monkeypatch):
    a = make_assessment(skills=[{"name": "Python", "count": 5, "type": "mcq"},
                                {"name": "SQL", "count": 5, "type": "mcq"}], question_count=10)
    real = provider.complete_json

    def flaky(feature, variables, **kw):
        if variables.get("skill") == "SQL":
            raise AiError("down")
        return real(feature, variables, **kw)

    monkeypatch.setattr(services, "complete_json", flaky)
    with pytest.raises(AiError):
        services.generate_paper(a)
    a.refresh_from_db()
    assert a.status == "draft" and a.generation_error
    kept = list(a.items.values_list("question__skill_name", flat=True))
    assert 0 < len(kept) < 10 and set(kept) == {"Python"}  # partial items kept
    monkeypatch.setattr(services, "complete_json", real)
    services.generate_paper(a)  # retry fills only the missing part
    a.refresh_from_db()
    assert a.status == "review" and a.items.count() == 10


def test_invalid_drafts_are_regenerated(catalog, make_assessment, monkeypatch):
    a = make_assessment(skills=[{"name": "Python", "count": 1, "type": "mcq", "question_type": "mcq_single"}],
                        question_count=5)
    real = provider.complete_json
    calls = []

    def bad_first(feature, variables, **kw):
        calls.append(1)
        out = real(feature, variables, **kw)
        if len(calls) == 1:
            for q in out["questions"]:
                q["explanation"] = ""
        return out

    monkeypatch.setattr(services, "complete_json", bad_first)
    services.generate_paper(a)
    assert len(calls) == 2 and a.items.count() == 1


def test_near_duplicate_rejected(tenant):
    from apps.ai.provider import embed
    from apps.ai.services import _DupIndex, content_hash

    idx = _DupIndex()
    v1, v2 = embed(["What does a Python generator yield lazily?", "What does a python generator yield lazily"])
    idx.add(content_hash("x"), v1, "x")
    assert idx.is_duplicate(content_hash("y"), v2)
    assert idx.is_duplicate(content_hash("x"), None)
    assert not idx.is_duplicate(content_hash("z"), embed(["Explain Kubernetes pod scheduling"])[0])


def test_coding_items_generated_and_verified(catalog, make_assessment):
    a = make_assessment(skills=[{"name": "Python", "count": 5, "type": "mcq"},
                                {"name": "Python", "count": 1, "type": "coding"}], question_count=6)
    services.generate_paper(a)
    coding = a.items.get(section="coding")
    q = coding.question
    assert coding.points == 10 and q.type == "coding"
    cp = q.coding
    assert cp.verification_status == "passed"
    assert "print" in decrypt(cp.reference_solution_enc)
    assert q.test_cases.filter(visibility="visible").count() >= 2
    assert q.test_cases.filter(visibility="hidden").count() >= 5
    assert q.starter_codes.count() == 4


def test_coding_reference_failure_needs_fix(catalog, make_assessment, monkeypatch):
    from apps.assessments.models import Question

    real = provider.complete_json

    def failing(feature, variables, **kw):
        out = real(feature, variables, **kw)
        out["reference_solution"] += "\n# FAIL\n"
        return out

    monkeypatch.setattr(services, "complete_json", failing)
    a = make_assessment()
    q = services.generate_coding_question(a, "Python", "easy")
    assert q.coding.verification_status == "needs_fix"
    assert Question.objects.filter(type="coding").count() == 1  # failed attempts discarded
    q.coding.reference_solution_enc = encrypt("print(1)")
    q.coding.save()
    assert services.verify_coding(q) is True


def test_regenerate_item(catalog, make_assessment):
    from apps.assessments.models import Question

    a = make_assessment(question_count=5, skills=[{"name": "Python", "count": 5, "type": "mcq"}])
    services.generate_paper(a)
    item = a.items.first()
    old = item.question
    item = services.regenerate_item(item)
    assert item.question_id != old.pk
    assert item.question.skill_name == old.skill_name and item.question.difficulty == old.difficulty
    assert not Question.objects.filter(pk=old.pk).exists()
    assert a.items.count() == 5
