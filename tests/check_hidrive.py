"""Opt-in smoke test. From repo root: python -m tests.check_hidrive (or PYTHONPATH=. python tests/check_hidrive.py).
Uses a private temporary namespace and no database. Never pass passwords on the command line.
"""
import getpass
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4


def check(result, label):
    if not result:
        raise RuntimeError(label)
    print("PASS", label)


def main():
    import django
    from django.conf import settings

    settings.configure(SECRET_KEY=uuid4().hex, STORAGE_BACKEND="hidrive", INSTALLED_APPS=[])
    django.setup()
    from apps.core import storage

    suite = unittest.defaultTestLoader.discover("tests", pattern="test_storage_runtime.py")
    if not suite.countTestCases() or not unittest.TextTestRunner().run(suite).wasSuccessful():
        return 1
    if not sys.stdin.isatty():
        raise RuntimeError("Interactive terminal required")
    namespace = "Pramanix-Test-" + uuid4().hex
    print("Temporary folder", namespace)
    settings.STORAGE_NAMESPACE = namespace
    settings.HIDRIVE_USERNAME = input("HiDrive username: ").strip()
    settings.HIDRIVE_PASSWORD = getpass.getpass("HiDrive password: ")
    with patch.object(storage, "connection") as db:
        def client(name):
            db.tenant = SimpleNamespace(slug=name, storage_bucket="pmx-" + name)
            return storage.TenantStorage()

        a, b = client("dummy-a"), client("dummy-b")
        dav = a._dav()
        if dav._list(namespace, "0"):
            raise RuntimeError("Existing test namespace")
        key = "same file.txt"
        try:
            a.save(key, b"alpha")
            check(a.read(key) == b"alpha", "A upload and download")
            check(not b.exists(key), "A object absent in B")
            b.save(key, b"beta")
            check(b.read(key) == b"beta" and a.read(key) == b"alpha", "same key isolated")
            for src, other in ((a, b), (b, a)):
                try:
                    src.read("../" + other.bucket + "/" + key)
                except ValueError:
                    continue
                raise RuntimeError("Cross-folder path accepted")
            check(True, "cross-folder paths rejected both ways")
            a.delete(key)
            check(not a.exists(key) and b.read(key) == b"beta", "delete A preserves B")
            b.delete(key)
            check(not b.exists(key), "delete B")
        finally:
            for obj in (a, b):
                if obj.exists(key):
                    obj.delete(key)
            for folder in (a._dav().folder, b._dav().folder, namespace + "/Clients", namespace):
                entries = dav._list(folder, "1")
                if entries == [(folder, True)]:
                    dav._request("DELETE", folder, {200, 204, 404})
            check(not dav._list(namespace, "0"), "temporary folder removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
