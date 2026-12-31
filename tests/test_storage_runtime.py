"""Storage contract tests. No network, database or live credentials required."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from apps.core.storage import TenantStorage, current_bucket


@override_settings(
    STORAGE_BACKEND="hidrive", STORAGE_NAMESPACE="Pramanix/Development",
    HIDRIVE_USERNAME="example", HIDRIVE_PASSWORD="test-only",
)
class StorageTests(SimpleTestCase):
    def test_move_same_key_between_providers(self):
        storage = TenantStorage("pmx-demo")
        key = "Candidates/123/CV 1.pdf"
        with patch("requests.request", return_value=Mock(status_code=201)) as request:
            self.assertEqual(storage.save(key, b"abc"), key)
            self.assertEqual(request.call_args.args, (
                "PUT", "https://webdav.hidrive.ionos.com/users/example/"
                "Pramanix/Development/Clients/pmx-demo/Candidates/123/CV%201.pdf",
            ))
            self.assertFalse(request.call_args.kwargs["allow_redirects"])
            request.return_value = Mock(status_code=200, content=b"abc")
            payload = storage.read(key)
        with override_settings(STORAGE_BACKEND="s3"), patch.object(storage, "_s3") as client:
            self.assertEqual(storage.save(key, payload), key)
            args = client.return_value.put_object.call_args.kwargs
            self.assertEqual(args["Bucket"], "pmx-demo")
            self.assertEqual(args["Key"], "Pramanix/Development/" + key)
            self.assertEqual(args["Body"], b"abc")

    def test_legacy_layout_and_isolation(self):
        with TemporaryDirectory() as root, override_settings(
            STORAGE_BACKEND="local", MEDIA_ROOT=root, STORAGE_NAMESPACE=""
        ):
            a, b = TenantStorage("pmx-a"), TenantStorage("pmx-b")
            key = a.save("reports/data.csv", b"a")
            self.assertEqual(Path(root, "pmx-a", key).read_bytes(), b"a")
            self.assertFalse(b.exists(key))
            b.save(key, b"b")
            self.assertEqual(a.delete_prefix("reports/"), 1)
            self.assertEqual(b.read(key), b"b")

    def test_dav_isolation_and_errors(self):
        with patch("requests.request", return_value=Mock(status_code=404)) as request:
            for client in ("pmx-a", "pmx-b"):
                self.assertFalse(TenantStorage(client).exists("same.pdf"))
                self.assertTrue(request.call_args.args[1].endswith(f"/Clients/{client}/same.pdf"))
            for status in (301, 403, 500):
                request.return_value.status_code = status
                with self.assertRaises(OSError):
                    TenantStorage("pmx-a").exists("same.pdf")

    def test_no_bucket_escape_or_implicit_local_fallback(self):
        for bad in ("../other", "/absolute", ".", "x//y", "a\\b", "a/../b", ""):
            with self.assertRaises(ValueError):
                TenantStorage("pmx-a").read(bad)
        with self.assertRaises(ValueError):
            TenantStorage("pmx-a/pmx-b")
        with override_settings(STORAGE_BACKEND="typo"), self.assertRaises(ImproperlyConfigured):
            TenantStorage("pmx-a").save("file.pdf", b"x")
        with override_settings(STORAGE_NAMESPACE=""), self.assertRaises(ImproperlyConfigured):
            TenantStorage("pmx-a").read("file.pdf")

    def test_stored_bucket_survives_rename(self):
        with patch("apps.core.storage.connection") as db:
            db.tenant.slug = "renamed"
            db.tenant.storage_bucket = "pmx-original"
            self.assertEqual(current_bucket(), "pmx-original")

    def test_dav_delete_refuses_collection(self):
        xml = b"""<multistatus xmlns="DAV:"><response>
        <href>/users/example/Pramanix/Development/Clients/pmx-a/files</href>
        <propstat><prop><resourcetype><collection/></resourcetype></prop></propstat>
        </response></multistatus>"""
        with patch("requests.request", return_value=Mock(status_code=207, content=xml)) as request:
            with self.assertRaises(IsADirectoryError):
                TenantStorage("pmx-a").delete("files")
            self.assertEqual(request.call_count, 1)
            self.assertEqual(request.call_args.args[0], "PROPFIND")
