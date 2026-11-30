"""Base settings shared across environments."""
from __future__ import annotations

import os
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

# -------------------------------------------------
# Paths
# -------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
BASE_DIR = ROOT_DIR / "tosca_api"

# -------------------------------------------------
# ENV selection: dev reads .env.development, prod reads .env.production
# -------------------------------------------------
ENV = os.getenv("ENV", "dev")  # dev | prod
ENV_FILE = ROOT_DIR / (".env.production" if ENV == "prod" else ".env.development")

# -------------------------------------------------
# django-environ setup
# -------------------------------------------------
env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    DJANGO_ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    DJANGO_CORS_ALLOW_CREDENTIALS=(bool, True),
)

if ENV_FILE.exists():
    env.read_env(os.fspath(ENV_FILE))
# Otherwise the variables are already in the environment (Docker, CI); there
# is no plain `.env` fallback.

# -------------------------------------------------
# Core
# -------------------------------------------------
SECRET_KEY = env("DJANGO_SECRET_KEY", default="change-me-in-production")
DEBUG = env("DJANGO_DEBUG")
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS")

# GeoSimulations runners call back to TOSCA at this base URL, e.g. http://django:8000
# inside the dev Docker network. Its host is accepted in addition to ALLOWED_HOSTS.
GEOSIMULATIONS_CALLBACK_BASE_URL = env("GEOSIMULATIONS_CALLBACK_BASE_URL", default="").rstrip("/")


def with_callback_host(hosts: list[str]) -> list[str]:
    """``hosts`` plus the runner callback host, when one is configured."""
    from urllib.parse import urlsplit

    host = urlsplit(GEOSIMULATIONS_CALLBACK_BASE_URL).hostname if GEOSIMULATIONS_CALLBACK_BASE_URL else None
    return [*hosts, host] if host and host not in hosts and "*" not in hosts else list(hosts)


ALLOWED_HOSTS = with_callback_host(ALLOWED_HOSTS)

# Background simulation jobs (run_simulation_worker): seconds between polls when
# idle, and how long an import may hold a job before another worker retries it.
GEOSIMULATIONS_WORKER = {
    "poll_seconds": env.int("GEOSIMULATIONS_WORKER_POLL_SECONDS", default=5),
    "lock_timeout_seconds": env.int("GEOSIMULATIONS_WORKER_LOCK_TIMEOUT_SECONDS", default=1800),
    "dispatch_timeout_seconds": 15,
    "max_dispatch_attempts": 3,
}

# --- Redis, cache and background task backend (all optional) ----------------
# Without REDIS_URL the shared cache is a database table (python manage.py
# createcachetable) and nothing else is needed. REDIS_URL switches the cache to
# Redis and is the Celery broker when TOSCA_TASK_BACKEND="celery".
# Use a password, e.g. redis://:<password>@redis:6379/0 (rediss:// for managed Redis).
REDIS_URL = env("REDIS_URL", default="")

if REDIS_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.db.DatabaseCache",
            "LOCATION": "tosca_cache",
        }
    }

# "database": Postgres queue + worker command, catalog jobs in threads (default).
# "celery": Celery worker and beat on Redis; needs the `celery` extra and REDIS_URL.
TOSCA_TASK_BACKEND = env("TOSCA_TASK_BACKEND", default="database")

# Celery settings are only used in celery mode (tosca_api/celery.py).
# Postgres stays the source of truth: tasks carry ids only and store no results.
CELERY_BROKER_URL = REDIS_URL or None
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = env.int("CELERY_TASK_TIME_LIMIT", default=3600)
# Must exceed the longest task, or Redis redelivers a task that is still running.
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "visibility_timeout": env.int("CELERY_VISIBILITY_TIMEOUT", default=7200),
}
CELERY_BEAT_SCHEDULE = {
    "geosim-drain": {
        "task": "geosim.drain",
        "schedule": float(GEOSIMULATIONS_WORKER["poll_seconds"]),
        "options": {"expires": float(GEOSIMULATIONS_WORKER["poll_seconds"])},
    },
    "geosim-purge": {"task": "geosim.purge", "schedule": 3600.0},
}

# Basemap of the GeoStory scene editor (Django admin): the same in-house basemap
# service as the frontend (VITE_INHOUSE_MAP_BASE_URL / VITE_INHOUSE_MAP_API_KEY,
# style styles/osm-bright.json). The key is a browser key: it ends up in the
# admin page. The service only answers allowed browser origins, so the admin's
# origin (e.g. http://localhost:8000) must be on its allow list. Without a base
# URL the editor falls back to OpenStreetMap raster tiles.
BASEMAP_BASE_URL = env("BASEMAP_BASE_URL", default="")
BASEMAP_API_KEY = env("BASEMAP_API_KEY", default="")
BASEMAP_STYLE_PATH = env("BASEMAP_STYLE_PATH", default="styles/osm-bright.json")

# Runs users start: how many may be active (queued or running) at once and how many
# may start per 24 hours, per user and per organization. Platform-exempt users
# (staff with platform access) are not limited.
# Runs and comparisons users start (POST …/runs/, …/comparisons/) need a simulation
# runner and the geosim-worker. Off by default (2026-10-15): no runner is deployed;
# imported packages work without it. Turn it on together with the frontend's
# "geosimulation-runs" feature.
GEOSIMULATIONS_RUNS_ENABLED = env.bool("GEOSIMULATIONS_RUNS_ENABLED", default=False)
# Until the frontend has sign-in, anonymous visitors may start runs too (2026-10-12);
# turn this off once sign-in exists. Anonymous runs are limited per client address
# (DRF's client identity, honouring NUM_PROXIES) and all together; a comparison
# starts two runs, so the per-address limit allows a pair.
GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS = env.bool("GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS", default=True)
# OGC API – Processes facade for external clients (/api/v1/ogcapi/): Keycloak Bearer
# tokens only, plus the role below on top of each model's run_access. Off by default.
GEOSIMULATIONS_OGC_API_ENABLED = env.bool("GEOSIMULATIONS_OGC_API_ENABLED", default=False)
GEOSIMULATIONS_OGC_API_ROLE = env("GEOSIMULATIONS_OGC_API_ROLE", default="simulation-api")
GEOSIMULATIONS_QUOTAS = {
    "anonymous_active": env.int("GEOSIMULATIONS_QUOTA_ANONYMOUS_ACTIVE", default=2),
    "anonymous_daily": env.int("GEOSIMULATIONS_QUOTA_ANONYMOUS_DAILY", default=6),
    "all_anonymous_active": env.int("GEOSIMULATIONS_QUOTA_ALL_ANONYMOUS_ACTIVE", default=4),
    "all_anonymous_daily": env.int("GEOSIMULATIONS_QUOTA_ALL_ANONYMOUS_DAILY", default=100),
    "user_active": env.int("GEOSIMULATIONS_QUOTA_USER_ACTIVE", default=2),
    "user_daily": env.int("GEOSIMULATIONS_QUOTA_USER_DAILY", default=10),
    "organization_active": env.int("GEOSIMULATIONS_QUOTA_ORG_ACTIVE", default=5),
    "organization_daily": env.int("GEOSIMULATIONS_QUOTA_ORG_DAILY", default=50),
}

# Largest GeoPackage TOSCA exports for a runner from a data binding (data-needs addendum, section 3).
GEOSIMULATIONS_DATA_EXPORT_MAX_BYTES = env.int("GEOSIMULATIONS_DATA_EXPORT_MAX_BYTES", default=2 * 1024**3)
# purge_simulation_runs (also run hourly by the worker): unpublished private runs
# and failed started runs are deleted with their files after these many days;
# packages and data exports a job left in storage after upload_days.
GEOSIMULATIONS_RETENTION = {
    "private_runs_days": env.int("GEOSIMULATIONS_RETENTION_PRIVATE_DAYS", default=30),
    "failed_runs_days": env.int("GEOSIMULATIONS_RETENTION_FAILED_DAYS", default=7),
    "upload_days": env.int("GEOSIMULATIONS_RETENTION_UPLOAD_DAYS", default=2),
}
CORS_ALLOWED_ORIGINS = env.list("DJANGO_CORS_ALLOWED_ORIGINS", default=[])
CORS_ALLOW_CREDENTIALS = env.bool("DJANGO_CORS_ALLOW_CREDENTIALS")
CORS_ALLOWED_METHODS = ["DELETE", "GET", "OPTIONS", "PATCH", "POST", "PUT"]
CORS_ALLOWED_HEADERS = [
    "accept",
    "authorization",
    "content-type",
    "origin",
    "x-csrftoken",
    "x-requested-with",
]
CORS_PREFLIGHT_MAX_AGE = 86400

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    "django.contrib.gis",  # GeoDjango for PostGIS support
    # Local apps that override third-party templates
    "tosca_api.apps.authentication",  # Override allauth templates
    # Third-party
    "rest_framework",
    "rest_framework_gis",
    "drf_spectacular",
    "rest_framework.authtoken",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.openid_connect",
    "dj_rest_auth",
    "dj_rest_auth.registration",
    "formbuilder",
    # Local apps
    "tosca_api.apps.core",
    "tosca_api.apps.footer",
    "tosca_api.apps.organizations",
    "tosca_api.apps.tosca_web",
    "tosca_api.apps.catalog_api.apps.CatalogApiConfig",
    "tosca_api.apps.geodata_providers.apps.GeodataProvidersConfig",
    "tosca_api.apps.campaigns",
    "tosca_api.apps.geocontext",
    "tosca_api.apps.geostories",
    "tosca_api.apps.featurelinks",
    "tosca_api.apps.events",
    "tosca_api.apps.feedback",
    "tosca_api.apps.external_catalog.apps.ExternalCatalogConfig",
    "tosca_api.apps.geosimulations.apps.GeoSimulationsConfig",
    "tosca_api.apps.ogcapi.apps.OgcApiConfig",
]

# Authorization foundation (security tickets ticket 03) -- the single source
# of truth for which apps' models are role-controlled (gate A) and
# entitleable per-organization (gate B). Entitling an *app* must not
# auto-expose every future model in it (revisions, audit logs, import jobs),
# so only models listed here get role-controlled; TOSCA_ENTITLEABLE_APPS is
# derived from the keys, never maintained twice.
TOSCA_PERMISSION_MODELS = {
    "campaigns": {"campaign"},
    # Scenes and their layers are edited on their own admin page (nested
    # under a story), so they need the same role ladder as the story itself.
    "geostories": {"geostory", "geostoryscene", "geostoryscenelayer", "geostoryscenesimulation"},
    # EventType/TaxonomyDimension/TaxonomyTerm are shared reference data with
    # no owning org (no FK path to Organization at all) -- unlike
    # EventSeries/EventTerm, which reach one through campaign, there is
    # nothing to queryset-scope; any staff entitled to `events` manages the
    # same shared rows, same as the app-wide entitlement model itself implies.
    "events": {
        "event", "eventseries", "eventterm",
        "eventtype", "taxonomydimension", "taxonomyterm",
    },
    # GeoFeedback stays out (A8: decided out of scope, see feedback/views.py)
    # -- its admin keeps its own hand-rolled get_queryset scope instead of
    # OrgScopedAdminMixin, deliberately not touched here. FeedbackSubmission
    # reaches its org through feedback__campaign__organization.
    "feedback": {"geofeedback", "feedbacksubmission"},
    # A9 (security tickets ticket 11): Store/Layer/LayerGroup/Style/SpriteAsset
    # reach their organization only through their owning Workspace (no direct
    # FK) -- their admin classes use org_lookup="workspace__organization__slug"
    # accordingly (Style/SpriteAsset's Workspace FK is optional; a
    # workspace-less row is engine-global and simply excluded from org-scoped
    # staff's queryset, same conservative default as Store/Layer). GeodataEngine
    # has no single owning org (shared platform infra -- see its `organizations`
    # M2M field) -- view/add go through the normal has_perm() ladder, scoped by
    # GeodataEngineAdmin.get_queryset (unrestricted engines + any explicitly
    # allow-listed for the caller's org); change/delete are overridden to
    # superuser-only in GeodataEngineAdmin regardless of org role level, since
    # an org WRITER/ADMIN must not be able to edit or delete an engine other
    # orgs may depend on (an org's connection-field edit breaking another org's
    # GeoServer access is a real incident this closed, see the admin.py comment).
    "geodata_providers": {
        "workspace", "store", "layer", "layergroup", "style", "spriteasset",
        "geodataengine",
    },
    # External catalog (OGC API / SensorThings curation, 2026-10-07 tickets):
    # ExternalService and Category carry a direct organization FK;
    # CategoryItem reaches its org through category__organization.
    "external_catalog": {"externalservice", "category", "categoryitem"},
    # GeoSimulations (Phase 12): SimulationModel carries a direct organization
    # FK; runs reach it through model__organization, outputs through
    # run__model__organization, and assets through their owner_org FK.
    "geosimulations": {
        "simulationmodel", "simulationrun", "simulationcomparison", "simulationoutput", "simulationasset",
        "simulationrunner", "simulationjob",
    },
}
TOSCA_ENTITLEABLE_APPS = set(TOSCA_PERMISSION_MODELS)

# django-basic-form-builder: enable read-only API endpoint
FORMBUILDER_API_ENABLED = True

SITE_ID = 1

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "tosca_api.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "tosca_api.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [ROOT_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

WSGI_APPLICATION = "tosca_api.wsgi.application"
ASGI_APPLICATION = "tosca_api.asgi.application"

# -------------------------------------------------
# Database (parametric; NO sqlite fallback)
# Priority:
#   1) DATABASE_URL if provided
#   2) PG_* variables (PG_HOST, PG_PORT, PG_DATABASE, PG_API_USER, PG_API_PASSWORD)
# -------------------------------------------------

# CONN_MAX_AGE: reuse a connection across requests for up to this many
# seconds instead of opening a fresh Postgres connection per request.
# CONN_HEALTH_CHECKS pings a reused connection before use so a connection
# that died server-side (e.g. Postgres restart) doesn't surface as a
# request-time error.
DB_CONN_MAX_AGE = env.int("DB_CONN_MAX_AGE", default=60)

# statement_timeout (ms): a stuck/runaway query is killed by Postgres
# instead of holding a worker (and a DB connection) hostage indefinitely.
DB_STATEMENT_TIMEOUT_MS = env.int("DB_STATEMENT_TIMEOUT_MS", default=30000)

DATABASES = {
        "default": {
            "ENGINE": "django.contrib.gis.db.backends.postgis",
            "NAME": env("PG_DATABASE"),
            "USER": env("PG_API_USER"),
            "PASSWORD": env("PG_API_PASSWORD"),
            "HOST": env("PG_HOST"),
            "PORT": env("PG_DOCKER_PORT"),
            "CONN_MAX_AGE": DB_CONN_MAX_AGE,
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": {
                # schema search_path + a hard statement timeout for every
                # connection Django opens.
                "options": (
                    f"-c search_path={env('PG_SCHEMA_API', default='public')},public "
                    f"-c statement_timeout={DB_STATEMENT_TIMEOUT_MS}"
                )
            },
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATICFILES_DIRS = [ROOT_DIR / "static"]
STATIC_URL = env("DJANGO_STATIC_URL", default="/static/")
STATIC_ROOT = Path(env("DJANGO_STATIC_ROOT", default=os.fspath(ROOT_DIR / "staticfiles")))
MEDIA_URL = env("DJANGO_MEDIA_URL", default="/media/")
MEDIA_ROOT = Path(env("DJANGO_MEDIA_ROOT", default=os.fspath(ROOT_DIR / "media")))

# Media storage is deliberately switchable so local development and the test
# suite keep using the filesystem while production can use Garage, MinIO, AWS
# S3, or another S3-compatible service without application-level boto calls.
DJANGO_STORAGE_BACKEND = env("DJANGO_STORAGE_BACKEND", default="filesystem").lower()
if DJANGO_STORAGE_BACKEND not in {"filesystem", "s3"}:
    raise ImproperlyConfigured(
        "DJANGO_STORAGE_BACKEND must be either 'filesystem' or 's3'."
    )

S3_ENDPOINT_URL = env("S3_ENDPOINT_URL", default="")
S3_REGION_NAME = env("S3_REGION_NAME", default="us-east-1")
S3_ACCESS_KEY_ID = env("S3_ACCESS_KEY_ID", default="")
S3_SECRET_ACCESS_KEY = env("S3_SECRET_ACCESS_KEY", default="")
S3_BUCKET_NAME = env("S3_BUCKET_NAME", default="")
S3_PUBLIC_BUCKET_NAME = env("S3_PUBLIC_BUCKET_NAME", default="")
S3_ARCHIVE_BUCKET_NAME = env("S3_ARCHIVE_BUCKET_NAME", default="")
S3_ADDRESSING_STYLE = env("S3_ADDRESSING_STYLE", default="auto")
S3_SIGNATURE_VERSION = env("S3_SIGNATURE_VERSION", default="s3v4")
MEDIA_PRIVATE_PREFIX = env("MEDIA_PRIVATE_PREFIX", default="")
MEDIA_DERIVATIVE_PREFIX = env("MEDIA_DERIVATIVE_PREFIX", default="derivatives/")

def build_storage_config(
    backend: str,
    *,
    bucket_name: str = "",
    public_bucket_name: str = "",
    archive_bucket_name: str = "",
    endpoint_url: str = "",
    region_name: str = "us-east-1",
    access_key: str = "",
    secret_key: str = "",
    addressing_style: str = "auto",
    signature_version: str = "s3v4",
    location: str = "",
) -> dict[str, dict[str, object]]:
    """Build media-storage aliases without coupling static files to S3."""
    if backend == "filesystem":
        # ``media_public`` mirrors ``default`` on local disk so application
        # code can always resolve the alias; the private/public split only
        # materialises on S3. ``media_archive`` is included for interface
        # parity (PR3's archive lifecycle) even though local dev has no
        # archive concept -- it also falls back to the local filesystem.
        return {
            "default": {
                "BACKEND": "django.core.files.storage.FileSystemStorage",
            },
            "media_public": {
                "BACKEND": "django.core.files.storage.FileSystemStorage",
            },
            "media_archive": {
                "BACKEND": "django.core.files.storage.FileSystemStorage",
            },
            "staticfiles": {
                "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
            },
        }
    if backend != "s3":
        raise ImproperlyConfigured("DJANGO_STORAGE_BACKEND must be either 'filesystem' or 's3'.")
    if not bucket_name:
        raise ImproperlyConfigured("S3_BUCKET_NAME is required when using S3 storage.")
    if not public_bucket_name:
        raise ImproperlyConfigured(
            "S3_PUBLIC_BUCKET_NAME is required when using S3 storage."
        )
    config = {
        "default": {
            "BACKEND": "storages.backends.s3.S3Storage",
            "OPTIONS": {
                "bucket_name": bucket_name,
                "endpoint_url": endpoint_url or None,
                "region_name": region_name,
                "access_key": access_key or None,
                "secret_key": secret_key or None,
                "addressing_style": addressing_style,
                "signature_version": signature_version,
                "default_acl": None,
                "file_overwrite": False,
                "querystring_auth": True,
                # Pinned explicitly rather than relying on django-storages'
                # default (also 3600s today) so the signed-URL TTL doesn't
                # silently change on a library upgrade (ticket 17).
                "querystring_expire": 3600,
                "location": location.strip("/"),
            },
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
    # ``media_public`` keeps its own bucket for lifecycle semantics (backfill,
    # promotion/demotion between aliases), but is not readable anonymously:
    # Garage has no public-website exposure configured for it, so the only
    # way to fetch an object here is a presigned URL Django issues after
    # checking the asset/entity is actually public/published (see
    # the shared content upload view). "Public" therefore means publicly
    # reachable through TOSCA's application logic, not anonymously readable
    # from the bucket itself.
    config["media_public"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": public_bucket_name,
            "endpoint_url": endpoint_url or None,
            "region_name": region_name,
            "access_key": access_key or None,
            "secret_key": secret_key or None,
            "addressing_style": addressing_style,
            "signature_version": signature_version,
            "default_acl": None,
            "file_overwrite": False,
            "querystring_auth": True,
            "querystring_expire": 3600,
            "location": "",
        },
    }
    # Archive bucket for the PR3 lifecycle (Campaign/GeoStory archive+restore).
    # Optional here: PR2 only provisions the bucket + env plumbing: nothing
    # writes to this alias yet, so an unset archive_bucket_name leaves the
    # alias absent rather than raising, matching how the pre-epic-11 config
    # had no public bucket requirement until that alias was actually used.
    if archive_bucket_name:
        config["media_archive"] = {
            "BACKEND": "storages.backends.s3.S3Storage",
            "OPTIONS": {
                "bucket_name": archive_bucket_name,
                "endpoint_url": endpoint_url or None,
                "region_name": region_name,
                "access_key": access_key or None,
                "secret_key": secret_key or None,
                "addressing_style": addressing_style,
                "signature_version": signature_version,
                "default_acl": None,
                "file_overwrite": False,
                "querystring_auth": True,
                "querystring_expire": 3600,
                "location": "",
            },
        }
    return config


STORAGES = build_storage_config(
    DJANGO_STORAGE_BACKEND,
    bucket_name=S3_BUCKET_NAME,
    public_bucket_name=S3_PUBLIC_BUCKET_NAME,
    archive_bucket_name=S3_ARCHIVE_BUCKET_NAME,
    endpoint_url=S3_ENDPOINT_URL,
    region_name=S3_REGION_NAME,
    access_key=S3_ACCESS_KEY_ID,
    secret_key=S3_SECRET_ACCESS_KEY,
    addressing_style=S3_ADDRESSING_STYLE,
    signature_version=S3_SIGNATURE_VERSION,
    location=MEDIA_PRIVATE_PREFIX,
)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

INTERNAL_API_BASE_URL = env(
    "INTERNAL_API_BASE_URL",
    default="http://localhost:8000/api/v1/providers/provider",
)

# Default PostGIS schema for GeoServer stores (task 3.5)
GIS_SCHEMA = env("PG_SCHEMA_GIS", default="public")

# Fernet key for encrypting GeoServer credentials in the DB.
# Generate once:  uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Required in every environment, including local dev — there is no default
# and this deliberately fails fast at startup if unset. Changing an existing
# key invalidates all stored credentials, so treat it like any other secret.
FIELD_ENCRYPTION_KEY = env("FIELD_ENCRYPTION_KEY")

REST_FRAMEWORK = {
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "tosca_api.apps.authentication.backends.KeycloakTokenAuthentication",  # JWT token auth
        "rest_framework.authentication.TokenAuthentication",  # DRF token for internal API calls
        "rest_framework.authentication.SessionAuthentication",  # Browser session
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "tosca_api.apps.core.pagination.StandardResultsSetPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_THROTTLE_RATES": {
        # EditorJS authoring endpoints. Uploads are far more expensive
        # (validation + storage round-trips) than listing the picker.
        "editorjs_upload": env("THROTTLE_EDITORJS_UPLOAD", default="30/minute"),
        "editorjs_media": env("THROTTLE_EDITORJS_MEDIA", default="120/minute"),
        # OGC API – Processes facade, per user: starting runs vs. every other call.
        "ogc_execute": env("THROTTLE_OGC_EXECUTE", default="30/minute"),
        "ogc_status": env("THROTTLE_OGC_STATUS", default="120/minute"),
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "TOSCA API",
    "DESCRIPTION": "Swagger/OpenAPI documentation for TOSCA Django REST endpoints.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    # The bearerAuth security scheme comes from the KeycloakTokenAuthentication
    # extension in tosca_api.apps.authentication.schema.
    # Postprocessing hooks to add common responses
    "POSTPROCESSING_HOOKS": [
        "tosca_api.apps.core.schema.add_common_responses",
    ],
}

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",  # Django native (fallback)
    "tosca_api.apps.organizations.auth_backend.OrgRolePermissionBackend",  # security tickets ticket 06
    "allauth.account.auth_backends.AuthenticationBackend",  # allauth
]

SOCIALACCOUNT_ADAPTER = "tosca_api.apps.authentication.backends.KeycloakAdapter"

# -------------------------------------------------
# Allauth (Keycloak-first)
# - Fixes deprecation warnings:
#   ACCOUNT_EMAIL_REQUIRED / ACCOUNT_USERNAME_REQUIRED removed
# - Keep explicit, consistent signup/login fields
# -------------------------------------------------
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]

# Disable local signup - only Keycloak login allowed
ACCOUNT_ADAPTER = "tosca_api.apps.authentication.backends.NoSignupAccountAdapter"
SOCIALACCOUNT_ONLY = True
SOCIALACCOUNT_LOGIN_ON_GET = True
ACCOUNT_EMAIL_VERIFICATION = "none"  # Keycloak handles it
ACCOUNT_LOGOUT_ON_GET = True
SOCIALACCOUNT_AUTO_SIGNUP = True

LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/welcome/"
SOCIALACCOUNT_LOGIN_REDIRECT_URL = "/welcome/"
LOGOUT_REDIRECT_URL = "/accounts/logout/"

# -------------------------------------------------
# Keycloak / OIDC
# -------------------------------------------------
KEYCLOAK_SERVER_URL = env("KEYCLOAK_SERVER_URL", default="https://auth2.dcs.hcu-hamburg.de/")
KEYCLOAK_REALM = env("KEYCLOAK_REALM", default="tosca-dev")
KEYCLOAK_CLIENT_ID = env("KEYCLOAK_CLIENT_ID", default="django-dev")
KEYCLOAK_CLIENT_SECRET = env("KEYCLOAK_CLIENT_SECRET", default="")
KEYCLOAK_DJANGO_STAFF_ROLES = env.list(
    # ADMIN is deliberately excluded -- it's the GeoServer console escape
    # valve, not a Django role (canonical §2 "Çakışma çözümü": Django staff
    # keys off DJANGO_STAFF, not ADMIN; DJANGO_SUPERADMIN already implies
    # staff via sync_user_permissions_from_roles).
    "KEYCLOAK_DJANGO_STAFF_ROLES",
    default=["DJANGO_STAFF", "DJANGO_SUPERADMIN"],
)
KEYCLOAK_DJANGO_SUPERUSER_ROLES = env.list(
    "KEYCLOAK_DJANGO_SUPERUSER_ROLES",
    default=["DJANGO_SUPERADMIN"],
)

# JWKS / issuer used to verify access/id tokens
KEYCLOAK_JWKS_URL = env("KEYCLOAK_JWKS_URL", default=f"{KEYCLOAK_SERVER_URL}realms/{KEYCLOAK_REALM}/protocol/openid-connect/certs")
KEYCLOAK_ISSUER = env("KEYCLOAK_ISSUER", default=f"{KEYCLOAK_SERVER_URL}realms/{KEYCLOAK_REALM}")

# Allow tokens from multiple clients (geoserver, tosca-web, mobile-app)
ALLOWED_TOKEN_AUDIENCES = env.list(
    "ALLOWED_TOKEN_AUDIENCES",
    default=["django-dev", "geoserver", "account"],
)
ALLOWED_TOKEN_CLIENTS = env.list(
    "ALLOWED_TOKEN_CLIENTS",
    default=["django-dev", "geoserver", "tosca-web"],
)
# Clock difference (seconds) tolerated between Keycloak and this server when
# checking token exp/iat/nbf. Docker VMs drift; fresh tokens otherwise fail
# with "not yet valid (iat)".
JWT_LEEWAY_SECONDS = env.int("JWT_LEEWAY_SECONDS", default=30)
# How long the realm's signing keys are kept in memory before they are
# fetched again (an unknown key id after rotation refetches at once).
KEYCLOAK_JWKS_CACHE_SECONDS = env.int("KEYCLOAK_JWKS_CACHE_SECONDS", default=3600)

SOCIALACCOUNT_PROVIDERS = {
    "openid_connect": {
        "APPS": [
            {
                "provider_id": "keycloak",
                "name": "Keycloak",
                "client_id": KEYCLOAK_CLIENT_ID,
                "secret": KEYCLOAK_CLIENT_SECRET,
                "settings": {
                    "server_url": f"{KEYCLOAK_SERVER_URL}realms/{KEYCLOAK_REALM}/.well-known/openid-configuration",
                    # get_pkce_params() reads app.settings, i.e. this nested dict —
                    # a top-level "oauth_pkce_enabled" key on the APP entry is ignored.
                    "oauth_pkce_enabled": True,
                },
            }
        ]
    }
}

# -------------------------------------------------
# Logging Configuration
# -------------------------------------------------
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {name} {process:d} {thread:d} {message}',
            'style': '{',
        },
        'simple': {
            'format': '{levelname} {name} {message}',
            'style': '{',
        },
        'security': {
            'format': '{levelname} {asctime} SECURITY {name} {message}',
            'style': '{',
        },
        'json': {
            '()': 'pythonjsonlogger.jsonlogger.JsonFormatter',
            'format': '%(levelname)s %(asctime)s %(name)s %(process)d %(thread)d %(message)s'
        },
    },
    'handlers': {
        'console': {
            'level': 'INFO',
            'class': 'logging.StreamHandler',
            'formatter': 'simple',
        },
        'security_console': {
            'level': 'WARNING',
            'class': 'logging.StreamHandler',
            'formatter': 'security',
        },
        'file': {
            'level': 'INFO',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': 'logs/tosca_api.log',
            'maxBytes': 10485760,  # 10MB
            'backupCount': 5,
            'formatter': 'json',
        },
        'security_file': {
            'level': 'WARNING',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': 'logs/security.log',
            'maxBytes': 10485760,  # 10MB
            'backupCount': 5,
            'formatter': 'json',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'WARNING',
    },
    'loggers': {
        'tosca_api': {
            'handlers': ['console', 'file'],
            'level': 'INFO',
            'propagate': False,
        },
        'tosca_api.apps.authentication': {
            'handlers': ['security_console', 'security_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'django.security': {
            'handlers': ['security_console', 'security_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'django.request': {
            'handlers': ['file'],
            'level': 'ERROR',
            'propagate': False,
        },
    },
}


# -------------------------------------------------
# GeoServer Configuration for Geodata Engine
# -------------------------------------------------
GEOSERVER_HOST = env("GEOSERVER_HOST", default="localhost")
GEOSERVER_PORT = env("GEOSERVER_PORT", default="8080")
GEOSERVER_PUBLIC_URL = env("GEOSERVER_PUBLIC_URL", default="")
GEOSERVER_ADMIN_USER = env("GEOSERVER_ADMIN_USER", default="admin2")
GEOSERVER_ADMIN_PASSWORD = env("GEOSERVER_ADMIN_PASSWORD", default="geoserver2")
