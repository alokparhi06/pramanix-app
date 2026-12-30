"""Client schema: question bank (MCQ and coding), assessments, papers, proctoring profiles, invitations.

PRD AIG-*, COD-*, PRC-01, INV-*.
"""
from __future__ import annotations

from django.contrib.postgres.fields import ArrayField
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from apps.core.models import BaseModel, CITextField, TimestampedModel, choice_check


class QuestionType(models.TextChoices):
    MCQ_SINGLE = "mcq_single", "Single choice"
    MCQ_MULTI = "mcq_multi", "Multiple choice"
    TRUE_FALSE = "true_false", "True / False"
    CODING = "coding", "Coding"


class Difficulty(models.TextChoices):
    EASY = "easy", "Easy"
    MEDIUM = "medium", "Medium"
    HARD = "hard", "Hard"


class QuestionSource(models.TextChoices):
    AI = "ai", "AI"
    BANK = "bank", "Bank"
    MANUAL = "manual", "Manual"


class QuestionStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    APPROVED = "approved", "Approved"
    RETIRED = "retired", "Retired"


class Question(BaseModel):
    """A question. Drafts belong to one paper under review; approval adds it to the org bank (AIG-07)."""

    type = models.CharField(max_length=20, choices=QuestionType.choices, default=QuestionType.MCQ_SINGLE)
    title = models.CharField(max_length=300, blank=True, default="")  # coding problems
    text = models.TextField()  # question text or problem statement (markdown)
    skill_name = CITextField()
    catalog_skill_id = models.UUIDField(null=True, blank=True)
    difficulty = models.CharField(max_length=10, choices=Difficulty.choices, default=Difficulty.MEDIUM)
    explanation = models.TextField(blank=True, default="")
    default_points = models.DecimalField(max_digits=5, decimal_places=2, default=1)
    source = models.CharField(max_length=10, choices=QuestionSource.choices, default=QuestionSource.AI)
    status = models.CharField(max_length=10, choices=QuestionStatus.choices, default=QuestionStatus.DRAFT)
    language = models.CharField(max_length=15, default="en")  # content language
    content_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    embedding = ArrayField(models.FloatField(), null=True, blank=True)
    times_served = models.PositiveIntegerField(default=0, db_default=0)
    times_correct = models.PositiveIntegerField(default=0, db_default=0)
    origin_question = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    retired_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "questions"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "skill_name", "type", "difficulty"], name="questions_bank_idx")]
        constraints = [
            choice_check("type", QuestionType, "questions_type_chk"),
            choice_check("difficulty", Difficulty, "questions_difficulty_chk"),
            choice_check("source", QuestionSource, "questions_source_chk"),
            choice_check("status", QuestionStatus, "questions_status_chk"),
        ]

    def __str__(self) -> str:
        return (self.title or self.text)[:80]

    @property
    def is_coding(self) -> bool:
        return self.type == QuestionType.CODING

    @property
    def p_value(self) -> float | None:
        return (self.times_correct / self.times_served) if self.times_served else None


class QuestionMcq(BaseModel):
    """One option of a choice question (mcq_single, mcq_multi, true_false)."""

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="options")
    position = models.PositiveSmallIntegerField()
    text = models.TextField()
    is_correct = models.BooleanField(default=False)

    class Meta:
        db_table = "question_mcq"
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["question", "position"], name="question_mcq_pos_uniq")]


class VerificationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PASSED = "passed", "Passed"
    FAILED = "failed", "Failed"
    NEEDS_FIX = "needs_fix", "Needs manual fix"


class CodingLanguage(models.TextChoices):
    CSHARP = "csharp", "C#"
    JAVA = "java", "Java"
    PYTHON = "python", "Python"
    JAVASCRIPT = "javascript", "JavaScript"


class CodingProblem(TimestampedModel):
    question = models.OneToOneField(Question, primary_key=True, on_delete=models.CASCADE, related_name="coding")
    input_format = models.TextField(blank=True, default="")
    output_format = models.TextField(blank=True, default="")
    constraints = models.TextField(blank=True, default="")
    examples = models.JSONField(default=list, blank=True)
    time_limit_ms = models.PositiveIntegerField(
        default=2000, validators=[MinValueValidator(1000), MaxValueValidator(10000)])
    memory_mb = models.PositiveIntegerField(default=256, validators=[MinValueValidator(64), MaxValueValidator(512)])
    allowed_languages = models.JSONField(default=list)
    reference_language = models.CharField(max_length=20, choices=CodingLanguage.choices, default=CodingLanguage.PYTHON)
    reference_solution_enc = models.TextField(blank=True, default="")
    verification_status = models.CharField(max_length=20, choices=VerificationStatus.choices,
                                           default=VerificationStatus.PENDING)
    verification_attempts = models.PositiveSmallIntegerField(default=0, db_default=0)
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_detail = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "coding_problems"
        constraints = [
            choice_check("verification_status", VerificationStatus, "coding_problems_verif_chk"),
            models.CheckConstraint(condition=Q(time_limit_ms__gte=1000, time_limit_ms__lte=10000),
                                   name="coding_problems_time_chk"),
            models.CheckConstraint(condition=Q(memory_mb__gte=64, memory_mb__lte=512), name="coding_problems_mem_chk"),
        ]


class ProblemStarterCode(BaseModel):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="starter_codes")
    language = models.CharField(max_length=20, choices=CodingLanguage.choices)
    code = models.TextField(blank=True, default="")

    class Meta:
        db_table = "problem_starter_codes"
        constraints = [
            models.UniqueConstraint(fields=["question", "language"], name="problem_starter_codes_uniq"),
            choice_check("language", CodingLanguage, "problem_starter_codes_lang_chk"),
        ]


class ProblemTestCase(BaseModel):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="test_cases")
    visibility = models.CharField(max_length=10, default="hidden")  # visible, hidden
    input = models.TextField(blank=True, default="")
    expected_output = models.TextField(blank=True, default="")
    weight = models.DecimalField(max_digits=5, decimal_places=2, default=1)
    sequence = models.PositiveSmallIntegerField(default=0)
    explanation = models.TextField(blank=True, default="")

    class Meta:
        db_table = "problem_test_cases"
        ordering = ["visibility", "sequence"]
        constraints = [choice_check("visibility", ["visible", "hidden"], "problem_test_cases_vis_chk")]


class Purpose(models.TextChoices):
    JD_BASED = "jd_based", "JD-based"
    SKILL_BASED = "skill_based", "Skill-based"
    TEMPLATE = "template", "Template"


class AssessmentStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    GENERATING = "generating", "Generating"
    REVIEW = "review", "Review"
    APPROVED = "approved", "Approved"
    ARCHIVED = "archived", "Archived"


class DifficultyProfile(models.TextChoices):
    JUNIOR = "junior", "Junior"
    MID = "mid", "Mid"
    SENIOR = "senior", "Senior"
    CUSTOM = "custom", "Custom"


class Assessment(BaseModel):
    title = models.CharField(max_length=300)
    purpose = models.CharField(max_length=20, choices=Purpose.choices, default=Purpose.JD_BASED)
    status = models.CharField(max_length=20, choices=AssessmentStatus.choices, default=AssessmentStatus.DRAFT)
    jd = models.ForeignKey("hiring.JobDescription", null=True, blank=True, on_delete=models.SET_NULL,
                           related_name="assessments")
    application = models.ForeignKey("hiring.Application", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="assessments")
    org_candidate = models.ForeignKey("hiring.OrgCandidate", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="assessments")
    template = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    language = models.CharField(max_length=15, default="en")
    skills = models.JSONField(default=list)  # [{"name": "Python", "count": 4, "type": "mcq"|"coding"}]
    difficulty_profile = models.CharField(max_length=10, choices=DifficultyProfile.choices,
                                          default=DifficultyProfile.MID)
    difficulty_mix = models.JSONField(default=dict)  # {"easy": 30, "medium": 50, "hard": 20}
    question_count = models.PositiveSmallIntegerField(default=20, validators=[MinValueValidator(5),
                                                                                MaxValueValidator(60)])
    coding_count = models.PositiveSmallIntegerField(default=0)
    duration_min = models.PositiveSmallIntegerField(default=30, validators=[MinValueValidator(10),
                                                                              MaxValueValidator(180)])
    pass_threshold = models.PositiveSmallIntegerField(default=60, validators=[MinValueValidator(30),
                                                                                MaxValueValidator(90)])
    negative_marking = models.BooleanField(default=False)
    bank_mix_pct = models.PositiveSmallIntegerField(default=50, validators=[MaxValueValidator(100)])
    ai_instruction = models.TextField(blank=True, default="")
    generation_progress = models.PositiveSmallIntegerField(default=0)
    generation_error = models.TextField(blank=True, default="")
    created_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "assessments"
        ordering = ["-created_at"]
        constraints = [
            choice_check("purpose", Purpose, "assessments_purpose_chk"),
            choice_check("status", AssessmentStatus, "assessments_status_chk"),
            choice_check("difficulty_profile", DifficultyProfile, "assessments_profile_chk"),
            models.CheckConstraint(condition=Q(duration_min__gte=10, duration_min__lte=180),
                                   name="assessments_duration_chk"),
            models.CheckConstraint(condition=Q(pass_threshold__gte=30, pass_threshold__lte=90),
                                   name="assessments_pass_chk"),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def is_frozen(self) -> bool:
        return self.status in (AssessmentStatus.APPROVED, AssessmentStatus.ARCHIVED)


class Section(models.TextChoices):
    MCQ = "mcq", "MCQ"
    CODING = "coding", "Coding"


class AssessmentQuestion(BaseModel):
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="items")
    question = models.ForeignKey(Question, on_delete=models.PROTECT, related_name="+")
    section = models.CharField(max_length=10, choices=Section.choices, default=Section.MCQ)
    sequence = models.PositiveSmallIntegerField(default=0)
    points = models.DecimalField(max_digits=5, decimal_places=2, default=1)
    time_limit_sec = models.PositiveIntegerField(null=True, blank=True)
    source = models.CharField(max_length=10, choices=QuestionSource.choices, default=QuestionSource.AI)
    snapshot = models.JSONField(default=dict, blank=True)  # frozen content at approval
    validation_issues = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = "assessment_questions"
        ordering = ["section", "sequence"]
        constraints = [
            models.UniqueConstraint(fields=["assessment", "question"], name="assessment_questions_uniq"),
            choice_check("section", Section, "assessment_questions_section_chk"),
        ]


class AssessmentProctoring(TimestampedModel):
    """Per-assessment proctoring profile, pre-filled from org defaults and frozen when sent (PRC-01)."""

    assessment = models.OneToOneField(Assessment, primary_key=True, on_delete=models.CASCADE,
                                      related_name="proctoring")
    layer1_enabled = models.BooleanField(default=True)
    max_focus_events = models.PositiveSmallIntegerField(default=3)
    block_copy_paste = models.BooleanField(default=True)
    detect_second_monitor = models.BooleanField(default=True)
    layer2_enabled = models.BooleanField(default=False)
    snapshot_interval_sec = models.PositiveSmallIntegerField(default=45, validators=[MinValueValidator(30),
                                                                                       MaxValueValidator(60)])
    face_detection = models.BooleanField(default=True)
    mic_check = models.BooleanField(default=False)
    layer3_enabled = models.BooleanField(default=False)
    layer4_enabled = models.BooleanField(default=True)
    shuffle = models.BooleanField(default=True)
    per_question_timer = models.BooleanField(default=False)
    no_back_navigation = models.BooleanField(default=False)
    frozen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "assessment_proctoring"

    def as_dict(self) -> dict:
        fields = ["layer1_enabled", "max_focus_events", "block_copy_paste", "detect_second_monitor",
                  "layer2_enabled", "snapshot_interval_sec", "face_detection", "mic_check", "layer3_enabled",
                  "layer4_enabled", "shuffle", "per_question_timer", "no_back_navigation"]
        return {f: getattr(self, f) for f in fields}


class InvitationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    IN_PROGRESS = "in_progress", "In progress"
    SUBMITTED = "submitted", "Submitted"
    EXPIRED = "expired", "Expired"
    SUPERSEDED = "superseded", "Superseded"


class Invitation(BaseModel):
    assessment = models.ForeignKey(Assessment, on_delete=models.PROTECT, related_name="invitations")
    org_candidate = models.ForeignKey("hiring.OrgCandidate", on_delete=models.PROTECT, related_name="invitations")
    application = models.ForeignKey("hiring.Application", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="invitations")
    candidate_id = models.UUIDField(db_index=True)  # public.candidates by value
    token_hash = models.CharField(max_length=64, unique=True)
    token_enc = models.TextField(blank=True, default="")  # for HR copy-link (INV-01)
    status = models.CharField(max_length=20, choices=InvitationStatus.choices, default=InvitationStatus.PENDING)
    expires_at = models.DateTimeField()
    message = models.TextField(blank=True, default="")
    sent_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    sent_at = models.DateTimeField(null=True, blank=True)
    email_sent = models.BooleanField(default=False)
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    superseded_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reissue_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reissue_reason = models.CharField(max_length=500, blank=True, default="")
    consent_declined_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "invitations"
        ordering = ["-created_at"]
        constraints = [choice_check("status", InvitationStatus, "invitations_status_chk")]
