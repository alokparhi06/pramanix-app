"""Celery app. Every tenant task receives the schema name and runs inside schema_context."""
import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pramanix.settings")

app = Celery("pramanix")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.beat_schedule = {
    "heartbeat-every-5-min": {"task": "control_link.send_heartbeat", "schedule": 300},
    "catalog-sync-every-10-min": {"task": "control_link.sync_catalog", "schedule": 600},
    "outbox-flush-every-minute": {"task": "control_link.flush_outbox", "schedule": 60},
    "usage-nightly": {"task": "control_link.report_usage", "schedule": crontab(hour=1, minute=0)},
    "expire-invitations-hourly": {"task": "assessments.expire_invitations_all", "schedule": crontab(minute=5)},
    "invitation-reminders-hourly": {"task": "assessments.send_reminders_all", "schedule": crontab(minute=20)},
    "auto-submit-overdue-every-minute": {"task": "testing.auto_submit_overdue_all", "schedule": 60},
    "retention-nightly": {"task": "org.retention_all", "schedule": crontab(hour=2, minute=0)},
    "drop-closed-tenant-schemas-nightly": {"task": "tenancy.drop_closed_schemas", "schedule": crontab(hour=3, minute=0)},
    "candidate-deletions-daily": {"task": "candidates_global.process_deletions", "schedule": crontab(hour=4, minute=0)},
    "tenant-outbox-every-minute": {"task": "audit.flush_tenant_outbox_all", "schedule": 60},
}
