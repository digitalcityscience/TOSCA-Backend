"""Documentation-only OpenAPI schema classes for GeoSimulations.

Nothing here runs at request time: the classes describe the JSON that the views
and serializers already build (``OpenApiParameter`` objects, typed response
shapes, examples), so the API reference at ``/api/v1/docs/`` carries the contract.
"""

from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse
from rest_framework import serializers

TAG = "GeoSimulations"

# -- shared prose -------------------------------------------------------------------

READ_ACCESS = (
    "**Access:** open, no credential needed. A Keycloak bearer token "
    "(`Authorization: Bearer <access-token>`) widens what the caller may read. "
    "Anything outside the caller's visibility answers `404`, never `403`."
)
FILE_URLS = (
    "File URLs (`url`, `tiles_url`) are presigned storage URLs issued after the visibility check. "
    "All URLs of one response share one expiry (`url_expires_at`, about one hour); fetch the resource "
    "again for fresh URLs."
)
CURSOR_ORDER = "Cursor pagination, 20 items per page; follow `next` and `previous`."

# -- parameters ---------------------------------------------------------------------

CURSOR = OpenApiParameter(
    "cursor",
    OpenApiTypes.STR,
    OpenApiParameter.QUERY,
    description="Opaque cursor taken from the `next` or `previous` link of a page. Omit it for the first page.",
)


def id_parameter(what: str) -> OpenApiParameter:
    return OpenApiParameter("id", OpenApiTypes.UUID, OpenApiParameter.PATH, description=f"Id of the {what}.")


RETRY_AFTER = OpenApiParameter(
    "Retry-After",
    OpenApiTypes.INT,
    OpenApiParameter.HEADER,
    response=[429],
    description=(
        "Seconds to wait. After an active-runs limit: 60. After a daily limit: the time until the "
        "oldest run of the last 24 hours leaves the window."
    ),
)

# -- error bodies -------------------------------------------------------------------


class ErrorDetailSerializer(serializers.Serializer):
    detail = serializers.CharField(help_text="Human-readable reason.")


class RunSubmissionErrorSerializer(serializers.Serializer):
    """``400`` body: errors keyed by the field that failed."""

    parameters = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        help_text='One message per problem, prefixed with the property path, e.g. "agents: 9000 is greater than the maximum of 5000".',
    )
    visibility = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        help_text='"Only members of the model\'s organization can share runs with it." when `organization` is chosen by an outsider.',
    )
    seed = serializers.ListField(child=serializers.CharField(), required=False, help_text="For example a negative seed.")
    title = serializers.ListField(child=serializers.CharField(), required=False, help_text="For example a title that is too long.")


ERR_401_START = OpenApiResponse(
    ErrorDetailSerializer,
    description=(
        "Anonymous caller, and starting needs a signed-in user: the model's `run_access` is not `anyone`, or "
        "`GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS` is off. Sent with `WWW-Authenticate: Bearer realm=\"api\"`."
    ),
)
ERR_403_START = OpenApiResponse(
    ErrorDetailSerializer, description="Signed-in caller whom the model's `run_access` does not allow."
)
ERR_404_START = OpenApiResponse(
    ErrorDetailSerializer,
    description=(
        "Unknown model, a model outside the caller's visibility, or `GEOSIMULATIONS_RUNS_ENABLED` is off "
        '(`{"detail": "Starting simulation runs is not enabled."}`).'
    ),
)
ERR_409 = OpenApiResponse(ErrorDetailSerializer, description="The model has no active runner (`runnable` is `false`).")
ERR_429 = OpenApiResponse(
    ErrorDetailSerializer,
    description=(
        "A quota is reached (`GEOSIMULATIONS_QUOTA_*`). `detail` starts with the subject: \"You\", "
        '"Your organization", "Runs from your connection" or "Anonymous visitors". The `Retry-After` header says how long to wait.'
    ),
)
ERR_400_START = OpenApiResponse(
    RunSubmissionErrorSerializer, description="Invalid parameters or another invalid field, keyed by field name."
)
ERR_404_READ = OpenApiResponse(ErrorDetailSerializer, description="Unknown id, or the item is outside the caller's visibility.")

# -- typed shapes inside responses ---------------------------------------------------


class SimulationTimeSerializer(serializers.Serializer):
    start = serializers.CharField(allow_null=True, help_text="Simulated start, ISO 8601 with the run's UTC offset.")
    end = serializers.CharField(allow_null=True, help_text="Simulated end, ISO 8601 with the run's UTC offset.")
    timezone = serializers.CharField(help_text="IANA timezone of the simulated clock, e.g. `Europe/Berlin`.")


class RunRefSerializer(serializers.Serializer):
    id = serializers.UUIDField(help_text="Run id.")
    key = serializers.CharField(help_text="Producer run key from the package manifest.")
    title = serializers.CharField(help_text="Run title.")


class ModelRefSerializer(serializers.Serializer):
    id = serializers.UUIDField(help_text="Model id.")
    key = serializers.CharField(help_text="Stable model key.")
    title = serializers.CharField(help_text="Model title.")
    readable = serializers.BooleanField(
        help_text="`false` when the run is public but its organization-only model is not readable by the caller."
    )


class OrganizationRefSerializer(serializers.Serializer):
    slug = serializers.CharField(help_text="Organization slug.")
    name = serializers.CharField(help_text="Organization name.")


class ExecutionSerializer(serializers.Serializer):
    message = serializers.CharField(help_text="The runner's latest status text (empty for imported items).")
    error = serializers.CharField(help_text="Why the run failed; empty unless `execution_state` is `failed`.")
    started_at = serializers.DateTimeField(allow_null=True, help_text="When the runner reported it started.")
    finished_at = serializers.DateTimeField(allow_null=True, help_text="When the job reached a final state.")


class ReferenceLayerSerializer(serializers.Serializer):
    """Entries of `x-tosca.referenceLayers` (see the simulation profile) plus how to draw each."""

    id = serializers.CharField(help_text="Layer id declared by the model; matches the `role` of the reference output.")
    tiles_url = serializers.CharField(allow_null=True, help_text="Presigned PMTiles URL; `null` without a reference run.")
    tiles_url_expires_at = serializers.CharField(allow_null=True, help_text="Expiry of `tiles_url`, ISO 8601.")
    source_layer = serializers.CharField(allow_null=True, help_text="MVT layer name inside the tiles.")
    style = serializers.ListField(child=serializers.DictField(), help_text="MapLibre style layers, without `source` and `source-layer`.")
    legend = serializers.DictField(allow_null=True, help_text="Legend of the layer; see the output `legend`.")
    bounds = serializers.ListField(
        child=serializers.FloatField(), allow_null=True, help_text="`[west, south, east, north]` in WGS84."
    )


class KpiChangeSerializer(serializers.Serializer):
    metric = serializers.CharField(help_text="Metric name, as in the runs' `kpis`.")
    baseline = serializers.FloatField(help_text="Value in the baseline run.")
    candidate = serializers.FloatField(help_text="Value in the candidate run.")
    delta = serializers.FloatField(help_text="`candidate - baseline`.")
    delta_percent = serializers.FloatField(allow_null=True, help_text="`delta` relative to the baseline; `null` when the baseline is 0.")


class TableDatasetSerializer(serializers.Serializer):
    """Canonical dataset of a `table` output; the full specification is in docs/api/geostories-simulation-results.md."""

    schema_version = serializers.IntegerField(help_text="Version of the dataset format (currently 1).")
    profile = serializers.CharField(help_text="Dataset profile, e.g. `metric_set`; says which views fit.")
    fields = serializers.ListField(
        child=serializers.DictField(),
        help_text="One entry per column: `key`, `label`, `type` and `semantic`.",
    )
    columns = serializers.ListField(child=serializers.CharField(), help_text="Column keys, in row order.")
    rows = serializers.ListField(
        child=serializers.ListField(),
        help_text="Cell values per row in `columns` order. Numbers stay numbers, empty cells are `null`. At most 5,000 rows.",
    )


class OutputSerializer(serializers.Serializer):
    """One output; the fields present depend on `kind`."""

    id = serializers.UUIDField(help_text="Output id.")
    role = serializers.CharField(
        help_text="Stable output key per simulation model, e.g. `bike_flow`, `replay`, `kpis`. New models bring new roles; identify an output by `kind`."
    )
    kind = serializers.ChoiceField(
        choices=["vector_layer", "trips", "table", "image"],
        help_text=(
            "`vector_layer`: map layer as a PMTiles archive. `trips`: gzip JSON replay of agents. "
            "`table`: rows in `data`. `image`: a picture."
        ),
    )
    title = serializers.CharField(help_text="Display title.")
    display_order = serializers.IntegerField(help_text="Position among the item's outputs; outputs come sorted by it.")
    url = serializers.URLField(
        required=False, help_text=(
            "`vector_layer`: PMTiles archive (tiles cover `minzoom` to `maxzoom`, EPSG:3857, every attribute plus `mvt_id`; categorical "
            "values translate through the item's `labels`). `trips` and `image`: the file. Presigned: use as is, never build storage URLs."
        )
    )
    url_expires_at = serializers.CharField(
        required=False, allow_null=True, help_text="Expiry of `url`, ISO 8601; one value per response."
    )
    source_layer = serializers.CharField(required=False, help_text="`vector_layer`: MVT layer name; set it as `source-layer` in the client.")
    geometry_type = serializers.CharField(required=False, allow_null=True, help_text="`vector_layer`: `Point`, `LineString` or `Polygon`.")
    minzoom = serializers.IntegerField(required=False, allow_null=True, help_text="`vector_layer`: lowest zoom with tiles.")
    maxzoom = serializers.IntegerField(required=False, allow_null=True, help_text="`vector_layer`: highest zoom with tiles.")
    bounds = serializers.ListField(
        child=serializers.FloatField(), required=False, allow_null=True,
        help_text="`vector_layer`: `[west, south, east, north]` in WGS84.",
    )
    features = serializers.IntegerField(required=False, allow_null=True, help_text="`vector_layer`: number of features.")
    style = serializers.ListField(
        child=serializers.DictField(), required=False,
        help_text="`vector_layer`: MapLibre style layers (style spec 24); they never carry `source` or `source-layer` (the client sets `source-layer` to `source_layer`).",
    )
    legend = serializers.DictField(
        required=False, allow_null=True,
        help_text=(
            "`vector_layer`: what colors and sizes mean, `{type, title, attribute, geometry, items}`. By `type`, `items` are: "
            "`graduated` and `diverging` `{color, label, min, max}` (diverging: decreases blue, increases red, five classes "
            "symmetric around 0, the open-ended first and last omit `min` or `max`); `proportional` `{value, label, size}` "
            "(`size` is a radius or width in px, plus `color`); `categorical` `{color, value, label}` (`label` is a string "
            "or `{en, de}`; the last may be \"Other\"); `heatmap` `{label, value}` low and high, plus `colors`; `simple` `{color, label}`."
        ),
    )
    size = serializers.IntegerField(required=False, help_text="`trips`: file size in bytes.")
    sha256 = serializers.CharField(required=False, help_text="`trips`: checksum, `sha256:<hex>`.")
    metadata = serializers.DictField(
        required=False,
        help_text=(
            "`trips`: `agents`, `encoding`, `encoding_version`, `vertices`, `stops`, `time_unit`, `time_origin` (those the producer set). "
            "The file at `url` is gzip JSON served with `Content-Encoding: gzip`, so `fetch()` returns plain JSON: "
            "`{encoding: \"tosca-trips\", encoding_version: 1, time_end_s, attributes: [...], trips: [{id, a, p, t}], stops: [{id, kind, p, t0, t1, movement?}]}`. "
            "Times are seconds since `time.start`; `a[i]` is the value of `attributes[i]` (translate it with `labels`); "
            "a wait is two identical coordinates `p` with different times `t`; `stops` are signal phases (`red_wait`, `queued`, `discharging`)."
        ),
    )
    data = TableDatasetSerializer(required=False, help_text="`table`: the canonical dataset.")
    views = serializers.ListField(
        child=serializers.DictField(), required=False,
        help_text="`table`: suggested views, each `{type, version, ...}`.",
    )
    mime = serializers.CharField(required=False, help_text="`image`: media type of the file.")


# -- callback ------------------------------------------------------------------------


class CallbackReportSerializer(serializers.Serializer):
    state = serializers.ChoiceField(
        choices=["running", "succeeded", "failed"],
        help_text="`running`: the job started. `succeeded`: the package is uploaded (fails the job if it is not). `failed`: the run failed.",
    )
    message = serializers.CharField(required=False, help_text="Status text; kept up to 500 characters.")
    error = serializers.CharField(required=False, help_text="Reason for `failed`; kept up to 5,000 characters.")


class CallbackAcceptedSerializer(serializers.Serializer):
    job_id = serializers.UUIDField(help_text="The job id from the URL.")
    state = serializers.CharField(
        help_text="Job state after the report: waiting, pending, dispatched, running, uploaded, importing, succeeded or failed."
    )


class CallbackErrorSerializer(serializers.Serializer):
    state = serializers.ListField(child=serializers.CharField(), help_text='"Expected running, succeeded or failed."')


# -- examples ------------------------------------------------------------------------

MODEL_ID = "0199e1c4-2a52-7c3e-9f1d-6b2a4c8e1a01"
RUN_ID = "0199e1c4-9d10-7a41-8b5e-3c7f0d2e4b02"
COMPARISON_ID = "0199e1c5-0b33-7e90-a2c4-1d8f5e6a7c03"
RUN_B_ID = "0199e1c4-c8f2-7d15-9a3b-5e0c1f7d8e04"

TIME = {"start": "2026-09-08T11:00:00+02:00", "end": "2026-09-08T14:14:29+02:00", "timezone": "Europe/Berlin"}
RUN_SUMMARY = {
    "id": RUN_ID,
    "key": "n1000_turn_queues_v2",
    "title": "1,000 cyclists, turn-aware junctions",
    "status": "published",
    "visibility": "public",
    "execution_state": "imported",
    "model_version": "0.2.0",
    "time": TIME,
    "created_at": "2026-10-11T07:32:39.414653Z",
}

MODEL_DETAIL_EXAMPLE = OpenApiExample(
    "Model detail",
    response_only=True,
    value={
        "id": MODEL_ID,
        "key": "hamburg-bike-abm",
        "title": "Hamburg bicycle agent simulation",
        "summary": "Agent-based simulation of cyclists riding to Hamburg Hauptbahnhof.",
        "status": "published",
        "visibility": "public",
        "preview_image_url": None,
        "run_count": 1,
        "updated_at": "2026-10-11T07:32:15.238703Z",
        "description_content": {"blocks": [{"type": "paragraph", "data": {"text": "Each cyclist combines a bike type and a pace."}}]},
        "organization": {"slug": "example-org", "name": "Example Organization"},
        "parameter_schema": {
            "type": "object",
            "properties": {"agents": {"type": "integer", "title": "Cyclists", "minimum": 10, "maximum": 5000}},
        },
        "default_parameters": {"agents": 250},
        "expected_outputs": [],
        "reference_layers": [],
        "run_access": "signed_in",
        "runnable": True,
        "can_run": True,
        "runs": [RUN_SUMMARY],
        "comparisons": [],
    },
)

RUN_DETAIL_EXAMPLE = OpenApiExample(
    "Run detail",
    response_only=True,
    value={
        "id": RUN_ID,
        "model": {"id": MODEL_ID, "key": "hamburg-bike-abm", "title": "Hamburg bicycle agent simulation", "readable": True},
        "key": "n1000_turn_queues_v2",
        "title": "1,000 cyclists, turn-aware junctions",
        "description_content": {"blocks": []},
        "status": "published",
        "visibility": "public",
        "is_owner": False,
        "execution_state": "imported",
        "execution": None,
        "model_version": "0.2.0",
        "parameters": {"agents": 1000, "turn_aware_signals": True},
        "seed": 42,
        "time": TIME,
        "bounds": [9.730131, 53.395011, 10.325277, 53.739437],
        "kpis": {"agents": 1000.0, "mean_trip_time_min": 44.83},
        "labels": {"bike": {"cargo": {"en": "Cargo bike", "de": "Lastenrad"}}},
        "outputs": [
            {
                "id": "0199e1c4-dd43-738e-b86c-f53862397f2c",
                "role": "bike_flow",
                "kind": "vector_layer",
                "title": "Cyclists per segment",
                "display_order": 0,
                "url": "https://storage.tosca.example/geosimulations/example-org/run/layers/bike_flow.pmtiles?X-Amz-Signature=example",
                "url_expires_at": "2026-10-11T08:43:28.066584+00:00",
                "source_layer": "bike_flow",
                "geometry_type": "LineString",
                "minzoom": 8,
                "maxzoom": 15,
                "bounds": [9.736516, 53.398343, 10.279689, 53.716093],
                "features": 16681,
                "style": [{"id": "bike_flow-line", "type": "line", "paint": {"line-color": "#fd8d3c"}}],
                "legend": {"type": "simple", "title": "Cyclists per segment", "items": [{"color": "#fd8d3c", "label": "Cyclists"}]},
            },
            {
                "id": "0199e1c4-ee01-7f23-8a45-9b0c1d2e3f04",
                "role": "kpis",
                "kind": "table",
                "title": "Key figures",
                "display_order": 1,
                "data": {
                    "schema_version": 1,
                    "profile": "metric_set",
                    "fields": [
                        {"key": "metric", "label": "Metric", "type": "string", "semantic": "metric"},
                        {"key": "value", "label": "Value", "type": "number", "semantic": "measure"},
                        {"key": "unit", "label": "Unit", "type": "string", "semantic": "unit"},
                    ],
                    "columns": ["metric", "value", "unit"],
                    "rows": [["agents", 1000.0, "count"]],
                },
                "views": [{"type": "metric_grid", "version": 1}],
            },
        ],
        "created_at": "2026-10-11T07:32:39.414653Z",
        "updated_at": "2026-10-11T07:32:39.7Z",
    },
)

COMPARISON_DETAIL_EXAMPLE = OpenApiExample(
    "Comparison detail",
    response_only=True,
    value={
        "id": COMPARISON_ID,
        "model": {"id": MODEL_ID, "key": "hamburg-bike-abm", "title": "Hamburg bicycle agent simulation", "readable": True},
        "key": "queues_vs_turn_queues",
        "title": "Turn-aware signal queues vs shared queues",
        "description_content": {"blocks": []},
        "status": "published",
        "visibility": "public",
        "is_owner": False,
        "execution_state": "imported",
        "execution": None,
        "baseline": RUN_SUMMARY,
        "candidate": {**RUN_SUMMARY, "id": RUN_B_ID, "key": "n1000_queues_v2", "title": "1,000 cyclists, shared queues"},
        "bounds": [9.751915, 53.431652, 10.221541, 53.675148],
        "labels": {},
        "kpi_changes": [
            {"metric": "mean_signal_red_wait_s", "baseline": 59.47, "candidate": 62.24, "delta": 2.77, "delta_percent": 4.66}
        ],
        "outputs": [],
        "created_at": "2026-10-11T17:10:38.009573Z",
        "updated_at": "2026-10-11T17:10:38.5Z",
    },
)

START_RUN_REQUEST_EXAMPLE = OpenApiExample(
    "Start a run",
    request_only=True,
    value={"parameters": {"agents": 250, "turn_aware_signals": True}, "seed": 7, "title": "Turn-aware, 250 cyclists", "visibility": "private"},
)
START_RUN_RESPONSE_EXAMPLE = OpenApiExample(
    "Queued run",
    response_only=True,
    status_codes=["202"],
    value={
        "id": RUN_ID,
        "key": "run-0199e1c4",
        "title": "Turn-aware, 250 cyclists",
        "status": "draft",
        "visibility": "private",
        "execution_state": "queued",
        "model_version": "",
        "time": {"start": None, "end": None, "timezone": "UTC"},
        "created_at": "2026-10-11T07:32:39.414653Z",
        "reused": False,
    },
)
START_COMPARISON_REQUEST_EXAMPLE = OpenApiExample(
    "Start a comparison",
    request_only=True,
    value={
        "baseline": {"parameters": {"agents": 40, "construction": False}},
        "candidate": {"parameters": {"agents": 40, "construction": True}},
        "seed": 11,
        "title": "With and without construction, 40 cyclists",
        "visibility": "private",
    },
)
CALLBACK_REQUEST_EXAMPLE = OpenApiExample(
    "Running report", request_only=True, value={"state": "running", "message": "Simulating"}
)
