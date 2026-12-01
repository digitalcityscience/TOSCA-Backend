"""Public read API for GeoSimulations (Task 12.5).

Reads are open. Status says whether an item is published; visibility says
who reads it once it is:

* Models: ``public`` (anyone) or ``organization`` (members of its organization).
* Runs and comparisons: ``public`` (anyone, even if the model is organization-only),
  ``organization`` (the model's organization) or ``private`` (only the user who
  started it); anonymous ``link`` runs are opened by id, never listed.
* Drafts and archived items: the model's organization (and a run's creator).
* Platform-exempt callers see everything.

Anything else is a 404, never a 403. Who may *start* runs is the model's
``run_access`` (see ``SimulationModel.can_start_runs``).
"""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count, Prefetch, Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import status, viewsets
from rest_framework.authentication import TokenAuthentication
from rest_framework.decorators import action
from rest_framework.pagination import CursorPagination
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from tosca_api.apps.authentication.backends import KeycloakTokenAuthentication
from . import api_schema as docs, policy
from .jobs import CallbackRejected, QuotaExceeded, RunnerUnavailable, RunSubmissionError, handle_callback
from .models import SimulationComparison, SimulationModel, SimulationOutput, SimulationRun
from .serializers import (
    ComparisonStartedSerializer,
    ComparisonSubmissionSerializer,
    RunStartedSerializer,
    SimulationComparisonDetailSerializer,
    SimulationComparisonSummarySerializer,
    SimulationModelDetailSerializer,
    SimulationModelListSerializer,
    RunSubmissionSerializer,
    SimulationRunDetailSerializer,
    SimulationRunSummarySerializer,
)

UUID_PATTERN = "[0-9a-f-]{36}"


class _DocumentedCursorPagination(CursorPagination):
    page_size = 20

    def get_paginated_response_schema(self, schema):
        """Schema only: the envelope with described members."""
        return {
            "type": "object",
            "required": ["results"],
            "properties": {
                "next": {
                    "type": "string", "nullable": True, "format": "uri",
                    "description": "URL of the next page; `null` on the last page.",
                    "example": "https://tosca.example/api/v1/geosimulations/runs/?cursor=cD0yMDI2",
                },
                "previous": {
                    "type": "string", "nullable": True, "format": "uri",
                    "description": "URL of the previous page; `null` on the first page.",
                    "example": None,
                },
                "results": {"type": "array", "items": schema, "description": "The items of this page (20 at most)."},
            },
        }


class TitleCursorPagination(_DocumentedCursorPagination):
    ordering = ("title", "id")


class NewestCursorPagination(_DocumentedCursorPagination):
    ordering = ("-created_at", "id")


class CanStartRuns(BasePermission):
    """Signed-in users, and anonymous visitors while ``GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS`` is on."""

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated) or settings.GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS


def _runs_disabled() -> Response:
    return Response({"detail": "Starting simulation runs is not enabled."}, status=status.HTTP_404_NOT_FOUND)


def _reader_scope(request) -> dict:
    return policy.Caller.from_request(request).reader_scope


def can_start_runs(request, model: SimulationModel) -> bool:
    """The model's ``run_access`` applied to the caller of ``request``."""
    return policy.may_start_runs(policy.Caller.from_request(request), model)


def _run_access_denied(request) -> Response:
    """``401`` for anonymous callers (signing in may help), ``403`` otherwise."""
    if not (request.user and request.user.is_authenticated):
        return Response(
            {"detail": "Sign in to start runs of this simulation."},
            status=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": 'Bearer realm="api"'},
        )
    return Response(
        {"detail": "You are not allowed to start runs of this simulation."},
        status=status.HTTP_403_FORBIDDEN,
    )


def _visibility_not_allowed() -> Response:
    return Response(
        {"visibility": ["Only members of the model's organization can share runs with it."]},
        status=status.HTTP_400_BAD_REQUEST,
    )


@extend_schema_view(
    list=extend_schema(
        summary="List simulation models",
        description=(
            f"{docs.READ_ACCESS}\n\n"
            "Returns the models the caller may read: published models whose `visibility` is `public` (anyone) or "
            "`organization` (members of the model's organization), plus every model of the caller's organization, "
            "including drafts and archived ones (see `status`). Platform-exempt callers see all. "
            "`run_count` counts only the runs the caller may read.\n\n"
            f"{docs.CURSOR_ORDER} Ordered by `title`, then `id`."
        ),
        tags=[docs.TAG],
        parameters=[docs.CURSOR],
        responses={200: SimulationModelListSerializer, 404: docs.ERR_404_READ},
    ),
    retrieve=extend_schema(
        summary="Get a simulation model with the runs the caller may read",
        description=(
            f"{docs.READ_ACCESS}\n\n"
            "The model with its parameter schema, reference layers, and the runs and comparisons the caller may read, "
            "newest first (anonymous `link` runs are never listed; open them by id). "
            "`runnable` says runs can be started at all (`GEOSIMULATIONS_RUNS_ENABLED` is on and the model has an active "
            "runner); `can_run` adds that this caller passes the model's `run_access`. When `can_run` is `false` while "
            "`runnable` is `true`, `run_access` says why (for example `signed_in`: signing in helps). "
            "The input form comes from `parameter_schema` (JSON Schema, draft 2020-12) with `default_parameters` as defaults. "
            f"{docs.FILE_URLS}"
        ),
        tags=[docs.TAG],
        parameters=[docs.id_parameter("simulation model")],
        responses={200: SimulationModelDetailSerializer, 404: docs.ERR_404_READ},
        examples=[docs.MODEL_DETAIL_EXAMPLE],
    ),
)
class SimulationModelViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [AllowAny]
    pagination_class = TitleCursorPagination
    lookup_value_regex = UUID_PATTERN

    def get_queryset(self):
        scope = _reader_scope(self.request)
        readable_runs = SimulationRun.objects.readable_by(**scope)
        return (
            SimulationModel.objects.readable_by(**scope)
            .select_related("organization", "preview_image")
            .annotate(run_count=Count("runs", filter=Q(runs__in=readable_runs), distinct=True))
        )

    def get_serializer_class(self):
        if self.action == "retrieve":
            return SimulationModelDetailSerializer
        return SimulationModelListSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if self.action == "retrieve" and "pk" in self.kwargs:
            scope = _reader_scope(self.request)
            context["readable_runs"] = (
                SimulationRun.objects.readable_by(**scope)
                .filter(model_id=self.kwargs["pk"])
                .order_by("-created_at")
            )
            context["readable_comparisons"] = (
                _readable_comparisons(scope)
                .filter(model_id=self.kwargs["pk"])
                .select_related("baseline_run", "candidate_run")
                .order_by("-created_at")
            )
        return context

    @extend_schema(
        summary="Start a simulation run",
        description=(
            "Starts a run of the model with the given parameters, or returns an identical run the caller can already read.\n\n"
            "**Access:** a Keycloak or DRF bearer token, or no credential while `GEOSIMULATIONS_ALLOW_ANONYMOUS_RUNS` is on. "
            "Session cookies are not accepted. The model's `run_access` decides who may start: `anyone` (any signed-in user, "
            "and anonymous visitors while anonymous runs are allowed), `signed_in` (any signed-in user), `organization` "
            "(members of the model's organization, the default) or `editors` (WRITER or ADMIN of the organization). "
            "Platform-exempt callers may always start and are not limited by quotas. "
            "Starting answers `404` while `GEOSIMULATIONS_RUNS_ENABLED` is off, `401` for an anonymous caller who "
            "might succeed by signing in, and `403` for a signed-in caller who may not.\n\n"
            "**Result:** `202` with `execution_state` `queued` for a new run; `200` with `reused: true` for an identical "
            "run the caller may read (same resolved parameters, seed and model version, finished or in progress). "
            "Follow the run with `GET /api/v1/geosimulations/runs/{id}/`. Anonymous runs are `link` runs: readable by id, "
            "never listed.\n\n"
            "**Quotas** apply to new runs only: active (queued or running) and started in the last 24 hours, per signed-in "
            "user (`GEOSIMULATIONS_QUOTA_USER_ACTIVE`, `_DAILY`), per organization (`GEOSIMULATIONS_QUOTA_ORG_*`), per "
            "client address (`GEOSIMULATIONS_QUOTA_ANONYMOUS_*`) and for all anonymous visitors together "
            "(`GEOSIMULATIONS_QUOTA_ALL_ANONYMOUS_*`). Reaching one answers `429` with `Retry-After`."
        ),
        tags=[docs.TAG],
        parameters=[docs.id_parameter("simulation model"), docs.RETRY_AFTER],
        request=RunSubmissionSerializer,
        responses={
            200: OpenApiResponse(RunStartedSerializer, description="An identical readable run exists (`reused: true`)."),
            202: OpenApiResponse(RunStartedSerializer, description="A new run is queued (`reused: false`)."),
            400: docs.ERR_400_START,
            401: docs.ERR_401_START,
            403: docs.ERR_403_START,
            404: docs.ERR_404_START,
            409: docs.ERR_409,
            429: docs.ERR_429,
        },
        examples=[docs.START_RUN_REQUEST_EXAMPLE, docs.START_RUN_RESPONSE_EXAMPLE],
    )
    # Token authentication only: a Django admin session cookie (shared across
    # localhost ports in dev) must not turn the frontend's request into a
    # session-authenticated one that needs a CSRF token.
    @action(
        detail=True,
        methods=["post"],
        url_path="runs",
        permission_classes=[CanStartRuns],
        authentication_classes=[KeycloakTokenAuthentication, TokenAuthentication],
    )
    def start_run(self, request, pk=None):
        """``202`` for a new queued run, ``200`` with ``reused: true`` for an identical readable run.

        ``400`` invalid parameters (``{"parameters": [...]}``), ``409`` the model
        has no runner, ``429`` a quota is reached (``Retry-After`` header).
        Anonymous visitors (while allowed) get ``link`` runs: readable by id, never listed.
        """
        if not policy.runs_enabled():
            return _runs_disabled()
        model = self.get_object()
        caller = policy.Caller.from_request(request)
        if not policy.may_start_runs(caller, model):
            return _run_access_denied(request)
        submission = RunSubmissionSerializer(data=request.data)
        submission.is_valid(raise_exception=True)
        data = submission.validated_data
        try:
            result = policy.start_run(
                caller,
                model,
                parameters=data["parameters"],
                seed=data["seed"],
                title=data["title"],
                visibility=data["visibility"],
            )
        except policy.VisibilityNotAllowed:
            return _visibility_not_allowed()
        except RunSubmissionError as exc:
            return _submission_error(exc)
        body = SimulationRunSummarySerializer(result.run, context=self.get_serializer_context()).data
        body["reused"] = result.reused
        return Response(body, status=status.HTTP_200_OK if result.reused else status.HTTP_202_ACCEPTED)

    @extend_schema(
        summary="Start a comparison of two runs",
        description=(
            "Starts two runs of the model with the same seed (so the same agents run in both) and a comparison the "
            "runner computes once both are done, or returns an identical existing comparison.\n\n"
            "Access, gates, quotas and error codes are those of `POST /api/v1/geosimulations/{id}/runs/`; the quotas "
            "count both new runs, and the two sides must differ. Each run is reused when an identical readable run "
            "exists; when both are, an existing comparison of the pair is returned.\n\n"
            "**Result:** `202` with `execution_state` `queued` for a new comparison, `200` with `reused: true` for an "
            "existing one. Follow it with `GET /api/v1/geosimulations/comparisons/{id}/` until `execution_state` is "
            "`succeeded` or `failed`; while it is `queued`, the `execution_state` of its two runs shows the step. "
            "Anonymous callers get `link` comparisons, which are not listed."
        ),
        tags=[docs.TAG],
        parameters=[docs.id_parameter("simulation model"), docs.RETRY_AFTER],
        request=ComparisonSubmissionSerializer,
        responses={
            200: OpenApiResponse(ComparisonStartedSerializer, description="An identical readable comparison exists (`reused: true`)."),
            202: OpenApiResponse(ComparisonStartedSerializer, description="A new comparison is queued (`reused: false`)."),
            400: docs.ERR_400_START,
            401: docs.ERR_401_START,
            403: docs.ERR_403_START,
            404: docs.ERR_404_START,
            409: docs.ERR_409,
            429: docs.ERR_429,
        },
        examples=[docs.START_COMPARISON_REQUEST_EXAMPLE],
    )
    @action(
        detail=True,
        methods=["post"],
        url_path="comparisons",
        permission_classes=[CanStartRuns],
        authentication_classes=[KeycloakTokenAuthentication, TokenAuthentication],
    )
    def start_comparison(self, request, pk=None):
        """Body ``{baseline: {parameters}, candidate: {parameters}, seed, title, visibility}``.

        ``202`` new comparison (its runs start now, the comparison follows),
        ``200`` with ``reused: true`` for an identical readable comparison; errors as for runs.
        """
        if not policy.runs_enabled():
            return _runs_disabled()
        model = self.get_object()
        caller = policy.Caller.from_request(request)
        if not policy.may_start_runs(caller, model):
            return _run_access_denied(request)
        submission = ComparisonSubmissionSerializer(data=request.data)
        submission.is_valid(raise_exception=True)
        data = submission.validated_data
        try:
            result = policy.start_comparison(
                caller,
                model,
                baseline=data["baseline"],
                candidate=data["candidate"],
                seed=data["seed"],
                title=data["title"],
                visibility=data["visibility"],
                readable_comparisons=_readable_comparisons(caller.reader_scope, by_id=True),
            )
        except policy.VisibilityNotAllowed:
            return _visibility_not_allowed()
        except RunSubmissionError as exc:
            return _submission_error(exc)
        body = SimulationComparisonSummarySerializer(result.comparison, context=self.get_serializer_context()).data
        body["reused"] = result.reused
        return Response(body, status=status.HTTP_200_OK if result.reused else status.HTTP_202_ACCEPTED)


def _submission_error(exc: RunSubmissionError) -> Response:
    if isinstance(exc, QuotaExceeded):
        return Response(
            {"detail": str(exc)},
            status=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(exc.retry_after)},
        )
    if isinstance(exc, RunnerUnavailable):
        return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
    return Response({"parameters": exc.errors}, status=status.HTTP_400_BAD_REQUEST)


def _readable_comparisons(scope: dict, *, by_id: bool = False):
    """Comparisons the caller may read whose two runs the caller may read too.

    ``by_id`` (detail views) adds anonymous ``link`` comparisons and runs.
    """
    readable_runs = SimulationRun.objects.readable_by(**scope)
    comparisons = SimulationComparison.objects.readable_by(**scope)
    if by_id:
        readable_runs = policy.link_readable(readable_runs)
        comparisons = SimulationComparison.objects.filter(
            Q(pk__in=comparisons.values("pk")) | Q(visibility=SimulationRun.Visibility.LINK)
        )
    return comparisons.filter(baseline_run__in=readable_runs, candidate_run__in=readable_runs)


@extend_schema_view(
    list=extend_schema(
        summary="List simulation runs the caller may read",
        description=(
            f"{docs.READ_ACCESS}\n\n"
            "Runs by `visibility` once published: `public` (anyone, even if the model is organization-only), "
            "`organization` (the model's organization) and `private` (only the user who started it). Drafts and archived "
            "runs are readable by the model's organization and by their creator. Anonymous `link` runs are never listed.\n\n"
            f"{docs.CURSOR_ORDER} Newest first (`created_at` descending, then `id`)."
        ),
        tags=[docs.TAG],
        parameters=[
            docs.CURSOR,
            OpenApiParameter("model", OpenApiTypes.UUID, description="Only runs of this model id."),
            OpenApiParameter(
                "mine",
                OpenApiTypes.STR,
                enum=["true", "1"],
                description="`true` or `1`: only runs the caller started. Anonymous callers get an empty list.",
            ),
        ],
        responses={200: SimulationRunSummarySerializer},
    ),
    retrieve=extend_schema(
        summary="Get a simulation run with outputs, file URLs, styles and legends",
        description=(
            f"{docs.READ_ACCESS}\n\n"
            "Visibility is as in the list, except that an anonymous `link` run opens by id. `execution` (progress and "
            "errors) is set only for the user who started the run, platform-exempt callers and anyone holding the id "
            "of a `link` run. `outputs` are map layers (PMTiles), an agent replay, tables and images, sorted by "
            "`display_order`; each `kind` carries its own fields. "
            f"{docs.FILE_URLS}\n\n"
            "`execution_state`: `queued`, `running`, then `succeeded` (outputs are there) or `failed`; imported runs are `imported`."
        ),
        tags=[docs.TAG],
        parameters=[docs.id_parameter("simulation run")],
        responses={200: SimulationRunDetailSerializer, 404: docs.ERR_404_READ},
        examples=[docs.RUN_DETAIL_EXAMPLE],
    ),
)
class SimulationRunViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [AllowAny]
    pagination_class = NewestCursorPagination
    lookup_value_regex = UUID_PATTERN

    def get_queryset(self):
        readable = SimulationRun.objects.readable_by(**_reader_scope(self.request))
        if self.action == "retrieve":
            # Anonymous runs are opened by id; lists never show them.
            readable = policy.link_readable(readable)
        queryset = readable.select_related("model")
        model_id = self.request.query_params.get("model")
        if model_id:
            queryset = queryset.filter(model_id=model_id)
        if self.request.query_params.get("mine") in ("1", "true"):
            user = self.request.user
            queryset = queryset.filter(created_by=user) if user.is_authenticated else queryset.none()
        if self.action == "retrieve":
            queryset = queryset.select_related("job").prefetch_related(
                Prefetch("outputs", queryset=SimulationOutput.objects.select_related("asset"))
            )
        return queryset

    def get_serializer_class(self):
        if self.action == "retrieve":
            return SimulationRunDetailSerializer
        return SimulationRunSummarySerializer

    def get_serializer_context(self):
        # One timestamp per response, so every URL reports the same expiry.
        return {
            **super().get_serializer_context(),
            "now": timezone.now(),
            "exempt": _reader_scope(self.request)["exempt"],
        }


@extend_schema_view(
    list=extend_schema(
        summary="List simulation comparisons the caller may read",
        description=(
            f"{docs.READ_ACCESS}\n\n"
            "A comparison sets two runs of one model side by side. It is listed only when the comparison, its model and "
            "both its runs are readable by the caller; visibility values are those of runs. Anonymous `link` comparisons "
            "are never listed.\n\n"
            f"{docs.CURSOR_ORDER} Newest first (`created_at` descending, then `id`)."
        ),
        tags=[docs.TAG],
        parameters=[
            docs.CURSOR,
            OpenApiParameter("model", OpenApiTypes.UUID, description="Only comparisons of this model id."),
            OpenApiParameter("run", OpenApiTypes.UUID, description="Only comparisons with this run on either side."),
        ],
        responses={200: SimulationComparisonSummarySerializer},
    ),
    retrieve=extend_schema(
        summary="Get a simulation comparison with both runs, KPI changes and outputs",
        description=(
            f"{docs.READ_ACCESS}\n\n"
            "Both runs, `kpi_changes` computed by TOSCA from the runs' `kpis`, and the outputs the producer computed "
            "(difference layers, usually with a `diverging` legend, and change tables; no `trips`). "
            "Only features that changed are in a difference layer. Anonymous `link` comparisons open by id. "
            f"{docs.FILE_URLS}"
        ),
        tags=[docs.TAG],
        parameters=[docs.id_parameter("simulation comparison")],
        responses={200: SimulationComparisonDetailSerializer, 404: docs.ERR_404_READ},
        examples=[docs.COMPARISON_DETAIL_EXAMPLE],
    ),
)
class SimulationComparisonViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [AllowAny]
    pagination_class = NewestCursorPagination
    lookup_value_regex = UUID_PATTERN

    def get_queryset(self):
        queryset = _readable_comparisons(
            _reader_scope(self.request), by_id=self.action == "retrieve"
        ).select_related(
            "model", "baseline_run", "candidate_run"
        )
        model_id = self.request.query_params.get("model")
        if model_id:
            queryset = queryset.filter(model_id=model_id)
        run_id = self.request.query_params.get("run")
        if run_id:
            queryset = queryset.filter(Q(baseline_run_id=run_id) | Q(candidate_run_id=run_id))
        if self.action == "retrieve":
            queryset = queryset.prefetch_related(
                Prefetch("outputs", queryset=SimulationOutput.objects.select_related("asset"))
            )
        return queryset

    def get_serializer_class(self):
        if self.action == "retrieve":
            return SimulationComparisonDetailSerializer
        return SimulationComparisonSummarySerializer

    def get_serializer_context(self):
        return {
            **super().get_serializer_context(),
            "now": timezone.now(),
            "exempt": _reader_scope(self.request)["exempt"],
        }


class SimulationJobCallbackView(APIView):
    """Status reports from a simulation runner (Phase 4 runner contract).

    Authenticated by the job's own callback token (``Authorization: Bearer``),
    which TOSCA sent with the job; unknown jobs and wrong tokens both answer 404.
    """

    authentication_classes: list = []
    permission_classes = [AllowAny]

    @extend_schema(
        summary="Report the status of a simulation job (runner callback)",
        description=(
            "Called by a simulation runner using the `tosca-v1` protocol, never by browsers. TOSCA sends the job to the "
            "runner with a callback URL built from `GEOSIMULATIONS_CALLBACK_BASE_URL` and a per-job token.\n\n"
            "**Access:** the job's own callback token as `Authorization: Bearer <token>`; no Keycloak token and no session. "
            "An unknown job, a wrong token and a job of an OGC runner (protocol `ogc-api-processes`, which is polled and "
            "never calls back) all answer `404`. Late or repeated reports do not move a job that has already gone on."
        ),
        tags=[docs.TAG],
        parameters=[OpenApiParameter("job_id", OpenApiTypes.UUID, OpenApiParameter.PATH, description="Job id sent to the runner.")],
        request=docs.CallbackReportSerializer,
        responses={
            202: OpenApiResponse(docs.CallbackAcceptedSerializer, description="Report accepted."),
            400: OpenApiResponse(docs.CallbackErrorSerializer, description="`state` is missing or not one of the three values."),
            404: OpenApiResponse(docs.ErrorDetailSerializer, description="Unknown job, wrong token, or an OGC runner's job."),
        },
        examples=[docs.CALLBACK_REQUEST_EXAMPLE],
    )
    def post(self, request, job_id):
        header = request.headers.get("Authorization", "")
        token = header.removeprefix("Bearer ").strip() if header.startswith("Bearer ") else ""
        report = request.data if isinstance(request.data, dict) else {}
        try:
            job = handle_callback(job_id, token, report)
        except CallbackRejected:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        except DjangoValidationError as exc:
            return Response(exc.message_dict, status=status.HTTP_400_BAD_REQUEST)
        return Response({"job_id": str(job.pk), "state": job.state}, status=status.HTTP_202_ACCEPTED)
