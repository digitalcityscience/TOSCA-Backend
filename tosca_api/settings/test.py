"""Settings for running automated tests."""
# ruff: noqa: F405  (settings come from the star import of base)
from .base import *  # noqa: F401,F403

# Automated tests must not write to the live dev Garage buckets. If the active
# environment uses S3, tests keep exercising S3 semantics but route writes to
# dedicated test buckets. If the active environment uses filesystem storage,
# tests use an isolated local media root.
MEDIA_ROOT = Path(env("DJANGO_TEST_MEDIA_ROOT", default="/tmp/tosca-test-media"))
if DJANGO_STORAGE_BACKEND == "s3":
    STORAGES = build_storage_config(
        "s3",
        bucket_name=env("S3_TEST_BUCKET_NAME", default="tosca-media-test-private"),
        public_bucket_name=env(
            "S3_TEST_PUBLIC_BUCKET_NAME", default="tosca-media-test-public"
        ),
        archive_bucket_name=env(
            "S3_TEST_ARCHIVE_BUCKET_NAME", default="tosca-media-test-archive"
        ),
        endpoint_url=S3_ENDPOINT_URL,
        region_name=S3_REGION_NAME,
        access_key=S3_ACCESS_KEY_ID,
        secret_key=S3_SECRET_ACCESS_KEY,
        addressing_style=S3_ADDRESSING_STYLE,
        signature_version=S3_SIGNATURE_VERSION,
        location=MEDIA_PRIVATE_PREFIX,
    )
else:
    STORAGES = build_storage_config("filesystem")

# Use pre-created PostGIS test database
# The test_tosca database must exist with PostGIS extension enabled.
# Create it with: CREATE DATABASE test_tosca; \c test_tosca; CREATE EXTENSION postgis;
DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": "test_tosca",
        "USER": env("PG_API_USER", default="tosca_api"),
        "PASSWORD": env("PG_API_PASSWORD", default="postgres_api"),
        "HOST": env("PG_HOST", default="db"),
        "PORT": "5432",  # Internal Docker port
        "OPTIONS": {
            "options": f"-c statement_timeout={DB_STATEMENT_TIMEOUT_MS}",
        },
        "TEST": {
            "NAME": "test_tosca",  # Use the same name (--reuse-db)
        },
    }
}

# Fast hashing for tests
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Test email backend
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Test-specific settings
# The reused test database has no cache table; keep tests on per-process memory.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_TASK_ALWAYS_EAGER = True
DEBUG = False
ALLOWED_HOSTS = ['testserver']  # Allow Django test client
