"""CLI fallback: show one tenant's status."""
import json

from django.core.management.base import BaseCommand, CommandError

from apps.tenancy.ops import tenant_snapshot
from apps.tenancy.services import ProvisioningError, get_client


class Command(BaseCommand):
    help = "Show a tenant's status, plan, domains and schema version."

    def add_arguments(self, parser):
        parser.add_argument("--slug", required=True)
        parser.add_argument("--json", action="store_true", help="Print JSON")

    def handle(self, *args, **opts):
        try:
            snap = tenant_snapshot(get_client(opts["slug"]))
        except ProvisioningError as exc:
            raise CommandError(str(exc))
        if opts["json"]:
            self.stdout.write(json.dumps(snap, indent=2))
            return
        for key, value in snap.items():
            self.stdout.write(f"{key:18} {value}")
