"""Public schema: read-only copies of Control DB catalog data (v2 doc 7.1). Master copy lives in pmx_control."""
from __future__ import annotations

from django.db import models

from apps.core.models import BaseModel, CITextField, TimestampedModel, choice_check


class CatalogSkill(BaseModel):
    name = CITextField(unique=True)
    category = models.CharField(max_length=100, blank=True, default="")
    is_active = models.BooleanField(default=True)
    catalog_version = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_skills"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class CatalogSkillAlias(BaseModel):
    skill = models.ForeignKey(CatalogSkill, null=True, blank=True, on_delete=models.CASCADE, related_name="aliases")
    alias = CITextField(unique=True)
    status = models.CharField(max_length=20, default="approved")  # approved, pending
    catalog_version = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_skill_aliases"
        constraints = [choice_check("status", ["approved", "pending"], "catalog_skill_aliases_status_chk")]


class CatalogPrompt(BaseModel):
    feature = models.CharField(max_length=60)
    version = models.PositiveIntegerField()
    system_prompt = models.TextField()
    user_template = models.TextField()
    json_schema = models.JSONField(default=dict, blank=True)
    model_tier = models.CharField(max_length=10, default="nano")  # nano (small), gen (large)
    is_active = models.BooleanField(default=True)
    catalog_version = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_prompts"
        constraints = [
            models.UniqueConstraint(fields=["feature", "version"], name="catalog_prompts_feature_version_uniq"),
            choice_check("model_tier", ["nano", "gen"], "catalog_prompts_tier_chk"),
        ]


class CatalogSetting(TimestampedModel):
    key = models.CharField(max_length=100, primary_key=True)
    value = models.JSONField(default=dict)
    version = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_settings"


class CatalogPlan(BaseModel):
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    hr_seats = models.PositiveIntegerField(null=True, blank=True)
    assessments_per_month = models.PositiveIntegerField(null=True, blank=True)
    ai_tokens_per_month = models.PositiveBigIntegerField(null=True, blank=True)
    coding_enabled = models.BooleanField(default=True)
    proctoring_layers_allowed = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    catalog_version = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_plans"


class CatalogVersion(TimestampedModel):
    kind = models.CharField(max_length=20, primary_key=True)  # skills, prompts, settings, plans
    version = models.PositiveIntegerField(default=0)
    synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "catalog_versions"
