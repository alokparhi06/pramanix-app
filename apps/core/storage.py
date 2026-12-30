"""Per-client object storage. Each client has its own bucket (pmx-<slug>); only paths go in the database.

STORAGE_BACKEND=local  -> files under MEDIA_ROOT/<bucket>/<path> (development)
STORAGE_BACKEND=s3     -> MinIO / S3 bucket per client, presigned URLs
"""
from __future__ import annotations

import mimetypes
import time
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.db import connection
from django.urls import reverse

URL_SALT = "pramanix.media"


def bucket_for_slug(slug: str) -> str:
    return f"pmx-{slug}"


_SLUG_BY_SCHEMA: dict[str, str] = {}


def current_bucket() -> str:
    tenant = getattr(connection, "tenant", None)
    slug = getattr(tenant, "slug", None)
    if not slug:
        # Background tasks run under schema_context(), whose FakeTenant carries only schema_name.
        schema = getattr(tenant, "schema_name", None) or connection.schema_name
        if schema and schema != "public":
            if schema not in _SLUG_BY_SCHEMA:
                from django_tenants.utils import get_tenant_model

                found = get_tenant_model().objects.filter(schema_name=schema).values_list("slug", flat=True).first()
                if found:
                    _SLUG_BY_SCHEMA[schema] = found
            slug = _SLUG_BY_SCHEMA.get(schema)
    return bucket_for_slug(slug or "public")


class TenantStorage:
    def __init__(self, bucket: str | None = None):
        self.bucket = bucket or current_bucket()

    # ------------------------------------------------------------------ helpers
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
        full = (root / path).resolve()
        if root not in full.parents and full != root:
            raise ValueError("Path escapes bucket")
        return full

    # ------------------------------------------------------------------ api
    def ensure_bucket(self) -> None:
        if settings.STORAGE_BACKEND == "s3":
            s3 = self._s3()
            existing = {b["Name"] for b in s3.list_buckets().get("Buckets", [])}
            if self.bucket not in existing:
                s3.create_bucket(Bucket=self.bucket)
        else:
            (Path(settings.MEDIA_ROOT) / self.bucket).mkdir(parents=True, exist_ok=True)

    def save(self, path: str, data: bytes, content_type: str | None = None) -> str:
        content_type = content_type or mimetypes.guess_type(path)[0] or "application/octet-stream"
        if settings.STORAGE_BACKEND == "s3":
            self._s3().put_object(Bucket=self.bucket, Key=path, Body=data, ContentType=content_type)
        else:
            full = self._local_path(path)
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_bytes(data)
        return path

    def read(self, path: str) -> bytes:
        if settings.STORAGE_BACKEND == "s3":
            return self._s3().get_object(Bucket=self.bucket, Key=path)["Body"].read()
        return self._local_path(path).read_bytes()

    def exists(self, path: str) -> bool:
        if not path:
            return False
        if settings.STORAGE_BACKEND == "s3":
            try:
                self._s3().head_object(Bucket=self.bucket, Key=path)
                return True
            except Exception:  # noqa: BLE001
                return False
        return self._local_path(path).exists()

    def delete(self, path: str) -> None:
        if not path:
            return
        if settings.STORAGE_BACKEND == "s3":
            self._s3().delete_object(Bucket=self.bucket, Key=path)
        else:
            p = self._local_path(path)
            if p.exists():
                p.unlink()

    def delete_prefix(self, prefix: str) -> int:
        count = 0
        if settings.STORAGE_BACKEND == "s3":
            s3 = self._s3()
            for page in s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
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
        """Short-lived URL. Local backend uses a Django-signed token served by core.views.media."""
        if settings.STORAGE_BACKEND == "s3":
            return self._s3().generate_presigned_url(
                "get_object", Params={"Bucket": self.bucket, "Key": path}, ExpiresIn=seconds
            )
        token = signing.dumps({"b": self.bucket, "p": path, "e": int(time.time()) + seconds}, salt=URL_SALT)
        return reverse("media_signed", kwargs={"token": token})


def read_signed(token: str) -> tuple[str, str]:
    data = signing.loads(token, salt=URL_SALT)
    if int(data.get("e", 0)) < int(time.time()):
        raise signing.SignatureExpired("Link expired")
    return data["b"], data["p"]
