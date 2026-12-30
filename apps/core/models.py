"""Shared model building blocks.

Conventions (v2 doc section 6): snake_case, explicit db_table on every model, uuid primary keys,
timestamptz in UTC, created_at and updated_at on every table. Database defaults are also declared
(db_default) so rows inserted by hand or by SQL scripts get the same values.
"""
from __future__ import annotations

import uuid

from django.contrib.postgres.functions import RandomUUID
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now
from django.utils import timezone


class CITextField(models.TextField):
    """PostgreSQL citext (case-insensitive text). The citext extension is created by tenancy 0001."""

    description = "Case-insensitive text"

    def db_type(self, connection):  # noqa: D401
        return "citext"


class CIEmailField(CITextField):
    default_validators = [models.EmailField.default_validators[0]]

    def formfield(self, **kwargs):
        from django import forms

        return super().formfield(**{"form_class": forms.EmailField, **kwargs})


class BaseModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, db_default=RandomUUID(), editable=False)
    created_at = models.DateTimeField(default=timezone.now, db_default=Now(), editable=False)
    updated_at = models.DateTimeField(auto_now=True, db_default=Now())

    class Meta:
        abstract = True
        ordering = ["-created_at"]


class TimestampedModel(models.Model):
    """For tables whose primary key is not a uuid (singletons, keyed tables)."""

    created_at = models.DateTimeField(default=timezone.now, db_default=Now(), editable=False)
    updated_at = models.DateTimeField(auto_now=True, db_default=Now())

    class Meta:
        abstract = True


def choice_check(field: str, choices, name: str, allow_null: bool = False) -> models.CheckConstraint:
    """CHECK constraint so the SQL schema enforces the same enum as the Python choices."""
    values = [c[0] for c in choices.choices] if hasattr(choices, "choices") else list(choices)
    cond = Q(**{f"{field}__in": values})
    if allow_null:
        cond = cond | Q(**{f"{field}__isnull": True})
    return models.CheckConstraint(condition=cond, name=name)
