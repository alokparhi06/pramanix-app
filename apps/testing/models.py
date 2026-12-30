"""Client schema: sittings, answers, coding submissions, proctoring and results (PRD TST, ACH, COD, PRC, RES)."""
from __future__ import annotations

from django.db import models
from django.db.models import Q

from apps.core.models import BaseModel, choice_check


class AttemptStatus(models.TextChoices):
    IN_PROGRESS = "in_progress", "In progress"
    SUBMITTED = "submitted", "Submitted"


class SubmitReason(models.TextChoices):
    MANUAL = "manual", "Submitted by candidate"
    TIMEOUT = "timeout", "Time ran out"
    FOCUS_LIMIT = "focus_limit", "Focus limit reached"
    SUPERSEDED = "superseded", "Superseded by re-issue"


class ProctoringStatus(models.TextChoices):
    NONE = "none", "None"
    ACTIVE = "active", "Active"
    PAUSED = "paused", "Paused"


class Attempt(BaseModel):
    """One sitting of one invitation; the server owns the deadline (TST-03, TST-06)."""

    invitation = models.OneToOneField("assessments.Invitation", on_delete=models.PROTECT, related_name="attempt")
    assessment = models.ForeignKey("assessments.Assessment", on_delete=models.PROTECT, related_name="attempts")
    candidate_id = models.UUIDField(db_index=True)
    status = models.CharField(max_length=20, choices=AttemptStatus.choices, default=AttemptStatus.IN_PROGRESS)
    started_at = models.DateTimeField()
    deadline_at = models.DateTimeField()
    submitted_at = models.DateTimeField(null=True, blank=True)
    submit_reason = models.CharField(max_length=20, choices=SubmitReason.choices, blank=True, default="")
    question_order = models.JSONField(default=list)  # [question_id, ...] frozen per attempt
    option_orders = models.JSONField(default=dict)  # {question_id: [option_id, ...]}
    current_seq = models.PositiveSmallIntegerField(default=1)
    focus_events = models.PositiveSmallIntegerField(default=0, db_default=0)
    active_session_key = models.CharField(max_length=64, blank=True, default="")
    reference_photo_path = models.CharField(max_length=300, blank=True, default="")
    proctoring_status = models.CharField(max_length=10, choices=ProctoringStatus.choices,
                                         default=ProctoringStatus.NONE)
    paused_reason = models.CharField(max_length=40, blank=True, default="")
    start_ip = models.GenericIPAddressField(null=True, blank=True)
    last_ip = models.GenericIPAddressField(null=True, blank=True)
    proctoring = models.JSONField(default=dict, blank=True)  # frozen copy of the profile
    media_deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "attempts"
        ordering = ["-started_at"]
        constraints = [
            choice_check("status", AttemptStatus, "attempts_status_chk"),
            choice_check("submit_reason", list(SubmitReason.values) + [""], "attempts_submit_reason_chk"),
            choice_check("proctoring_status", ProctoringStatus, "attempts_proctoring_status_chk"),
        ]

    @property
    def is_open(self) -> bool:
        return self.status == AttemptStatus.IN_PROGRESS


class AttemptQuestion(BaseModel):
    """Server enforcement of order, per-question timers and no going back (PRC-08..10)."""

    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name="questions")
    question = models.ForeignKey("assessments.Question", on_delete=models.PROTECT, related_name="+")
    assessment_question = models.ForeignKey("assessments.AssessmentQuestion", on_delete=models.PROTECT,
                                            related_name="+")
    sequence = models.PositiveSmallIntegerField()
    served_at = models.DateTimeField(null=True, blank=True)
    deadline_at = models.DateTimeField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    marked_for_review = models.BooleanField(default=False)
    locked = models.BooleanField(default=False)

    class Meta:
        db_table = "attempt_questions"
        ordering = ["sequence"]
        constraints = [
            models.UniqueConstraint(fields=["attempt", "question"], name="attempt_questions_uniq"),
            models.UniqueConstraint(fields=["attempt", "sequence"], name="attempt_questions_seq_uniq"),
        ]


class AttemptSession(BaseModel):
    """Every device/browser session; one active at a time (ACH-04, PRC-06)."""

    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name="sessions")
    session_key = models.CharField(max_length=64)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=400, blank=True, default="")
    device_fingerprint = models.CharField(max_length=128, blank=True, default="")
    screen_count = models.PositiveSmallIntegerField(null=True, blank=True)
    started_at = models.DateTimeField()
    last_seen_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        db_table = "attempt_sessions"
        ordering = ["started_at"]


class Consent(BaseModel):
    """Proof of informed consent per invitation (TST-02, PRC-21)."""

    invitation = models.ForeignKey("assessments.Invitation", on_delete=models.CASCADE, related_name="consents")
    attempt = models.ForeignKey(Attempt, null=True, blank=True, on_delete=models.SET_NULL, related_name="consents")
    candidate_id = models.UUIDField()
    scopes = models.JSONField(default=dict)  # {"camera": true, "microphone": false, "screen": false, "events": true}
    text_version = models.CharField(max_length=20, default="v1")
    language = models.CharField(max_length=15, default="en")
    retention_days_shown = models.PositiveSmallIntegerField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    declined_at = models.DateTimeField(null=True, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=400, blank=True, default="")

    class Meta:
        db_table = "consents"


class Answer(BaseModel):
    """Choice answers (selected option ids). Saved on every change (TST-05)."""

    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name="answers")
    question = models.ForeignKey("assessments.Question", on_delete=models.PROTECT, related_name="+")
    selected = models.JSONField(default=list)
    is_correct = models.BooleanField(null=True, blank=True)
    points_awarded = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    time_spent_ms = models.PositiveIntegerField(default=0, db_default=0)
    change_count = models.PositiveSmallIntegerField(default=0, db_default=0)
    first_answered_at = models.DateTimeField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "answers"
        constraints = [models.UniqueConstraint(fields=["attempt", "question"], name="answers_attempt_question_uniq")]


class SubmissionStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    GRADED = "graded", "Graded"
    ERROR = "error", "Error"
    PENDING_REGRADE = "pending_regrade", "Pending regrade"


class CodingSubmission(BaseModel):
    """The final Submit per coding question per attempt (Runs are never stored) — COD-09, COD-13."""

    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name="coding_submissions")
    question = models.ForeignKey("assessments.Question", on_delete=models.PROTECT, related_name="+")
    language = models.CharField(max_length=20)
    source_code = models.TextField()
    status = models.CharField(max_length=20, choices=SubmissionStatus.choices, default=SubmissionStatus.QUEUED)
    submit_count = models.PositiveSmallIntegerField(default=1)
    passed_weight = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    total_weight = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    passed_cases = models.PositiveSmallIntegerField(default=0)
    total_cases = models.PositiveSmallIntegerField(default=0)
    points_earned = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    compile_output = models.TextField(blank=True, default="")
    judge0_batch_id = models.CharField(max_length=200, blank=True, default="")
    auto_submitted = models.BooleanField(default=False)
    grade_attempts = models.PositiveSmallIntegerField(default=0)
    submitted_at = models.DateTimeField()
    graded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "coding_submissions"
        constraints = [
            models.UniqueConstraint(fields=["attempt", "question"], name="coding_submissions_uniq"),
            choice_check("status", SubmissionStatus, "coding_submissions_status_chk"),
        ]


class CaseStatus(models.TextChoices):
    ACCEPTED = "accepted", "Accepted"
    WRONG_ANSWER = "wrong_answer", "Wrong answer"
    TIME_LIMIT = "time_limit", "Time limit exceeded"
    MEMORY_LIMIT = "memory_limit", "Memory limit exceeded"
    RUNTIME_ERROR = "runtime_error", "Runtime error"
    COMPILE_ERROR = "compile_error", "Compile error"


class SubmissionTestResult(BaseModel):
    submission = models.ForeignKey(CodingSubmission, on_delete=models.CASCADE, related_name="results")
    test_case = models.ForeignKey("assessments.ProblemTestCase", on_delete=models.CASCADE, related_name="+")
    passed = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=CaseStatus.choices)
    time_ms = models.PositiveIntegerField(null=True, blank=True)
    memory_kb = models.PositiveIntegerField(null=True, blank=True)
    stdout = models.TextField(blank=True, default="")

    class Meta:
        db_table = "submission_test_results"
        constraints = [
            models.UniqueConstraint(fields=["submission", "test_case"], name="submission_test_results_uniq"),
            choice_check("status", CaseStatus, "submission_test_results_status_chk"),
        ]


class Severity(models.TextChoices):
    INFO = "info", "Info"
    LOW = "low", "Low"
    MEDIUM = "medium", "Medium"
    HIGH = "high", "High"


class ProctoringEvent(models.Model):
    """Every monitoring event and periodic snapshot (PRD 8.9). 'counted' marks events used in the score."""

    id = models.BigAutoField(primary_key=True)
    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name="events")
    layer = models.PositiveSmallIntegerField(default=1)
    type = models.CharField(max_length=40)
    severity = models.CharField(max_length=10, choices=Severity.choices, default=Severity.LOW)
    question_seq = models.PositiveSmallIntegerField(null=True, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    snapshot_path = models.CharField(max_length=300, blank=True, default="")
    client_ts = models.DateTimeField(null=True, blank=True)
    server_ts = models.DateTimeField(auto_now_add=True)
    counted = models.BooleanField(default=False)
    weight_applied = models.PositiveSmallIntegerField(default=0)
    client_event_id = models.CharField(max_length=64, blank=True, default="")  # dedupe of browser batches

    class Meta:
        db_table = "proctoring_events"
        ordering = ["server_ts"]
        indexes = [models.Index(fields=["attempt", "type", "server_ts"], name="proctoring_events_att_idx")]
        constraints = [
            choice_check("severity", Severity, "proctoring_events_severity_chk"),
            models.CheckConstraint(condition=Q(layer__gte=1, layer__lte=4), name="proctoring_events_layer_chk"),
            models.UniqueConstraint(fields=["attempt", "client_event_id"], condition=~Q(client_event_id=""),
                                    name="proctoring_events_client_id_uniq"),
        ]


class Band(models.TextChoices):
    STRONG = "strong", "Strong"
    GOOD = "good", "Good"
    AVERAGE = "average", "Average"
    WEAK = "weak", "Weak"


class IntegrityLabel(models.TextChoices):
    HIGH = "high", "High"
    MEDIUM = "medium", "Medium"
    LOW = "low", "Low"


class Result(BaseModel):
    attempt = models.OneToOneField(Attempt, on_delete=models.CASCADE, related_name="result")
    total_points = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    earned_points = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    percentage = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    band = models.CharField(max_length=10, choices=Band.choices)
    passed = models.BooleanField(default=False)
    section_scores = models.JSONField(default=dict)
    skill_scores = models.JSONField(default=dict)
    answered_count = models.PositiveSmallIntegerField(default=0)
    correct_count = models.PositiveSmallIntegerField(default=0)
    time_used_sec = models.PositiveIntegerField(default=0)
    integrity_score = models.PositiveSmallIntegerField(default=100)
    integrity_label = models.CharField(max_length=10, choices=IntegrityLabel.choices, default=IntegrityLabel.HIGH)
    integrity_flags = models.JSONField(default=dict)
    coding_pending = models.BooleanField(default=False)
    verification_id = models.CharField(max_length=24, unique=True)
    recommendation = models.TextField(blank=True, default="")
    recommended_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="+")
    recommended_at = models.DateTimeField(null=True, blank=True)
    pdf_path = models.CharField(max_length=300, blank=True, default="")
    pdf_generated_at = models.DateTimeField(null=True, blank=True)
    similarity_flags = models.JSONField(default=list, blank=True)
    computed_at = models.DateTimeField()

    class Meta:
        db_table = "results"
        constraints = [
            choice_check("band", Band, "results_band_chk"),
            choice_check("integrity_label", IntegrityLabel, "results_integrity_label_chk"),
        ]
