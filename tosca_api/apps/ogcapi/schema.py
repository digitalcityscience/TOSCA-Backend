"""Documentation-only OpenAPI schema classes for the OGC API facade.

They describe documents that ``core`` and ``processes.mapping`` already build; the structure follows
OGC API - Processes Part 1: Core 1.0. Nothing here runs at request time.
"""

from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse
from rest_framework import serializers

PART1 = "The structure follows OGC API - Processes Part 1: Core 1.0."
ACCESS = (
    "**Access:** Keycloak bearer token only (`Authorization: Bearer <access-token>`), and the token must carry the role "
    "in `GEOSIMULATIONS_OGC_API_ROLE` (a platform-exempt role does not replace it). The whole API answers `404` while "
    "`GEOSIMULATIONS_OGC_API_ENABLED` is off. Callers are never platform-exempt: visibility, the model's `run_access` "
    "and quotas always apply. Per-user throttles: `THROTTLE_OGC_STATUS` for every call, `THROTTLE_OGC_EXECUTE` "
    "for execution (`429` with `Retry-After`)."
)

LIMIT = OpenApiParameter(
    "limit", OpenApiTypes.INT, description="Page size, 1 to 100 (default 10). Other values answer `400`."
)
OFFSET = OpenApiParameter("offset", OpenApiTypes.INT, description="Items to skip, 0 or more (default 0).")
PROCESS_ID = OpenApiParameter(
    "process_id",
    OpenApiTypes.STR,
    OpenApiParameter.PATH,
    description="Process id: the `key` of the simulation model (not its UUID).",
)
JOB_ID = OpenApiParameter(
    "job_id", OpenApiTypes.UUID, OpenApiParameter.PATH, description="Job id: the id of the simulation run."
)
RETRY_AFTER = OpenApiParameter(
    "Retry-After", OpenApiTypes.INT, OpenApiParameter.HEADER, response=[429], description="Seconds to wait."
)


class OgcExceptionSerializer(serializers.Serializer):
    """OGC exception document (RFC 7807 shaped). Extra members may follow, such as `errors` for invalid inputs."""

    type = serializers.URLField(
        help_text="URI of the error class: a part-specific URI (no-such-process, no-such-job, result-not-ready) or the HTTP status semantics (RFC 9110)."
    )
    title = serializers.CharField(help_text="Short name, e.g. `No such process`, `Invalid execute request`.")
    status = serializers.IntegerField(help_text="HTTP status code.")
    detail = serializers.CharField(required=False, help_text="Explanation written for clients.")


def error(description: str) -> OpenApiResponse:
    return OpenApiResponse(OgcExceptionSerializer, description=description)


ERR_AUTH = {
    401: error("No valid Keycloak token."),
    403: error("The token lacks the role in `GEOSIMULATIONS_OGC_API_ROLE`."),
    404: error("The API is off (`GEOSIMULATIONS_OGC_API_ENABLED`), or the process or job does not exist."),
    429: error("Throttle reached; see `Retry-After`."),
}


class LinkSerializer(serializers.Serializer):
    href = serializers.URLField(help_text="Target URL.")
    rel = serializers.CharField(help_text="Link relation, e.g. `self`, `next`, `service-desc`, `conformance`.")
    type = serializers.CharField(help_text="Media type of the target.")
    title = serializers.CharField(required=False, help_text="Human-readable label.")


class LandingPageSerializer(serializers.Serializer):
    """OGC API landing page. """ + PART1

    title = serializers.CharField(help_text="Service title.")
    description = serializers.CharField(help_text="Service description.")
    links = LinkSerializer(many=True, help_text="`self`, `service-desc` (the OpenAPI definition), `conformance`, `processes` and `job-list`.")


class ConformanceSerializer(serializers.Serializer):
    """Conformance declaration. """ + PART1

    conformsTo = serializers.ListField(child=serializers.URLField(), help_text="URIs of the conformance classes the API implements.")


class ProcessSummarySerializer(serializers.Serializer):
    """One process in the list. """ + PART1

    id = serializers.CharField(help_text="Process id: the model key.")
    title = serializers.CharField(help_text="Model title.")
    description = serializers.CharField(help_text="Model summary.")
    version = serializers.CharField(help_text="Version the runner reports; `unversioned` when none.")
    jobControlOptions = serializers.ListField(child=serializers.CharField(), help_text="Always `[\"async-execute\"]`: execution is asynchronous.")
    outputTransmission = serializers.ListField(child=serializers.CharField(), help_text="Always `[\"reference\"]`: outputs are links.")
    links = LinkSerializer(many=True, help_text="`self`: the process description.")


class ProcessListSerializer(serializers.Serializer):
    """Processes the caller may run. """ + PART1

    processes = ProcessSummarySerializer(many=True, help_text="Published models the caller may read and run, ordered by key.")
    links = LinkSerializer(many=True, help_text="`self`, and `next` when more follow.")


class ProcessDescriptionSerializer(ProcessSummarySerializer):
    """Process description. """ + PART1 + (
        " Models that declare expected outputs or reference layers add an `x-tosca` member "
        "(`profile`, `outputs`, `referenceLayers`) from the simulation profile."
    )

    inputs = serializers.DictField(
        help_text=(
            "Input per model parameter (`title`, `description`, `schema`, `minOccurs`), plus the reserved inputs "
            "`tosca_seed`, `tosca_title` and `tosca_visibility` (`private` or `organization`)."
        )
    )
    outputs = serializers.DictField(help_text="Output per role that finished runs delivered as files: `{title, schema}` with the media type.")


class ExecuteRequestSerializer(serializers.Serializer):
    inputs = serializers.DictField(
        required=False,
        help_text=(
            "Input values by name: a plain value or `{\"value\": ...}`; inputs by reference (`href`) are rejected. "
            "Names are the model's parameters and the reserved `tosca_seed` (integer, 0 or more), `tosca_title` "
            "(string, at most 255 characters) and `tosca_visibility` (`private` or `organization`). Other `tosca_` names are reserved."
        ),
    )
    response = serializers.ChoiceField(
        choices=["raw", "document"], required=False,
        help_text="Result style of the results link in the response (default `raw`). It is not stored with the job.",
    )


class StatusInfoSerializer(serializers.Serializer):
    """Job status. """ + PART1 + " The runner's error text is never exposed."

    jobID = serializers.UUIDField(help_text="The run id.")
    processID = serializers.CharField(help_text="The model key.")
    type = serializers.CharField(help_text="Always `process`.")
    status = serializers.ChoiceField(
        choices=["accepted", "running", "successful", "failed"],
        help_text="From the run's `execution_state`: `accepted` (queued), `running`, `successful` (succeeded or imported), `failed`.",
    )
    created = serializers.DateTimeField(help_text="When the job was created.")
    updated = serializers.DateTimeField(help_text="Last change.")
    started = serializers.DateTimeField(required=False, help_text="When the runner started; present once it did.")
    finished = serializers.DateTimeField(required=False, help_text="When the job finished; present once it did.")
    message = serializers.CharField(required=False, help_text="The runner's latest status text, or a fixed text for a failed job.")
    links = LinkSerializer(many=True, help_text="`self`, and `http://www.opengis.net/def/rel/ogc/1.0/results` once successful.")


class ExecuteResponseSerializer(StatusInfoSerializer):
    reused = serializers.BooleanField(help_text="`true` when an identical readable run was returned instead of a new one.")


class JobListSerializer(serializers.Serializer):
    """Jobs the caller started. """ + PART1

    jobs = StatusInfoSerializer(many=True, help_text="Newest first.")
    links = LinkSerializer(many=True, help_text="`self`, and `next` when more follow.")


RESULTS_DOCUMENT = {
    "type": "object",
    "description": (
        "Results by output role (`response=document`). " + PART1
    ),
    "additionalProperties": {
        "type": "object",
        "properties": {
            "href": {"type": "string", "format": "uri", "description": "Presigned file URL."},
            "type": {"type": "string", "description": "Media type of the file."},
            "expires": {"type": "string", "format": "date-time", "description": "Expiry of `href`; one value per response."},
        },
        "required": ["href", "type"],
    },
}

EXECUTE_REQUEST_EXAMPLE = OpenApiExample(
    "Execute a process",
    request_only=True,
    value={"inputs": {"agents": 250, "tosca_seed": 7, "tosca_title": "250 cyclists"}, "response": "document"},
)
STATUS_EXAMPLE = OpenApiExample(
    "Job status",
    response_only=True,
    value={
        "jobID": "0199e1c4-9d10-7a41-8b5e-3c7f0d2e4b02",
        "processID": "hamburg-bike-abm",
        "type": "process",
        "status": "successful",
        "created": "2026-10-11T07:32:39.414653+00:00",
        "updated": "2026-10-11T07:40:02.118+00:00",
        "started": "2026-10-11T07:32:45+00:00",
        "finished": "2026-10-11T07:40:01+00:00",
        "links": [
            {"href": "https://tosca.example/api/v1/ogcapi/jobs/0199e1c4-9d10-7a41-8b5e-3c7f0d2e4b02", "rel": "self", "type": "application/json", "title": "Job status"},
            {"href": "https://tosca.example/api/v1/ogcapi/jobs/0199e1c4-9d10-7a41-8b5e-3c7f0d2e4b02/results", "rel": "http://www.opengis.net/def/rel/ogc/1.0/results", "type": "application/json", "title": "Job results"},
        ],
    },
)
EXCEPTION_EXAMPLE = OpenApiExample(
    "No such process",
    response_only=True,
    status_codes=["404"],
    value={
        "type": "http://www.opengis.net/def/exceptions/ogcapi-processes-1/1.0/no-such-process",
        "title": "No such process",
        "status": 404,
        "detail": "The process does not exist.",
    },
)
