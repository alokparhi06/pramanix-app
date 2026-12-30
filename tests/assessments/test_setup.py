"""S40/S41/S45: setup prefill, PRD 8.7 limits, generation start, AIG-10 bank-only build."""
from decimal import Decimal

from apps.assessments import services
from apps.assessments.models import Assessment, AssessmentStatus, QuestionStatus

from .conftest import make_mcq

BASE = {
    "title": "Backend test", "language": "en", "difficulty_profile": "mid", "duration_min": "45",
    "pass_threshold": "60", "bank_mix_pct": "50", "ai_instruction": "",
    "skill_name": ["Python", "SQL"], "skill_mcq": ["6", "4"], "skill_coding": ["1", "0"],
    "pr-layer1_enabled": "on", "pr-max_focus_events": "3", "pr-block_copy_paste": "on",
    "pr-snapshot_interval_sec": "45", "pr-layer4_enabled": "on", "pr-shuffle": "on",
}


def test_profile_suggestion_from_experience():
    assert services.suggest_profile(Decimal("1.5")) == "junior"
    assert services.suggest_profile(Decimal("4")) == "mid"
    assert services.suggest_profile(Decimal("8")) == "senior"
    assert services.suggest_profile(None, "senior") == "senior"


def test_allocate_spreads_total():
    assert sum(services.allocate(20, [2, 2, 1])) == 20
    assert services.allocate(2, [1, 1, 1]) == [1, 1, 0]


def test_jd_prefill_page(staff_client, admin_user, application):
    r = staff_client(admin_user).get(f"/assessments/new/?application={application.pk}")
    assert r.status_code == 200
    body = r.content.decode()
    assert "Django" in body and "Docker" in body and "On resume" in body
    rows, profile = services.prefill_from_application(application)
    assert profile == "mid" and sum(r.mcq for r in rows) == 20
    assert rows[0].mcq > rows[2].mcq  # core weighted above nice-to-have


def test_create_valid_starts_generation(staff_client, admin_user, application, no_ai_jobs):
    r = staff_client(admin_user).post("/assessments/new/", {**BASE, "application": str(application.pk)})
    assert r.status_code == 302 and "/generating/" in r["Location"]
    a = Assessment.objects.get()
    assert a.status == AssessmentStatus.GENERATING and a.purpose == "jd_based"
    assert a.question_count == 11 and a.coding_count == 1
    assert {"name": "Python", "count": 1, "type": "coding"} in a.skills
    assert a.difficulty_mix == {"easy": 30, "medium": 50, "hard": 20}
    assert a.proctoring.layer1_enabled and not a.proctoring.layer2_enabled and a.proctoring.frozen_at is None
    assert a.org_candidate_id == application.org_candidate_id and a.jd_id == application.jd_id
    assert no_ai_jobs[0][0] == "generate_paper"


def _post_errors(client, **over):
    data = {**BASE, **over}
    r = client.post("/assessments/new/", data)
    assert r.status_code == 200, "invalid setup must re-render the form"
    assert not Assessment.objects.exists()
    return r.content.decode()


def test_limits_enforced(staff_client, admin_user):
    c = staff_client(admin_user)
    assert "5 to 60" in _post_errors(c, skill_name=["Python"], skill_mcq=["3"], skill_coding=["0"])
    _post_errors(c, skill_name=["Python", "SQL"], skill_mcq=["40", "30"], skill_coding=["0", "0"])
    _post_errors(c, duration_min="200")
    _post_errors(c, duration_min="5")
    _post_errors(c, pass_threshold="95")
    _post_errors(c, pass_threshold="20")
    _post_errors(c, difficulty_profile="custom", mix_easy="30", mix_medium="30", mix_hard="30")
    _post_errors(c, skill_name=["Python", "python"], skill_mcq=["5", "5"], skill_coding=["0", "0"])


def test_custom_mix_saved(staff_client, admin_user):
    r = staff_client(admin_user).post("/assessments/new/", {**BASE, "difficulty_profile": "custom", "mix_easy": "20",
                                                            "mix_medium": "40", "mix_hard": "40"})
    assert r.status_code == 302
    assert Assessment.objects.get().difficulty_mix == {"easy": 20, "medium": 40, "hard": 40}


def test_generation_failure_offers_retry_and_bank(staff_client, admin_user):
    a = Assessment.objects.create(title="T", created_by=admin_user, status=AssessmentStatus.DRAFT,
                                  generation_error="AI timeout",
                                  skills=[{"name": "Python", "count": 5, "type": "mcq"}], question_count=5)
    c = staff_client(admin_user)
    r = c.get(f"/assessments/{a.pk}/generating/")
    assert r.status_code == 200 and b"Build from bank only" in r.content
    for i in range(6):
        make_mcq(status=QuestionStatus.APPROVED, difficulty=["easy", "medium", "hard"][i % 3])
    r = c.post(f"/assessments/{a.pk}/generating/from-bank/")
    a.refresh_from_db()
    assert a.status == AssessmentStatus.REVIEW and a.items.count() == 5
    assert set(a.items.values_list("source", flat=True)) == {"bank"}


def test_generating_status_redirects_when_ready(staff_client, admin_user):
    a = Assessment.objects.create(title="T", created_by=admin_user, status=AssessmentStatus.REVIEW)
    r = staff_client(admin_user).get(f"/assessments/{a.pk}/generating/status/", HTTP_HX_REQUEST="true")
    assert r["HX-Redirect"].endswith(f"/assessments/{a.pk}/review/")
