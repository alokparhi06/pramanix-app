"""S42/S44/S14: review edits, approve rules (AIG-06, COD-06), freeze, bank entry (AIG-07), retire, cross-tenant."""
import pytest
from django_tenants.utils import schema_context

from apps.assessments import services
from apps.assessments.models import (
    AssessmentQuestion,
    AssessmentStatus,
    Question,
    QuestionStatus,
    VerificationStatus,
)
from apps.assessments.services import AssessmentError

from .conftest import make_coding, make_mcq, make_paper


def test_approve_requires_five_questions(admin_user):
    a = make_paper(admin_user, n=4)
    with pytest.raises(AssessmentError, match="at least 5"):
        services.approve(a, admin_user)
    a.refresh_from_db()
    assert a.status == AssessmentStatus.REVIEW


def test_approve_requires_verified_coding(admin_user):
    q = make_coding(verification=VerificationStatus.PENDING)
    a = make_paper(admin_user, n=5, coding=q)
    with pytest.raises(AssessmentError, match="verification"):
        services.approve(a, admin_user)
    q.coding.verification_status = VerificationStatus.PASSED
    q.coding.save()
    services.approve(a, admin_user)
    a.refresh_from_db()
    assert a.status == AssessmentStatus.APPROVED


def test_approve_freezes_and_adds_to_bank(staff_client, admin_user):
    a = make_paper(admin_user, n=5, coding=make_coding())
    r = staff_client(admin_user).post(f"/assessments/{a.pk}/approve/")
    assert r.status_code == 302
    a.refresh_from_db()
    assert a.status == AssessmentStatus.APPROVED and a.approved_by == admin_user and a.approved_at
    for it in a.items.select_related("question"):
        assert it.question.status == QuestionStatus.APPROVED and it.question.approved_at
        snap = it.snapshot
        for key in ("text", "title", "options", "explanation", "skill_name", "difficulty", "type"):
            assert key in snap
        if it.question.type == "coding":
            assert snap["allowed_languages"] == ["python"] and snap["limits"]["time_limit_ms"] == 2000
        else:
            assert {"id", "text", "is_correct", "position"} <= set(snap["options"][0])
    assert services.bank_queryset().count() == 6


def test_frozen_paper_rejects_edits(staff_client, admin_user, approved_paper):
    item = approved_paper.items.first()
    with pytest.raises(AssessmentError):
        services.update_mcq(item, text="Changed", explanation="x", points=1, difficulty="easy", qtype="mcq_single",
                            options=[{"text": "a", "is_correct": True}, {"text": "b", "is_correct": False}])
    with pytest.raises(AssessmentError):
        services.delete_item(item)
    c = staff_client(admin_user)
    r = c.post(f"/assessments/{approved_paper.pk}/items/{item.pk}/edit/",
               {"text": "Hacked", "explanation": "x", "points": "1", "difficulty": "easy", "type": "mcq_single",
                "option_text": ["a", "b"], "option_correct": ["0"]}, HTTP_HX_REQUEST="true")
    assert "frozen" in r["HX-Trigger"]
    c.post(f"/assessments/{approved_paper.pk}/items/{item.pk}/delete/", HTTP_HX_REQUEST="true")
    item.question.refresh_from_db()
    assert item.question.text != "Hacked" and approved_paper.items.count() == 5
    r = c.get(f"/assessments/{approved_paper.pk}/review/")
    assert r.status_code == 200 and b"Duplicate as new" in r.content


def test_inline_edit_and_bank_copy(staff_client, admin_user):
    a = make_paper(admin_user, n=5)
    bank_q = make_mcq(status=QuestionStatus.APPROVED, text="Bank question?")
    item = services.add_from_bank(a, bank_q)
    r = staff_client(admin_user).post(
        f"/assessments/{a.pk}/items/{item.pk}/edit/",
        {"text": "Edited question?", "explanation": "Because", "points": "2", "difficulty": "hard", "type": "mcq_multi",
         "option_text": ["One", "Two", "Three", "Four"], "option_correct": ["0", "2"]}, HTTP_HX_REQUEST="true")
    assert r.status_code == 200 and r["HX-Retarget"] == "#paper"
    item.refresh_from_db()
    bank_q.refresh_from_db()
    assert bank_q.text == "Bank question?"  # the bank question itself is untouched
    q = item.question
    assert q.pk != bank_q.pk and q.origin_question_id == bank_q.pk and q.status == QuestionStatus.DRAFT
    assert q.text == "Edited question?" and str(item.points) == "2.00"
    assert [o.is_correct for o in q.options.all()] == [True, False, True, False]


def test_inline_edit_validation(staff_client, admin_user):
    a = make_paper(admin_user, n=5)
    item = a.items.first()
    r = staff_client(admin_user).post(
        f"/assessments/{a.pk}/items/{item.pk}/edit/",
        {"text": "Q?", "explanation": "E", "points": "1", "difficulty": "easy", "type": "mcq_single",
         "option_text": ["Same", "Same"], "option_correct": []}, HTTP_HX_REQUEST="true")
    assert b"correct answer" in r.content and b"different" in r.content


def test_delete_move_and_replace(staff_client, admin_user):
    a = make_paper(admin_user, n=6)
    c = staff_client(admin_user)
    items = list(a.items.order_by("sequence"))
    c.post(f"/assessments/{a.pk}/items/{items[1].pk}/move/", {"direction": "up"}, HTTP_HX_REQUEST="true")
    items[1].refresh_from_db()
    assert items[1].sequence == 1
    draft_q = items[0].question_id
    c.post(f"/assessments/{a.pk}/items/{items[0].pk}/delete/", HTTP_HX_REQUEST="true")
    assert a.items.count() == 5 and not Question.objects.filter(pk=draft_q).exists()
    assert sorted(a.items.values_list("sequence", flat=True)) == [1, 2, 3, 4, 5]
    bank_q = make_mcq(status=QuestionStatus.APPROVED)
    target = a.items.order_by("sequence").first()
    c.post(f"/assessments/{a.pk}/items/{target.pk}/replace/", {"question": str(bank_q.pk)}, HTTP_HX_REQUEST="true")
    target.refresh_from_db()
    assert target.question_id == bank_q.pk and target.source == "bank"
    r = c.get(f"/assessments/{a.pk}/bank-search/?mode=add", HTTP_HX_REQUEST="true")
    assert r.status_code == 200


def test_coding_edit_resets_verification(staff_client, admin_user):
    q = make_coding()
    a = make_paper(admin_user, n=5, coding=q)
    item = a.items.get(section="coding")
    c = staff_client(admin_user)
    r = c.get(f"/assessments/{a.pk}/items/{item.pk}/coding/")
    assert r.status_code == 200 and b"print(a+b)" in r.content  # reference decrypted for staff
    cases = list(q.test_cases.order_by("visibility", "sequence"))
    data = {"title": "Sum", "text": "Add numbers", "time_limit_ms": "3000", "memory_mb": "256", "points": "10",
            "allowed_languages": ["python", "java"], "reference_language": "python",
            "reference_solution": "a,b=map(int,input().split());print(a+b)", "starter_python": "# hi",
            "starter_java": "class Main {}",
            "case_visibility": [t.visibility for t in cases], "case_input": [t.input for t in cases],
            "case_output": [t.expected_output for t in cases], "case_weight": ["1"] * len(cases),
            "case_explanation": [""] * len(cases), "case_delete": ["0"] * len(cases)}
    r = c.post(f"/assessments/{a.pk}/items/{item.pk}/coding/", data)
    assert r.status_code == 302
    q.coding.refresh_from_db()
    assert q.coding.verification_status == VerificationStatus.PENDING and q.coding.time_limit_ms == 3000
    assert set(q.starter_codes.values_list("language", flat=True)) == {"python", "java"}
    assert services.approval_blockers(a)
    # removing a hidden case below the COD-03 minimum is rejected
    data["case_delete"] = ["0"] * (len(cases) - 1) + ["1"]
    r = c.post(f"/assessments/{a.pk}/items/{item.pk}/coding/", data)
    assert r.status_code == 200 and b"5 hidden" in r.content


def test_bank_retire_restore(staff_client, admin_user, hr_user, approved_paper):
    q = approved_paper.items.first().question
    r = staff_client(hr_user).post(f"/bank/{q.pk}/status/", {"action": "retire"})
    assert r.status_code == 403
    staff_client(admin_user).post(f"/bank/{q.pk}/status/", {"action": "retire"})
    q.refresh_from_db()
    assert q.status == QuestionStatus.RETIRED and q.retired_at
    assert not services.bank_queryset().filter(pk=q.pk).exists()
    staff_client(admin_user).post(f"/bank/{q.pk}/status/", {"action": "restore"})
    q.refresh_from_db()
    assert q.status == QuestionStatus.APPROVED and q.retired_at is None
    r = staff_client(hr_user).get("/bank/?sort=pvalue")
    assert r.status_code == 200
    assert staff_client(hr_user).get(f"/bank/{q.pk}/").status_code == 200


def test_duplicate_as_new(staff_client, admin_user, approved_paper):
    r = staff_client(admin_user).post(f"/assessments/{approved_paper.pk}/duplicate/")
    assert r.status_code == 302
    from apps.assessments.models import Assessment

    new = Assessment.objects.exclude(pk=approved_paper.pk).get()
    assert new.status == AssessmentStatus.REVIEW and new.items.count() == 5
    assert set(new.items.values_list("source", flat=True)) == {"bank"}


def test_list_and_views_render(staff_client, admin_user, approved_paper):
    c = staff_client(admin_user)
    assert c.get("/assessments/").status_code == 200
    assert c.get("/assessments/?status=approved&purpose=template&q=Python").status_code == 200
    assert c.get(f"/assessments/{approved_paper.pk}/").status_code == 200
    assert c.get(f"/assessments/{approved_paper.pk}/send/").status_code == 200


def test_cross_tenant_404(staff_client, admin_user, other_tenant):
    a = make_paper(admin_user, n=5)
    item = a.items.first()
    with schema_context(other_tenant.schema_name):
        from apps.accounts.models import User

        beta = User(email="admin@beta.test", name="Beta Admin", role="org_admin")
        beta.set_permanent_password("Passw0rd!x")
        beta.save()
        c = staff_client(beta, slug=other_tenant.slug)
        assert c.get(f"/assessments/{a.pk}/review/").status_code == 404
        assert c.post(f"/assessments/{a.pk}/approve/").status_code == 404
        assert c.get(f"/assessments/{a.pk}/send/").status_code == 404
        assert c.post(f"/assessments/{a.pk}/items/{item.pk}/delete/").status_code == 404
        assert c.get(f"/bank/{item.question_id}/").status_code == 404
    assert AssessmentQuestion.objects.filter(pk=item.pk).exists()


def test_review_partials_render(staff_client, admin_user):
    from apps.assessments.models import Assessment

    a = make_paper(admin_user, n=5, coding=make_coding())
    item = a.items.filter(section="mcq").first()
    c = staff_client(admin_user)
    r = c.get(f"/assessments/{a.pk}/review/")
    assert r.status_code == 200 and b"Approve paper" in r.content and b"Replace from bank" in r.content
    assert c.get(f"/assessments/{a.pk}/items/{item.pk}/edit/", HTTP_HX_REQUEST="true").status_code == 200
    assert c.get(f"/assessments/{a.pk}/items/{item.pk}/", HTTP_HX_REQUEST="true").status_code == 200
    r = c.get(f"/assessments/{a.pk}/bank-search/?mode=replace&item={item.pk}", HTTP_HX_REQUEST="true")
    assert r.status_code == 200
    g = Assessment.objects.create(title="G", created_by=admin_user, status="generating", question_count=10)
    r = c.get(f"/assessments/{g.pk}/generating/")
    assert r.status_code == 200 and b"Drafting your paper" in r.content
    assert c.get("/assessments/new/").status_code == 200
    assert c.get("/assessments/skills/suggest/?q=Py").status_code == 200
    # proctoring profile is editable until sent
    r = c.post(f"/assessments/{a.pk}/proctoring/", {"pr-layer2_enabled": "on", "pr-max_focus_events": "5",
                                                     "pr-snapshot_interval_sec": "30"})
    a.proctoring.refresh_from_db()
    assert a.proctoring.layer2_enabled and a.proctoring.max_focus_events == 5
