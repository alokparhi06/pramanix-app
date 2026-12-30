"""Seed the public skill master, aliases and default AI prompts (idempotent).

    manage.py load_default_catalog

Existing rows are kept: skills get a category only when they have none, aliases are (re)pointed at their skill
and approved, and prompt version 1 of each feature is created only when missing.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction
from django_tenants.utils import get_public_schema_name, schema_context

from apps.ai import prompts, skilldata


def load_default_catalog() -> dict:
    from apps.catalog.models import CatalogPrompt, CatalogSkill, CatalogSkillAlias

    stats = {"skills": 0, "aliases": 0, "prompts": 0}
    with transaction.atomic():
        by_name = {}
        for name, category in skilldata.SKILLS:
            skill = CatalogSkill.objects.filter(name__iexact=name).first()
            if skill is None:
                skill = CatalogSkill.objects.create(name=name, category=category, is_active=True)
                stats["skills"] += 1
            elif not skill.category:
                skill.category = category
                skill.save(update_fields=["category", "updated_at"])
            by_name[name.lower()] = skill
        for alias, target in skilldata.ALIASES.items():
            skill = by_name.get(target.lower())
            if skill is None or alias.lower() == target.lower():
                continue
            if CatalogSkill.objects.filter(name__iexact=alias).exists():
                continue  # an alias may not shadow a real skill name
            row = CatalogSkillAlias.objects.filter(alias__iexact=alias).first()
            if row is None:
                CatalogSkillAlias.objects.create(alias=alias, skill=skill, status="approved")
                stats["aliases"] += 1
            elif row.skill_id is None or row.status != "approved":
                row.skill = skill
                row.status = "approved"
                row.save(update_fields=["skill", "status", "updated_at"])
        for feature in prompts.FEATURES:
            d = prompts.DEFAULTS[feature]
            _obj, created = CatalogPrompt.objects.get_or_create(
                feature=feature, version=1,
                defaults={"system_prompt": d["system"], "user_template": d["user"],
                          "json_schema": prompts.SCHEMAS.get(feature, {}), "model_tier": d["tier"],
                          "is_active": True})
            stats["prompts"] += int(created)
    return stats


class Command(BaseCommand):
    help = "Seed default catalog skills, skill aliases and AI prompts into the public schema (idempotent)."

    def handle(self, *args, **options):
        with schema_context(get_public_schema_name()):
            stats = load_default_catalog()
        self.stdout.write(self.style.SUCCESS(
            f"Catalog loaded: {stats['skills']} new skills, {stats['aliases']} new aliases, "
            f"{stats['prompts']} new prompts."))
