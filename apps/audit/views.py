"""Audit log UI (DAT-01): Org Admin only. Filters, pagination, JSON detail drawer, CSV export."""
from __future__ import annotations

import csv
import json
from datetime import datetime, time, timedelta

from django.core.paginator import Paginator
from django.http import StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from apps.accounts.permissions import org_admin_required

from .models import AuditLog
from .services import audit

PAGE_SIZE = 50


def _parse_date(value: str):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def filtered_queryset(params):
    qs = AuditLog.objects.all().order_by("-created_at", "-id")
    f = {k: (params.get(k) or "").strip() for k in ("actor", "action", "entity", "date_from", "date_to")}
    if f["actor"]:
        qs = qs.filter(actor_email__icontains=f["actor"])
    if f["action"]:
        qs = qs.filter(action__startswith=f["action"])
    if f["entity"]:
        qs = qs.filter(entity_type=f["entity"])
    tz = timezone.get_current_timezone()
    d_from, d_to = _parse_date(f["date_from"]), _parse_date(f["date_to"])
    if d_from:
        qs = qs.filter(created_at__gte=timezone.make_aware(datetime.combine(d_from, time.min), tz))
    if d_to:
        qs = qs.filter(created_at__lt=timezone.make_aware(datetime.combine(d_to + timedelta(days=1), time.min), tz))
    return qs, f


@org_admin_required
@require_GET
def audit_list(request):
    qs, filters = filtered_queryset(request.GET)
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    prefixes = sorted({a.split(".")[0] + "." for a in AuditLog.objects.values_list("action", flat=True).distinct()})
    entities = sorted(e for e in AuditLog.objects.exclude(entity_type="").values_list("entity_type", flat=True)
                      .distinct())
    query = request.GET.copy()
    query.pop("page", None)
    rows = [{"log": log, "detail_json": json.dumps(log.detail or {}, indent=2, ensure_ascii=False, default=str)}
            for log in page.object_list]
    return render(request, "audit/list.html", {
        "page": page, "rows": rows, "filters": filters, "prefixes": prefixes, "entities": entities,
        "query": query.urlencode(), "total": page.paginator.count,
    })


class _Echo:
    def write(self, value):
        return value


@org_admin_required
@require_GET
def audit_export(request):
    qs, filters = filtered_queryset(request.GET)
    audit(request, "audit.exported", detail={"filters": filters, "rows": qs.count()})
    writer = csv.writer(_Echo())

    def rows():
        yield "﻿"
        yield writer.writerow(["created_at", "actor_type", "actor_email", "action", "entity_type", "entity_id",
                               "ip", "detail"])
        for log in qs.iterator(chunk_size=500):
            yield writer.writerow([log.created_at.isoformat(), log.actor_type, log.actor_email, log.action,
                                   log.entity_type, log.entity_id, log.ip or "",
                                   json.dumps(log.detail or {}, ensure_ascii=False, default=str)])

    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    resp = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="audit-log-{stamp}.csv"'
    return resp
