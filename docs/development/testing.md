# Testing

How you run the backend tests locally and in a container.

## Prepare the test database

The tests need a database `test_tosca` with the PostGIS extension, owned by the application user. The application user cannot create it, so you create it once as the PostgreSQL superuser:

```sql
CREATE DATABASE test_tosca OWNER tosca_api;
\c test_tosca
CREATE EXTENSION postgis;
```

## Run tests

The Make targets run pytest inside the `django` container of the selected environment (see `make which-env`) with `DJANGO_SETTINGS_MODULE=tosca_api.settings.test`.

Normal suite (excludes tests marked `integration`):

```bash
make django-test
```

One app (`tosca_api/apps/<APP>`):

```bash
make django-test APP=geodata_providers
```

A path:

```bash
make django-test TEST_PATH=tosca_api/apps/authentication/tests
```

Unit tests, verbose:

```bash
make django-test-unit
```

Integration tests, which need live services such as GeoServer:

```bash
make django-test-integration
```

`make test` and `make test-integration` are aliases for the first and last of these; `make test-geoserver` is an alias for the integration run.

## Notes

- `pytest.ini` sets `--reuse-db`, so pytest keeps the test database between runs.
- `tosca_api/settings/test.py` fixes the database name to `test_tosca`. Every local run uses that one database, so start one test run at a time.
- The `integration` marker selects tests that need live external services.
- pytest skips the `vendor/` directory (the `geoserver-rest` submodule).
- When the active environment uses S3 storage, tests write to separate test buckets (`S3_TEST_BUCKET_NAME` and the two related names), not to the development buckets.
- CI runs the same suite against throwaway PostGIS and Garage containers with `scripts/ci/run.sh test <image>`; see [Releases](releases.md).

## Related

- [Setup and configuration](../guides/setup-and-configuration.md)
- [Git workflow](git-workflow.md)
- [Releases](releases.md)
