"""Read-only API serializers for GeoSimulations (Task 12.5)."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from django.conf import settings

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .delivery import asset_url, file_url
from .models import SimulationComparison, SimulationModel, SimulationOutput, SimulationRun

TRIPS_METADATA = ("agents", "encoding", "encoding_version", "vertices", "stops", "time_unit", "time_origin")


def _time(run: SimulationRun) -> dict:
    """Simulated time in the run's own timezone (the database returns UTC)."""
    zone = ZoneInfo(run.timezone)

    def local(moment):
        return moment.astimezone(zone).isoformat() if moment else None

    return {"start": local(run.time_start), "end": local(run.time_end), "timezone": run.timezone}


class _ModelRefSerializer(serializers.ModelSerializer):
    readable = serializers.SerializerMethodField()

    class Meta:
        model = SimulationModel
        fields = ["id", "key", "title", "readable"]
        read_only_fields = fields

    def get_readable(self, model: SimulationModel) -> bool:
        """The caller may open the model: a public run of an organization-only
        model is readable while its model (and starting runs) is not."""
        request = self.context.get("request")
        if request is None:
            return model.is_public
        from .views import _reader_scope

        return SimulationModel.objects.readable_by(**_reader_scope(request)).filter(pk=model.pk).exists()


class SimulationRunSummarySerializer(serializers.ModelSerializer):
    time = serializers.SerializerMethodField()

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

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_time(self, run: SimulationRun) -> dict:
        return _time(run)


class SimulationComparisonSummarySerializer(serializers.ModelSerializer):
    baseline = serializers.SerializerMethodField()
    candidate = serializers.SerializerMethodField()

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

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_baseline(self, comparison: SimulationComparison) -> dict:
        return _run_ref(comparison.baseline_run)

    @extend_schema_field(OpenApiTypes.OBJECT)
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
    run_count = serializers.IntegerField(read_only=True)
    preview_image_url = serializers.SerializerMethodField()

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

    def get_preview_image_url(self, model: SimulationModel) -> str | None:
        image = model.preview_image
        if image is None:
            return None
        return file_url(image.storage_alias, image.storage_path, self.context.get("request")).url


class SimulationModelDetailSerializer(SimulationModelListSerializer):
    organization = serializers.SerializerMethodField()
    runs = serializers.SerializerMethodField()
    comparisons = serializers.SerializerMethodField()
    runnable = serializers.SerializerMethodField()
    can_run = serializers.SerializerMethodField()
    reference_layers = serializers.SerializerMethodField()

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

    @extend_schema_field(OpenApiTypes.OBJECT)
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

    @extend_schema_field({"type": "array", "items": {"type": "object"}})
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
    model = _ModelRefSerializer(read_only=True)
    time = serializers.SerializerMethodField()
    is_owner = serializers.SerializerMethodField()
    execution = serializers.SerializerMethodField()
    labels = serializers.SerializerMethodField()
    outputs = serializers.SerializerMethodField()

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

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_time(self, run: SimulationRun) -> dict:
        return _time(run)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_labels(self, run: SimulationRun) -> dict:
        return (run.manifest or {}).get("labels", {})

    def get_is_owner(self, run: SimulationRun) -> bool:
        return _is_owner(self.context, run)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_execution(self, run: SimulationRun) -> dict | None:
        """Progress and errors of a started run: for the user who started it, exempt staff,
        and anyone holding the id of an anonymous (``link``) run."""
        return _execution(self.context, run)

    @extend_schema_field({"type": "array", "items": {"type": "object"}})
    def get_outputs(self, run: SimulationRun) -> list[dict]:
        return SimulationOutputSerializer(run.outputs.all(), many=True, context=self.context).data


class SimulationComparisonDetailSerializer(serializers.ModelSerializer):
    model = _ModelRefSerializer(read_only=True)
    is_owner = serializers.SerializerMethodField()
    execution = serializers.SerializerMethodField()
    baseline = serializers.SerializerMethodField()
    candidate = serializers.SerializerMethodField()
    labels = serializers.SerializerMethodField()
    kpi_changes = serializers.SerializerMethodField()
    outputs = serializers.SerializerMethodField()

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

    def get_is_owner(self, comparison: SimulationComparison) -> bool:
        return _is_owner(self.context, comparison)

    @extend_schema_field(OpenApiTypes.OBJECT)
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

    @extend_schema_field({"type": "array", "items": {"type": "object"}})
    def get_kpi_changes(self, comparison: SimulationComparison) -> list[dict]:
        return comparison.kpi_changes()

    @extend_schema_field({"type": "array", "items": {"type": "object"}})
    def get_outputs(self, comparison: SimulationComparison) -> list[dict]:
        return SimulationOutputSerializer(comparison.outputs.all(), many=True, context=self.context).data


class RunSubmissionSerializer(serializers.Serializer):
    """Body of ``POST /api/v1/geosimulations/{model_id}/runs/``."""

    parameters = serializers.DictField(required=False, default=dict)
    seed = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=0)
    title = serializers.CharField(required=False, allow_blank=True, max_length=255, default="")
    visibility = serializers.ChoiceField(
        choices=[(value, SimulationRun.Visibility(value).label) for value in SimulationRun.STARTABLE_VISIBILITIES],
        required=False,
        default=SimulationRun.Visibility.PRIVATE,
        help_text="Who reads the run once staff publish it; anonymous runs are always link runs.",
    )


class ComparisonSubmissionSerializer(serializers.Serializer):
    """Body of ``POST /api/v1/geosimulations/{model_id}/comparisons/``."""

    baseline = serializers.DictField(help_text="{parameters: {...}}")
    candidate = serializers.DictField(help_text="{parameters: {...}}")
    seed = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=0)
    title = serializers.CharField(required=False, allow_blank=True, max_length=240, default="")
    visibility = serializers.ChoiceField(
        choices=[(value, SimulationRun.Visibility(value).label) for value in SimulationRun.STARTABLE_VISIBILITIES],
        required=False,
        default=SimulationRun.Visibility.PRIVATE,
        help_text="Who reads the run once staff publish it; anonymous runs are always link runs.",
    )

    def validate(self, attrs):
        for side in ("baseline", "candidate"):
            parameters = attrs[side].get("parameters", {})
            if not isinstance(parameters, dict):
                raise serializers.ValidationError({side: "parameters must be an object."})
            attrs[side] = parameters
        return attrs
