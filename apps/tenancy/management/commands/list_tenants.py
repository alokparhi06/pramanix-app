"""CLI fallback: list tenants in this install."""
from django.core.management.base import BaseCommand

from apps.tenancy.models import Client


class Command(BaseCommand):
    help = "List tenants with status, plan and primary domain."

    def add_arguments(self, parser):
        parser.add_argument("--status", default="", help="Filter by status")

    def handle(self, *args, **opts):
        qs = Client.objects.exclude(schema_name="public").order_by("slug").prefetch_related("domains")
        if opts["status"]:
            qs = qs.filter(status=opts["status"])
        self.stdout.write(f"{'slug':24} {'status':12} {'plan':12} {'schema':28} domain")
        n = 0
        for c in qs:
            primary = next((d.domain for d in c.domains.all() if d.is_primary), "")
            self.stdout.write(f"{c.slug:24} {c.status:12} {c.plan_code or '-':12} {c.schema_name:28} {primary}")
            n += 1
        self.stdout.write(f"{n} tenant(s)")
