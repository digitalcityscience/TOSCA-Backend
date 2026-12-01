.PHONY: help set-env which-env image release initialize-project jdbc-settings-activation build up down restart logs rebuild rmvolumes \
	django-restart django-logs django-cmd django-shell django-migrate django-makemigrations \
	django-test django-test-unit django-test-integration test-geoserver \
	django-createsuperuser uv-sync uv-install uv-add uv-lock ps clean \
	sync-django-geoengine smoke-test list list-media list-test-media list-static media test-media static test test-integration \
	reconcile-postgis-service-passwords configure-storage-cors seed-geosimulations docs-schema

# -------------------------------------------------
# ENV selection (DEFAULT = dev) or prod
# -------------------------------------------------
ENV_CONFIG := .make.env
-include $(ENV_CONFIG)

ENV ?= dev

# ENV=dev reads .env.development, ENV=prod reads .env.production. Create the
# file from its committed template: cp .env.development.example .env.development
ENV_NAME := $(if $(filter prod,$(ENV)),production,development)
ENV_FILE := .env.$(ENV_NAME)
COMPOSE_FILE := docker-compose-$(ENV).yml
DEV_COMPOSE_FILE := docker-compose-dev.yml
PROD_COMPOSE_FILE_PRIMARY := docker-compose-prod.yml
PROD_COMPOSE_FILE_FALLBACK := docker-compose.yml

# Safety: allow only dev / prod
ifeq ($(ENV),dev)
	COMPOSE_FILE := $(DEV_COMPOSE_FILE)
endif

ifeq ($(ENV),prod)
	ifneq ("$(wildcard $(PROD_COMPOSE_FILE_PRIMARY))","")
		COMPOSE_FILE := $(PROD_COMPOSE_FILE_PRIMARY)
	else
		COMPOSE_FILE := $(PROD_COMPOSE_FILE_FALLBACK)
	endif
endif

ifneq ($(filter $(ENV),dev prod),$(ENV))
  $(error ❌ Invalid ENV=$(ENV). Allowed values: dev, prod)
endif

# -------------------------------------------------
# Load env file
# -------------------------------------------------
# `make set-env`, `make image`, `make release` and `make help` need no env file.
NO_ENV_GOALS := set-env image release help
ifeq ($(MAKECMDGOALS),)
  NEEDS_ENV := yes
else ifneq ($(filter-out $(NO_ENV_GOALS),$(MAKECMDGOALS)),)
  NEEDS_ENV := yes
endif

ifdef NEEDS_ENV
ifneq ("$(wildcard $(ENV_FILE))","")
  include $(ENV_FILE)
  export $(shell sed -n 's/^\s*\([A-Za-z_][A-Za-z0-9_]*\)\s*=.*/\1/p' $(ENV_FILE))
  # The compose files read ${ENV_FILE}; it is always the file selected here,
  # whatever an older copy of the file itself still says.
  override ENV_FILE := .env.$(ENV_NAME)
  export ENV_FILE
else ifneq ("$(wildcard .env.$(ENV))","")
  $(error ❌ Missing $(ENV_FILE). Environment files are now named with the full mode: mv .env.$(ENV) $(ENV_FILE))
else
  $(error ❌ Missing $(ENV_FILE). Create it: cp $(ENV_FILE).example $(ENV_FILE))
endif
endif

# -------------------------------------------------
# Check compose file
# -------------------------------------------------
ifdef NEEDS_ENV
ifneq ("$(wildcard $(COMPOSE_FILE))","")
else
  $(error ❌ Missing $(COMPOSE_FILE))
endif
endif

# -------------------------------------------------
# Colors for output
# -------------------------------------------------
COLOR_RESET = \033[0m
COLOR_BOLD = \033[1m
COLOR_GREEN = \033[32m
COLOR_BLUE = \033[34m
COLOR_YELLOW = \033[33m
COLOR_RED = \033[31m

# -------------------------------------------------
# Help
# -------------------------------------------------
help:
	@echo ""
	@echo "$(COLOR_BOLD)TOSCA Django API - Docker Management$(COLOR_RESET)"
	@echo ""
	@echo "$(COLOR_GREEN)General Commands:$(COLOR_RESET)"
	@echo "  make up              - Start all services (db, geoserver, django) and show django logs"
	@echo "  make down            - Stop all services"
	@echo "  make build           - Build all Docker images"
	@echo "  make rebuild         - Rebuild and restart all services"
	@echo "  make restart         - Restart all services"
	@echo "  make logs            - Follow logs for all services"
	@echo "  make ps              - Show running containers"
	@echo "  make clean           - Clean up stopped containers and dangling images"
	@echo "  make rmvolumes       - Remove all volumes (⚠️  DANGEROUS - deletes data)"
	@echo ""
	@echo "$(COLOR_BLUE)Django-specific Commands:$(COLOR_RESET)"
	@echo "  make django-restart  - Restart only Django service"
	@echo "  make django-logs     - Follow Django logs"
	@echo "  make django-cmd      - Open bash shell in Django container"
	@echo "  make django-shell    - Open Django shell (python manage.py shell)"
	@echo "  make list-media      - List private, public, and archive media storage contents"
	@echo "  make list-test-media - List test private, public, and archive media storage contents"
	@echo "  make list-static     - List static storage contents"
	@echo "  make django-migrate [APP=app] [MIGRATION=0003] - Run migrations"
	@echo "  make django-makemigrations [APP=app] - Create new migrations"
	@echo "  make django-test           - Run Django tests (unit & integration)"
	@echo "  make django-test-unit      - Run unit tests with mocks"
	@echo "  make django-test-integration - Run integration tests with real GeoServer"
	@echo "  make test-geoserver        - Quick alias for integration tests"
	@echo "  make django-createsuperuser - Create Django superuser"
	@echo ""
	@echo "$(COLOR_YELLOW)UV/Python Package Management:$(COLOR_RESET)"
	@echo "  make uv-sync         - Sync dependencies from pyproject.toml and uv.lock"
	@echo "  make uv-install      - Install all dependencies including dev"
	@echo "  make uv-add PKG=<package> - Add a new package (e.g., make uv-add PKG=requests)"
	@echo "  make uv-lock         - Update uv.lock file"
	@echo ""
	@echo "$(COLOR_BLUE)GeoEngine Management:$(COLOR_RESET)"
	@echo "  make sync-django-geoengine   - Sync GeoEngine with active engine"
	@echo "  make smoke-test              - Run GeoEngine smoke test (validate setup)"
	@echo ""
	@echo "$(COLOR_BLUE)GeoSimulations:$(COLOR_RESET)"
	@echo "  make configure-storage-cors  - Let the frontend origins fetch() files from the media buckets"
	@echo "  make seed-geosimulations PACKAGES=../geodata-science/output/tosca ORG=dcs"
	@echo "                               - Import every simulation package (.zip) in PACKAGES, published (existing ones are skipped)"
	@echo ""
	@echo "$(COLOR_GREEN)Project Initialization:$(COLOR_RESET)"
	@echo "  make initialize-project - Build, start all services, run migrations, restart Django"
	@echo "  make jdbc-settings-activation - Run GeoServer JDBC settings activation script"
	@echo "  make reconcile-postgis-service-passwords CONFIRM=1 - Apply PG_API_PASSWORD and PG_GS_PASSWORD to existing DB roles"
	@echo "  make reconcile-postgis-service-passwords CONFIRM=1 DRY_RUN=1 - Validate the roles without changing passwords"
	@echo ""
	@echo "$(COLOR_GREEN)Environment Selection:$(COLOR_RESET)"
	@echo "  make set-env ENV=dev    - Persist dev environment for future make commands"
	@echo "  make set-env ENV=prod   - Persist prod environment for future make commands"
	@echo "  make which-env          - Show active environment and compose file"
	@echo "  dev reads .env.development, prod reads .env.production (copy the matching .example file)"
	@echo ""
	@echo "$(COLOR_GREEN)Documentation:$(COLOR_RESET)"
	@echo "  make docs-schema      - Regenerate docs/architecture/tosca-schema-archimate.xml and docs/visuals/database-schema.html"
	@echo ""
	@echo "$(COLOR_GREEN)Image and release (no env file needed):$(COLOR_RESET)"
	@echo "  make image [IMAGE=name:tag]   - Build the production image as CI does (default tosca-backend:dev)"
	@echo "  make release VERSION=X.Y.Z    - Tag main as vX.Y.Z and push the tag; CI publishes the image"
	@echo "$(COLOR_GREEN)Environment:$(COLOR_RESET) ENV=$(ENV) | ENV_FILE=$(ENV_FILE) | COMPOSE_FILE=$(COMPOSE_FILE)"
	@echo ""
	@echo "  make test                     # Run pytest suite excluding integration tests"
	@echo "  make test-integration         # Run integration tests only"
	@echo "  make test APP=authentication  # Run tests for a single app"
	@echo "  make test TEST_PATH=path/to/tests  # Run tests for a specific path"
	@echo ""

	
# -------------------------------------------------
# Project Initialization
# -------------------------------------------------
# Builds all Docker images, starts all services, runs Django migrations, and restarts only the Django container.
initialize-project: which-env
	@echo "$(COLOR_GREEN)🚀 Initializing project: build, up, migrate, restart Django...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) build
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) up -d
	@echo "$(COLOR_BLUE)📦 Running Django migrations...$(COLOR_RESET)"
	$(MAKE) django-migrate
	@echo "$(COLOR_BLUE)🔄 Restarting Django service...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) restart django
	@echo "$(COLOR_GREEN)✅ Project initialized!$(COLOR_RESET)"
	@echo ""
	@sleep 2
	@echo "$(COLOR_RED)📋 Please initialize PostgreSQL schemas and roles before proceeding.$(COLOR_RESET)"
	@echo "  make jdbc-settings-activation"

# -------------------------------------------------
# Helpers
# -------------------------------------------------
set-env:
	@if [ "$(ENV)" != "dev" ] && [ "$(ENV)" != "prod" ]; then \
		echo "$(COLOR_RED)❌ Invalid ENV=$(ENV). Allowed values: dev, prod$(COLOR_RESET)"; \
		exit 1; \
	fi
	@if [ ! -f "$(ENV_FILE)" ]; then \
		echo "$(COLOR_RED)❌ Missing $(ENV_FILE). Create it: cp $(ENV_FILE).example $(ENV_FILE)$(COLOR_RESET)"; \
		exit 1; \
	fi
	@if [ ! -f "$(COMPOSE_FILE)" ]; then \
		echo "$(COLOR_RED)❌ Missing $(COMPOSE_FILE)$(COLOR_RESET)"; \
		exit 1; \
	fi
	@printf "ENV := %s\n" "$(ENV)" > $(ENV_CONFIG)
	@echo "$(COLOR_GREEN)✅ Saved ENV=$(ENV) in $(ENV_CONFIG)$(COLOR_RESET)"

which-env:
	@echo "🔧 ENV=$(ENV)"
	@echo "📄 ENV_FILE=$(ENV_FILE)"
	@echo "🐳 COMPOSE_FILE=$(COMPOSE_FILE)"

# -------------------------------------------------
# Persisted database role password reconciliation
# -------------------------------------------------
# Postgres init scripts run only when its data volume is first created. This
# explicit operation keeps an existing volume's service-role passwords aligned
# with the selected environment without changing them on every container boot.
RECONCILE_MODE := $(if $(filter 1,$(DRY_RUN)),--dry-run,)

reconcile-postgis-service-passwords: which-env
	@if [ "$(CONFIRM)" != "1" ]; then \
		echo "$(COLOR_RED)❌ This changes passwords in the existing Postgres volume.$(COLOR_RESET)"; \
		echo "Run: make reconcile-postgis-service-passwords CONFIRM=1 [ENV=dev|prod]"; \
		exit 1; \
	fi
	@echo "$(COLOR_YELLOW)🔐 Reconciling persisted Postgres service-role passwords for $(ENV).$(COLOR_RESET)"
	@docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T \
		-e PG_SUPERUSER \
		-e PG_DATABASE \
		-e PG_API_USER \
		-e PG_API_PASSWORD \
		-e PG_GS_USER \
		-e PG_GS_PASSWORD \
		db bash -s -- $(RECONCILE_MODE) < docker/postgis/operations/reconcile_service_role_passwords.sh
	@if [ "$(DRY_RUN)" = "1" ]; then \
		echo "$(COLOR_GREEN)✅ Roles validated; no passwords changed.$(COLOR_RESET)"; \
	else \
		echo "$(COLOR_GREEN)✅ Passwords reconciled. Restart dependent services to load the selected environment.$(COLOR_RESET)"; \
	fi

list:
	@if [ "$(filter media,$(MAKECMDGOALS))" = "media" ]; then \
		$(MAKE) list-media; \
	elif [ "$(filter test-media,$(MAKECMDGOALS))" = "test-media" ]; then \
		$(MAKE) list-test-media; \
	elif [ "$(filter static,$(MAKECMDGOALS))" = "static" ]; then \
		$(MAKE) list-static; \
	else \
		$(MAKE) help; \
	fi

media:
	@:

test-media:
	@:

static:
	@:

list-media: which-env
	@echo "$(COLOR_BLUE)🪣 Listing media storage buckets...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django uv run python scripts/list_media_buckets.py

list-test-media: which-env
	@echo "$(COLOR_BLUE)🪣 Listing test media storage buckets...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T \
		-e S3_BUCKET_NAME=$${S3_TEST_BUCKET_NAME:-tosca-media-test-private} \
		-e S3_PUBLIC_BUCKET_NAME=$${S3_TEST_PUBLIC_BUCKET_NAME:-tosca-media-test-public} \
		-e S3_ARCHIVE_BUCKET_NAME=$${S3_TEST_ARCHIVE_BUCKET_NAME:-tosca-media-test-archive} \
		django uv run python scripts/list_media_buckets.py

list-static: which-env
	@echo "$(COLOR_BLUE)🪣 Listing static storage bucket...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T \
		-e LIST_STATIC=1 \
		django uv run python scripts/list_media_buckets.py

# -------------------------------------------------
# Build
# -------------------------------------------------
build: which-env
	@echo "$(COLOR_GREEN)🐳 Building all services ($(ENV))$(COLOR_RESET)"
	docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		build --no-cache

# -------------------------------------------------
# Up - Start all services and follow Django logs
# -------------------------------------------------
up: which-env
	@echo "$(COLOR_GREEN)🚀 Starting all services ($(ENV))$(COLOR_RESET)"
	docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		up -d
	@echo ""
	@echo "$(COLOR_BLUE)📋 Services started! Following Django logs...$(COLOR_RESET)"
	@echo "$(COLOR_YELLOW)Press Ctrl+C to stop following logs (services will keep running)$(COLOR_RESET)"
	@echo ""
	@sleep 2
	@docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		logs -f django

# -------------------------------------------------
# Down
# -------------------------------------------------
down: which-env
	@echo "$(COLOR_RED)🛑 Stopping all services ($(ENV))$(COLOR_RESET)"
	docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		down

# -------------------------------------------------
# Restart
# -------------------------------------------------
restart: down up

# -------------------------------------------------
# Logs
# -------------------------------------------------
logs: which-env
	@echo "$(COLOR_BLUE)📋 Following logs for all services...$(COLOR_RESET)"
	@if [ -z "$(filter-out $@,$(MAKECMDGOALS))" ]; then \
		docker compose \
			--env-file $(ENV_FILE) \
			-f $(COMPOSE_FILE) \
			logs -f; \
	else \
		docker compose \
			--env-file $(ENV_FILE) \
			-f $(COMPOSE_FILE) \
			logs -f $(filter-out $@,$(MAKECMDGOALS)); \
	fi

# -------------------------------------------------
# Rebuild
# -------------------------------------------------
rebuild: which-env
	@echo "$(COLOR_YELLOW)♻️  Rebuilding all services ($(ENV))$(COLOR_RESET)"
	docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		build --no-cache
	docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		up -d
	@echo ""
	@echo "$(COLOR_BLUE)📋 Following Django logs...$(COLOR_RESET)"
	@sleep 2
	@docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		logs -f django

# -------------------------------------------------
# Volume cleanup (DANGEROUS)
# -------------------------------------------------
rmvolumes: which-env
	@echo "$(COLOR_RED)⚠️  Removing all volumes ($(ENV)) - This will delete all data!$(COLOR_RESET)"
	@echo "Press Ctrl+C to cancel, or wait 5 seconds to continue..."
	@sleep 5
	docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		down -v
	@echo "$(COLOR_GREEN)✅ Volumes removed$(COLOR_RESET)"


# -------------------------------------------------
# Pytest via uv inside container
# Usage:
#   make test
#   make test APP=authentication
#   make test TEST_PATH=tosca_api/apps/authentication/tests
# -------------------------------------------------
test: django-test

test-integration: django-test-integration

# -------------------------------------------------
# Django test commands
# Usage:
#   make django-test                  - Run all tests
#   make django-test app=geodata_engine  - Run specific app tests  
#   make django-test-unit            - Run unit tests only
#   make django-test-integration     - Run integration tests only
# -------------------------------------------------
django-test: which-env
	@echo "$(COLOR_BLUE)🧪 Running Django pytest suite without integration tests...$(COLOR_RESET)"
	@if [ -n "$(APP)" ] || [ -n "$(app)" ]; then \
		APP_NAME=$${APP:-$(app)}; \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django bash -lc "APP_PATH=tosca_api/apps/$$APP_NAME; APP_PKG=tosca_api.apps.$$APP_NAME; TARGET=\$\$([ -d \"\$\$APP_PATH/tests\" ] && echo \"\$\$APP_PKG.tests\" || echo \"\$\$APP_PKG\"); DJANGO_SETTINGS_MODULE=tosca_api.settings.test uv run pytest --pyargs -m 'not integration' --ds=tosca_api.settings.test \"\$\$TARGET\""; \
	elif [ -n "$(TEST_PATH)" ] || [ -n "$(path)" ]; then \
		TEST_PATH_VALUE=$${TEST_PATH:-$(path)}; \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django bash -lc "DJANGO_SETTINGS_MODULE=tosca_api.settings.test uv run pytest -m 'not integration' --ds=tosca_api.settings.test $$TEST_PATH_VALUE"; \
	elif [ -n "$(test)" ]; then \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django bash -lc "DJANGO_SETTINGS_MODULE=tosca_api.settings.test uv run pytest -m 'not integration' --ds=tosca_api.settings.test $(test)"; \
	else \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django bash -lc "DJANGO_SETTINGS_MODULE=tosca_api.settings.test uv run pytest -m 'not integration' --ds=tosca_api.settings.test"; \
	fi

# Run unit tests with mocks (fast, no external dependencies)
django-test-unit: which-env
	@echo "$(COLOR_BLUE)⚡ Running unit tests without integration markers...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django bash -lc "DJANGO_SETTINGS_MODULE=tosca_api.settings.test uv run pytest -m 'not integration' --ds=tosca_api.settings.test -v --tb=short"

# Run integration tests with real GeoServer (slower, needs services)
django-test-integration: which-env
	@echo "$(COLOR_BLUE)🌐 Running integration tests (real services)...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django bash -lc "DJANGO_SETTINGS_MODULE=tosca_api.settings.test uv run pytest -m integration --ds=tosca_api.settings.test -v"

# Quick alias for integration test
test-geoserver: django-test-integration

# -------------------------------------------------
# Django-specific Commands
# -------------------------------------------------

# Restart only Django service
django-restart: which-env
	@echo "$(COLOR_BLUE)🔄 Restarting Django service...$(COLOR_RESET)"
	docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		restart django
	@echo ""
	@echo "$(COLOR_GREEN)✅ Django restarted! Following logs...$(COLOR_RESET)"
	@sleep 1
	@docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		logs -f django

# Follow Django logs
django-logs: which-env
	@echo "$(COLOR_BLUE)📋 Following Django logs...$(COLOR_RESET)"
	docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		logs -f django

# Open bash shell in Django container
django-cmd: which-env
	@echo "$(COLOR_BLUE)💻 Opening bash shell in Django container...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django bash

# Open Django shell
django-shell: which-env
	@echo "$(COLOR_BLUE)🐍 Opening Django shell...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv run python manage.py shell

# Run Django migrations
# Usage: make django-migrate
#        make django-migrate APP=myapp
#        make django-migrate APP=myapp MIGRATION=0003
django-migrate: which-env
	@echo "$(COLOR_BLUE)📦 Running Django migrations...$(COLOR_RESET)"
	@if [ -n "$(APP)" ] && [ -n "$(MIGRATION)" ]; then \
		echo "Running: migrate $(APP) $(MIGRATION)"; \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv run python manage.py migrate $(APP) $(MIGRATION); \
	elif [ -n "$(APP)" ]; then \
		echo "Running: migrate $(APP)"; \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv run python manage.py migrate $(APP); \
	else \
		echo "Running: migrate (all apps)"; \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv run python manage.py migrate; \
	fi
	@docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv run python manage.py createcachetable

# Create new Django migrations
# Usage: make django-makemigrations
#        make django-makemigrations APP=myapp
django-makemigrations: which-env
	@echo "$(COLOR_BLUE)📝 Creating new Django migrations...$(COLOR_RESET)"
	@if [ -n "$(APP)" ]; then \
		echo "Running: makemigrations $(APP)"; \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv run python manage.py makemigrations $(APP); \
	else \
		echo "Running: makemigrations (all apps)"; \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv run python manage.py makemigrations; \
	fi

# Create Django superuser
django-createsuperuser: which-env
	@echo "$(COLOR_BLUE)👤 Creating Django superuser...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv run python manage.py createsuperuser

# -------------------------------------------------
# UV Package Management Commands
# -------------------------------------------------

# Sync dependencies from pyproject.toml and uv.lock
uv-sync: which-env
	@echo "$(COLOR_YELLOW)📦 Syncing dependencies with uv...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv sync

# Install all dependencies including dev
uv-install: which-env
	@echo "$(COLOR_YELLOW)📦 Installing all dependencies (including dev)...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv sync --all-extras

# Add a new package
uv-add: which-env
ifndef PKG
	@echo "$(COLOR_RED)❌ Error: PKG variable is required$(COLOR_RESET)"
	@echo "Usage: make uv-add PKG=<package-name>"
	@echo "Example: make uv-add PKG=requests"
else
	@echo "$(COLOR_YELLOW)➕ Adding package: $(PKG)$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv add $(PKG)
	@echo "$(COLOR_GREEN)✅ Package added! Don't forget to rebuild the image.$(COLOR_RESET)"
endif

# Update uv.lock file
uv-lock: which-env
	@echo "$(COLOR_YELLOW)🔒 Updating uv.lock file...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv lock

# -------------------------------------------------
# Utility Commands
# -------------------------------------------------

# Show running containers
ps: which-env
	@echo "$(COLOR_BLUE)📊 Running containers:$(COLOR_RESET)"
	docker compose \
		--env-file $(ENV_FILE) \
		-f $(COMPOSE_FILE) \
		ps

# Clean up
clean:
	@echo "$(COLOR_YELLOW)🧹 Cleaning up stopped containers and dangling images...$(COLOR_RESET)"
	docker container prune -f
	docker image prune -f
	@echo "$(COLOR_GREEN)✅ Cleanup complete$(COLOR_RESET)"

# Sync GeoEngine with active engine
sync-django-geoengine: which-env
	@echo "$(COLOR_BLUE)🔄 Syncing GeoEngine with active engine...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv run python manage.py sync_geoengine_dev

# Run GeoEngine smoke test
smoke-test: which-env
	@echo "$(COLOR_BLUE)🧪 Running GeoEngine smoke test...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec django uv run python manage.py geoengine_smoke_test

# -------------------------------------------------
# GeoSimulations
# -------------------------------------------------
# Once per environment (and when DJANGO_CORS_ALLOWED_ORIGINS changes): map
# tiles and replays are fetch()ed from presigned storage URLs by the frontend.
configure-storage-cors: which-env
	@echo "$(COLOR_BLUE)🌐 Configuring media bucket CORS...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django uv run python manage.py configure_storage_cors

# Seed simulation runs and comparisons from package zips (geodata-science
# bike-export-tosca / bike-export-tosca-comparison output). Runs are imported
# before *_comparison.zip packages, which need them. Re-running skips runs and
# comparisons that already exist; delete one in the admin to re-import it.
# Usage: make seed-geosimulations PACKAGES=../geodata-science/output/tosca ORG=dcs
seed-geosimulations: which-env
	@if [ -z "$(PACKAGES)" ] || [ -z "$(ORG)" ]; then \
		echo "Usage: make seed-geosimulations PACKAGES=<dir with .zip packages> ORG=<organization slug>"; exit 1; \
	fi
	@set -e; for package in $$(ls $(PACKAGES)/*.zip | grep -v '_comparison\.zip$$') $$(ls $(PACKAGES)/*_comparison.zip 2>/dev/null); do \
		echo "$(COLOR_BLUE)📦 Importing $$package...$(COLOR_RESET)"; \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) cp "$$package" django:/tmp/geosim-seed.zip; \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django uv run python manage.py \
			import_simulation_package /tmp/geosim-seed.zip --organization $(ORG) --publish --skip-existing; \
		docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django rm -f /tmp/geosim-seed.zip; \
	done

# -------------------------------------------------
# Documentation
# -------------------------------------------------
# Regenerate the schema docs (ArchiMate model and HTML explorer) from the live
# database. Needs the dev stack up; never edit the outputs by hand.
docs-schema: which-env
	@echo "$(COLOR_BLUE)📚 Generating schema docs...$(COLOR_RESET)"
	docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE) exec -T django uv run python scripts/generate_schema_docs.py

# Allow arguments to be passed to certain commands
%:
	@:

# -------------------------------------------------
# Image and release (no env file needed)
# -------------------------------------------------
IMAGE ?= tosca-backend:dev

# Same Dockerfile and build arguments as .github/workflows/ci.yml.
image:
	@[ -n "$$(ls -A vendor/geoserver-rest 2>/dev/null)" ] || { \
		echo "$(COLOR_RED)❌ vendor/geoserver-rest is empty. Run: git submodule update --init --recursive$(COLOR_RESET)"; exit 1; }
	DOCKER_BUILDKIT=1 docker build -f docker/django/Dockerfile.prod \
	  --build-arg VERSION=local-$$(git rev-parse --short HEAD) \
	  --build-arg REVISION=$$(git rev-parse HEAD)$$([ -z "$$(git status --porcelain)" ] || echo -dirty) \
	  -t $(IMAGE) .
	@echo "Built $(IMAGE). Check it with: scripts/ci/run.sh test $(IMAGE) && scripts/ci/run.sh smoke $(IMAGE)"

release:
	@scripts/release.sh "$(VERSION)"
