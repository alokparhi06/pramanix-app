"""PRD 8.1 match score: hand-computed cases."""
from __future__ import annotations

import pytest

from apps.ai.services import compute_match, match_breakdown


def test_full_example():
    jd = [{"name": "Python", "importance": "core", "weight": 2, "expected_years": 3},
          {"name": "Django", "importance": "core", "weight": 1, "expected_years": None},
          {"name": "Docker", "importance": "nice", "weight": 1, "expected_years": None},
          {"name": "AWS", "importance": "nice", "weight": 1, "expected_years": None}]
    cand = [{"name": "python", "years": 4}, {"name": "Django", "years": 1}, {"name": "Docker", "years": None}]
    r = match_breakdown(jd, cand, experience_years=5, experience_min=3, experience_max=6, seniority="mid",
                        similarity=0.5)
    # core 50; nice 1/2*15=7.5; exp 15; depth (2*1 + 1*(1/3))/3*10=7.78; semantic 5 -> 85.28
    assert r["parts"] == {"core": 50.0, "nice": 7.5, "experience": 15.0, "depth": 7.8, "semantic": 5.0}
    assert r["score"] == 85
    assert r["matched"] == ["Python", "Docker"]
    assert r["partial"] == ["Django"]
    assert r["missing"] == ["AWS"]


def test_missing_core_and_experience_gap():
    jd = [{"name": "Python", "importance": "core", "weight": 1, "expected_years": 2},
          {"name": "Java", "importance": "core", "weight": 3, "expected_years": 2}]
    cand = [{"name": "Python", "years": None}]
    r = match_breakdown(jd, cand, experience_years=1, experience_min=3, experience_max=6, seniority="mid",
                        similarity=0.31)
    # core 12.5; nice group empty -> 15; exp gap 2 -> 5; depth unknown years 0.5 -> 5; semantic 3.1
    assert r["parts"] == {"core": 12.5, "nice": 15.0, "experience": 5.0, "depth": 5.0, "semantic": 3.1}
    assert r["score"] == 41
    assert r["missing"] == ["Java"]


def test_far_outside_range_and_no_skills():
    r = match_breakdown([], [], experience_years=12, experience_min=2, experience_max=5, seniority="mid",
                        similarity=-0.4)
    assert r["parts"] == {"core": 0.0, "nice": 0.0, "experience": 0.0, "depth": 0.0, "semantic": 0.0}
    assert r["score"] == 0


def test_above_range_linear():
    r = match_breakdown([], [], experience_years=7.5, experience_min=2, experience_max=6, seniority="mid",
                        similarity=1)
    assert r["parts"]["experience"] == 7.5
    assert r["parts"]["semantic"] == 10.0


def test_default_expected_years_by_seniority():
    jd = [{"name": "Go", "importance": "core", "weight": 1, "expected_years": None}]
    cand = [{"name": "Go", "years": 4}]
    senior = match_breakdown(jd, cand, experience_years=4, experience_min=0, experience_max=10,
                             seniority="senior", similarity=0)
    junior = match_breakdown(jd, cand, experience_years=4, experience_min=0, experience_max=10,
                             seniority="junior", similarity=0)
    assert senior["partial"] == ["Go"] and senior["parts"]["depth"] == 8.0
    assert junior["matched"] == ["Go"] and junior["parts"]["depth"] == 10.0


@pytest.mark.django_db
def test_compute_match_on_models(catalog, application):
    from apps.ai.services import extract_jd, parse_resume

    extract_jd(application.jd)
    parse_resume(application.org_candidate)
    application.refresh_from_db()
    compute_match(application)
    application.refresh_from_db()
    b = application.match_breakdown
    assert 0 <= application.match_score <= 100
    assert set(b["parts"]) == {"core", "nice", "experience", "depth", "semantic"}
    assert "Python" in b["matched"] + b["partial"]
    assert "REST APIs" in b["missing"] and "AWS" in b["matched"]  # AWS via certification line
    assert application.status == "scanned"
