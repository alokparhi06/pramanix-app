"""CLI fallback commands (v2 doc 3) smoke tests."""
from __future__ import annotations

from datetime import timedelta
from io import StringIO
from unittest import mock

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.tenancy.models import Client


def run(*args, **kwargs) -> str:
    out = StringIO()
    call_command(*args, stdout=out, stderr=StringIO(), **kwargs)
    return out.getvalue()


def test_list_and_status(db):
    out = run("list_tenants")
    assert "acme" in out and "beta" in out and "public" not in out.split("\n", 1)[1]
    out = run("tenant_status", "--slug", "acme")
    assert "t_acme" in out and "active" in out
    with pytest.raises(CommandError):
        run("tenant_status", "--slug", "nope")


def test_provision_existing_is_idempotent(db):
    out = run("provision_tenant", "--slug", "acme", "--name", "Acme Ltd")
    assert "already existed" in out
    with pytest.raises(CommandError):
        run("provision_tenant", "--slug", "www", "--name", "Reserved")


def test_create_org_admin_prints_password_once(db):
    out = run("create_org_admin", "--slug", "acme", "--email", "cli@acme.test", "--name", "Cli Admin")
    assert "Temporary password" in out
    out = run("create_org_admin", "--slug", "acme", "--email", "cli@acme.test", "--name", "Cli Admin")
    assert "already exists" in out and "Temporary password" not in out


def test_set_status(db):
    out = run("set_tenant_status", "--slug", "beta", "--status", "suspended")
    assert "suspended" in out and Client.objects.get(slug="beta").status == "suspended"
    run("set_tenant_status", "--slug", "beta", "--status", "active")
    assert Client.objects.get(slug="beta").status == "active"
    with pytest.raises(CommandError):
        run("set_tenant_status", "--slug", "beta", "--status", "bogus")


def test_drop_closed_tenants_dry_run_and_confirm(db):
    assert "No closed tenants" in run("drop_closed_tenants")
    Client.objects.filter(slug="beta").update(status="closed", closed_at=timezone.now() - timedelta(days=31),
                                              drop_after=timezone.now() - timedelta(days=1))
    with mock.patch("apps.tenancy.management.commands.drop_closed_tenants.drop_closed_schemas",
                    return_value=["beta"]) as drop:
        out = run("drop_closed_tenants")
        assert "beta" in out and "Dry run" in out
        drop.assert_not_called()
        out = run("drop_closed_tenants", "--confirm")
        drop.assert_called_once()
        assert "Dropped 1" in out


def test_export_tenant_builds_pg_dump_command(db, tmp_path, monkeypatch):
    monkeypatch.setenv("PG_DUMP", "/opt/pg/bin/pg_dump")
    target = tmp_path / "acme.dump"
    with mock.patch("apps.tenancy.export.subprocess.run") as runp:
        runp.return_value = mock.Mock(returncode=0, stderr="")
        out = run("export_tenant", "--slug", "acme", "--output", str(target))
    cmd = runp.call_args.args[0]
    assert cmd[0] == "/opt/pg/bin/pg_dump" and "--schema=t_acme" in cmd and f"--file={target}" in cmd
    assert "Exported acme" in out


def test_export_tenant_missing_binary(db, tmp_path, monkeypatch):
    monkeypatch.setenv("PG_DUMP", str(tmp_path / "no-such-pg_dump"))
    with pytest.raises(CommandError, match="pg_dump"):
        run("export_tenant", "--slug", "acme", "--output", str(tmp_path / "x.dump"))


def test_migrate_all_tenants(db):
    out = run("migrate_all_tenants", "--skip-shared")
    assert "acme" in out and "beta" in out


def test_migrate_all_tenants_reports_failures(db):
    with mock.patch("apps.tenancy.management.commands.migrate_all_tenants.call_command",
                    side_effect=RuntimeError("boom")):
        with pytest.raises(CommandError, match="failed"):
            run("migrate_all_tenants", "--skip-shared", "--slug", "beta")
