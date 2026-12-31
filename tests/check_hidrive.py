"""Opt-in smoke test. From repo root: PYTHONPATH=. python -P tests/check_hidrive.py.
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
    from urllib.parse import quote
    from uuid import UUID

    import requests

    def clean_empty_tree(dav, root):
        # Never follow redirects with credentials. WebDAV collections need a final slash.
        for suffix in ("/Clients/pmx-dummy-a", "/Clients/pmx-dummy-b", "/Clients", ""):
            folder = root + suffix
            entries = dav._list(folder, "1")
            if entries == [(folder, True)]:
                response = requests.delete(
                    dav.base + quote(folder, safe="/") + "/", auth=dav.auth,
                    allow_redirects=False, timeout=(5, 60),
                )
                check(response.status_code in {200, 204, 404}, "empty collection removed")
        check(not dav._list(root, "0"), "temporary folder removed")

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
        if len(sys.argv) == 3 and sys.argv[1] == "--clean-empty":
            clean_empty_tree(dav, "Pramanix-Test-" + UUID(sys.argv[2]).hex)
            return 0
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
            clean_empty_tree(dav, namespace)
    return 0


if __name__ == "__main__":
    sys.exit(main())
