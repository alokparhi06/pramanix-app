"""Release step (v2 doc 10): shared migrations, then every tenant schema; failures reported per schema."""
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django_tenants.utils import schema_exists

from apps.tenancy.models import Client, ClientStatus
from apps.tenancy.services import _latest_schema_version


class Command(BaseCommand):
    help = "Run migrate_schemas --shared, then migrate each tenant schema separately and report failures."

    def add_arguments(self, parser):
        parser.add_argument("--skip-shared", action="store_true")
        parser.add_argument("--slug", action="append", default=[], help="Only these tenants (repeatable)")

    def handle(self, *args, **opts):
        verbosity = max(0, opts["verbosity"] - 1)
        if not opts["skip_shared"]:
            self.stdout.write("Migrating shared (public) schema...")
            call_command("migrate_schemas", shared=True, interactive=False, verbosity=verbosity)
        qs = Client.objects.exclude(schema_name="public").exclude(status=ClientStatus.CLOSED).order_by("slug")
        if opts["slug"]:
            qs = qs.filter(slug__in=opts["slug"])
        version = _latest_schema_version()
        ok, failed = [], []
        for c in qs:
            if not schema_exists(c.schema_name):
                failed.append((c.slug, "schema does not exist"))
                continue
            try:
                call_command("migrate_schemas", schema_name=c.schema_name, interactive=False, verbosity=verbosity)
            except Exception as exc:  # noqa: BLE001
                failed.append((c.slug, f"{exc.__class__.__name__}: {exc}"))
                continue
            if c.schema_version != version:
                Client.objects.filter(pk=c.pk).update(schema_version=version)
            ok.append(c.slug)
        self.stdout.write(self.style.SUCCESS(f"Migrated {len(ok)} tenant schema(s): {', '.join(ok) or '-'}"))
        for slug, err in failed:
            self.stderr.write(self.style.ERROR(f"FAILED {slug}: {err}"))
        if failed:
            raise CommandError(f"{len(failed)} tenant schema(s) failed to migrate")
