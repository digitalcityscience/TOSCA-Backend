# Code conventions

The rules and habits every change to the TOSCA backend follows, whether a person or an AI agent makes it. Each one is taken from existing code; the examples name where to look. Ruff enforces style (see `pyproject.toml`), and the other development pages cover [testing](testing.md), [Git workflow](git-workflow.md), [releases](releases.md) and [logging](logging-strategy.md).

## Rules

Break a rule and the build, data, security or another component breaks.

1. **Keep Celery and Redis optional.** A feature that uses them must also work on the default `database` task backend. Start background work with `run_in_background(thread_target, task_path, *ids)` and pass plain ids; the task reloads from the database. Examples: `core/task_backend.py:run_in_background`, `external_catalog/harvest.py:start_in_background`, `geosimulations/tasks.py:drain` (same work as the `run_simulation_worker` command). Enforced by the system checks `tosca.settings.E020` to `E023` in `core/checks.py`.
2. **Read every new setting from the environment in `settings/base.py` with a safe default.** Add the variable to both `.env.*.example` templates and to [the configuration reference](../guides/configuration-reference.md). Enforced by `core/tests/test_docs.py:test_every_template_variable_is_in_the_configuration_reference`. Settings that must not be empty or insecure in production get a check in `core/checks.py` (`check_secret_key`, `check_field_encryption_key`).
3. **Scope organization data through the helpers in `organizations/permissions.py`.** Use `org_scoped_queryset` with `OrgScopedPermission`, `CampaignScopedPermission` for campaign-owned rows, `OrgScopedAdminMixin` in the Django admin, and `get_request_org_context` for the caller's organization. Never write an ad hoc `filter(organization__slug=...)` for the caller. Examples: `campaigns/views.py:CampaignViewSet`, `geostories/views.py:GeoStoryViewSet`, `events/admin.py:EventAdmin`, `geostories/admin.py:GeoStoryAdmin`. Exceptions: the footer has no organization, and `feedback/admin.py:GeoFeedbackAdmin` scopes its own queryset.
4. **Register a new organization-gated app in `TOSCA_PERMISSION_MODELS` and ship a data migration that entitles existing organizations.** `TOSCA_ENTITLEABLE_APPS` is derived from it, and a migration seeds the rows. Examples: `external_catalog/migrations/0002_seed_external_catalog_entitlements.py`, `geosimulations/migrations/0002_seed_geosimulations_entitlements.py`.
5. **Check the target before any outbound request to a URL a user or admin supplies.** Require http or https, a public address or an allow-listed host, and a redirect cap. Examples: `geocontext/views.py:_assert_public_url`, `external_catalog/remote.py:_assert_public_host`, `geosimulations/ogc_runner.py:_check_url`. The three guards are separate; reuse the one next to your code.
6. **Store rich content as normalized Editor.js JSON and sanitize text in the model.** Call `validate_and_normalize` from `core/editorjs.py` in `clean()` and `sanitize_simple` from `core/sanitization.py` in `save()`. The API and the Django admin then get the same result. Examples: `events/models.py:Event`, `feedback/models.py:GeoFeedback`, `geostories/models.py:GeoStory`. Do not add a second sanitizer in a view.
7. **Reach stored files through `storages[alias]`.** Never write to `MEDIA_ROOT` or a bucket directly. Examples: `geosimulations/storage.py`, `core/media_lifecycle_signals.py`, `geocontext/views.py`. Exception: `geosimulations/storage.py` uses `boto3` for S3 moves that Django storage cannot do.
8. **Reach GeoServer through `EngineClientFactory`.** It picks the client by engine type. Examples: every admin view, API view and command in `geodata_providers`; `geodata_providers/tests/test_service_layer_boundary.py` fails if the client is imported elsewhere inside that app. Exception: `catalog_api/services/v1/geoserver_remote_service.py` builds `GeoServerClient` itself.
9. **Keep the OpenAPI schema warning-free.** Put documentation-only classes in a separate module, imported `as docs`. Examples: `catalog_api/schema.py`, `geosimulations/api_schema.py`, `external_catalog/api_schema.py`, `ogcapi/schema.py`. See [writing-docs.md](writing-docs.md) for `help_text` and the `spectacular` command.

## Patterns

Deviate with a reason.

### App layout

An app holds `models.py`, `serializers.py`, `views.py`, `urls.py`, `admin.py`, `apps.py`, `migrations/` and `tests/`, plus only the modules it needs.

- Signals live in `signals.py` or `<topic>_signals.py` and are imported in `AppConfig.ready()`. Examples: `geosimulations/apps.py`, `organizations/apps.py`, `core/apps.py`.
- Admin forms live in `forms.py`. Example: `events/forms.py`, `geostories/forms.py`, `footer/forms.py`. Only `geodata_providers` splits the admin into `admin_actions/` and `admin_views/`.
- Management commands live in `management/commands/`. Seeds and imports are commands too: `external_catalog/management/commands/seed_external_catalog_hamburg.py`.

### Business logic

- Rules that span several models live in plain modules beside the models: `events/services.py`, `footer/services.py`, `geosimulations/policy.py`, `external_catalog/visibility.py`. Views call them and stay thin.
- `geodata_providers` is larger and splits `services/commands/` from `services/queries/`; `catalog_api` keeps builders in `services/v1/`.
- Validation lives on the model: `clean()` raises `django.core.exceptions.ValidationError`, and `save()` calls `full_clean()`. Examples: `events/models.py:Event`, `geostories/models.py:GeoStory`, `geosimulations/models.py:SimulationRun`. Exceptions: `campaigns/models.py:Campaign` and `footer/models.py:Footer` only sanitize. `bulk_create` and `update()` skip validation.
- Multi-row writes use `transaction.atomic`: `events/services.py`, `footer/services.py`, `geodata_providers/services/commands/layer_service.py`.
- Work that touches storage or another system starts after commit with `transaction.on_commit`: `geosimulations/signals.py:delete_stored_object`, `core/content_asset_signals.py:_claim_after_commit`, `external_catalog/health.py`.
- A signal captures the old state in `pre_save` and acts in `post_save` on a change: `core/media_lifecycle_signals.py`, `organizations/signals.py`, `geodata_providers/signals.py`.

### Models

- Inherit `TimeStampedModel` from `core/models.py` and use `id = UUIDField(primary_key=True, default=uuid.uuid7, editable=False)`. Examples: `campaigns/models.py:Campaign`, `footer/models.py:Footer`, `events/models.py:Event`. Exceptions: `authentication/models.py:KeycloakRole`, `external_catalog/models.py:ServiceSource`, the three `events/models.py` profile models (one-to-one primary key).
- Public visibility is a method on the model's `QuerySet`, and views call it instead of repeating the filter: `events/models.py:EventQuerySet.published_public`, `geostories/models.py:GeoStoryQuerySet.published`, `feedback/models.py:GeoFeedbackQuerySet.published_public`. `geosimulations/models.py` uses `public_model_q` and `public_run_q` for the same job.
- Model fields carry no documentation `help_text`; new fields follow [writing-docs.md](writing-docs.md). Older models in `geodata_providers`, `external_catalog` and `geosimulations` still have it.
- A data migration is named `NNNN_seed_<what>` or `NNNN_backfill_<what>`, defines a reverse function, and uses `apps.get_model`: `events/migrations/0018_seed_ph_taxonomy.py`, `core/migrations/0003_backfill_media_asset_ownership.py`.

### Views and routing

- Resources are `ModelViewSet`s on a `DefaultRouter`: `campaigns/urls.py`, `geostories/urls.py`, `events/urls.py`, `feedback/urls.py`. Read-only resources use `ReadOnlyModelViewSet` (`geosimulations/views.py`). Single-purpose and hand-built payload endpoints use `APIView`: `footer/views.py`, `catalog_api/views.py`, `external_catalog/api.py`.
- A viewset picks its serializer in `get_serializer_class()` by action: list, detail and write. Examples: `campaigns/views.py:CampaignViewSet`, `geostories/views.py:GeoStoryViewSet`.
- Each viewset names its own `CursorPagination` subclass in `views.py`: `GeoStoryCursorPagination`, `EventCursorPagination`, `FeedbackCursorPagination`, `StandardCursorPagination`. The project default is `core/pagination.py:StandardResultsSetPagination`.
- The default permission is `IsAuthenticated`. A public endpoint says `permission_classes = [AllowAny]` or `DjangoModelPermissionsOrAnonReadOnly`. Writes compose a model-permission class with the scoped class, as in `events/views.py:EventViewSet`.
- Viewsets document every action with `@extend_schema_view(list=extend_schema(...))`; `APIView` methods use `@extend_schema`. Examples: `geostories/views.py`, `campaigns/views.py`, `catalog_api/views.py`.

### API standards

Before designing a format, endpoint shape or protocol, use a standard the backend already speaks. A new one needs a reason.

| Need | Standard in use | Where |
|---|---|---|
| Describe the HTTP API | OpenAPI 3, generated by drf-spectacular | `extend_schema` on views, the `schema.py` and `api_schema.py` modules |
| Offer or call a long-running computation | OGC API Processes, Part 1: Core (version 1.0) | `ogcapi/processes/` (TOSCA as server), `geosimulations/ogc_runner.py` (TOSCA as client) |
| Add another OGC API part | The shared landing page, conformance registry, paging and exception body | `ogcapi/core.py` |
| Describe or validate structured input | JSON Schema, draft 2020-12 | `geosimulations/schemas/*.schema.json`, `geosimulations/profile.py`, `geosimulations/jobs.py:parameter_errors` |
| Return geometry or features | GeoJSON (`application/geo+json`), WGS 84 longitude and latitude | `events/serializers.py:EventGeoSerializer`, `geosimulations/data_needs.py` |
| Read vector data from another server | OGC API Features | `external_catalog/remote.py:index_ogc_sources` |
| Read sensor data from another server | OGC SensorThings API | `external_catalog/remote.py:index_sta_sources` |
| Serve map tiles and styles | WMS and WMTS from GeoServer, Mapbox Vector Tiles, SLD and MBStyle | `catalog_api/services/v1/render_manifest.py`, `catalog_api/views.py` |
| Hand over a dataset as a file | GeoPackage, or GeoJSON when the CRS is CRS84 | `geosimulations/data_needs.py` |
| Report an error from an OGC endpoint | The OGC exception document, with RFC 9110 status references as `type` | `ogcapi/core.py` |
| Authenticate a caller | OpenID Connect; a bearer JWT in `Authorization`; `401` with `WWW-Authenticate` | `authentication/backends.py:KeycloakTokenAuthentication` |
| Refuse because of a limit | `429` with `Retry-After` | `geosimulations/policy.py`, `geosimulations/views.py` |
| Let clients cache a response | `ETag` with `If-None-Match` | `footer/views.py` |
| Identify a row | UUID version 7 | `uuid.uuid7` as the default of `id` on most models |

Extend a standard through its own extension points and keep the document valid without the additions: simulation profile 1 adds only `x-ui` and `x-tosca` keys to an OGC process description, see [the profile](../api/geosimulations-profile.md).

### Serializers

- Name them `<Resource>ListSerializer`, `<Resource>DetailSerializer` and `<Resource>WriteSerializer`: `CampaignListSerializer`, `GeoStoryWriteSerializer`, `GeoFeedbackDetailSerializer`, `EventDetailSerializer`.
- Read serializers are read-only (`read_only_fields = fields`) and carry `help_text` in `extra_kwargs`: `campaigns/serializers.py`.
- A `SerializerMethodField` getter has a return annotation, and a structured result adds `@extend_schema_field`: `geostories/serializers.py:get_provider`, `geosimulations/serializers.py:get_time`.

### Errors

- Raise DRF `serializers.ValidationError` in serializers and `NotFound` in views; let the default handler build the body (`{"detail": ...}` or a field map). There is no custom exception handler.
- Convert a model's Django `ValidationError` at the boundary with `exc.message_dict`: `geostories/serializers.py`, `feedback/views.py`, `geosimulations/views.py`.
- Domain errors of `geodata_providers` are `GeodataEngineError` subclasses (`geodata_providers/exceptions.py`); its views return HTTP 400 with `{"success": false, "error": ...}`. Other apps do not use that shape.

### Admin

- An admin class for organization-owned data inherits `OrgScopedAdminMixin` first: `campaigns/admin.py:CampaignAdmin`, `geostories/admin.py:GeoStoryAdmin`, `events/admin.py:EventSeriesAdmin`. `external_catalog/admin.py:OrganizationOwnedAdminMixin` adds organization resolution on top.
- Shared reference data without an owner uses `PlatformOnlyChangeDeleteMixin`: `events/admin.py:EventTypeAdmin`, `TaxonomyTermAdmin`.

### Tests

- Tests sit in `<app>/tests/test_<topic>.py`. Newer apps use pytest functions with `@pytest.mark.django_db` (`events`, `geostories`, `campaigns`, `geosimulations`, `external_catalog`); older code uses Django `TestCase` classes (`feedback`, `catalog_api`, `geodata_providers`). Follow the style of the app.
- A resource with write access has a role matrix test through `APIClient`: `campaigns/tests/test_permission_matrix.py`, `events/tests/test_permission_matrix.py`, `geostories/tests/test_permission_matrix.py`. Organization-owned content adds an isolation test: `geostories/tests/test_org_isolation.py`.
- An API that builds its payload by hand has a test that compares real payloads with the documented keys: `external_catalog/tests/test_api_docs.py`, `catalog_api/tests/test_api_docs.py`.
- A migration with data has its own test: `external_catalog/tests/test_seed_entitlements_migration.py`, `organizations/tests/test_seed_entitlements_migration.py`.

### Logging and typing

- A module logs with `logger = logging.getLogger(__name__)`, in all 41 modules that log.
- Public functions in service-style modules carry type hints and `from __future__ import annotations`: `events/services.py`, `footer/services.py`, `core/task_backend.py`. Docstrings are short and describe the contract.

## Related

- [Architecture overview](../architecture/overview.md)
- [Authentication and organizations](../architecture/auth-and-organizations.md)
- [Media storage](../architecture/media-storage.md)
- [Writing documentation](writing-docs.md)
- [Testing](testing.md)
- [GLOSSARY.md](../../GLOSSARY.md)
