"""Tenant storage. Persist only the logical key returned by save().
STORAGE_NAMESPACE (e.g. Pramanix/Development) is required for hidrive.
Leave it unset for existing local/S3 layouts. Never store the provider root in DB.
"""
from __future__ import annotations

import mimetypes
import os
import time
from pathlib import Path

from urllib.parse import quote, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured
from django.conf import settings
from django.core import signing
from django.db import connection
from django.urls import reverse

URL_SALT = "pramanix.media"


def bucket_for_slug(slug: str) -> str:
    return f"pmx-{slug}"


def current_bucket() -> str:
    tenant = getattr(connection, "tenant", None)
    bucket = getattr(tenant, "storage_bucket", None)
    if bucket:
        return bucket
    slug = getattr(tenant, "slug", None)
    if slug:
        return bucket_for_slug(slug)
    schema = getattr(tenant, "schema_name", None) or connection.schema_name
    if schema == "public":
        return bucket_for_slug("public")
    if not schema:
        raise ImproperlyConfigured("Missing tenant schema")
    from django_tenants.utils import get_tenant_model

    client = get_tenant_model().objects.only("slug", "storage_bucket").get(schema_name=schema)
    return client.storage_bucket or bucket_for_slug(client.slug)


def _key(value: str) -> str:
    """Validate before joining or encoding. Never normalize away a tenant boundary."""
    if not isinstance(value, str) or any(
        part in ("", ".", "..") for part in value.split("/")
    ) or "\\" in value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Expected a relative storage key")
    return value


def _option(name: str) -> str:
    return getattr(settings, name, os.environ.get(name, ""))


def _namespace() -> str:
    value = _option("STORAGE_NAMESPACE")
    return _key(value) if value else ""


class _HiDrive:
    """IONOS WebDAV. All requests stay on the configured user's private drive."""

    def __init__(self, bucket: str):
        user, password = _option("HIDRIVE_USERNAME"), _option("HIDRIVE_PASSWORD")
        namespace = _namespace()
        if not user or not password or not namespace or "/" in user:
            raise ImproperlyConfigured("Set HIDRIVE_USERNAME, HIDRIVE_PASSWORD and STORAGE_NAMESPACE")
        self.auth = (user, password)
        self.base = "https://webdav.hidrive.ionos.com/users/" + quote(_key(user), safe="") + "/"
        self.folder = f"{namespace}/Clients/{bucket}"

    def _request(self, method, key, allowed, **kwargs):
        import requests

        response = requests.request(
            method, self.base + quote(_key(key), safe="/"), auth=self.auth,
            allow_redirects=False, timeout=(5, 60), **kwargs,
        )
        if response.status_code not in allowed:
            if response.status_code == 404:
                raise FileNotFoundError(key)
            raise OSError(f"HiDrive {method} failed with status {response.status_code}")
        return response

    def mkdirs(self, folder):
        parts = _key(folder).split("/")
        for i in range(1, len(parts) + 1):
            # WebDAV returns 405 for an already existing collection.
            self._request("MKCOL", "/".join(parts[:i]), {201, 405})

    def save(self, key, data, content_type):
        target = f"{self.folder}/{_key(key)}"
        self.mkdirs(target.rsplit("/", 1)[0])
        self._request("PUT", target, {200, 201, 204}, data=data, headers={"Content-Type": content_type})

    def read(self, key):
        return self._request("GET", f"{self.folder}/{_key(key)}", {200}).content

    def exists(self, key):
        return self._request("HEAD", f"{self.folder}/{_key(key)}", {200, 404}).status_code == 200

    def delete(self, key):
        # Never send a recursive WebDAV DELETE for a collection.
        target = f"{self.folder}/{_key(key)}"
        listing = self._list(target, "0")
        if not listing:
            return 0
        if listing != [(target, False)]:
            raise IsADirectoryError(key)
        return int(self._request("DELETE", target, {200, 204, 404}).status_code != 404)

    def _list(self, target, depth):
        from xml.etree import ElementTree

        result = self._request(
            "PROPFIND", target, {207, 404}, headers={"Depth": depth, "Content-Type": "application/xml"},
            data=b'<propfind xmlns="DAV:"><prop><resourcetype/></prop></propfind>',
        )
        if result.status_code == 404:
            return []
        base = unquote(urlsplit(self.base).path)
        entries = []
        for item in ElementTree.fromstring(result.content).findall("{DAV:}response"):
            path = unquote(urlsplit(item.findtext("{DAV:}href") or "").path).rstrip("/")
            if not path.startswith(base):
                raise ValueError("Unexpected WebDAV root")
            name = _key(path[len(base):])
            if name != target and (depth != "1" or name.rpartition("/")[0] != target):
                raise ValueError("Unexpected WebDAV entry")
            kind = item.find(".//{DAV:}resourcetype")
            if kind is None:
                raise OSError("Missing WebDAV resource type")
            entries.append((name, kind.find("{DAV:}collection") is not None))
        return entries

    def delete_prefix(self, prefix):
        start = f"{self.folder}/{_key(prefix)}"
        pending, count = [start], 0
        while pending:
            parent = pending.pop()
            for name, directory in self._list(parent, "1"):
                if name == parent:
                    continue
                if directory:
                    pending.append(name)
                else:
                    count += self.delete(name[len(self.folder) + 1:])
        return count


class TenantStorage:
    def __init__(self, bucket: str | None = None):
        self.bucket = _key(current_bucket() if bucket is None else bucket)
        if "/" in self.bucket:
            raise ValueError("Invalid tenant bucket")

    @property
    def backend(self):
        backend = settings.STORAGE_BACKEND
        if backend not in {"s3", "local", "hidrive"}:
            raise ImproperlyConfigured("Unknown STORAGE_BACKEND")
        return backend

    def _physical(self, key):
        namespace = _namespace()
        return f"{namespace}/{_key(key)}" if namespace else _key(key)

    def _dav(self):
        return _HiDrive(self.bucket)

    def _s3(self):
        import boto3

        return boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT_URL,
            aws_access_key_id=settings.S3_ACCESS_KEY,
            aws_secret_access_key=settings.S3_SECRET_KEY,
            region_name=settings.S3_REGION,
        )

    def _local_path(self, path: str) -> Path:
        root = (Path(settings.MEDIA_ROOT) / self.bucket).resolve()
        full = (root / self._physical(path)).resolve()
        if root not in full.parents and full != root:
            raise ValueError("Path escapes bucket")
        return full

    # ------------------------------------------------------------------ api
    def ensure_bucket(self) -> None:
        if self.backend == "hidrive":
            dav = self._dav()
            dav.mkdirs(dav.folder)
        elif self.backend == "s3":
            s3 = self._s3()
            existing = {b["Name"] for b in s3.list_buckets().get("Buckets", [])}
            if self.bucket not in existing:
                s3.create_bucket(Bucket=self.bucket)
        else:
            (Path(settings.MEDIA_ROOT) / self.bucket).mkdir(parents=True, exist_ok=True)

    def save(self, path: str, data: bytes, content_type: str | None = None) -> str:
        content_type = content_type or mimetypes.guess_type(path)[0] or "application/octet-stream"
        if self.backend == "hidrive":
            self._dav().save(path, data, content_type)
        elif self.backend == "s3":
            self._s3().put_object(Bucket=self.bucket, Key=self._physical(path), Body=data, ContentType=content_type)
        else:
            full = self._local_path(path)
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_bytes(data)
        return path

    def read(self, path: str) -> bytes:
        if self.backend == "hidrive":
            return self._dav().read(path)
        if self.backend == "s3":
            return self._s3().get_object(Bucket=self.bucket, Key=self._physical(path))["Body"].read()
        return self._local_path(path).read_bytes()

    def exists(self, path: str) -> bool:
        if not path:
            return False
        if self.backend == "hidrive":
            return self._dav().exists(path)
        if self.backend == "s3":
            key = self._physical(path)
            try:
                self._s3().head_object(Bucket=self.bucket, Key=key)
                return True
            except Exception:  # noqa: BLE001
                return False
        return self._local_path(path).exists()

    def delete(self, path: str) -> None:
        if not path:
            return
        if self.backend == "hidrive":
            self._dav().delete(path)
        elif self.backend == "s3":
            self._s3().delete_object(Bucket=self.bucket, Key=self._physical(path))
        else:
            p = self._local_path(path)
            if p.exists():
                p.unlink()

    def delete_prefix(self, prefix: str) -> int:
        prefix = _key(prefix.removesuffix("/"))
        if self.backend == "hidrive":
            return self._dav().delete_prefix(prefix)
        count = 0
        if self.backend == "s3":
            s3 = self._s3()
            for page in s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=self._physical(prefix) + '/'):
                for obj in page.get("Contents", []):
                    s3.delete_object(Bucket=self.bucket, Key=obj["Key"])
                    count += 1
        else:
            root = self._local_path(prefix)
            if root.exists():
                for f in sorted(root.rglob("*"), reverse=True):
                    if f.is_file():
                        f.unlink()
                        count += 1
        return count

    def signed_url(self, path: str, seconds: int = 300) -> str:
        """Short-lived URL. Local and HiDrive use the signed Django file endpoint."""
        _key(path)
        if self.backend == "s3":
            return self._s3().generate_presigned_url(
                "get_object", Params={"Bucket": self.bucket, "Key": self._physical(path)}, ExpiresIn=seconds
            )
        token = signing.dumps({"b": self.bucket, "p": path, "e": int(time.time()) + seconds}, salt=URL_SALT)
        return reverse("media_signed", kwargs={"token": token})


def read_signed(token: str) -> tuple[str, str]:
    data = signing.loads(token, salt=URL_SALT)
    if int(data.get("e", 0)) < int(time.time()):
        raise signing.SignatureExpired("Link expired")
    return data["b"], data["p"]
