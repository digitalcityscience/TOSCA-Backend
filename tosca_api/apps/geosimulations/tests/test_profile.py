"""Simulation profile 1 (``profile.py``): declarations, sync, value checks, reference run, API, validator."""

from __future__ import annotations

import copy
import json
import zipfile
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import storages
from django.core.management import CommandError, call_command
from django.utils import timezone
from rest_framework.test import APIClient

from tosca_api.apps.geosimulations import importer, jobs, ogc_runner, profile, retention
from tosca_api.apps.geosimulations.importer import PackageImportError, import_package
from tosca_api.apps.geosimulations.models import (
    SimulationAsset,
    SimulationJob,
    SimulationModel,
    SimulationRun,
    SimulationRunner,
    Status,
)
from tosca_api.apps.geosimulations.seed_bundles import export_seed

from .helpers import org, simulation_model, simulation_run
from .package_helpers import (
    comparison_manifest,
    manifest_template,
    write_comparison_package,
    write_real_package,
    zip_dir,
)
from .test_ogc_runner import FakeHttp, reply

pytestmark = pytest.mark.django_db

BASE = "http://ogc-runner:5000/api"
NETWORK = {
    "id": "bike_flow",
    "title": "Cycling network",
    "idProperty": "street_name",
    "geometryType": "LineString",
    "editable": {
        "create": True,
        "delete": True,
        "properties": {
            "type": "object",
            "properties": {"surface": {"type": "string", "title": "Surface", "enum": ["Asphalt", "Cobbles"]}},
        },
    },
}
X_TOSCA = {
    "profile": 1,
    "outputs": [
        {"role": "bike_flow", "kind": "vector_layer", "title": "Cyclists per segment", "required": True},
        {"role": "kpis", "kind": "table", "title": "Key figures"},
    ],
    "referenceLayers": [NETWORK],
}
EDITS_UI = {"widget": "feature-edits", "layer": "bike_flow", "maxEdits": 3, "maxAreaKm2": 4}
DESCRIPTION = {
    "id": "hamburg-bike-abm",
    "version": "2.0.0",
    "jobControlOptions": ["async-execute"],
    "outputTransmission": ["reference"],
    "inputs": {
        "agents": {"schema": {"type": "integer", "minimum": 1, "default": 10, "x-ui": {"group": "Demand", "unit": "1"}}},
        "start": {"minOccurs": 0, "schema": {"type": "string", "format": "date-time"}},
        "area": {"minOccurs": 0, "schema": {"type": "object", "format": "geojson-geometry",
                                            "x-ui": {"geometryTypes": ["Polygon"]}}},
        "closed": {"minOccurs": 0, "schema": {"type": "array", "x-ui": {"widget": "feature-select",
                                                                         "layer": "bike_flow", "maxItems": 2}}},
        "edits": {"minOccurs": 0, "title": "Network edits", "schema": {"type": "object", "x-ui": EDITS_UI}},
    },
    "outputs": {"package": {"schema": {"type": "string", "contentMediaType": "application/zip"}}},
    "x-tosca": X_TOSCA,
}


def _description(**changes) -> dict:
    description = copy.deepcopy(DESCRIPTION)
    description.update(changes)
    return description


def _http(fake):
    return patch("tosca_api.apps.geosimulations.ogc_runner.requests.request", fake)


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
    return simulation_model(dcs, runner=runner, **ogc_runner.model_fields(_description()))


@pytest.fixture
def cleanup(django_capture_on_commit_callbacks):
    yield
    with django_capture_on_commit_callbacks(execute=True):
        SimulationModel.objects.update(reference_run=None)
        for run in SimulationRun.objects.all():
            run.delete()
        SimulationAsset.objects.all().delete()


# ---------------------------------------------------------------------------
# Reading a process description
# ---------------------------------------------------------------------------


def test_sync_keeps_format_and_x_ui_and_stores_the_declarations():
    fields = ogc_runner.model_fields(DESCRIPTION)

    properties = fields["parameter_schema"]["properties"]
    assert properties["agents"]["x-ui"] == {"group": "Demand", "unit": "1"}
    assert properties["start"]["format"] == "date-time"
    assert properties["area"]["x-ui"] == {"geometryTypes": ["Polygon"]}
    assert fields["parameter_schema"]["x-order"] == ["agents", "start", "area", "closed", "edits"]
    assert fields["expected_outputs"] == X_TOSCA["outputs"]
    assert fields["reference_layers"] == [NETWORK]


def test_profile_inputs_get_the_fixed_value_schema():
    properties = ogc_runner.model_fields(DESCRIPTION)["parameter_schema"]["properties"]

    closed, edits = properties["closed"], properties["edits"]
    assert closed["type"] == "array" and closed["maxItems"] == 2 and closed["uniqueItems"] is True
    assert closed["x-ui"]["layer"] == "bike_flow"
    assert edits["type"] == "object" and edits["required"] == ["area"] and edits["title"] == "Network edits"
    assert {edits["properties"][key]["maxItems"] for key in ("deleted", "updated", "created")} == {3}
    assert "$ref" not in json.dumps(edits)


def test_a_process_without_declarations_is_unchanged():
    description = _description(inputs={"agents": {"schema": {"type": "integer"}}})
    del description["x-tosca"]

    fields = ogc_runner.model_fields(description)

    assert fields["parameter_schema"]["properties"] == {"agents": {"type": "integer"}}
    assert fields["expected_outputs"] == [] and fields["reference_layers"] == []


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"type": "integer", "format": "date", "x-ui": {"widget": "text"}}, "text"),
        ({"type": "string", "format": "geojson-geometry", "enum": ["a"]}, "geometry"),
        ({"type": "string", "format": "ogc-bbox"}, "bbox"),
        ({"type": "integer", "enum": [1, 2]}, "select"),
        ({"type": "boolean"}, "switch"),
        ({"type": "array", "items": {"type": "string", "enum": ["a"]}}, "list"),
        ({"type": "array", "items": {"type": "object"}}, None),
        ({"type": "object"}, None),
    ],
)
def test_widgets_follow_x_ui_then_format_then_enum_then_type(schema, expected):
    assert profile.widget(schema) == expected


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"x-tosca": {**X_TOSCA, "referenceLayers": [NETWORK] * 11}}, "referenceLayers"),
        ({"x-tosca": {**X_TOSCA, "outputs": [{"role": "a", "kind": "video"}]}}, "kind"),
        ({"x-tosca": {**X_TOSCA, "unknown": 1}}, "unknown"),
        ({"x-tosca": {**X_TOSCA, "outputs": [{"role": "a", "kind": "table"}] * 2}}, "unique"),
        ({"x-tosca": {**X_TOSCA, "referenceLayers": [{**NETWORK, "editable": {"properties": {
            "type": "object", "properties": {"x": {"$ref": "http://evil.example/s.json"}}}}}]}}, "x-tosca"),
        ({"x-tosca": {**X_TOSCA, "referenceLayers": [{**NETWORK, "editable": {"properties": {
            "type": "object", "properties": {f"p{i}": {"type": "string"} for i in range(51)}}}}]}}, "x-tosca"),
        ({"x-tosca": {**X_TOSCA, "reference": {"href": "/p", "version": "v" * 101}}}, "version"),
        ({"x-tosca": {**X_TOSCA, "referenceLayers": [{**NETWORK, "editable": {"properties": {
            **NETWORK["editable"]["properties"], "required": ["speed"]}}}]}}, "undeclared property"),
    ],
)
def test_invalid_declarations_stop_the_sync(change, error):
    with pytest.raises(ogc_runner.RunnerError, match=error):
        ogc_runner.model_fields(_description(**change))


@pytest.mark.parametrize(
    ("schema", "error"),
    [
        ({"type": "array", "x-ui": {"widget": "feature-select", "layer": "streets"}}, "not a declared reference layer"),
        ({"type": "array", "x-ui": {"widget": "feature-select"}}, "needs x-ui.layer"),
        ({"type": "string", "x-ui": {"layer": "streets"}}, "not a declared reference layer"),
        ({"type": "object", "x-ui": {"widget": "feature-edits", "layer": "bike_flow", "maxEdits": 501}}, "maxEdits"),
        ({"type": "string", "x-ui": {"widget": "slider"}}, "widget"),
        ({"type": "string", "x-ui": {"colour": "red"}}, "colour"),
        ({"$ref": "https://evil.example/schema.json"}, r"\$ref"),
        ({"type": "object", "properties": {"a": {"$ref": "other.json#/x"}}}, r"\$ref"),
        ({"type": "object", "$defs": {"a": {"$ref": "#/$defs/a"}}, "$ref": "#/$defs/a"}, r"\$ref"),
        ({"type": "string", "pattern": "^(a+)+$"}, "pattern"),
        ({"type": "object", "patternProperties": {"^a": {}}}, "patternProperties"),
        ({"type": "object", "propertyNames": {"maxLength": 3}}, "propertyNames"),
        ({"type": "array", "items": {"type": "object", "properties": {"x": {"$dynamicRef": "#a"}}}}, "dynamicRef"),
    ],
)
def test_input_problems_name_the_input(schema, error):
    description = _description(inputs={"bad_input": {"schema": schema}})

    with pytest.raises(ogc_runner.RunnerError, match=error) as caught:
        ogc_runner.model_fields(description)
    assert "'bad_input'" in str(caught.value)


def test_deep_input_schemas_are_refused_without_recursion():
    deep = {"type": "object"}
    for _ in range(5000):
        deep = {"type": "array", "items": deep}

    with pytest.raises(ogc_runner.RunnerError, match="'bad_input': the schema is nested deeper"):
        ogc_runner.model_fields(_description(inputs={"bad_input": {"schema": deep}}))
    named = {"type": "object", "properties": {"pattern": {"type": "string", "format": "date", "enum": [{"pattern": 1}]}}}
    assert ogc_runner.model_fields(_description(inputs={"ok": {"schema": named}}))["parameter_schema"]["properties"]["ok"] == named


def test_a_process_without_the_profile_drops_invalid_x_ui_and_warns(dcs, runner, capsys):
    model = simulation_model(dcs, runner=runner)
    plain = _description(inputs={"agents": {"schema": {"type": "integer", "x-ui": {"widget": "slider"}}}})
    del plain["x-tosca"]
    fake = FakeHttp({("GET", f"{BASE}/processes/hamburg-bike-abm"): reply(body=plain)})

    with _http(fake):
        call_command("sync_simulation_runners")

    model.refresh_from_db()
    assert model.parameter_schema["properties"]["agents"] == {"type": "integer"}
    assert "hamburg-bike-abm: Input 'agents': x-ui.widget" in capsys.readouterr().out
    with pytest.raises(ogc_runner.RunnerError, match="slider"):
        ogc_runner.model_fields({**plain, "x-tosca": {"profile": 1}})


def test_one_failing_runner_does_not_stop_the_sync_of_the_others(dcs, runner, capsys):
    SimulationRunner.objects.create(organization=dcs, name="Second", base_url="http://second:5000")

    command = "tosca_api.apps.geosimulations.management.commands.sync_simulation_runners"
    with patch(f"{command}.sync_runner_models", side_effect=[RuntimeError("boom"), []]):
        call_command("sync_simulation_runners")

    captured = capsys.readouterr()  # runners come in no fixed order
    assert ": boom" in captured.err and ": no models" in captured.out


def test_feature_edits_need_an_editable_layer_and_one_value():
    readonly = {**X_TOSCA, "referenceLayers": [{key: value for key, value in NETWORK.items() if key != "editable"}]}
    with pytest.raises(ogc_runner.RunnerError, match="not editable"):
        ogc_runner.model_fields(_description(**{"x-tosca": readonly}))
    many = _description()
    many["inputs"]["edits"]["maxOccurs"] = 2
    with pytest.raises(ogc_runner.RunnerError, match="maxOccurs 1"):
        ogc_runner.model_fields(many)


def test_a_profile_error_stops_the_whole_sync(dcs, runner):
    model = simulation_model(dcs, runner=runner)
    bad = _description(inputs={"edits": {"schema": {"x-ui": {"widget": "feature-edits", "layer": "nope"}}}})
    fake = FakeHttp({("GET", f"{BASE}/processes/hamburg-bike-abm"): reply(body=bad)})

    with _http(fake), pytest.raises(ogc_runner.RunnerError, match="Process 'hamburg-bike-abm': Input 'edits'"):
        jobs.sync_runner_models(runner)

    model.refresh_from_db()
    assert model.runner_version == "" and model.reference_layers == []


def test_process_extras_for_the_facade(model, dcs):
    assert profile.process_extras(model) == {
        "x-tosca": {"profile": 1, "outputs": X_TOSCA["outputs"], "referenceLayers": [NETWORK]}
    }
    assert profile.process_extras(simulation_model(dcs, key="plain")) == {}


# ---------------------------------------------------------------------------
# Run parameters
# ---------------------------------------------------------------------------

AREA = [9.98, 53.54, 10.00, 53.55]
LINE = {"type": "LineString", "coordinates": [[9.99, 53.545], [9.991, 53.546]]}


def _edits(**changes) -> dict:
    return {"area": AREA, **changes}


def _errors(model, edits) -> list[str]:
    with pytest.raises(jobs.RunSubmissionError) as caught:
        jobs.resolve_parameters(model, {"edits": edits})
    return caught.value.errors


def test_required_attributes_apply_to_new_features_only(model):
    model.reference_layers[0]["editable"]["properties"]["required"] = ["surface"]
    model.save()

    partial_update = _edits(updated=[{"id": "DEHH_2", "properties": {}}])
    assert jobs.resolve_parameters(model, {"edits": partial_update})["edits"] == partial_update
    incomplete = _edits(created=[{"type": "Feature", "geometry": LINE, "properties": {}}])
    assert any("created.0.properties" in error for error in _errors(model, incomplete))


def test_a_valid_change_set_passes(model):
    edits = _edits(
        deleted=["DEHH_1"],
        updated=[{"id": "DEHH_2", "properties": {"surface": "Cobbles"}}],
        created=[{"type": "Feature", "geometry": LINE, "properties": {"surface": "Asphalt"}}],
    )

    assert jobs.resolve_parameters(model, {"edits": edits})["edits"] == edits


@pytest.mark.parametrize(
    ("edits", "error"),
    [
        (_edits(deleted=["a", "b"], created=[{"type": "Feature", "geometry": LINE, "properties": {}}] * 2),
         "edits: at most 3 edits per run."),
        ({"area": [9.0, 53.0, 10.0, 54.0]}, "edits.area: larger than 4 km²."),
        ({"area": [10.0, 53.54, 9.98, 53.55]}, "edits.area: must be [west, south, east, north]"),
        (_edits(updated=[{"id": "x", "properties": {"surface": "Gravel"}}]), "edits.updated.0.properties.surface: "),
        (_edits(updated=[{"id": "x", "properties": {"speed": 30}}]), "edits.updated.0.properties: Additional"),
        (_edits(created=[{"type": "Feature", "properties": {},
                          "geometry": {"type": "LineString", "coordinates": [[9.99, 53.545], [10.5, 53.6]]}}]),
         "edits.created.0.geometry: must be valid and lie inside the edit area."),
        (_edits(created=[{"type": "Feature", "properties": {},
                          "geometry": {"type": "Point", "coordinates": [9.99, 53.545]}}]),
         "edits.created.0.geometry: must be a LineString."),
        (_edits(created=[{"type": "Feature", "properties": {},
                          "geometry": {"type": "LineString", "coordinates": [["a"]]}}]),
         "edits.created.0.geometry: not a valid GeoJSON geometry."),
        (_edits(extra=1), "edits: Additional properties"),
        (_edits(updated=[{"id": "x", "properties": {}}] * 2), "edits.updated: each id may appear only once."),
        (_edits(deleted=["x"], updated=[{"id": "x", "properties": {}}]), "edits: a feature cannot be both"),
        (_edits(deleted=["x", "x"]), "edits.deleted: "),
        (_edits(deleted=[7]), "edits.deleted.0: 7 is not of type 'string'"),
        (_edits(updated=[{"id": 7, "properties": {}}]), "edits.updated.0.id: 7 is not of type 'string'"),
    ],
)
def test_change_sets_are_checked(model, edits, error):
    assert any(message.startswith(error) for message in _errors(model, edits)), _errors(model, edits)


def test_layers_that_forbid_edits_refuse_them(model):
    model.reference_layers = [{**NETWORK, "editable": {"properties": NETWORK["editable"]["properties"]}}]
    model.save()

    errors = _errors(model, _edits(deleted=["a"], created=[{"type": "Feature", "geometry": LINE, "properties": {}}]))

    assert "edits.deleted: this layer does not allow deleting features." in errors
    assert "edits.created: this layer does not allow new features." in errors


def test_the_edit_cap_is_500_whatever_the_schema_says(model):
    edits_schema = model.parameter_schema["properties"]["edits"]
    edits_schema["x-ui"]["maxEdits"] = 10_000
    for key in ("deleted", "updated", "created"):
        edits_schema["properties"][key]["maxItems"] = 10_000
    model.save()

    assert any("is too long" in error for error in _errors(model, _edits(deleted=[f"f{i}" for i in range(501)])))
    edits = _edits(deleted=[f"f{i}" for i in range(300)], updated=[{"id": f"u{i}", "properties": {}} for i in range(201)])
    assert "edits: at most 500 edits per run." in _errors(model, edits)


def test_the_area_must_lie_inside_the_reference_bounds(model):
    model.reference_run = simulation_run(model, key="ref", bounds=[10.1, 53.5, 10.2, 53.6])
    model.save(update_fields=["reference_run"])

    assert "edits.area: outside the model's bounds." in _errors(model, _edits())


def test_geometry_inputs_respect_geometry_types(model):
    with pytest.raises(jobs.RunSubmissionError) as caught:
        jobs.resolve_parameters(model, {"area": LINE})

    assert caught.value.errors == ["area: geometries must be of type Polygon."]


def test_change_sets_and_geometries_are_sent_as_qualified_values(model):
    model.process_inputs = {"agents": 1, "area": 1, "closed": 1, "edits": 1}
    model.transfer_mode, model.package_output = "pull", "package"
    model.save()
    polygon = {"type": "Polygon", "coordinates": [[[9.98, 53.54], [10.0, 53.54], [10.0, 53.55], [9.98, 53.54]]]}
    edits = _edits(deleted=["DEHH_1"])
    run = jobs.submit_run(model, {"area": polygon, "edits": edits, "closed": ["DEHH_2"]})

    inputs = ogc_runner.execute_request(run.job)["inputs"]

    assert inputs["edits"] == {"value": edits}
    assert inputs["area"] == {"value": polygon}
    assert inputs["closed"] == {"value": ["DEHH_2"]}
    assert all("href" not in value for value in inputs.values() if isinstance(value, dict))


# ---------------------------------------------------------------------------
# Reference run
# ---------------------------------------------------------------------------

REFERENCE_URL = "http://ogc-runner:5000/reference/package"


def _reference_zip(tmp_path, run_key="network_2026_11") -> bytes:
    archive = tmp_path / f"{run_key}.zip"
    if not archive.exists():
        manifest = manifest_template()
        manifest["run"]["key"] = run_key
        write_real_package(tmp_path / run_key, manifest)
        zip_dir(tmp_path / run_key, archive)
    return archive.read_bytes()


def _sync(runner, tmp_path, version="2026-11", run_key="network_2026_11", href="/reference/package", answer=None,
          x_tosca=X_TOSCA):
    description = _description(**{"x-tosca": {**x_tosca, "reference": {"href": href, "version": version}}})
    fake = FakeHttp({
        ("GET", f"{BASE}/processes/hamburg-bike-abm"): reply(body=description),
        ("GET", REFERENCE_URL): answer or reply(body=_reference_zip(tmp_path, run_key)),
    })
    with _http(fake):
        jobs.sync_runner_models(runner)
    return fake


def test_the_reference_package_becomes_the_hidden_reference_run(model, runner, tmp_path, cleanup):
    fake = _sync(runner, tmp_path)

    model.refresh_from_db()
    reference = model.reference_run
    assert model.reference_version == "2026-11"
    assert reference.key == "network_2026_11" and reference.execution_state == SimulationRun.ExecutionState.SUCCEEDED
    assert set(reference.outputs.values_list("role", flat=True)) == {"bike_flow", "replay", "kpis", "preview"}
    assert fake.call(REFERENCE_URL)["headers"]["Accept"] == "*/*"

    calls = len(fake.calls)
    fake = _sync(runner, tmp_path)  # same version: nothing downloaded
    assert all(call["url"] != REFERENCE_URL for call in fake.calls) and calls == 2


def test_a_new_version_replaces_the_reference_run(model, runner, tmp_path, cleanup):
    _sync(runner, tmp_path)
    old = SimulationModel.objects.get(pk=model.pk).reference_run

    _sync(runner, tmp_path, version="2026-12", run_key="network_2026_12")

    model.refresh_from_db()
    assert model.reference_version == "2026-12" and model.reference_run.key == "network_2026_12"
    assert not SimulationRun.objects.filter(pk=old.pk).exists()


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"answer": reply(404)}, "HTTP 404"),
        ({"answer": reply(body=b"not a zip")}, "reference package"),
        ({"href": "https://elsewhere.example/package.zip"}, "not on the runner's own address"),
        ({"run_key": "published"}, "already taken"),
    ],
)
def test_a_failed_reference_import_keeps_the_old_one(model, runner, tmp_path, cleanup, kwargs, error):
    _sync(runner, tmp_path)
    old = SimulationModel.objects.get(pk=model.pk).reference_run
    simulation_run(model, key="published")

    with pytest.raises(ogc_runner.RunnerError, match=error):
        _sync(runner, tmp_path, version="2026-12", **kwargs)

    model.refresh_from_db()
    assert model.reference_run == old and model.reference_version == "2026-11"
    assert model.runner_version == "2.0.0"  # the rest of the sync still applied


def test_a_reference_redirect_off_the_runner_is_refused(model, runner, tmp_path, cleanup):
    redirect = reply(302, body=b"", headers={"Location": "https://results.example.org/p.zip"})

    with pytest.raises(ogc_runner.RunnerError, match="not allowed"):
        _sync(runner, tmp_path, answer=redirect)

    model.refresh_from_db()
    assert model.reference_run is None


def test_a_stale_model_cannot_undo_the_reference_swap(model, runner, tmp_path, cleanup):
    stale = SimulationModel.objects.get(pk=model.pk)  # e.g. an admin form, or a second sync, opened earlier
    _sync(runner, tmp_path)

    stale.title = "Renamed"
    stale.save()
    model.refresh_from_db()
    assert model.title == "Renamed" and model.reference_run.key == "network_2026_11"

    # A concurrent sync that read the model before the swap replaces the current run, not "key taken".
    with _http(FakeHttp({("GET", REFERENCE_URL): reply(body=_reference_zip(tmp_path))})):
        run = jobs.sync_reference_run(stale, {"href": "/reference/package", "version": "2026-11"})
    model.refresh_from_db()
    assert model.reference_run == run and SimulationRun.objects.filter(key="network_2026_11").count() == 1


def test_a_missing_reference_run_is_fetched_again_and_dropped_with_its_declaration(model, runner, tmp_path, cleanup):
    _sync(runner, tmp_path)
    SimulationModel.objects.get(pk=model.pk).reference_run.delete()  # the version stays behind

    fake = _sync(runner, tmp_path)
    model.refresh_from_db()
    assert fake.call(REFERENCE_URL) and model.reference_run.key == "network_2026_11"

    with _http(FakeHttp({("GET", f"{BASE}/processes/hamburg-bike-abm"): reply(body=_description())})):
        jobs.sync_runner_models(runner)
    model.refresh_from_db()
    assert model.reference_run is None and model.reference_version == ""
    assert not SimulationRun.objects.filter(key="network_2026_11").exists()


def test_the_reference_run_cannot_be_replaced_compared_or_exported(model, runner, tmp_path, cleanup):
    _sync(runner, tmp_path)
    simulation_run(model, key="candidate_v1", execution_state=SimulationRun.ExecutionState.QUEUED)

    with pytest.raises(PackageImportError, match="reference data"):
        import_package(tmp_path / "network_2026_11.zip", organization=model.organization, replace=True)
    write_comparison_package(tmp_path / "cmp", comparison_manifest(baseline_key="network_2026_11"), real_gpkg=False)
    with pytest.raises(PackageImportError, match="does not exist"):
        import_package(tmp_path / "cmp", organization=model.organization)
    seed, _ = export_seed(model, tmp_path / "seed.zip")
    with zipfile.ZipFile(seed) as bundle:
        assert json.loads(bundle.read("seed.json"))["runs"] == []
    assert SimulationModel.objects.get(pk=model.pk).reference_run.key == "network_2026_11"


def test_a_reference_package_without_the_id_attribute_is_refused(model, runner, tmp_path, cleanup):
    _sync(runner, tmp_path)
    old = SimulationModel.objects.get(pk=model.pk).reference_run
    gml = {**X_TOSCA, "referenceLayers": [{**NETWORK, "idProperty": "gml_id"}]}

    with pytest.raises(ogc_runner.RunnerError, match="layer 'bike_flow' has no 'gml_id' attribute"):
        _sync(runner, tmp_path, version="2026-12", x_tosca=gml)

    model.refresh_from_db()
    assert model.reference_run == old and model.reference_version == "2026-11"


@pytest.fixture
def hidden_reference(model, dcs):
    model.status = Status.PUBLISHED
    model.reference_run = simulation_run(model, key="reference", status=Status.PUBLISHED)
    model.save(update_fields=["status", "reference_run"])
    simulation_run(model, key="published", status=Status.PUBLISHED)
    return model


def test_the_reference_run_is_hidden_from_every_list(hidden_reference, django_user_model):
    exempt = django_user_model.objects.create_user(username="staff")
    client = APIClient()
    client.force_authenticate(user=exempt, token={"realm_access": {"roles": ["DJANGO_SUPERADMIN"]}})

    for caller in (APIClient(), client):
        runs = caller.get("/api/v1/geosimulations/runs/").data["results"]
        detail = caller.get(f"/api/v1/geosimulations/{hidden_reference.pk}/").data
        models = caller.get("/api/v1/geosimulations/").data["results"]
        assert [run["key"] for run in runs] == ["published"]
        assert [run["key"] for run in detail["runs"]] == ["published"]
        assert models[0]["run_count"] == 1
        assert caller.get(f"/api/v1/geosimulations/runs/{hidden_reference.reference_run_id}/").status_code == 404
    assert SimulationRun.objects.readable_by(org_slug="dcs", exempt=True).filter(key="reference").count() == 0


def test_the_reference_run_is_never_reused_purged_or_counted(hidden_reference, django_user_model):
    reference = hidden_reference.reference_run
    SimulationRun.objects.filter(pk=reference.pk).update(
        status=Status.DRAFT, visibility=SimulationRun.Visibility.PRIVATE,
        created_at=timezone.now() - timedelta(days=400),
    )
    hidden_reference.runner_version = reference.model_version
    hidden_reference.save()
    readable = SimulationRun.objects.readable_by(org_slug=None, exempt=True)
    only_reference = SimulationRun.objects.filter(pk=reference.pk)

    # Same parameters, seed and version: only the hiding keeps it from being reused.
    assert jobs.find_reusable_run(only_reference, hidden_reference, reference.parameters, reference.seed) == reference
    assert jobs.find_reusable_run(readable & only_reference, hidden_reference, reference.parameters, reference.seed) is None
    assert reference.key not in retention.purge(dry_run=True).deleted_runs
    jobs.check_quotas(None, None, "anyone")  # the reference run counts toward no quota


def test_runs_are_reused_only_on_the_same_reference_data(model, dcs):
    plain = simulation_run(simulation_model(dcs, key="plain"), key="old", parameters={"a": 1})
    # Runs of models without reference data keep the hash they always had.
    assert plain.params_hash == SimulationRun.compute_params_hash("plain", plain.model_version, {"a": 1})
    SimulationModel.objects.filter(pk=model.pk).update(reference_version="2026-11")
    model.refresh_from_db()
    run = jobs.submit_run(model, {"agents": 1})
    SimulationRun.objects.filter(pk=run.pk).update(execution_state=SimulationRun.ExecutionState.SUCCEEDED)

    assert jobs.find_reusable_run(SimulationRun.objects.all(), model, run.parameters, None) == run
    model.reference_version = "2026-12"
    assert jobs.find_reusable_run(SimulationRun.objects.all(), model, run.parameters, None) is None


# ---------------------------------------------------------------------------
# Expected outputs and REST
# ---------------------------------------------------------------------------


def test_a_missing_required_output_fails_the_job(model, tmp_path, cleanup):
    run = jobs.submit_run(model, {"agents": 1})
    manifest = manifest_template()
    manifest["run"]["key"] = run.key
    manifest["outputs"] = [output for output in manifest["outputs"] if output["role"] != "bike_flow"]
    write_real_package(tmp_path / "package", manifest)
    job = run.job
    job.upload_path = storages["default"].save(
        jobs.upload_path(job), ContentFile(zip_dir(tmp_path / "package", tmp_path / "p.zip").read_bytes())
    )
    job.state = SimulationJob.State.IMPORTING
    job.save()

    # Checked against the manifest, before the run could count as succeeded.
    with patch.object(importer._PackageImporter, "_archive", side_effect=AssertionError("imported")):
        jobs.import_uploaded_package(job)

    run.refresh_from_db()
    assert run.execution_state == SimulationRun.ExecutionState.FAILED
    assert run.execution_error == "Import failed: The runner's package lacks the declared outputs: bike_flow"
    assert not run.outputs.exists() and not run.assets.exists()


def test_model_detail_exposes_expected_outputs_and_reference_layers(model, runner, tmp_path, cleanup):
    model.status = Status.PUBLISHED
    model.save()
    _sync(runner, tmp_path)

    detail = APIClient().get(f"/api/v1/geosimulations/{model.pk}/").data

    assert detail["expected_outputs"] == X_TOSCA["outputs"]
    [layer] = detail["reference_layers"]
    assert {key: layer[key] for key in NETWORK} == NETWORK
    assert layer["tiles_url"] and layer["source_layer"] == "bike_flow"
    assert layer["style"] and layer["legend"]["items"] and len(layer["bounds"]) == 4


def test_reference_layers_without_a_reference_run_have_no_tiles(model):
    model.status = Status.PUBLISHED
    model.save()

    [layer] = APIClient().get(f"/api/v1/geosimulations/{model.pk}/").data["reference_layers"]

    assert layer["id"] == "bike_flow" and layer["tiles_url"] is None and layer["style"] == []


# ---------------------------------------------------------------------------
# validate_simulation_contract
# ---------------------------------------------------------------------------


def _write(tmp_path, description) -> str:
    path = tmp_path / "process.json"
    path.write_text(json.dumps(description), encoding="utf-8")
    return str(path)


def test_the_validator_accepts_a_clean_process(tmp_path, capsys):
    call_command("validate_simulation_contract", "--process", _write(tmp_path, DESCRIPTION))

    assert "No problems found." in capsys.readouterr().out


def test_the_validator_reports_every_problem(tmp_path, capsys):
    description = _description(jobControlOptions=["sync-execute"])
    description["x-tosca"] = {**X_TOSCA, "outputs": [{"role": "a", "kind": "video"}]}
    description["inputs"]["agents"]["schema"]["x-ui"] = {"widget": "slider"}
    description["inputs"]["closed"]["schema"]["x-ui"]["layer"] = "streets"

    # "edits" is reported too: with x-tosca invalid, no reference layer counts as declared.
    with pytest.raises(CommandError, match="5 problem"):
        call_command("validate_simulation_contract", "--process", _write(tmp_path, description))

    out = capsys.readouterr().out
    assert "x-tosca.outputs.0.kind" in out and "Input 'agents'" in out and "Input 'closed'" in out
    assert "asynchronous" in out


def test_the_validator_checks_a_package_against_the_declarations(tmp_path, capsys):
    manifest = manifest_template()
    manifest["outputs"] = [output for output in manifest["outputs"] if output["role"] != "bike_flow"]
    write_real_package(tmp_path / "package", manifest)
    package = zip_dir(tmp_path / "package", tmp_path / "package.zip")

    with pytest.raises(CommandError, match="1 problem"):
        call_command("validate_simulation_contract", "--process", _write(tmp_path, DESCRIPTION), "--package", str(package))

    assert "required output 'bike_flow' is missing" in capsys.readouterr().out


def test_the_validator_checks_the_reference_package_like_the_sync(tmp_path, capsys):
    write_real_package(tmp_path / "package", manifest_template())
    package = zip_dir(tmp_path / "package", tmp_path / "package.zip")
    gml = _description(**{"x-tosca": {**X_TOSCA, "referenceLayers": [{**NETWORK, "idProperty": "gml_id"}]}})

    with pytest.raises(CommandError, match="1 problem"):
        call_command("validate_simulation_contract", "--process", _write(tmp_path, gml), "--package", str(package))

    assert "layer 'bike_flow' has no 'gml_id' attribute" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (reply(302, b"", {"Location": "http://elsewhere.example/p.json"}), "HTTP 302 \\(redirects are not followed\\)"),
        (reply(body=b" " * (ogc_runner.MAX_JSON_BYTES + 1)), "too large"),
    ],
)
def test_the_validator_fetches_without_redirects_and_with_a_size_cap(answer, error):
    command = "tosca_api.apps.geosimulations.management.commands.validate_simulation_contract"
    with patch(f"{command}.requests.get", return_value=answer()) as get, pytest.raises(CommandError, match=error):
        call_command("validate_simulation_contract", "--process", "http://runner.example/processes/bike")

    assert get.call_args.kwargs["allow_redirects"] is False
