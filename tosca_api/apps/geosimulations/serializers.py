"""Read-only API serializers for GeoSimulations (Task 12.5)."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from django.conf import settings

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from . import api_schema as docs
from .delivery import asset_url, file_url
from .models import SimulationComparison, SimulationModel, SimulationOutput, SimulationRun

TRIPS_METADATA = ("agents", "encoding", "encoding_version", "vertices", "stops", "time_unit", "time_origin")


KEY_HELP = "Producer key from the package manifest; unique per model."
TITLE_HELP = "Display title."
STATUS_HELP = "`draft`, `published` or `archived`. Draft and archived items are readable only by the model's organization (and a run's creator)."
VISIBILITY_HELP = (
    "Audience once published: `public` (anyone), `organization` (the model's organization), `private` (only the user "
    "who started it), `link` (anonymous runs: anyone with the id, never listed)."
)
EXECUTION_STATE_HELP = (
    "`imported` (curated, from a package), or for started items `queued`, `running`, then `succeeded` (outputs are "
    "there) or `failed`."
)
CREATED_HELP = "Creation time, ISO 8601 UTC."
UPDATED_HELP = "Last change, ISO 8601 UTC."
DESCRIPTION_HELP = "Editor.js document (paragraphs, lists, links) written by staff: `{time, blocks, version}`."
BOUNDS_HELP = "`[west, south, east, north]` in WGS84."
OWNER_HELP = "The caller started this item."
EXECUTION_HELP = (
    "Progress and errors of an item users started. Set only for the user who started it, platform-exempt callers and "
    "anyone holding the id of an anonymous (`link`) item; `null` otherwise."
)


def _time(run: SimulationRun) -> dict:
    """Simulated time in the run's own timezone (the database returns UTC)."""
    zone = ZoneInfo(run.timezone)

    def local(moment):
        return moment.astimezone(zone).isoformat() if moment else None

    return {"start": local(run.time_start), "end": local(run.time_end), "timezone": run.timezone}


class _ModelRefSerializer(serializers.ModelSerializer):
    readable = serializers.SerializerMethodField(
        help_text="`false` when the run is public but its organization-only model is not readable by the caller."
    )

    class Meta:
        model = SimulationModel
        fields = ["id", "key", "title", "readable"]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Model id."},
            "key": {"help_text": "Stable model key."},
            "title": {"help_text": "Model title."},
        }

    def get_readable(self, model: SimulationModel) -> bool:
        """The caller may open the model: a public run of an organization-only
        model is readable while its model (and starting runs) is not."""
        request = self.context.get("request")
        if request is None:
            return model.is_public
        from .views import _reader_scope

        return SimulationModel.objects.readable_by(**_reader_scope(request)).filter(pk=model.pk).exists()


class SimulationRunSummarySerializer(serializers.ModelSerializer):
    time = serializers.SerializerMethodField(help_text="Simulated time span in the run's own timezone.")

    class Meta:
        model = SimulationRun
        fields = [
            "id",
            "key",
            "title",
            "status",
            "visibility",
            "execution_state",
            "model_version",
            "time",
            "created_at",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Run id."},
            "key": {"help_text": KEY_HELP},
            "title": {"help_text": TITLE_HELP},
            "status": {"help_text": STATUS_HELP},
            "visibility": {"help_text": VISIBILITY_HELP},
            "execution_state": {"help_text": EXECUTION_STATE_HELP},
            "model_version": {"help_text": "Model version that produced the run, from the package; empty while a started run is queued."},
            "created_at": {"help_text": CREATED_HELP},
        }

    @extend_schema_field(docs.SimulationTimeSerializer)
    def get_time(self, run: SimulationRun) -> dict:
        return _time(run)


class SimulationComparisonSummarySerializer(serializers.ModelSerializer):
    baseline = serializers.SerializerMethodField(help_text="The run the candidate is compared against.")
    candidate = serializers.SerializerMethodField(help_text="The run that is compared with the baseline.")

    class Meta:
        model = SimulationComparison
        fields = [
            "id",
            "key",
            "title",
            "status",
            "visibility",
            "execution_state",
            "baseline",
            "candidate",
            "created_at",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Comparison id."},
            "key": {"help_text": KEY_HELP},
            "title": {"help_text": TITLE_HELP},
            "status": {"help_text": STATUS_HELP},
            "visibility": {"help_text": VISIBILITY_HELP},
            "execution_state": {
                "help_text": EXECUTION_STATE_HELP + " While a started comparison is `queued`, the `execution_state` of its two runs shows the step."
            },
            "created_at": {"help_text": CREATED_HELP},
        }

    @extend_schema_field(docs.RunRefSerializer)
    def get_baseline(self, comparison: SimulationComparison) -> dict:
        return _run_ref(comparison.baseline_run)

    @extend_schema_field(docs.RunRefSerializer)
    def get_candidate(self, comparison: SimulationComparison) -> dict:
        return _run_ref(comparison.candidate_run)


def _run_ref(run: SimulationRun) -> dict:
    return {"id": str(run.pk), "key": run.key, "title": run.title}


def _is_owner(context: dict, item) -> bool:
    user = getattr(context.get("request"), "user", None)
    return bool(user and user.is_authenticated and item.created_by_id == user.pk)


def _execution(context: dict, item) -> dict | None:
    """``{message, error, started_at, finished_at}`` of a run or comparison users started."""
    anonymous = item.visibility == SimulationRun.Visibility.LINK
    if not (_is_owner(context, item) or context.get("exempt") or anonymous):
        return None
    # A missing reverse one-to-one raises a subclass of AttributeError: imported items have no job.
    job = getattr(item, "job", None)
    return {
        "message": job.message if job else "",
        "error": item.execution_error,
        "started_at": job.started_at.isoformat() if job and job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job and job.finished_at else None,
    }


class SimulationModelListSerializer(serializers.ModelSerializer):
    run_count = serializers.IntegerField(read_only=True, help_text="Number of runs of this model the caller may read.")
    preview_image_url = serializers.SerializerMethodField(
        help_text="Presigned URL of the preview image; `null` without one. Expires like other file URLs."
    )

    class Meta:
        model = SimulationModel
        fields = [
            "id",
            "key",
            "title",
            "summary",
            "status",
            "visibility",
            "preview_image_url",
            "run_count",
            "updated_at",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Model id."},
            "key": {"help_text": "Stable model key; also the process id in the OGC API."},
            "title": {"help_text": TITLE_HELP},
            "summary": {"help_text": "One-paragraph description of the model."},
            "status": {"help_text": STATUS_HELP},
            "visibility": {"help_text": "Who reads the model once it is published: `public` (anyone) or `organization` (members of its organization)."},
            "updated_at": {"help_text": UPDATED_HELP},
        }

    @extend_schema_field(OpenApiTypes.URI)
    def get_preview_image_url(self, model: SimulationModel) -> str | None:
        image = model.preview_image
        if image is None:
            return None
        return file_url(image.storage_alias, image.storage_path, self.context.get("request")).url


class SimulationModelDetailSerializer(SimulationModelListSerializer):
    organization = serializers.SerializerMethodField(help_text="The organization that owns the model.")
    runs = serializers.SerializerMethodField(help_text="Runs the caller may read, newest first (summary shape of the runs list).")
    comparisons = serializers.SerializerMethodField(
        help_text="Comparisons the caller may read, newest first; only those whose two runs the caller may also read."
    )
    runnable = serializers.SerializerMethodField(
        help_text="Users can start runs: `GEOSIMULATIONS_RUNS_ENABLED` is on and the model has an active runner."
    )
    can_run = serializers.SerializerMethodField(
        help_text="This caller may start runs: `runnable`, and the model's `run_access` allows the caller."
    )
    reference_layers = serializers.SerializerMethodField(
        help_text=(
            "Data users may select from or edit (`x-tosca.referenceLayers` of the simulation profile), each with "
            "what is needed to draw it from the model's reference run."
        )
    )

    class Meta(SimulationModelListSerializer.Meta):
        fields = SimulationModelListSerializer.Meta.fields + [
            "description_content",
            "organization",
            "parameter_schema",
            "default_parameters",
            "expected_outputs",
            "reference_layers",
            "run_access",
            "runnable",
            "can_run",
            "runs",
            "comparisons",
        ]
        read_only_fields = fields
        extra_kwargs = {
            **SimulationModelListSerializer.Meta.extra_kwargs,
            "description_content": {"help_text": DESCRIPTION_HELP},
            "parameter_schema": {
                "help_text": "JSON Schema (draft 2020-12) of the runnable parameters; the input form comes from it. `null` when the model declares none."
            },
            "default_parameters": {"help_text": "Defaults for `parameter_schema`; `{}` when none."},
            "expected_outputs": {"help_text": "Outputs a run produces (`x-tosca.outputs` of the simulation profile)."},
            "run_access": {
                "help_text": (
                    "Who may start runs: `anyone` (any signed-in user; anonymous visitors while anonymous runs are allowed), "
                    "`signed_in` (any signed-in user), `organization` (members of the model's organization) or "
                    "`editors` (WRITER or ADMIN of the organization)."
                )
            },
        }

    @extend_schema_field(docs.OrganizationRefSerializer)
    def get_organization(self, model: SimulationModel) -> dict:
        return {"slug": model.organization.slug, "name": model.organization.name}

    def get_runnable(self, model: SimulationModel) -> bool:
        """Users can start runs (``POST …/{id}/runs/``): runs are enabled and the model has an active runner."""
        return (
            settings.GEOSIMULATIONS_RUNS_ENABLED and model.runner_id is not None and model.runner.is_active
        )

    def get_can_run(self, model: SimulationModel) -> bool:
        """This caller may start runs (``runnable`` and the model's ``run_access`` allows them).

        When false while ``runnable`` is true, ``run_access`` tells the frontend
        why (e.g. ``signed_in``: signing in helps).
        """
        request = self.context.get("request")
        if request is None or not self.get_runnable(model):
            return False
        from .views import can_start_runs

        return can_start_runs(request, model)

    @extend_schema_field(docs.ReferenceLayerSerializer(many=True))
    def get_reference_layers(self, model: SimulationModel) -> list[dict]:
        """``x-tosca.referenceLayers`` entries plus how to draw each from the model's reference run."""
        outputs = {}
        if model.reference_run_id:
            outputs = {
                output.role: output
                for output in model.reference_run.outputs.select_related("asset").filter(
                    kind=SimulationOutput.Kind.VECTOR_LAYER, asset__isnull=False
                )
            }
        layers = []
        for layer in model.reference_layers or []:
            output = outputs.get(layer.get("id"))
            link = output and asset_url(output.asset, self.context.get("request"), now=self.context.get("now"))
            metadata = (output and output.metadata) or {}
            layers.append({
                **layer,
                "tiles_url": link.url if link else None,
                "tiles_url_expires_at": link.expires_at.isoformat() if link and link.expires_at else None,
                "source_layer": metadata.get("source_layer", output.role) if output else None,
                "style": (output and output.style) or [],
                "legend": output.legend if output else None,
                "bounds": metadata.get("bounds"),
            })
        return layers

    @extend_schema_field(SimulationRunSummarySerializer(many=True))
    def get_runs(self, model: SimulationModel) -> list[dict]:
        # The view passes the runs this caller may read, newest first.
        runs = self.context.get("readable_runs", [])
        return SimulationRunSummarySerializer(runs, many=True, context=self.context).data

    @extend_schema_field(SimulationComparisonSummarySerializer(many=True))
    def get_comparisons(self, model: SimulationModel) -> list[dict]:
        # Comparisons this caller may read, newest first (both runs readable too).
        comparisons = self.context.get("readable_comparisons", [])
        return SimulationComparisonSummarySerializer(comparisons, many=True, context=self.context).data


class SimulationOutputSerializer(serializers.BaseSerializer):
    """One output, with the fields its kind needs (see the frontend contract)."""

    def to_representation(self, output: SimulationOutput) -> dict:
        request, now = self.context.get("request"), self.context.get("now")
        data = {
            "id": str(output.pk),
            "role": output.role,
            "kind": output.kind,
            "title": output.title,
            "display_order": output.display_order,
        }
        if output.asset_id:
            link = asset_url(output.asset, request, now=now)
            data["url"] = link.url
            data["url_expires_at"] = link.expires_at.isoformat() if link.expires_at else None
        metadata = output.metadata or {}
        if output.kind == SimulationOutput.Kind.VECTOR_LAYER:
            data.update(
                source_layer=metadata.get("source_layer", output.role),
                geometry_type=metadata.get("geometry_type"),
                minzoom=metadata.get("minzoom"),
                maxzoom=metadata.get("maxzoom"),
                bounds=metadata.get("bounds"),
                features=metadata.get("features"),
                style=output.style or [],
                legend=output.legend,
            )
        elif output.kind == SimulationOutput.Kind.TRIPS:
            data.update(
                size=output.asset.size,
                sha256=output.asset.sha256,
                metadata={key: metadata[key] for key in TRIPS_METADATA if key in metadata},
            )
        elif output.kind == SimulationOutput.Kind.TABLE:
            from .output_contracts import default_views, normalize_dataset

            data["data"] = normalize_dataset(output.data, metadata=metadata)
            data["views"] = default_views(data["data"], metadata.get("views"))
        elif output.kind == SimulationOutput.Kind.IMAGE:
            data["mime"] = output.asset.mime
        return data


class SimulationRunDetailSerializer(serializers.ModelSerializer):
    model = _ModelRefSerializer(read_only=True, help_text="The model this run belongs to.")
    time = serializers.SerializerMethodField(help_text="Simulated time span in the run's own timezone.")
    is_owner = serializers.SerializerMethodField(help_text=OWNER_HELP)
    execution = serializers.SerializerMethodField(help_text=EXECUTION_HELP)
    labels = serializers.SerializerMethodField(
        help_text="`{attribute: {value: {en, de}}}`: translations of categorical values in tiles, popups and legends."
    )
    outputs = serializers.SerializerMethodField(help_text="Outputs of the run, sorted by `display_order`.")

    class Meta:
        model = SimulationRun
        fields = [
            "id",
            "model",
            "key",
            "title",
            "description_content",
            "status",
            "visibility",
            "is_owner",
            "execution_state",
            "execution",
            "model_version",
            "parameters",
            "seed",
            "time",
            "bounds",
            "kpis",
            "labels",
            "outputs",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Run id."},
            "key": {"help_text": KEY_HELP},
            "title": {"help_text": TITLE_HELP},
            "description_content": {"help_text": DESCRIPTION_HELP},
            "status": {"help_text": STATUS_HELP},
            "visibility": {"help_text": VISIBILITY_HELP},
            "execution_state": {"help_text": EXECUTION_STATE_HELP},
            "model_version": {"help_text": "Model version that produced the run; empty while a started run is queued."},
            "parameters": {"help_text": "Resolved input parameters of the run. Producer-defined: keys differ between models."},
            "seed": {"help_text": "Random seed of the run; `null` when none was set."},
            "bounds": {"help_text": BOUNDS_HELP},
            "kpis": {"help_text": "`{metric: number}`, unrounded. Units are in the `kpis` table output (`metric`, `value`, `unit`)."},
            "created_at": {"help_text": CREATED_HELP},
            "updated_at": {"help_text": UPDATED_HELP},
        }

    @extend_schema_field(docs.SimulationTimeSerializer)
    def get_time(self, run: SimulationRun) -> dict:
        return _time(run)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_labels(self, run: SimulationRun) -> dict:
        return (run.manifest or {}).get("labels", {})

    def get_is_owner(self, run: SimulationRun) -> bool:
        return _is_owner(self.context, run)

    @extend_schema_field(docs.ExecutionSerializer(allow_null=True))
    def get_execution(self, run: SimulationRun) -> dict | None:
        """Progress and errors of a started run: for the user who started it, exempt staff,
        and anyone holding the id of an anonymous (``link``) run."""
        return _execution(self.context, run)

    @extend_schema_field(docs.OutputSerializer(many=True))
    def get_outputs(self, run: SimulationRun) -> list[dict]:
        return SimulationOutputSerializer(run.outputs.all(), many=True, context=self.context).data


class SimulationComparisonDetailSerializer(serializers.ModelSerializer):
    model = _ModelRefSerializer(read_only=True, help_text="The model both runs belong to.")
    is_owner = serializers.SerializerMethodField(help_text=OWNER_HELP)
    execution = serializers.SerializerMethodField(help_text=EXECUTION_HELP)
    baseline = serializers.SerializerMethodField(help_text="The run the candidate is compared against (run summary).")
    candidate = serializers.SerializerMethodField(help_text="The run that is compared with the baseline (run summary).")
    labels = serializers.SerializerMethodField(
        help_text="Both runs' labels, overridden by the comparison package's own; same shape as the run `labels`."
    )
    kpi_changes = serializers.SerializerMethodField(
        help_text=(
            "Computed by TOSCA from both runs' `kpis`: every numeric metric both runs report, with "
            "`delta = candidate - baseline` and `delta_percent`."
        )
    )
    outputs = serializers.SerializerMethodField(
        help_text="What the producer computed: difference layers (`vector_layer`, usually a `diverging` legend) and change tables."
    )

    class Meta:
        model = SimulationComparison
        fields = [
            "id",
            "model",
            "key",
            "title",
            "description_content",
            "status",
            "visibility",
            "is_owner",
            "execution_state",
            "execution",
            "baseline",
            "candidate",
            "bounds",
            "labels",
            "kpi_changes",
            "outputs",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Comparison id."},
            "key": {"help_text": KEY_HELP},
            "title": {"help_text": TITLE_HELP},
            "description_content": {"help_text": DESCRIPTION_HELP},
            "status": {"help_text": STATUS_HELP},
            "visibility": {"help_text": VISIBILITY_HELP},
            "execution_state": {"help_text": EXECUTION_STATE_HELP},
            "bounds": {"help_text": "Extent of the difference layers, " + BOUNDS_HELP},
            "created_at": {"help_text": CREATED_HELP},
            "updated_at": {"help_text": UPDATED_HELP},
        }

    def get_is_owner(self, comparison: SimulationComparison) -> bool:
        return _is_owner(self.context, comparison)

    @extend_schema_field(docs.ExecutionSerializer(allow_null=True))
    def get_execution(self, comparison: SimulationComparison) -> dict | None:
        """Progress of a comparison users started (same rules as for runs)."""
        return _execution(self.context, comparison)

    @extend_schema_field(SimulationRunSummarySerializer)
    def get_baseline(self, comparison: SimulationComparison) -> dict:
        return SimulationRunSummarySerializer(comparison.baseline_run, context=self.context).data

    @extend_schema_field(SimulationRunSummarySerializer)
    def get_candidate(self, comparison: SimulationComparison) -> dict:
        return SimulationRunSummarySerializer(comparison.candidate_run, context=self.context).data

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_labels(self, comparison: SimulationComparison) -> dict:
        """Both runs' labels, overridden by the comparison package's own."""
        labels: dict = {}
        for source in (comparison.baseline_run.manifest, comparison.candidate_run.manifest, comparison.manifest):
            for attribute, values in ((source or {}).get("labels") or {}).items():
                labels.setdefault(attribute, {}).update(values)
        return labels

    @extend_schema_field(docs.KpiChangeSerializer(many=True))
    def get_kpi_changes(self, comparison: SimulationComparison) -> list[dict]:
        return comparison.kpi_changes()

    @extend_schema_field(docs.OutputSerializer(many=True))
    def get_outputs(self, comparison: SimulationComparison) -> list[dict]:
        return SimulationOutputSerializer(comparison.outputs.all(), many=True, context=self.context).data


class RunSubmissionSerializer(serializers.Serializer):
    """Body of ``POST /api/v1/geosimulations/{model_id}/runs/``."""

    parameters = serializers.DictField(
        required=False,
        default=dict,
        help_text="Input parameters. May leave out defaults; TOSCA fills them in and validates against the model's `parameter_schema`.",
    )
    seed = serializers.IntegerField(
        required=False,
        allow_null=True,
        default=None,
        min_value=0,
        help_text="Random seed, 0 or more. It makes runs repeatable; without one the runner's default is used.",
    )
    title = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
        default="",
        help_text="Run title, at most 255 characters. Default: the model and the time.",
    )
    visibility = serializers.ChoiceField(
        choices=[(value, SimulationRun.Visibility(value).label) for value in SimulationRun.STARTABLE_VISIBILITIES],
        required=False,
        default=SimulationRun.Visibility.PRIVATE,
        help_text=(
            "`private` (default): only you. `organization`: members of the model's organization, and only members may choose it. "
            "Anonymous runs are always `link` runs, whatever is sent."
        ),
    )


class ComparisonSubmissionSerializer(serializers.Serializer):
    """Body of ``POST /api/v1/geosimulations/{model_id}/comparisons/``."""

    baseline = serializers.DictField(help_text='`{"parameters": {...}}` for the baseline run; resolved and validated like a single run.')
    candidate = serializers.DictField(help_text='`{"parameters": {...}}` for the candidate run. The two sides must differ.')
    seed = serializers.IntegerField(
        required=False,
        allow_null=True,
        default=None,
        min_value=0,
        help_text="One seed for both runs, so the same agents run in both. 0 or more.",
    )
    title = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=240,
        default="",
        help_text="Comparison title, at most 240 characters. The runs are titled `<title> · baseline` and `· candidate`.",
    )
    visibility = serializers.ChoiceField(
        choices=[(value, SimulationRun.Visibility(value).label) for value in SimulationRun.STARTABLE_VISIBILITIES],
        required=False,
        default=SimulationRun.Visibility.PRIVATE,
        help_text=(
            "`private` (default): only you. `organization`: members of the model's organization, and only members may choose it. "
            "Anonymous runs are always `link` runs, whatever is sent."
        ),
    )

    def validate(self, attrs):
        for side in ("baseline", "candidate"):
            parameters = attrs[side].get("parameters", {})
            if not isinstance(parameters, dict):
                raise serializers.ValidationError({side: "parameters must be an object."})
            attrs[side] = parameters
        return attrs


class RunStartedSerializer(SimulationRunSummarySerializer):
    """Documentation only: the start response, a run summary plus ``reused``."""

    reused = serializers.BooleanField(
        help_text="`true` when an identical run the caller may read was returned (HTTP 200) instead of a new one (HTTP 202)."
    )

    class Meta(SimulationRunSummarySerializer.Meta):
        fields = SimulationRunSummarySerializer.Meta.fields + ["reused"]
        read_only_fields = fields


class ComparisonStartedSerializer(SimulationComparisonSummarySerializer):
    """Documentation only: the start response, a comparison summary plus ``reused``."""

    reused = serializers.BooleanField(
        help_text="`true` when an identical comparison the caller may read was returned (HTTP 200) instead of a new one (HTTP 202)."
    )

    class Meta(SimulationComparisonSummarySerializer.Meta):
        fields = SimulationComparisonSummarySerializer.Meta.fields + ["reused"]
        read_only_fields = fields
