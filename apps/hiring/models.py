"""Client schema: job descriptions, org candidates, skills and applications (PRD JD-*, CAN-*).

Embeddings are stored as double precision[] so the schema runs on PostgreSQL without pgvector;
similarity is computed in Python (apps.ai.embeddings). A later migration can switch to vector(1536).
"""
from __future__ import annotations

from django.contrib.postgres.fields import ArrayField
from django.core.validators import MaxValueValidator
from django.db import models
from django.db.models import F, Q

from apps.core.models import BaseModel, CIEmailField, CITextField, choice_check


class JdStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    OPEN = "open", "Open"
    CLOSED = "closed", "Closed"


class EmploymentType(models.TextChoices):
    FULL_TIME = "full_time", "Full time"
    PART_TIME = "part_time", "Part time"
    CONTRACT = "contract", "Contract"
    INTERNSHIP = "internship", "Internship"


class Seniority(models.TextChoices):
    JUNIOR = "junior", "Junior"
    MID = "mid", "Mid"
    SENIOR = "senior", "Senior"


class JobDescription(BaseModel):
    title = models.CharField(max_length=200)
    department = models.CharField(max_length=120, blank=True, default="")
    location = models.CharField(max_length=120, blank=True, default="")
    employment_type = models.CharField(max_length=20, choices=EmploymentType.choices, default=EmploymentType.FULL_TIME)
    experience_min = models.DecimalField(max_digits=4, decimal_places=1, default=0)
    experience_max = models.DecimalField(max_digits=4, decimal_places=1, default=5)
    description_text = models.TextField()
    source_file_path = models.CharField(max_length=300, blank=True, default="")
    seniority = models.CharField(max_length=10, choices=Seniority.choices, blank=True, default="")
    status = models.CharField(max_length=10, choices=JdStatus.choices, default=JdStatus.DRAFT)
    extraction_status = models.CharField(max_length=20, default="none")  # none, pending, done, failed
    embedding = ArrayField(models.FloatField(), null=True, blank=True)
    owner = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    opened_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "job_descriptions"
        ordering = ["-created_at"]
        constraints = [
            choice_check("status", JdStatus, "job_descriptions_status_chk"),
            choice_check("employment_type", EmploymentType, "job_descriptions_emp_type_chk"),
            models.CheckConstraint(condition=Q(experience_min__lte=F("experience_max")),
                                   name="job_descriptions_exp_range_chk"),
        ]

    def __str__(self) -> str:
        return self.title


class Importance(models.TextChoices):
    CORE = "core", "Core"
    NICE = "nice", "Nice to have"


class JdSkill(BaseModel):
    jd = models.ForeignKey(JobDescription, on_delete=models.CASCADE, related_name="skills")
    skill_name = CITextField()
    catalog_skill_id = models.UUIDField(null=True, blank=True)  # public.catalog_skills by value
    importance = models.CharField(max_length=10, choices=Importance.choices, default=Importance.CORE)
    weight = models.DecimalField(max_digits=4, decimal_places=2, default=1)
    expected_years = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)

    class Meta:
        db_table = "jd_skills"
        ordering = ["importance", "skill_name"]
        constraints = [
            models.UniqueConstraint(fields=["jd", "skill_name"], name="jd_skills_jd_skill_uniq"),
            choice_check("importance", Importance, "jd_skills_importance_chk"),
        ]


class ParseStatus(models.TextChoices):
    NONE = "none", "No resume"
    PENDING = "pending", "Parsing"
    PARSED = "parsed", "Parsed"
    FAILED = "failed", "Failed"


class OrgCandidate(BaseModel):
    """The candidate as known inside this organisation; one per person (CAN-02)."""

    candidate_id = models.UUIDField(null=True, blank=True, db_index=True)  # public.candidates by value
    email = CIEmailField(unique=True)
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=True, default="")
    location = models.CharField(max_length=120, blank=True, default="")
    current_title = models.CharField(max_length=200, blank=True, default="")
    total_experience_years = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    resume_path = models.CharField(max_length=300, blank=True, default="")
    resume_filename = models.CharField(max_length=255, blank=True, default="")
    resume_text = models.TextField(blank=True, default="")
    resume_sha256 = models.CharField(max_length=64, blank=True, default="")
    parsed = models.JSONField(default=dict, blank=True)  # roles, education, certifications, summary
    parse_status = models.CharField(max_length=10, choices=ParseStatus.choices, default=ParseStatus.NONE)
    parse_error = models.CharField(max_length=500, blank=True, default="")
    embedding = ArrayField(models.FloatField(), null=True, blank=True)
    owner = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    notes = models.TextField(blank=True, default="")
    anonymised_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "org_candidates"
        ordering = ["-created_at"]
        constraints = [choice_check("parse_status", ParseStatus, "org_candidates_parse_status_chk")]

    def __str__(self) -> str:
        return self.name


class SkillSource(models.TextChoices):
    AI = "ai", "AI"
    HR = "hr", "HR"


class CandidateSkill(BaseModel):
    org_candidate = models.ForeignKey(OrgCandidate, on_delete=models.CASCADE, related_name="skills")
    skill_name = CITextField()
    catalog_skill_id = models.UUIDField(null=True, blank=True)
    years = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    source = models.CharField(max_length=5, choices=SkillSource.choices, default=SkillSource.AI)

    class Meta:
        db_table = "candidate_skills"
        ordering = ["skill_name"]
        constraints = [
            models.UniqueConstraint(fields=["org_candidate", "skill_name"], name="candidate_skills_uniq"),
            choice_check("source", SkillSource, "candidate_skills_source_chk"),
        ]


class ApplicationStatus(models.TextChoices):
    ADDED = "added", "Added"
    SCANNED = "scanned", "Scanned"
    ASSESSMENT_SENT = "assessment_sent", "Assessment sent"
    IN_PROGRESS = "in_progress", "In progress"
    SUBMITTED = "submitted", "Submitted"
    SHORTLISTED = "shortlisted", "Shortlisted"
    REJECTED = "rejected", "Rejected"


class Application(BaseModel):
    """An org candidate considered for one JD; holds the match score and pipeline status (CAN-04, CAN-07)."""

    jd = models.ForeignKey(JobDescription, on_delete=models.CASCADE, related_name="applications")
    org_candidate = models.ForeignKey(OrgCandidate, on_delete=models.CASCADE, related_name="applications")
    status = models.CharField(max_length=20, choices=ApplicationStatus.choices, default=ApplicationStatus.ADDED)
    match_score = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MaxValueValidator(100)])
    match_breakdown = models.JSONField(default=dict, blank=True)
    status_note = models.CharField(max_length=500, blank=True, default="")
    status_changed_at = models.DateTimeField(null=True, blank=True)
    owner = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "applications"
        ordering = ["-match_score", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["jd", "org_candidate"], name="applications_jd_candidate_uniq"),
            choice_check("status", ApplicationStatus, "applications_status_chk"),
            models.CheckConstraint(condition=Q(match_score__isnull=True) | Q(match_score__lte=100),
                                   name="applications_match_score_chk"),
        ]
