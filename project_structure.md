# TOSCA-Web API - Proje Yapısı

```
tosca-web-api/
│
├── .github/
│   ├── workflows/
│   ├── ISSUE_TEMPLATE/
│   ├── PULL_REQUEST_TEMPLATE.md
│   └── CONTRIBUTING.md
│
├── docs/
│   ├── api/
│   ├── deployment/
│   └── development/
│
├── tosca_api/
│   ├── __init__.py
│   ├── asgi.py
│   ├── urls.py
│   ├── wsgi.py
│   ├── settings/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── development.py
│   │   ├── production.py
│   │   └── test.py
│   └── apps/
│       ├── __init__.py
│       ├── core/
│       │   ├── apps.py
│       │   ├── models.py
│       │   ├── pagination.py
│       │   ├── permissions.py
│       │   └── utils.py
│       ├── authentication/
│       │   ├── apps.py
│       │   ├── backends.py
│       │   ├── middleware.py
│       │   ├── permissions.py
│       │   ├── urls.py
│       │   ├── views.py
│       │   └── tests/
│       ├── users/
│       │   ├── apps.py
│       │   ├── models.py
│       │   ├── serializers.py
│       │   ├── urls.py
│       │   ├── views.py
│       │   └── tests/
│       └── tosca_web/
│           ├── apps.py
│           ├── urls.py
│           ├── layers/
│           │   ├── models.py
│           │   ├── serializers.py
│           │   ├── urls.py
│           │   ├── views.py
│           │   └── tests/
│           ├── participation/
│           │   ├── models.py
│           │   ├── serializers.py
│           │   ├── urls.py
│           │   ├── views.py
│           │   └── tests/
│           ├── projects/
│           │   ├── models.py
│           │   ├── serializers.py
│           │   ├── urls.py
│           │   ├── views.py
│           │   └── tests/
│           └── geojson/
│               ├── urls.py
│               ├── views.py
│               └── tests/
│
├── docs/
│
├── scripts/
│   ├── init_db.py
│   └── load_sample_data.py
│
├── tests/
│   ├── conftest.py
│   └── factories.py
│
├── docker/
│   ├── Dockerfile
│   └── docker-compose.yml
│
├── .env.*.example
├── .gitignore
├── pyproject.toml
├── uv.lock
├── pytest.ini
├── manage.py
├── README.md
└── LICENSE
```

## Ana Yapı Mantığı

```
apps/
├── core/           → Herkesin kullandığı ortak kod
├── authentication/ → Keycloak JWT doğrulama
├── users/         → Kullanıcı profilleri
├── tosca_web/     → 🎯 Frontend için tüm endpoint'ler
│   ├── layers/
│   ├── participation/
│   ├── projects/
│   └── geojson/
```

## API Endpoint Yapısı

```
/api/v1/
├── auth/                              # Keycloak login/logout
├── users/                             # Kullanıcı yönetimi
│
├── tosca-web/                         # 🎯 TOSCA-Web endpoints
│   ├── layers/                        # Layer yönetimi
│   ├── participation/                 # Vatandaş katılımı
│   ├── projects/project-x/            # Proje-X özel endpoint'leri
│   └── geojson/                       # PostGIS direkt sorgular
│
```

## pyproject.toml (UV Configuration)

```toml
[project]
name = "tosca_api"
version = "0.1.0"
description = "TOSCA-Web API - Backend for geospatial web applications"
requires-python = ">=3.14"

dependencies = [
    "django>=5.2.16,<5.3",
    "djangorestframework>=3.15.0",
    "djangorestframework-gis>=1.2.0",
    "drf-spectacular>=0.29.0",
    "django-environ>=0.11.0",
    "django-allauth==65.14.1",
    "dj-rest-auth>=7.0.1",
    "python-keycloak>=4.0.0",
    "pyjwt[crypto]>=2.13.0",
    "psycopg[binary]>=3.2.0",
    "sqlalchemy>=2.0",
    "django-storages[s3]>=1.14.6",
    "boto3>=1.42.0",
    "geoserver-rest",          # vendored submodule: vendor/geoserver-rest
    "jsonschema>=4.26.0",
    "gunicorn>=22.0.0",
    "whitenoise>=6.7.0",
    # ... see pyproject.toml for the full list
]

[project.optional-dependencies]
dev = [
    "pytest>=9.0.3",
    "pytest-django>=4.8.0",
    "ruff>=0.5.0",
    "mypy>=1.11.0",
    "pre-commit>=4.0.0",
]

# Optional task backend (TOSCA_TASK_BACKEND=celery); the default install has neither.
celery = [
    "celery>=5.5.0",
    "redis>=5.2.0",
]

[tool.ruff]
line-length = 100
target-version = "py314"
```

## Quick Start

```bash
# UV ile kurulum
curl -LsSf https://astral.sh/uv/install.sh | sh
git clone <repo>
cd tosca-web-api

# Virtual environment + dependencies
uv venv dcs-api
source dcs-api/bin/activate
uv sync

# Database setup
cp .env.development.example .env.development
uv run python manage.py migrate
uv run python manage.py runserver
```
