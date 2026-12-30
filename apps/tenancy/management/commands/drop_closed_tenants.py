"""CLI fallback: drop schemas of closed tenants whose grace period has ended."""
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.tenancy.models import Client, ClientStatus
from apps.tenancy.services import drop_closed_schemas


class Command(BaseCommand):
    help = "List (or with --confirm, drop) schemas of closed tenants past their drop_after date."

    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true", help="Actually drop the schemas")

    def handle(self, *args, **opts):
        due = list(Client.objects.filter(status=ClientStatus.CLOSED, drop_after__lte=timezone.now()).order_by("slug"))
        if not due:
            self.stdout.write("No closed tenants are due for dropping.")
            return
        for c in due:
            closed = f"{c.closed_at:%Y-%m-%d}" if c.closed_at else "?"
            self.stdout.write(f"  {c.slug} (schema {c.schema_name}, closed {closed})")
        if not opts["confirm"]:
            self.stdout.write(self.style.WARNING("Dry run. Re-run with --confirm to drop these schemas."))
            return
        dropped = drop_closed_schemas()
        self.stdout.write(self.style.SUCCESS(f"Dropped {len(dropped)} schema(s): {', '.join(dropped)}"))
