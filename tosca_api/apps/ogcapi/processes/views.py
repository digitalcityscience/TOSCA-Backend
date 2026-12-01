"""OGC API – Processes (Part 1: Core 1.0) views.

A thin layer over ``policy`` and the run models: the same rules as the REST
API, with three differences. Only Keycloak Bearer tokens authenticate and the
token must carry ``GEOSIMULATIONS_OGC_API_ROLE``; callers are never
platform-exempt, so quotas and visibility always apply; results are expiring
links only. Everything answers 404 while ``GEOSIMULATIONS_OGC_API_ENABLED`` is off.

Process id = ``SimulationModel.key`` (unique, URL-safe and stable across
environments; the REST API uses the UUID). Job id = ``SimulationRun.id``.

Result style: ``GET jobs/{id}/results`` answers ``raw`` (204 + ``Link`` headers, the
spec default) unless ``?response=document``. The style asked for in the execute
request is not stored per job; it only shapes the results link of the execute
response.
"""

from __future__ import annotations

import uuid
from dataclasses import replace

from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from tosca_api.apps.geosimulations import policy
from tosca_api.apps.geosimulations.delivery import file_url
from tosca_api.apps.geosimulations.jobs import QuotaExceeded, RunnerUnavailable, RunSubmissionError
from tosca_api.apps.geosimulations.models import SimulationModel, SimulationOutput, SimulationRun, Status
from tosca_api.apps.ogcapi import core, schema
from tosca_api.apps.ogcapi.core import REL, TAG, OgcError, OgcExecuteThrottle, link

from . import mapping


class OgcApiView(core.OgcApiView):
    @property
    def caller(self) -> policy.Caller:
        """The caller with the platform exemption removed: quotas and visibility always apply."""
        return replace(policy.Caller.from_request(self.request), exempt=False)

    # Processes

    def runnable_models(self):
        """Published models the caller sees and may run, by key (none while runs are off)."""
        if not policy.runs_enabled():
            return []
        caller = self.caller
        models = (
            SimulationModel.objects.readable_by(**caller.reader_scope)
            .filter(status=Status.PUBLISHED, runner__is_active=True)
            .select_related("organization", "runner")
            .order_by("key")
        )
        return [model for model in models if policy.may_start_runs(caller, model)]

    def is_runnable(self, model: SimulationModel) -> bool:
        runner = model.runner
        return (
            policy.runs_enabled()
            and runner is not None
            and runner.is_active
            and policy.may_start_runs(self.caller, model)
        )

    def visible_model(self, process_id: str) -> SimulationModel:
        model = (
            SimulationModel.objects.readable_by(**self.caller.reader_scope)
            .filter(key=process_id, status=Status.PUBLISHED)
            .select_related("organization", "runner")
            .first()
        )
        if model is None:
            raise no_such_process()
        return model

    # Jobs

    def readable_run(self, job_id: str) -> SimulationRun:
        run = (
            policy.readable_runs(self.caller, by_id=True)  # a reused anonymous link run is readable by id
            .filter(pk=job_id)
            .select_related("model", "job")
            .first()
            if _is_uuid(job_id)
            else None
        )
        if run is None:
            raise no_such_job(job_id)
        return run

    def job_status(self, run: SimulationRun) -> dict:
        return mapping.status_info(
            run,
            job_href=self.url("ogcapi-job", job_id=run.pk),
            results_href=self.url("ogcapi-job-results", job_id=run.pk),
        )


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def no_such_process() -> OgcError:
    return OgcError(404, "No such process", "The process does not exist.", type=mapping.NO_SUCH_PROCESS)


def no_such_job(job_id: str) -> OgcError:
    return OgcError(404, "No such job", "The job does not exist.", type=mapping.NO_SUCH_JOB)


class ProcessListView(OgcApiView):
    @extend_schema(
        tags=[TAG],
        summary="List processes (simulation models the caller may run)",
        description=(
            "Published simulation models the caller may read and run (the model's `run_access` applies; none while runs "
            f"are disabled), ordered by key. Paged with `limit` and `offset`; a `next` link follows while more remain. {schema.PART1}\n\n{schema.ACCESS}"
        ),
        operation_id="ogcapi_processes_list",
        parameters=[schema.LIMIT, schema.OFFSET],
        responses={200: schema.ProcessListSerializer, 400: schema.error("Invalid paging parameters."), **schema.ERR_AUTH},
    )
    def get(self, request):
        limit, offset = self.paging()
        models = self.runnable_models()
        page = models[offset : offset + limit]
        return Response(
            {
                "processes": [
                    mapping.process_summary(model, self_href=self.url("ogcapi-process", process_id=model.key))
                    for model in page
                ],
                "links": self.page_links(offset, limit, has_next=len(models) > offset + limit),
            }
        )


class ProcessView(OgcApiView):
    @extend_schema(
        tags=[TAG],
        summary="Get a process description",
        description=(
            "Inputs, outputs and links of one process. Inputs come from the model's `parameter_schema`; outputs list the "
            f"roles finished runs the caller may read delivered as files. {schema.PART1}\n\n{schema.ACCESS}"
        ),
        operation_id="ogcapi_process_retrieve",
        parameters=[schema.PROCESS_ID],
        responses={200: schema.ProcessDescriptionSerializer, **schema.ERR_AUTH},
        examples=[schema.EXCEPTION_EXAMPLE],
    )
    def get(self, request, process_id):
        model = self.visible_model(process_id)
        if not self.is_runnable(model):
            raise no_such_process()
        return Response(
            mapping.process_description(
                model,
                self_href=self.url("ogcapi-process", process_id=model.key),
                execute_href=self.url("ogcapi-execution", process_id=model.key),
                output_specs=self.output_specs(model),
            )
        )

    def output_specs(self, model: SimulationModel) -> list[dict]:
        """Output roles the runs the caller may read delivered as files."""
        rows = (
            SimulationOutput.objects.filter(
                run__in=policy.readable_runs(self.caller).filter(model=model), asset__isnull=False
            )
            .order_by("role", "display_order")
            .values("role", "title", "asset__mime")
        )
        specs: dict[str, dict] = {}
        for row in rows:
            specs.setdefault(row["role"], {"role": row["role"], "title": row["title"], "mime": row["asset__mime"]})
        return list(specs.values())


class ExecutionView(OgcApiView):
    throttle_classes = [OgcExecuteThrottle]

    @extend_schema(
        tags=[TAG],
        summary="Execute a process",
        description=(
            "Starts a run of the model asynchronously and answers `201` with the job status, a `Location` header and "
            "`reused`. An identical readable run is returned instead of a new one (`reused: true`, still `201`). "
            "Same rules as `POST /api/v1/geosimulations/{id}/runs/`: the model's `run_access`, "
            "`GEOSIMULATIONS_RUNS_ENABLED` (`404` when off) and the `GEOSIMULATIONS_QUOTA_*` quotas (`429`). "
            f"{schema.PART1}\n\n{schema.ACCESS}"
        ),
        operation_id="ogcapi_process_execute",
        parameters=[
            schema.PROCESS_ID,
            OpenApiParameter("Location", OpenApiTypes.URI, OpenApiParameter.HEADER, response=[201], description="URL of the job status."),
            schema.RETRY_AFTER,
        ],
        request=schema.ExecuteRequestSerializer,
        responses={
            201: schema.ExecuteResponseSerializer,
            400: schema.error("Invalid execute request, invalid inputs (`errors` lists the problems) or a visibility the caller may not choose."),
            409: schema.error("Process unavailable: the model has no active runner."),
            **schema.ERR_AUTH,
        },
        examples=[schema.EXECUTE_REQUEST_EXAMPLE],
    )
    def post(self, request, process_id):
        caller = self.caller
        model = self.visible_model(process_id)
        try:
            parsed = mapping.parse_execute_body(request.data)
        except mapping.ExecuteBodyError as exc:
            raise OgcError(400, "Invalid execute request", str(exc)) from exc
        try:
            result = policy.start_run(
                caller,
                model,
                parameters=parsed.parameters,
                seed=parsed.seed,
                title=parsed.title,
                visibility=parsed.visibility,
            )
        except policy.RunsDisabled as exc:
            raise OgcError(404, "Not found", "Starting runs is not enabled.") from exc
        except policy.RunAccessDenied as exc:
            raise OgcError(403, "Forbidden", "You are not allowed to run this process.") from exc
        except policy.VisibilityNotAllowed as exc:
            raise OgcError(
                400, "Invalid execute request",
                "Only members of the model's organization can share runs with it.",
            ) from exc
        except QuotaExceeded as exc:
            raise OgcError(
                429, "Too many requests", str(exc), headers={"Retry-After": str(exc.retry_after)}
            ) from exc
        except RunnerUnavailable as exc:
            raise OgcError(409, "Process unavailable", str(exc)) from exc
        except RunSubmissionError as exc:
            raise OgcError(400, "Invalid inputs", "The inputs are not valid for this process.", errors=exc.errors) from exc
        run = result.run
        run.model = model
        info = self.job_status(run)
        results_href = mapping.results_href(self.url("ogcapi-job-results", job_id=run.pk), parsed.response)
        info["links"] = [item for item in info["links"] if item["rel"] != REL + "results"]
        info["links"].append(link(results_href, REL + "results", title="Job results"))
        body = {**info, "reused": result.reused}
        return Response(
            body, status=status.HTTP_201_CREATED, headers={"Location": self.url("ogcapi-job", job_id=run.pk)}
        )


class JobListView(OgcApiView):
    @extend_schema(
        tags=[TAG],
        summary="List jobs (runs the caller started)",
        description=(
            "The caller's own runs, newest first, as job statuses. Paged with `limit` and `offset`. "
            f"{schema.PART1}\n\n{schema.ACCESS}"
        ),
        operation_id="ogcapi_jobs_list",
        parameters=[
            schema.LIMIT,
            schema.OFFSET,
            OpenApiParameter(
                "status", OpenApiTypes.STR, enum=list(mapping.STATUS_STATES),
                description="Only jobs in this state: `accepted` (queued), `running`, `successful` (succeeded or imported) or `failed`.",
            ),
            OpenApiParameter("processID", OpenApiTypes.STR, description="Only jobs of this process (model key)."),
            OpenApiParameter(
                "type", OpenApiTypes.STR, enum=["process"],
                description="Job type; only `process` exists, any other value gives an empty list.",
            ),
        ],
        responses={
            200: schema.JobListSerializer,
            400: schema.error("Invalid paging parameters or status filter."),
            **schema.ERR_AUTH,
        },
    )
    def get(self, request):
        limit, offset = self.paging()
        runs = (
            policy.readable_runs(self.caller)
            .filter(created_by=request.user)
            .select_related("model", "job")
            .order_by("-created_at", "id")
        )
        params = request.query_params
        if (kind := params.get("type")) is not None and kind != "process":
            runs = runs.none()
        if (state := params.get("status")) is not None:
            if state not in mapping.STATUS_STATES:
                raise OgcError(400, "Invalid status filter", f"'status' must be one of: {', '.join(mapping.STATUS_STATES)}.")
            runs = runs.filter(execution_state__in=mapping.STATUS_STATES[state])
        if process_id := params.get("processID"):
            runs = runs.filter(model__key=process_id)
        page = list(runs[offset : offset + limit + 1])
        return Response(
            {
                "jobs": [self.job_status(run) for run in page[:limit]],
                "links": self.page_links(offset, limit, has_next=len(page) > limit),
            }
        )


class JobView(OgcApiView):
    @extend_schema(
        tags=[TAG],
        summary="Get a job status",
        description=(
            "Status of a run the caller may read (the caller's own, or a reused anonymous `link` run by id). "
            f"{schema.PART1}\n\n{schema.ACCESS}"
        ),
        operation_id="ogcapi_job_retrieve",
        parameters=[schema.JOB_ID],
        responses={200: schema.StatusInfoSerializer, **schema.ERR_AUTH},
        examples=[schema.STATUS_EXAMPLE],
    )
    def get(self, request, job_id):
        return Response(self.job_status(self.readable_run(job_id)))


class JobResultsView(OgcApiView):
    @extend_schema(
        tags=[TAG],
        summary="Get job results as expiring links",
        description=(
            "File outputs of a successful job as presigned links, all expiring at the same time. "
            "`response=raw` (default) answers `204` with one `Link` header entry per output (`rel=\"item\"`, `title` is the "
            "output role); `response=document` answers `200` with a JSON object by role. "
            "`404` (result-not-ready) while the job has not finished; `500` for a failed job. "
            f"{schema.PART1}\n\n{schema.ACCESS}"
        ),
        operation_id="ogcapi_job_results",
        parameters=[
            schema.JOB_ID,
            OpenApiParameter("response", OpenApiTypes.STR, enum=["raw", "document"], description="Result style; default `raw`."),
            OpenApiParameter("Link", OpenApiTypes.STR, OpenApiParameter.HEADER, response=[204], description="`raw` style: links to the output files (RFC 8288)."),
        ],
        responses={
            200: OpenApiResponse(schema.RESULTS_DOCUMENT, description="`response=document`: links by output role."),
            204: OpenApiResponse(description="`response=raw`: the links are in the `Link` header; no body."),
            400: schema.error("Invalid `response` parameter."),
            500: schema.error("Job failed: the run failed and has no results."),
            **schema.ERR_AUTH,
        },
    )
    def get(self, request, job_id):
        style = request.query_params.get("response", "raw")
        if style not in ("raw", "document"):
            raise OgcError(400, "Invalid response parameter", "'response' must be 'raw' or 'document'.")
        run = self.readable_run(job_id)
        state = mapping.job_status(run)
        if state == "failed":
            raise OgcError(500, "Job failed", "The simulation run failed; there are no results.")
        if state != "successful":
            raise OgcError(
                404, "Result not ready", "The job has not finished yet.", type=mapping.RESULT_NOT_READY
            )
        files = self.files(run)
        if style == "document":
            return Response(mapping.results_document(files))
        response = HttpResponse(status=status.HTTP_204_NO_CONTENT)
        if files:
            response["Link"] = mapping.results_link_header(files)
        return response

    def files(self, run: SimulationRun) -> list[dict]:
        """Outputs that are files, as expiring links (one timestamp for the whole response)."""
        now = timezone.now()
        files = []
        for output in run.outputs.filter(asset__isnull=False).select_related("asset").order_by("display_order", "role"):
            asset = output.asset
            link = file_url(asset.storage_alias, asset.storage_path, self.request, now=now)
            files.append(
                {"role": output.role, "url": link.url, "mime": asset.mime, "expires_at": link.expires_at}
            )
        return files
