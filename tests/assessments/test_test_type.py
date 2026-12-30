"""Test type switch (MCQ only / MCQ + Coding / Coding only) on the setup screen."""
from apps.assessments.services import MIN_QUESTIONS, SkillRow, apply_test_type


def rows():
    return [SkillRow(name="Azure", mcq=3), SkillRow(name=".NET", mcq=3), SkillRow(name="Scrum", mcq=3)]


def test_mcq_unchanged():
    out, extra = apply_test_type(rows(), "mcq")
    assert [r.coding for r in out] == [0, 0, 0] and extra == 0


def test_mixed_puts_coding_on_code_friendly_skill():
    out, extra = apply_test_type(rows(), "mixed")
    coding = {r.name: r.coding for r in out}
    assert coding[".NET"] == 1 and coding["Azure"] == 0 and coding["Scrum"] == 0 and extra == 15


def test_coding_only_meets_minimum():
    out, extra = apply_test_type(rows(), "coding")
    assert all(r.mcq == 0 for r in out)
    assert sum(r.coding for r in out) == MIN_QUESTIONS and extra == 15 * MIN_QUESTIONS


def test_setup_page_and_mixed_paper(tenant, admin_user, staff_client, settings):
    """Mixed paper end to end with the fake AI + fake Judge0: coding item generated and verified."""
    from apps.ai.services import generate_paper
    from apps.assessments.models import Assessment, Section
    from apps.hiring.models import OrgCandidate

    oc = OrgCandidate.objects.create(email="mix@example.com", name="Mix", owner=admin_user, total_experience_years=5)
    oc.skills.create(skill_name=".NET", years=5)
    oc.skills.create(skill_name="Azure", years=4)
    c = staff_client(admin_user)
    html = c.get(f"/assessments/new/?candidate={oc.pk}&type=mixed").content.decode()
    assert "MCQ + Coding" in html and 'name="skill_coding" value="1"' in html

    a = Assessment.objects.create(title="Mixed", purpose="skill_based", org_candidate=oc, created_by=admin_user,
                                  skills=[{"name": ".NET", "count": 4, "type": "mcq"},
                                          {"name": ".NET", "count": 1, "type": "coding"}],
                                  question_count=5, coding_count=1, bank_mix_pct=0)
    generate_paper(a)
    coding = a.items.filter(section=Section.CODING)
    assert coding.count() == 1
    assert coding.first().question.coding.verification_status == "passed"
