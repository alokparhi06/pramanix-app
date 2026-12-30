"""CLI fallback (v2 doc 3): create a client schema, domain, bucket and default settings."""
from django.core.management.base import BaseCommand, CommandError

from apps.tenancy import ops
from apps.tenancy.services import ProvisioningError, ensure_public_client


class Command(BaseCommand):
    help = "Provision a tenant (idempotent by slug)."

    def add_arguments(self, parser):
        parser.add_argument("--slug", required=True)
        parser.add_argument("--name", required=True)
        parser.add_argument("--plan", default="")
        parser.add_argument("--language", default="en")

    def handle(self, *args, **opts):
        ensure_public_client()
        try:
            result = ops.provision(opts["slug"], opts["name"], plan_code=opts["plan"],
                                   default_language=opts["language"], actor_type="system")
        except ProvisioningError as exc:
            raise CommandError(str(exc))
        c = result.client
        verb = "created" if result.created else "already existed (re-checked)"
        self.stdout.write(self.style.SUCCESS(f"Tenant {c.slug} {verb}: schema {c.schema_name}, status {c.status}, "
                                             f"schema version {result.schema_version}"))
        for d in c.domains.values_list("domain", flat=True):
            self.stdout.write(f"  domain: {d}")
