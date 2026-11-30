"""Data needs (``data_needs.py``, the data-needs addendum): declaration, binding, reference layer, run start, export."""

from __future__ import annotations

import copy
import json
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from django.contrib.gis.gdal import DataSource
from django.core.files.storage import storages
from django.core.management import CommandError, call_command
from django.conf import settings
from django.db import connection, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from tosca_api.apps.geodata_providers.models import GeodataEngine, Layer, Store, Workspace
from tosca_api.apps.geosimulations import data_needs, jobs, ogc_runner, retention
from tosca_api.apps.geosimulations.models import (
    SimulationAsset,
    SimulationDataBinding,
    SimulationJob,
    SimulationModel,
    SimulationRun,
    SimulationRunner,
    Status,
)

from .helpers import org, simulation_model
from .test_ogc_runner import FakeHttp, reply

pytestmark = pytest.mark.django_db

BASE = "http://ogc-runner:5000/api"
EXECUTE = f"{BASE}/processes/hamburg-bike-abm/execution"
SURFACE = {"type": "string", "enum": ["Asphalt", "Kopfsteinpflaster"]}
NEED = {
    "id": "network",
    "title": "Cycling network",
    "kind": "vector",
    "providers": ["runner", "tosca"],
    "input": "network_data",
    "geometryType": "LineString",
    "idProperty": "gml_id",
    "properties": {
        "type": "object",
        "required": ["oberflaeche"],
        "properties": {"oberflaeche": SURFACE, "lanes": {"type": "integer"}},
    },
}
LAYER = {
    "id": "network",
    "title": "Cycling network",
    "idProperty": "gml_id",
    "geometryType": "LineString",
    "editable": {"create": True, "delete": True,
                 "properties": {"type": "object", "properties": {"oberflaeche": SURFACE}}},
}
DESCRIPTION = {
    "id": "hamburg-bike-abm",
    "version": "2.0.0",
    "jobControlOptions": ["async-execute"],
    "outputTransmission": ["reference"],
    "inputs": {
        "agents": {"schema": {"type": "integer", "default": 10}},
        "study_area": {"minOccurs": 0, "schema": {"type": "object", "format": "ogc-bbox",
                                                  "x-ui": {"role": "study-area", "maxAreaKm2": 50}}},
        "network_data": {"minOccurs": 0, "schema": {"type": "string", "contentMediaType": data_needs.GPKG_TYPE}},
        "network_edits": {"minOccurs": 0, "schema": {"type": "object",
                                                     "x-ui": {"widget": "feature-edits", "layer": "network"}}},
    },
    "outputs": {"package": {"schema": {"type": "string", "contentMediaType": "application/zip"}}},
    "x-tosca": {"profile": 1, "referenceLayers": [LAYER], "dataNeeds": [NEED]},
}
STUDY = {"bbox": [9.98, 53.54, 10.0, 53.55]}
EDIT_AREA = [9.985, 53.542, 9.999, 53.549]
NEW_LINE = {"type": "LineString", "coordinates": [[9.99, 53.546], [9.991, 53.547]]}
EDITS = {
    "area": EDIT_AREA,
    "deleted": ["B"],
    "updated": [{"id": "A", "properties": {"oberflaeche": "Kopfsteinpflaster"}}],
    "created": [{"type": "Feature", "geometry": NEW_LINE, "properties": {"oberflaeche": "Asphalt"}}],
}
TABLE = "tosca_test_network"
REAL_DATABASE = data_needs._database


@contextmanager
def _test_transaction(store, timeout_ms=None):
    """Tests only: the test's tables exist only in its open transaction, on Django's connection."""
    with transaction.atomic():
        yield connection.connection


@pytest.fixture(autouse=True)
def own_connection():
    """Production code always connects with the store's own credentials; tests substitute that one function."""
    with patch.object(data_needs, "_database", _test_transaction):
        yield


def _description(*, need=None, inputs=None, **x_tosca) -> dict:
    description = copy.deepcopy(DESCRIPTION)
    if need is not None:
        description["x-tosca"]["dataNeeds"] = [need]
    description["inputs"].update(inputs or {})
    description["x-tosca"].update(x_tosca)
    return description


@pytest.fixture
def dcs():
    return org("dcs")


@pytest.fixture
def runner(dcs):
    return SimulationRunner.objects.create(
        organization=dcs, name="OGC runner", base_url=BASE, protocol=SimulationRunner.Protocol.OGC_API_PROCESSES
    )


@pytest.fixture
def model(dcs, runner):
    return simulation_model(dcs, runner=runner, status=Status.PUBLISHED, **ogc_runner.model_fields(_description()))


def _layer(organization, user, table=TABLE, geometry_column="geom", public=True) -> Layer:
    """A layer on a PostGIS table of the test database (public and published unless ``public=False``)."""
    engine, _ = GeodataEngine.objects.get_or_create(
        name="test-engine",
        defaults={"engine_type": "geoserver", "base_url": "http://example.com/geoserver",
                  "public_url": "http://example.com/geoserver", "admin_username": "admin",
                  "admin_password": "secret", "created_by": user},
    )
    workspace, _ = Workspace.objects.get_or_create(
        geodata_engine=engine, name=f"ws-{organization.slug}",
        defaults={"organization": organization, "created_by": user,
                  "visibility": "public" if public else "private"},
    )
    own = connection.settings_dict
    store, _ = Store.objects.get_or_create(
        workspace=workspace, name="postgis",
        defaults={"store_type": "postgis", "host": own["HOST"], "port": int(own["PORT"]), "database": own["NAME"],
                  "username": own["USER"], "password": "store-password", "schema": "public", "created_by": user},
    )
    return Layer.objects.create(
        workspace=workspace, store=store, name=table, table_name=table, geometry_column=geometry_column,
        geometry_type="LineString", srid=25832, created_by=user, is_public=public,
        publishing_state=Layer.PublishingState.PUBLISHED if public else Layer.PublishingState.DRAFT,
    )


@pytest.fixture
def layer(dcs, django_user_model):
    with connection.cursor() as cursor:  # rolled back with the test's transaction
        cursor.execute(
            f"CREATE TABLE {TABLE} (gml_id text, belag text, lanes integer, width numeric, geom geometry(LineString, 25832))"
        )
        cursor.execute(
            f"INSERT INTO {TABLE} VALUES "
            "('A', 'asphalt', 2, 1.5, ST_Transform(ST_GeomFromText('LINESTRING(9.990 53.545, 9.991 53.546)', 4326), 25832)),"
            "('B', 'pflaster', 1, 1, ST_Transform(ST_GeomFromText('LINESTRING(9.995 53.545, 9.996 53.546)', 4326), 25832)),"
            "('C', 'asphalt', 1, 1, ST_Transform(ST_GeomFromText('LINESTRING(10.100 53.600, 10.101 53.601)', 4326), 25832))"
        )
    return _layer(dcs, django_user_model.objects.create_user(username="geodata"))


def _binding(model, layer, **fields) -> SimulationDataBinding:
    values = {
        "model": model,
        "need_id": "network",
        "layer": layer,
        "id_column": "gml_id",
        "attribute_map": {"oberflaeche": "belag", "lanes": "lanes"},
        "value_maps": {"oberflaeche": {"map": {"asphalt": "Asphalt", "pflaster": "Kopfsteinpflaster"}}},
    }
    values.update(fields)
    return SimulationDataBinding(**values)


@pytest.fixture
def binding(model, layer):
    binding = _binding(model, layer, is_valid=True)
    binding.full_clean()
    binding.save()
    return binding


@pytest.fixture
def cleanup(django_capture_on_commit_callbacks):
    yield
    for job in SimulationJob.objects.all():
        data_needs.remove_exports(job)
    with django_capture_on_commit_callbacks(execute=True):
        SimulationModel.objects.update(reference_run=None)
        for run in SimulationRun.objects.all():
            run.delete()
        SimulationAsset.objects.all().delete()


# ---------------------------------------------------------------------------
# Declaration and sync
# ---------------------------------------------------------------------------


def test_sync_stores_the_needs_and_hides_their_input():
    fields = ogc_runner.model_fields(DESCRIPTION)

    assert fields["data_needs"] == [NEED]
    properties = fields["parameter_schema"]["properties"]
    assert "network_data" not in properties and "network_data" not in fields["parameter_schema"]["x-order"]
    assert properties["study_area"]["x-ui"]["role"] == "study-area"


def test_the_data_input_is_never_accepted_from_a_user(model):
    with pytest.raises(jobs.RunSubmissionError, match="network_data"):
        jobs.resolve_parameters(model, {"network_data": "http://evil.example/data.gpkg"})


def test_raster_and_3d_needs_are_accepted_but_only_the_runner_provides_them():
    warnings = []
    terrain = {"id": "terrain", "title": "Terrain", "kind": "raster", "providers": ["runner", "tosca"], "input": "dem"}
    description = _description(need=terrain, inputs={"dem": {"schema": {"type": "string", "contentMediaType": "image/tiff"}}})

    fields = ogc_runner.model_fields(description, warnings)

    assert fields["data_needs"] == [terrain] and "dem" not in fields["parameter_schema"]["properties"]
    assert warnings == ["Data need 'terrain': TOSCA cannot provide raster data yet."]


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"need": {**NEED, "input": "nowhere"}}, "input 'nowhere' must be a declared string input"),
        ({"inputs": {"network_data": {"schema": {"type": "string"}}}}, "with contentMediaType"),
        ({"inputs": {"network_data": {"maxOccurs": 2, "schema": {"type": "string", "contentMediaType": "x/y"}}}},
         "takes one value"),
        ({"dataNeeds": [NEED, NEED]}, "each id must be unique"),
        ({"need": {**NEED, "kind": "video"}}, "x-tosca.dataNeeds.0.kind"),
        ({"need": {**NEED, "providers": ["someone"]}}, "x-tosca.dataNeeds.0.providers"),
        ({"need": {**NEED, "bufferM": 20000}}, "x-tosca.dataNeeds.0.bufferM"),
        ({"need": {key: value for key, value in NEED.items() if key != "idProperty"}}, "'idProperty' is a required"),
        ({"need": {**NEED, "properties": {"type": "object", "required": ["x"], "properties": {}}}},
         "required names an undeclared property"),
        ({"need": {**NEED, "idProperty": "osm_id"}}, "must match reference layer 'network'"),
        ({"inputs": {"second": {"schema": {"type": "object", "format": "ogc-bbox", "x-ui": {"role": "study-area"}}}}},
         "At most one input"),
        ({"inputs": {"study_area": {"schema": {"type": "string", "x-ui": {"role": "study-area"}}}}},
         "a study area is an ogc-bbox"),
        ({"inputs": {"study_area": {"schema": {"type": "object", "format": "geojson-geometry",
                                               "x-ui": {"role": "study-area", "geometryTypes": ["Point"]}}}}},
         "a study area is an ogc-bbox"),
    ],
)
def test_invalid_data_needs_stop_the_sync(change, error):
    with pytest.raises(ogc_runner.RunnerError, match=error):
        ogc_runner.model_fields(_description(**change))


def test_the_validator_understands_data_needs(tmp_path, capsys):
    path = tmp_path / "process.json"
    path.write_text(json.dumps(_description(need={**NEED, "input": "nowhere"})), encoding="utf-8")

    with pytest.raises(CommandError, match="1 problem"):
        call_command("validate_simulation_contract", "--process", str(path))

    assert "x-tosca.dataNeeds 'network': input 'nowhere'" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Binding
# ---------------------------------------------------------------------------


def test_a_matching_binding_is_valid(model, layer):
    assert data_needs.binding_errors(_binding(model, layer)) == []


@pytest.mark.parametrize(
    ("fields", "sql", "error"),
    [
        ({"need_id": "terrain"}, None, "declares no data need 'terrain'"),
        ({"attribute_map": {"lanes": "lanes"}}, None, "required attribute(s) oberflaeche need a column"),
        ({"attribute_map": {"oberflaeche": "belag", "colour": "belag"}}, None, "has no attribute colour"),
        ({"attribute_map": ["belag"]}, None, "Attribute map: write"),
        ({"value_maps": {}}, None, "does not map the layer value(s)"),
        ({"value_maps": {"oberflaeche": ["asphalt"]}}, None, "'oberflaeche' takes"),
        ({"value_maps": {"oberflaeche": {"map": {"asphalt": "Tarmac"}, "default": "Asphalt"}}}, None,
         "maps to ['Tarmac']"),
        ({"value_maps": {"oberflaeche": {"map": {"asphalt": "Asphalt"}}, "lanes": {"map": {}}}}, None,
         "'lanes' has no enum"),
        ({"id_column": "osm_id"}, None, "The id column: the table has no column 'osm_id'"),
        ({"attribute_map": {"oberflaeche": "surface"}}, None, "the table has no column 'surface'"),
        ({"attribute_map": {"oberflaeche": "belag", "lanes": "belag"}}, None,
         "Attribute 'lanes' is of type integer, but column 'belag' is text"),
        ({"id_column": "geom"}, None, "column 'geom' is a geometry column"),
        ({}, "UPDATE {t} SET gml_id = 'A'", "The id column 'gml_id' is not unique"),
        ({}, "UPDATE {t} SET gml_id = NULL WHERE gml_id = 'C'", "is empty for 1 feature(s)"),
        ({}, "UPDATE {t} SET belag = 'gravel' WHERE gml_id = 'C'", "does not map the layer value(s) ['gravel']"),
        ({}, "ALTER TABLE {t} ALTER geom TYPE geometry(MultiLineString, 25832) USING ST_Multi(geom)",
         "holds MULTILINESTRING geometries; the data need asks for LineString"),
    ],
)
def test_binding_checks(model, layer, fields, sql, error):
    if sql:
        with connection.cursor() as cursor:
            cursor.execute(sql.format(t=TABLE))

    errors = data_needs.binding_errors(_binding(model, layer, **fields))

    assert any(error in message for message in errors), errors


def test_values_that_are_already_allowed_need_no_map(model, layer):
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {TABLE} SET belag = CASE belag WHEN 'asphalt' THEN 'Asphalt' ELSE 'Kopfsteinpflaster' END")

    assert data_needs.binding_errors(_binding(model, layer, value_maps={})) == []


def test_a_default_covers_unmapped_values(model, layer):
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {TABLE} SET belag = 'gravel' WHERE gml_id = 'C'")
    value_maps = {"oberflaeche": {"map": {"asphalt": "Asphalt"}, "default": "Asphalt"}}

    assert data_needs.binding_errors(_binding(model, layer, value_maps=value_maps)) == []


def test_a_missing_table_and_a_runner_only_need_are_refused(model, layer, runner, dcs, django_user_model):
    missing = _layer(dcs, layer.created_by, table="no_such_table")
    assert "does not exist" in data_needs.binding_errors(_binding(model, missing))[0]

    runner_only = simulation_model(
        dcs, key="runner-only", runner=runner, **ogc_runner.model_fields(_description(need={**NEED, "providers": ["runner"]}))
    )
    assert "TOSCA cannot provide data need 'network'" in data_needs.binding_errors(_binding(runner_only, layer))[0]


def test_only_layers_the_models_organization_may_read_can_be_bound(model, layer, django_user_model):
    other = _layer(org("other"), layer.created_by, table=TABLE, public=False)

    assert data_needs.binding_errors(_binding(model, other)) == ["The model's organization may not read this layer."]
    with pytest.raises(Exception, match="may not read this layer"):
        _binding(model, other).full_clean()


def test_every_store_gets_its_own_read_only_connection_with_its_own_password(model, layer):
    # The test store names Django's own host, database and user: that must not open Django's connection.
    with patch.object(data_needs, "_database", REAL_DATABASE):
        with patch("tosca_api.apps.geosimulations.data_needs.psycopg.connect", side_effect=data_needs.psycopg.OperationalError):
            errors = data_needs.binding_errors(_binding(model, layer))
        with patch("tosca_api.apps.geosimulations.data_needs.psycopg.connect") as connect:
            connect.return_value.execute.return_value.fetchall.return_value = []
            data_needs.binding_errors(_binding(model, layer))
        Store.objects.filter(pk=layer.store_id).update(password="")
        layer.refresh_from_db()
        with patch("tosca_api.apps.geosimulations.data_needs.psycopg.connect") as unused:
            no_password = data_needs.binding_errors(_binding(model, layer))

    assert errors == ["Cannot connect to the bound layer's database."]
    options = connect.call_args.kwargs
    assert options["user"] == connection.settings_dict["USER"] and options["password"] == "store-password"
    assert "default_transaction_read_only=on" in options["options"]
    assert f"statement_timeout={data_needs.STATEMENT_TIMEOUT_MS}" in options["options"]
    assert no_password == ["The bound layer's store has no usable password; set the store's credentials."]
    assert not unused.called


def test_the_admin_shows_the_binding_inline(model, binding, django_user_model):
    admin = django_user_model.objects.create_superuser(username="root", password="x", email="root@example.org")
    client = APIClient()
    client.force_login(admin)

    page = client.get(f"/admin/geosimulations/simulationmodel/{model.pk}/change/")

    assert page.status_code == 200 and b"data_bindings-0-attribute_map" in page.content


# ---------------------------------------------------------------------------
# Reference layer
# ---------------------------------------------------------------------------


def test_a_valid_binding_builds_the_reference_layer(model, binding, cleanup):
    data_needs.rebuild_reference(model)

    model.refresh_from_db()
    assert model.reference_version.startswith(data_needs.BOUND_VERSION)
    [output] = model.reference_run.outputs.all()
    assert output.role == "network" and output.kind == "vector_layer"

    detail = APIClient().get(f"/api/v1/geosimulations/{model.pk}/").data
    [shown] = detail["reference_layers"]
    assert shown["id"] == "network" and shown["tiles_url"] and len(shown["bounds"]) == 4


def test_the_bound_reference_wins_over_the_runners_and_goes_with_its_binding(model, binding, runner, cleanup):
    data_needs.rebuild_reference(model)
    built = SimulationModel.objects.get(pk=model.pk).reference_run
    described = _description(reference={"href": "/reference/package", "version": "2026-11"})

    with patch("tosca_api.apps.geosimulations.ogc_runner.requests.request",
               FakeHttp({("GET", f"{BASE}/processes/hamburg-bike-abm"): reply(body=described)})):
        jobs.sync_runner_models(runner)  # no reference download: the binding wins

    model.refresh_from_db()
    assert model.reference_run == built
    binding.delete()
    data_needs.rebuild_reference(model)
    model.refresh_from_db()
    assert model.reference_run is None and model.reference_version == ""


# ---------------------------------------------------------------------------
# Run start
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("parameters", "error"),
    [
        ({"study_area": {"bbox": [9.0, 53.0, 10.0, 54.0]}}, "study_area: larger than 50 km²"),
        ({"study_area": {"bbox": [10.0, 53.0, 9.0, 54.0]}}, "study_area: bbox must be"),
        ({"study_area": STUDY, "network_edits": {**EDITS, "area": [9.999, 53.542, 10.001, 53.549]}},
         "network_edits.area: must lie inside the study area"),
    ],
)
def test_run_start_checks_the_study_area(model, parameters, error):
    with pytest.raises(jobs.RunSubmissionError) as raised:
        jobs.resolve_parameters(model, parameters)

    assert any(message.startswith(error) for message in raised.value.errors), raised.value.errors


def test_a_polygon_study_area_is_checked_too(model):
    model.parameter_schema["properties"]["study_area"] = {
        "type": "object", "format": "geojson-geometry", "x-ui": {"role": "study-area", "maxAreaKm2": 1}
    }
    square = {"type": "Polygon", "coordinates": [[[9.98, 53.54], [10.0, 53.54], [10.0, 53.55], [9.98, 53.55], [9.98, 53.54]]]}

    with pytest.raises(jobs.RunSubmissionError, match="larger than 1 km²"):
        jobs.resolve_parameters(model, {"study_area": square})
    with pytest.raises(jobs.RunSubmissionError, match="Polygon or MultiPolygon"):
        jobs.resolve_parameters(model, {"study_area": {"type": "Point", "coordinates": [10, 53.5]}})


def test_a_need_only_tosca_provides_blocks_runs_until_it_is_bound(dcs, runner, layer, django_user_model):
    only_tosca = simulation_model(
        dcs, runner=runner, status=Status.PUBLISHED,
        **ogc_runner.model_fields(_description(need={**NEED, "providers": ["tosca"]})),
    )

    with override_settings(GEOSIMULATIONS_RUNS_ENABLED=True):
        response = APIClient().post(f"/api/v1/geosimulations/{only_tosca.pk}/runs/", {"parameters": {}}, format="json")
    assert response.status_code == 409 and "not set up to provide: network" in response.data["detail"]

    _binding(only_tosca, layer, is_valid=True).save()
    assert jobs.submit_run(only_tosca, {}).execution_state == SimulationRun.ExecutionState.QUEUED


# ---------------------------------------------------------------------------
# Export at dispatch
# ---------------------------------------------------------------------------


def _dispatch(run, answer=None) -> tuple[SimulationJob, FakeHttp]:
    status = f"{BASE}/jobs/j-1"
    fake = FakeHttp({("POST", EXECUTE): answer or reply(201, {"jobID": "j-1"}, {"Location": status})})
    with patch("tosca_api.apps.geosimulations.ogc_runner.requests.request", fake):
        job = jobs.claim_next_job("test-worker")
        assert job.pk == run.job.pk
        jobs.process_job(job)
    return SimulationJob.objects.select_related("run").get(pk=job.pk), fake


def _features(record, tmp_path) -> dict:
    target = Path(tmp_path) / "export.gpkg"
    with storages["default"].open(record["path"], "rb") as stored:
        target.write_bytes(stored.read())
    layer = DataSource(str(target))["network"]
    assert layer.srs.srid == 4326 and layer.geom_type.name == "LineString"
    return {
        feature.get("gml_id"): {**{name: feature.get(name) for name in layer.fields}, "x": feature.geom.coords[0][0]}
        for feature in layer
    }


def test_the_export_is_clipped_mapped_edited_and_linked(model, binding, tmp_path, cleanup):
    run = jobs.submit_run(model, {"study_area": STUDY, "network_edits": EDITS})

    job, fake = _dispatch(run)

    assert job.state == SimulationJob.State.DISPATCHED, job.error
    inputs = fake.call(EXECUTE)["json"]["inputs"]
    assert "network_edits" not in inputs  # applied by TOSCA
    assert inputs["network_data"]["type"] == "application/geopackage+sqlite3"
    assert "X-Amz-Signature" in inputs["network_data"]["href"] and set(inputs["network_data"]) == {"href", "type"}
    [record] = job.data_exports
    assert record["need"] == "network" and record["path"] == data_needs.export_path(job, "network")
    assert len(record["sha256"]) == 64 and record["bytes"] == storages["default"].size(record["path"])

    features = _features(record, tmp_path)
    new = f"tosca-new-{job.pk}-1"
    assert set(features) == {"A", new}  # C lies outside the study area, B was deleted
    assert features["A"]["oberflaeche"] == "Kopfsteinpflaster" and features["A"]["lanes"] == 2
    assert features[new]["oberflaeche"] == "Asphalt"
    assert features["A"]["x"] == pytest.approx(9.99)  # reprojected to longitude / latitude


def test_without_study_area_the_whole_layer_is_sent_with_mapped_values(model, binding, tmp_path, cleanup):
    run = jobs.submit_run(model, {})

    job, _fake = _dispatch(run)

    features = _features(job.data_exports[0], tmp_path)
    assert {key: value["oberflaeche"] for key, value in features.items()} == {
        "A": "Asphalt", "B": "Kopfsteinpflaster", "C": "Asphalt"
    }


def test_features_without_geometry_are_left_out(model, binding, tmp_path, cleanup):
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {TABLE} SET geom = ST_SetSRID('LINESTRING EMPTY'::geometry, ST_SRID(geom)) WHERE gml_id = 'B'")
        cursor.execute(f"UPDATE {TABLE} SET geom = NULL WHERE gml_id = 'C'")

    job, _fake = _dispatch(jobs.submit_run(model, {}))

    assert set(_features(job.data_exports[0], tmp_path)) == {"A"}


def test_without_a_binding_the_runner_uses_its_own_data(model, cleanup):
    run = jobs.submit_run(model, {"study_area": STUDY, "network_edits": EDITS})

    job, fake = _dispatch(run)

    inputs = fake.call(EXECUTE)["json"]["inputs"]
    assert "network_data" not in inputs and inputs["network_edits"] == {"value": EDITS}
    assert job.data_exports == []


@pytest.mark.parametrize(
    ("setup", "error"),
    [
        ({"settings": {"GEOSIMULATIONS_DATA_EXPORT_MAX_BYTES": 100}}, "larger than 100 bytes"),
        ({"sql": f"UPDATE {TABLE} SET belag = 'gravel' WHERE gml_id = 'A'"}, "does not map"),
        ({"edits": {"area": EDIT_AREA, "deleted": ["Z"]}}, "Edited feature(s) not in the exported data: Z"),
        ({"settings": {"GEOSIMULATIONS_WORKER": {**settings.GEOSIMULATIONS_WORKER, "lock_timeout_seconds": 0}}},
         "The export took too long"),
    ],
)
def test_export_failures_fail_the_job_with_a_clear_message(model, binding, setup, error, cleanup):
    run = jobs.submit_run(model, {"study_area": STUDY, "network_edits": setup.get("edits", EDITS)})
    if "sql" in setup:
        with connection.cursor() as cursor:
            cursor.execute(setup["sql"])

    with override_settings(**setup.get("settings", {})):
        job, fake = _dispatch(run)

    assert job.state == SimulationJob.State.FAILED and error in job.error and job.error.startswith("Data export failed")
    assert job.run.execution_state == SimulationRun.ExecutionState.FAILED
    assert not fake.calls and all(not record["path"] for record in job.data_exports)


def test_the_export_is_removed_when_the_job_ends(model, binding, cleanup):
    run = jobs.submit_run(model, {})
    job, _fake = _dispatch(run, answer=reply(400))  # the runner refuses the job: it fails

    assert job.state == SimulationJob.State.FAILED
    [record] = job.data_exports
    assert record["path"] == "" and len(record["sha256"]) == 64
    assert not storages["default"].exists(data_needs.export_path(job, "network"))


def test_the_retention_purge_removes_leftover_exports(model, binding, cleanup):
    run = jobs.submit_run(model, {})
    job, _fake = _dispatch(run)
    path = job.data_exports[0]["path"]
    SimulationJob.objects.filter(pk=job.pk).update(
        state=SimulationJob.State.SUCCEEDED, finished_at=timezone.now() - timedelta(days=30)
    )

    retention.purge()

    assert not storages["default"].exists(path)
    assert SimulationJob.objects.get(pk=job.pk).data_exports[0]["path"] == ""


# ---------------------------------------------------------------------------
# Reuse
# ---------------------------------------------------------------------------


def test_runs_are_reused_only_while_binding_and_layer_are_unchanged(model, binding, dcs):
    plain = simulation_model(dcs, key="plain")
    assert data_needs.data_version(plain) == ""  # other models keep their hash
    run = jobs.submit_run(model, {"agents": 3})
    SimulationRun.objects.filter(pk=run.pk).update(execution_state=SimulationRun.ExecutionState.SUCCEEDED)
    readable = SimulationRun.objects.all()

    assert jobs.find_reusable_run(readable, model, run.parameters, None) == run
    binding.save()  # e.g. the admin's "data changed" action
    assert jobs.find_reusable_run(readable, model, run.parameters, None) is None

    second = jobs.submit_run(model, {"agents": 3})
    SimulationRun.objects.filter(pk=second.pk).update(execution_state=SimulationRun.ExecutionState.SUCCEEDED)
    assert jobs.find_reusable_run(readable, model, run.parameters, None) == second
    Layer.objects.filter(pk=binding.layer_id).update(updated_at=timezone.now() + timedelta(seconds=1))
    assert jobs.find_reusable_run(readable, model, run.parameters, None) is None


def test_data_changed_rechecks_bindings_and_invalidates_reuse(model, binding, cleanup):
    before = binding.updated_at
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {TABLE} SET belag = 'gravel' WHERE gml_id = 'C'")

    data_needs.recheck(model, touch=True)

    binding.refresh_from_db()
    assert not binding.is_valid and "gravel" in binding.validation_message and binding.updated_at > before
    assert data_needs.active_bindings(model) == []


# ---------------------------------------------------------------------------
# Review findings
# ---------------------------------------------------------------------------


def test_a_binding_the_organization_can_no_longer_read_fails_runs_and_drops_its_reference(model, binding, cleanup):
    data_needs.rebuild_reference(model)
    run = jobs.submit_run(model, {})
    Workspace.objects.filter(pk=binding.layer.workspace_id).update(organization=org("other"))
    Layer.objects.filter(pk=binding.layer_id).update(is_public=False)

    job, fake = _dispatch(run)

    assert job.state == SimulationJob.State.FAILED and "no longer allowed" in job.error and not fake.calls
    binding.refresh_from_db()
    assert not binding.is_valid and "may not read this layer" in binding.validation_message
    model.refresh_from_db()
    assert model.reference_run is None and model.reference_version == ""


def test_a_model_seen_beyond_its_organization_binds_only_public_published_layers(model, layer):
    Layer.objects.filter(pk=layer.pk).update(publishing_state=Layer.PublishingState.DRAFT)
    layer.refresh_from_db()

    assert data_needs.binding_errors(_binding(model, layer)) == [
        "The model is visible beyond its organization, so the layer must be public and published."
    ]
    model.visibility = SimulationModel.Visibility.ORGANIZATION
    assert data_needs.binding_errors(_binding(model, layer)) == []


def test_the_export_runs_before_the_runner_lock_is_reused_and_only_the_lock_holder_sends(model, binding, runner, cleanup):
    runner.max_concurrent_jobs = 1
    runner.save()
    busy = jobs.submit_run(model, {"agents": 1})
    SimulationJob.objects.filter(pk=busy.job.pk).update(
        state=SimulationJob.State.RUNNING, available_at=timezone.now() + timedelta(hours=1)
    )
    run = jobs.submit_run(model, {})

    with patch.object(data_needs, "export", wraps=data_needs.export) as export:
        job, fake = _dispatch(run)  # the runner is busy: exported, then released
        assert job.state == SimulationJob.State.PENDING and export.call_count == 1 and not fake.calls
        assert job.data_exports[0]["sha256"]
        SimulationJob.objects.filter(pk=busy.job.pk).update(state=SimulationJob.State.SUCCEEDED)
        SimulationJob.objects.filter(pk=job.pk).update(available_at=timezone.now())

        claimed = jobs.claim_next_job("worker-a")
        SimulationJob.objects.filter(pk=claimed.pk).update(locked_by="worker-b")  # its lock went stale meanwhile
        with patch("tosca_api.apps.geosimulations.ogc_runner.requests.request", FakeHttp({})) as nobody:
            jobs.process_job(claimed)
        assert SimulationJob.objects.get(pk=claimed.pk).state == SimulationJob.State.PENDING and not nobody.calls

        SimulationJob.objects.filter(pk=claimed.pk).update(locked_by="", locked_at=None)
        job, fake = _dispatch(run)

    assert job.state == SimulationJob.State.DISPATCHED and export.call_count == 1  # the export was reused
    assert fake.call(EXECUTE)["json"]["inputs"]["network_data"]["href"]
    assert data_needs.export_budget_seconds() < settings.GEOSIMULATIONS_WORKER["lock_timeout_seconds"]


def test_export_files_are_recorded_before_upload_and_go_with_their_run(model, binding, cleanup, django_capture_on_commit_callbacks):
    run = jobs.submit_run(model, {})
    with patch.object(data_needs.storage, "upload_file", side_effect=RuntimeError("storage down")):
        job, _fake = _dispatch(run)  # an unexpected error: retried later
    assert job.state == SimulationJob.State.PENDING
    assert job.data_exports[0]["path"] == data_needs.export_path(job, "network")  # committed before the upload

    SimulationJob.objects.filter(pk=job.pk).update(available_at=timezone.now(), locked_by="", locked_at=None)
    job, _fake = _dispatch(run)
    path = job.data_exports[0]["path"]
    assert storages["default"].exists(path)
    with django_capture_on_commit_callbacks(execute=True):
        SimulationRun.objects.get(pk=run.pk).delete()

    assert not storages["default"].exists(path)


def test_the_data_version_is_a_fixed_length_digest_of_the_whole_reference_version(model, binding):
    model.reference_version = "v" * 90 + "a"
    first = data_needs.data_version(model)
    model.reference_version = "v" * 90 + "b"

    assert first != data_needs.data_version(model) and len(first) == len(data_needs.data_version(model)) <= 100


@pytest.mark.parametrize(
    ("sql", "error"),
    [
        ("ALTER TABLE {t} ALTER geom TYPE geometry USING ST_SetSRID(geom, 0)", "one coordinate reference system (SRID), not 0"),
        ("ALTER TABLE {t} ALTER geom TYPE geometry; UPDATE {t} SET geom = ST_Transform(geom, 4326) WHERE gml_id = 'C'",
         "one coordinate reference system (SRID), not"),
    ],
)
def test_layers_without_one_srid_cannot_be_bound(model, layer, sql, error):
    with connection.cursor() as cursor:
        cursor.execute(sql.format(t=TABLE))

    assert any(error in message for message in data_needs.binding_errors(_binding(model, layer)))


def test_typed_enums_without_a_value_map_compare_typed_values(dcs, runner, layer):
    need = copy.deepcopy(NEED)
    need["properties"]["properties"]["lanes"]["enum"] = [1, 2]
    typed = simulation_model(dcs, key="typed", runner=runner, **ogc_runner.model_fields(_description(need=need)))

    assert data_needs.binding_errors(_binding(typed, layer)) == []
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {TABLE} SET lanes = 3 WHERE gml_id = 'C'")
    assert any("[3]" in message for message in data_needs.binding_errors(_binding(typed, layer)))


def test_new_features_get_defaults_unique_ids_and_never_an_id_from_the_change_set(dcs, runner, layer, tmp_path, cleanup):
    need = copy.deepcopy(NEED)
    need["properties"]["required"] = ["oberflaeche", "lanes"]
    with pytest.raises(ogc_runner.RunnerError, match="required attribute 'lanes' is neither editable"):
        ogc_runner.model_fields(_description(need=need))
    id_editable = copy.deepcopy(LAYER)
    id_editable["editable"]["properties"]["properties"]["gml_id"] = {"type": "string"}
    with pytest.raises(ogc_runner.RunnerError, match="idProperty must not be editable"):
        ogc_runner.model_fields(_description(referenceLayers=[id_editable]))

    need["properties"]["properties"]["lanes"]["default"] = 1
    model = simulation_model(dcs, runner=runner, status=Status.PUBLISHED, **ogc_runner.model_fields(_description(need=need)))
    _binding(model, layer, is_valid=True).save()
    lacking = {**EDITS, "created": [{"type": "Feature", "geometry": NEW_LINE, "properties": {}}]}
    with pytest.raises(jobs.RunSubmissionError, match="missing required attribute\\(s\\) oberflaeche"):
        jobs.resolve_parameters(model, {"network_edits": lacking})

    run = jobs.submit_run(model, {"network_edits": EDITS})
    job, _fake = _dispatch(run)
    features = _features(job.data_exports[0], tmp_path)
    assert features[f"tosca-new-{job.pk}-1"]["lanes"] == 1

    second = jobs.submit_run(model, {"agents": 2, "network_edits": EDITS})
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {TABLE} SET gml_id = %s WHERE gml_id = 'C'", [f"tosca-new-{second.job.pk}-1"])
    job, _fake = _dispatch(second)
    assert job.state == SimulationJob.State.FAILED and "is already taken" in job.error


def test_reference_follows_binding_validity_and_removal(model, binding, runner, cleanup, django_capture_on_commit_callbacks):
    data_needs.rebuild_reference(model)
    before = binding.updated_at
    SimulationModel.objects.filter(pk=model.pk).update(reference_version="")  # e.g. a stale model copy
    described = _description(reference={"href": "/reference/package", "version": "2026-11"})
    with patch("tosca_api.apps.geosimulations.ogc_runner.requests.request",
               FakeHttp({("GET", f"{BASE}/processes/hamburg-bike-abm"): reply(body=described)})):
        jobs.sync_runner_models(runner)  # no reference download: the valid binding wins
    model.refresh_from_db()
    assert model.reference_version.startswith(data_needs.BOUND_VERSION)

    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {TABLE} SET belag = 'gravel' WHERE gml_id = 'C'")
    data_needs.recheck(model)
    binding.refresh_from_db()
    model.refresh_from_db()
    assert not binding.is_valid and binding.updated_at > before  # earlier runs are not reused
    assert model.reference_run is None

    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {TABLE} SET belag = 'asphalt' WHERE gml_id = 'C'")
    data_needs.recheck(model)
    model.refresh_from_db()
    assert model.reference_version.startswith(data_needs.BOUND_VERSION)
    with django_capture_on_commit_callbacks(execute=True):
        Layer.objects.get(pk=binding.layer_id).delete()  # cascades to the binding
    model.refresh_from_db()
    assert model.reference_run is None and model.reference_version == ""


def test_a_study_area_without_a_declared_cap_gets_the_default(model):
    del model.parameter_schema["properties"]["study_area"]["x-ui"]["maxAreaKm2"]

    with pytest.raises(jobs.RunSubmissionError, match="larger than 100 km²"):
        jobs.resolve_parameters(model, {"study_area": {"bbox": [9.8, 53.5, 10.0, 53.6]}})
    assert jobs.resolve_parameters(model, {"study_area": STUDY})


# ---------------------------------------------------------------------------
# Delivery options (crs, formats, maxBytes)
# ---------------------------------------------------------------------------

EPSG = "http://www.opengis.net/def/crs/EPSG/0/"
UTM = EPSG + "25832"


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"crs": []}, "dataNeeds.0.crs"),
        ({"crs": ["EPSG:25832"]}, "dataNeeds.0.crs.0"),
        ({"crs": [EPSG + "1234567"]}, "dataNeeds.0.crs.0"),
        ({"crs": [EPSG + "0"]}, "dataNeeds.0.crs.0"),
        ({"crs": ["https://www.opengis.net/def/crs/OGC/1.3/CRS84"]}, "dataNeeds.0.crs.0"),
        ({"crs": [UTM, UTM]}, "dataNeeds.0.crs"),
        ({"crs": [EPSG + str(code) for code in range(4000, 4011)]}, "dataNeeds.0.crs"),
        ({"formats": []}, "dataNeeds.0.formats"),
        ({"formats": ["geopackage"]}, "dataNeeds.0.formats.0"),
        ({"formats": ["application/x; rm -rf"]}, "dataNeeds.0.formats.0"),
        ({"formats": ["application/" + "x" * 200]}, "dataNeeds.0.formats.0"),
        ({"formats": [data_needs.GPKG_TYPE, data_needs.GPKG_TYPE]}, "dataNeeds.0.formats"),
        ({"maxBytes": 0}, "dataNeeds.0.maxBytes"),
        ({"maxBytes": 1.5}, "dataNeeds.0.maxBytes"),
        ({"maxBytes": "100"}, "dataNeeds.0.maxBytes"),
        ({"providers": ["tosca"], "formats": ["image/tiff"]}, "TOSCA delivers none of the formats"),
        ({"providers": ["tosca"], "formats": [data_needs.GEOJSON_TYPE], "crs": [UTM]},
         "TOSCA delivers none of the formats"),
    ],
)
def test_invalid_delivery_options_stop_the_sync(change, error):
    with pytest.raises(ogc_runner.RunnerError, match=error):
        ogc_runner.model_fields(_description(need={**NEED, **change}))


def test_a_need_in_formats_tosca_cannot_deliver_is_left_to_the_runner(dcs, runner, layer):
    warnings = []
    fields = ogc_runner.model_fields(_description(need={**NEED, "formats": ["text/csv"]}), warnings)
    model = simulation_model(dcs, key="csv", runner=runner, **fields)

    assert warnings == ["x-tosca.dataNeeds 'network': TOSCA delivers none of the formats ['text/csv'] "
                        "(it delivers application/geopackage+sqlite3, and application/geo+json when crs lists CRS84)."]
    assert "TOSCA cannot provide data need 'network'" in data_needs.binding_errors(_binding(model, layer))[0]


def test_the_validator_reports_delivery_options(tmp_path, capsys):
    path = tmp_path / "process.json"
    path.write_text(json.dumps(_description(need={**NEED, "crs": ["EPSG:25832"], "maxBytes": 0})), encoding="utf-8")

    with pytest.raises(CommandError, match="problem"):
        call_command("validate_simulation_contract", "--process", str(path))

    out = capsys.readouterr().out
    assert "x-tosca.dataNeeds.0.crs.0" in out and "x-tosca.dataNeeds.0.maxBytes" in out


@pytest.mark.parametrize(
    ("options", "layer_srid", "srid", "media_type"),
    [
        ({}, 25832, 4326, data_needs.GPKG_TYPE),  # defaults: CRS84, GeoPackage
        ({"crs": [data_needs.CRS84, UTM]}, 25832, 25832, data_needs.GPKG_TYPE),  # the layer's own system
        ({"crs": [UTM, data_needs.CRS84]}, 3857, 25832, data_needs.GPKG_TYPE),  # else the first listed
        ({"crs": [data_needs.CRS84]}, 4326, 4326, data_needs.GPKG_TYPE),
        ({"crs": [UTM, data_needs.CRS84], "formats": [data_needs.GEOJSON_TYPE]}, 25832, 4326, data_needs.GEOJSON_TYPE),
        ({"crs": [UTM], "formats": [data_needs.GEOJSON_TYPE, data_needs.GPKG_TYPE]}, 25832, 25832, data_needs.GPKG_TYPE),
        ({"formats": ["text/csv", data_needs.GEOJSON_TYPE]}, 25832, 4326, data_needs.GEOJSON_TYPE),
    ],
)
def test_the_delivery_system_and_format(options, layer_srid, srid, media_type):
    need = {**NEED, **options}

    assert data_needs.delivery_srid(need, layer_srid) == srid
    assert data_needs.delivery_format(need) == media_type


def test_a_delivery_system_the_database_does_not_know_makes_the_binding_invalid(dcs, runner, layer):
    model = simulation_model(dcs, key="unknown-crs", runner=runner,
                             **ogc_runner.model_fields(_description(need={**NEED, "crs": [EPSG + "999999"]})))

    assert data_needs.binding_errors(_binding(model, layer)) == [
        "The database cannot transform the layer from EPSG:25832 to EPSG:999999, the data need's delivery system."
    ]
    utm = simulation_model(dcs, key="utm", runner=runner,
                           **ogc_runner.model_fields(_description(need={**NEED, "crs": [EPSG + "3857"]})))
    assert data_needs.binding_errors(_binding(utm, layer)) == []


def _delivering(dcs, runner, layer, **options) -> SimulationModel:
    model = simulation_model(dcs, runner=runner, status=Status.PUBLISHED,
                             **ogc_runner.model_fields(_description(need={**NEED, **options})))
    _binding(model, layer, is_valid=True).save()
    return model


def test_the_export_is_delivered_in_the_layers_own_system(dcs, runner, layer, tmp_path, cleanup):
    from django.contrib.gis.geos import Point

    model = _delivering(dcs, runner, layer, crs=[data_needs.CRS84, UTM])
    job, fake = _dispatch(jobs.submit_run(model, {"study_area": STUDY, "network_edits": EDITS}))

    assert job.state == SimulationJob.State.DISPATCHED, job.error
    assert fake.call(EXECUTE)["json"]["inputs"]["network_data"]["type"] == data_needs.GPKG_TYPE
    [record] = job.data_exports
    assert record["path"].endswith(".gpkg")
    target = tmp_path / "export.gpkg"
    with storages["default"].open(record["path"], "rb") as stored:
        target.write_bytes(stored.read())
    exported = DataSource(str(target))["network"]
    assert exported.srs.srid == 25832
    coords = {feature.get("gml_id"): feature.geom.coords[0] for feature in exported}
    assert set(coords) == {"A", f"tosca-new-{job.pk}-1"}
    assert 500_000 < coords["A"][0] < 600_000 and 5_900_000 < coords["A"][1] < 6_000_000  # metres, not degrees
    expected = Point(*NEW_LINE["coordinates"][0], srid=4326)
    expected.transform(25832)
    assert coords[f"tosca-new-{job.pk}-1"] == pytest.approx(expected.coords, abs=0.01)


def test_the_export_is_delivered_as_geojson(dcs, runner, layer, cleanup):
    model = _delivering(dcs, runner, layer, crs=[UTM, data_needs.CRS84],
                        formats=[data_needs.GEOJSON_TYPE, data_needs.GPKG_TYPE])
    job, fake = _dispatch(jobs.submit_run(model, {"study_area": STUDY, "network_edits": EDITS}))

    assert job.state == SimulationJob.State.DISPATCHED, job.error
    assert fake.call(EXECUTE)["json"]["inputs"]["network_data"]["type"] == data_needs.GEOJSON_TYPE
    [record] = job.data_exports
    assert record["path"] == data_needs.export_path(job, "network", data_needs.GEOJSON_TYPE)
    assert record["path"].endswith(".geojson")
    with storages["default"].open(record["path"], "rb") as stored:
        collection = json.loads(stored.read())
    features = {feature["properties"]["gml_id"]: feature for feature in collection["features"]}
    assert set(features) == {"A", f"tosca-new-{job.pk}-1"}
    assert features["A"]["properties"]["oberflaeche"] == "Kopfsteinpflaster"
    assert features["A"]["geometry"]["coordinates"][0][0] == pytest.approx(9.99)  # CRS84
    assert features[f"tosca-new-{job.pk}-1"]["geometry"] == NEW_LINE


def test_max_bytes_fails_the_export(dcs, runner, layer, cleanup):
    model = _delivering(dcs, runner, layer, maxBytes=100)
    job, fake = _dispatch(jobs.submit_run(model, {}))

    assert job.state == SimulationJob.State.FAILED and "larger than 100 bytes" in job.error
    assert not fake.calls and all(not record["path"] for record in job.data_exports)


def test_the_reference_layer_stays_in_crs84_whatever_the_delivery_system(dcs, runner, layer, cleanup):
    model = _delivering(dcs, runner, layer, crs=[UTM], maxBytes=100)

    data_needs.rebuild_reference(model)

    model.refresh_from_db()
    [output] = model.reference_run.outputs.all()
    assert output.role == "network" and output.kind == "vector_layer"
