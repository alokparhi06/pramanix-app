"""Test settings: always use the private development cluster, never the real server from .env.

Override with TEST_DB_HOST / TEST_DB_PORT / TEST_DB_USER / TEST_DB_PASSWORD (default localhost:5499, postgres, trust).
"""
import os

from .settings import *  # noqa: F401,F403
from .settings import DATABASES

DATABASES["default"].update({
    "HOST": os.environ.get("TEST_DB_HOST", "localhost"),
    "PORT": os.environ.get("TEST_DB_PORT", "5499"),
    "USER": os.environ.get("TEST_DB_USER", "postgres"),
    "PASSWORD": os.environ.get("TEST_DB_PASSWORD", ""),
    "NAME": "pmx_tenants_testbase",
})
if DATABASES["default"]["PORT"] == "5432":
    raise RuntimeError("Tests must not run against the real server on port 5432")

# test uploads (resumes, snapshots, PDFs) go to a throw-away folder, never the real media folder
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

MEDIA_ROOT = Path(tempfile.gettempdir()) / "pramanix-test-media"
