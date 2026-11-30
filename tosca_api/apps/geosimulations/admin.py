"""Admin for GeoSimulations (read-mostly).

Runs, comparisons, outputs, and assets enter through package imports
(``import_simulation_package``, Task 12.3), so their admin only lets staff
edit what is authored in TOSCA: titles, descriptions, and reader status.
Every admin is row-scoped to the caller's organization.
"""

import json
import logging
import tempfile
from pathlib import Path

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from tosca_api.apps.authentication.role_sync import org_role_level
from tosca_api.apps.catalog_api.services.v1.visibility_service import CatalogViewer, visible_to
from tosca_api.apps.external_catalog.admin import OrganizationOwnedAdminMixin
from tosca_api.apps.geocontext.widgets import EditorJsWidget
from tosca_api.apps.geodata_providers.models import Layer
from tosca_api.apps.organizations.models import Organization
from tosca_api.apps.organizations.permissions import (
    OrgScopedAdminMixin,
    get_request_org_context,
    resolve_write_organization,
)

from . import data_needs, jobs
from .importer import PackageImportError, import_package
from .models import (
    SimulationAsset,
    SimulationComparison,
    SimulationDataBinding,
    SimulationJob,
    SimulationModel,
    SimulationOutput,
    SimulationRun,
    SimulationRunner,
)
from .packages import PackageValidationError

logger = logging.getLogger(__name__)


def _pretty_json(value) -> str:
    if value in (None, {}, []):
        return "—"
    return format_html(
        '<pre style="white-space: pre-wrap; max-height: 24rem; overflow: auto">{}</pre>',
        json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True),
    )


class SimulationModelAdminForm(forms.ModelForm):
    class Meta:
        model = SimulationModel
        fields = "__all__"
        widgets = {"description_content": EditorJsWidget(profile="description")}


class SimulationRunAdminForm(forms.ModelForm):
    class Meta:
        model = SimulationRun
        fields = "__all__"
        widgets = {"description_content": EditorJsWidget(profile="description")}


class PackageImportForm(forms.Form):
    package = forms.FileField(
        help_text="A simulation package (.zip), for example written by geodata-science "
        "bike-export-tosca, or a comparison package of two runs imported before."
    )
    organization = forms.ModelChoiceField(
        queryset=Organization.objects.order_by("name"),
        required=False,
        help_text="Owning organization (platform administrators only).",
    )
    publish = forms.BooleanField(
        required=False, help_text="Publish the run, and its simulation model if it is a draft."
    )
    visibility = forms.ChoiceField(
        choices=[
            (value, SimulationRun.Visibility(value).label)
            for value in (
                SimulationRun.Visibility.ORGANIZATION,
                SimulationRun.Visibility.PUBLIC,
                SimulationRun.Visibility.PRIVATE,
            )
        ],
        initial=SimulationRun.Visibility.ORGANIZATION,
        required=False,
        help_text="Who reads the run or comparison once it is published. Anyone also needs the "
        "model to be visible to anyone.",
    )
    replace = forms.BooleanField(
        required=False, help_text="Replace an existing run with the same key, including its files."
    )


class SimulationRunInline(admin.TabularInline):
    """Read-only run overview on the model page; runs are edited on their own page."""

    model = SimulationRun
    fields = ("title", "status", "visibility", "execution_state", "time_start", "model_version")
    readonly_fields = fields
    extra = 0
    can_delete = False
    show_change_link = True

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class SimulationDataBindingInline(admin.StackedInline):
    """A TOSCA layer that provides one of the process's data needs (x-tosca.dataNeeds).

    Saving checks it against the real table; a valid one also rebuilds the
    model's reference layer from it.
    """

    model = SimulationDataBinding
    fields = ("need_id", "layer", "id_column", "attribute_map", "value_maps", "is_valid", "validation_message")
    readonly_fields = ("is_valid", "validation_message")
    extra = 0

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "layer":
            _roles, org_slug, exempt = get_request_org_context(request)
            readable = visible_to(CatalogViewer(org_slug=org_slug or None, exempt=bool(exempt)))
            layers = Layer.objects.select_related("workspace")
            kwargs["queryset"] = layers if readable is None or request.user.is_superuser else layers.filter(readable)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(SimulationModel)
class SimulationModelAdmin(OrganizationOwnedAdminMixin, admin.ModelAdmin):
    form = SimulationModelAdminForm
    list_display = ("title", "key", "organization", "status", "visibility", "run_access", "run_count", "updated_at")
    list_filter = ("status", "visibility", "run_access", "organization")
    search_fields = ("title", "key", "summary")
    raw_id_fields = ("preview_image",)
    inlines = [SimulationDataBindingInline, SimulationRunInline]
    actions = ["data_changed"]
    readonly_fields = (
        "id",
        "parameter_schema_display",
        "default_parameters_display",
        "runner_version",
        "created_by",
        "created_at",
        "updated_at",
    )
    fieldsets = (
        (None, {"fields": ("id", "organization", "key", "title", "summary")}),
        (
            "Publishing and access",
            {
                "fields": ("status", "visibility", "run_access"),
                "description": "Status says whether the model is published; Visibility says who "
                "sees it then. Drafts and archived models are seen only by the organization.",
            },
        ),
        ("Description", {"fields": ("description_content", "preview_image")}),
        (
            "Parameters",
            {
                "fields": (
                    "runner",
                    "runner_version",
                    "parameter_schema_display",
                    "default_parameters_display",
                ),
                "description": "The runner executes runs started in TOSCA; the schema validates their parameters.",
            },
        ),
        ("Record", {"fields": ("created_by", "created_at", "updated_at")}),
    )

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj is not None:
            # Imports match models by key; renaming one would orphan the next import.
            readonly.append("key")
        return readonly

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_run_count=Count("runs"))

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "runner" and not request.user.is_superuser:
            _roles, org_slug, exempt = get_request_org_context(request)
            if not exempt:
                kwargs["queryset"] = SimulationRunner.objects.filter(organization__slug=org_slug)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_formset(self, request, form, formset, change):
        if formset.model is not SimulationDataBinding:
            return super().save_formset(request, form, formset, change)
        bindings = formset.save(commit=False)
        for binding in formset.deleted_objects:
            binding.delete()
        for binding in bindings:  # checked against the table by the form (SimulationDataBinding.clean)
            binding.is_valid, binding.validation_message = True, ""
            binding.save()
        if bindings or formset.deleted_objects:
            self._rebuild_reference(request, form.instance)

    def _rebuild_reference(self, request, model: SimulationModel) -> None:
        try:
            data_needs.rebuild_reference(model)
        except Exception as exc:  # the bindings stay; "data changed" tries again
            logger.exception("Building the reference layer of %s from its data bindings failed", model.key)
            self.message_user(
                request,
                f"{model.key}: the reference layer could not be built: {jobs.public_error(str(exc)) or exc.__class__.__name__}",
                messages.ERROR,
            )

    @admin.action(description="Data of the bound layers changed: check the bindings again and rebuild the reference layer")
    def data_changed(self, request, queryset):
        for model in queryset:
            try:
                data_needs.recheck(model, touch=True)
            except Exception as exc:
                logger.exception("Checking the data bindings of %s failed", model.key)
                self.message_user(request, f"{model.key}: {jobs.public_error(str(exc))}", messages.ERROR)
                continue
            invalid = model.data_bindings.filter(is_valid=False).count()
            level = messages.WARNING if invalid else messages.SUCCESS
            self.message_user(request, f"{model.key}: bindings checked, {invalid} invalid; finished runs are not reused.", level)

    @admin.display(description="Runs (all statuses)", ordering="_run_count")
    def run_count(self, obj: SimulationModel) -> int:
        return obj._run_count

    @admin.display(description="Parameter schema")
    def parameter_schema_display(self, obj: SimulationModel):
        return _pretty_json(obj.parameter_schema)

    @admin.display(description="Default parameters")
    def default_parameters_display(self, obj: SimulationModel):
        return _pretty_json(obj.default_parameters)


class SimulationOutputInline(admin.TabularInline):
    """Outputs come from the package; only their order and titles are authored here."""

    model = SimulationOutput
    fields = ("display_order", "title", "role", "kind", "asset", "summary")
    readonly_fields = ("role", "kind", "asset", "summary")
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="Details")
    def summary(self, obj: SimulationOutput) -> str:
        metadata = obj.metadata or {}
        size = f"{obj.asset.size / 1e6:.1f} MB" if obj.asset_id else ""
        if obj.kind == SimulationOutput.Kind.VECTOR_LAYER:
            return (
                f"{metadata.get('features', '?')} {metadata.get('geometry_type', '')} features"
                f" · z{metadata.get('minzoom', '?')}–{metadata.get('maxzoom', '?')} · {size}"
            )
        if obj.kind == SimulationOutput.Kind.TRIPS:
            return f"{metadata.get('agents', '?')} agents · {size}"
        if obj.kind == SimulationOutput.Kind.TABLE:
            rows = obj.data.get("rows", []) if isinstance(obj.data, dict) else obj.data or []
            return f"{len(rows)} rows"
        return size or "—"


@admin.register(SimulationRun)
class SimulationRunAdmin(OrgScopedAdminMixin, admin.ModelAdmin):
    org_lookup = "model__organization__slug"

    form = SimulationRunAdminForm
    list_display = ("title", "model", "status", "visibility", "execution_state", "time_start", "created_at")
    list_filter = ("status", "visibility", "execution_state", "model")
    search_fields = ("title", "key", "model__title")
    list_select_related = ("model",)
    inlines = [SimulationOutputInline]
    readonly_fields = (
        "id",
        "model",
        "key",
        "model_version",
        "seed",
        "params_hash",
        "execution_state",
        "execution_error",
        "runner",
        "job_link",
        "submitted_org",
        "time_start",
        "time_end",
        "timezone",
        "bounds",
        "parameters_display",
        "kpis_display",
        "manifest_display",
        "created_by",
        "created_at",
        "updated_at",
    )
    fieldsets = (
        (None, {"fields": ("id", "model", "key", "title", "submitted_org")}),
        (
            "Publishing and access",
            {
                "fields": ("status", "visibility"),
                "description": "Status says whether the run is published; Visibility says who reads "
                "it then. Drafts and archived runs are read by the model's organization and the "
                "user who started them; Only the user who started it stays with that user.",
            },
        ),
        ("Description", {"fields": ("description_content",)}),
        (
            "Execution",
            {
                "fields": (
                    "execution_state",
                    "execution_error",
                    "runner",
                    "job_link",
                    "model_version",
                    "seed",
                    "params_hash",
                    "parameters_display",
                )
            },
        ),
        ("Simulated time and area", {"fields": ("time_start", "time_end", "timezone", "bounds")}),
        ("Results", {"fields": ("kpis_display",)}),
        (
            "Provenance",
            {"fields": ("manifest_display", "created_by", "created_at", "updated_at"),
             "classes": ("collapse",)},
        ),
    )

    def has_add_permission(self, request):
        # Runs are created by package imports, never by hand (see import_view).
        return False

    def get_urls(self):
        urls = [
            path(
                "import/",
                self.admin_site.admin_view(self.import_view),
                name="geosimulations_simulationrun_import",
            )
        ]
        return urls + super().get_urls()

    def _can_import(self, request) -> bool:
        """Any member of an organization (READER included) may import and publish
        packages for their organization; platform administrators for any."""
        if not self._is_active_staff(request):
            return False
        roles, org_slug, exempt = get_request_org_context(request)
        if exempt or request.user.is_superuser:
            return True
        return bool(org_slug) and org_role_level(roles, org_slug) is not None

    def changelist_view(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), "can_import_packages": self._can_import(request)}
        return super().changelist_view(request, extra_context=extra_context)

    def import_view(self, request):
        """Upload a package and import it with the same service as the command."""
        if not self._can_import(request):
            raise PermissionDenied
        _roles, _org_slug, exempt = get_request_org_context(request)
        choose_organization = request.user.is_superuser or exempt
        form = PackageImportForm(request.POST or None, request.FILES or None)
        if not choose_organization:
            del form.fields["organization"]

        if request.method == "POST" and form.is_valid():
            organization = (
                form.cleaned_data.get("organization")
                if choose_organization
                else resolve_write_organization(request)
            )
            if organization is None:
                form.add_error(
                    "organization" if choose_organization else None,
                    "Choose the organization that owns this simulation.",
                )
            elif form.cleaned_data["replace"] and not request.user.has_perm(
                "geosimulations.delete_simulationrun"
            ):
                form.add_error("replace", "Replacing a run needs permission to delete runs.")
            else:
                item = self._import_upload(request, form, organization)
                if item is not None:
                    name = item._meta.model_name
                    return HttpResponseRedirect(
                        reverse(f"admin:geosimulations_{name}_change", args=[item.pk])
                    )

        context = {
            **self.admin_site.each_context(request),
            "title": "Import simulation package",
            "opts": self.opts,
            "form": form,
        }
        return TemplateResponse(
            request, "admin/geosimulations/simulationrun/import_package.html", context
        )

    def _import_upload(self, request, form, organization):
        upload = form.cleaned_data["package"]
        with tempfile.TemporaryDirectory(prefix="geosim-upload-") as staging:
            archive = Path(staging) / "package.zip"
            with archive.open("wb") as handle:
                for chunk in upload.chunks():
                    handle.write(chunk)
            try:
                result = import_package(
                    archive,
                    organization=organization,
                    user=request.user,
                    publish=form.cleaned_data["publish"],
                    visibility=form.cleaned_data["visibility"] or SimulationRun.Visibility.ORGANIZATION,
                    replace=form.cleaned_data["replace"],
                )
            except PackageValidationError as exc:
                for issue in exc.issues:
                    form.add_error("package", str(issue))
                return None
            except PackageImportError as exc:
                form.add_error(None, str(exc))
                return None
        for warning in result.warnings:
            self.message_user(request, f"Warning: {warning}", messages.WARNING)
        item = result.item
        self.message_user(
            request,
            f"Imported {item._meta.verbose_name} '{item.title}' with {item.outputs.count()} "
            f"outputs ({item.get_status_display().lower()}).",
        )
        return item

    @admin.display(description="Job")
    def job_link(self, obj: SimulationRun):
        job = SimulationJob.objects.filter(run=obj).first()
        if job is None:
            return "— (imported)"
        url = reverse("admin:geosimulations_simulationjob_change", args=[job.pk])
        return format_html('<a href="{}">{}</a>', url, job.get_state_display())

    @admin.display(description="Parameters")
    def parameters_display(self, obj: SimulationRun):
        return _pretty_json(obj.parameters)

    @admin.display(description="Key figures")
    def kpis_display(self, obj: SimulationRun):
        return _pretty_json(obj.kpis)

    @admin.display(description="Package manifest")
    def manifest_display(self, obj: SimulationRun):
        return _pretty_json(obj.manifest)


class SimulationComparisonAdminForm(forms.ModelForm):
    class Meta:
        model = SimulationComparison
        fields = ["title", "status", "visibility", "description_content"]
        widgets = {"description_content": EditorJsWidget(profile="description")}


@admin.register(SimulationComparison)
class SimulationComparisonAdmin(OrgScopedAdminMixin, admin.ModelAdmin):
    """Comparisons come from comparison packages (imported on the run list)."""

    org_lookup = "model__organization__slug"

    form = SimulationComparisonAdminForm
    list_display = ("title", "model", "baseline_run", "candidate_run", "status", "visibility", "created_at")
    list_filter = ("status", "visibility", "model")
    search_fields = ("title", "key", "model__title", "baseline_run__title", "candidate_run__title")
    list_select_related = ("model", "baseline_run", "candidate_run")
    inlines = [SimulationOutputInline]
    readonly_fields = (
        "id",
        "model",
        "key",
        "baseline_run",
        "candidate_run",
        "bounds",
        "kpi_changes_display",
        "manifest_display",
        "created_by",
        "created_at",
        "updated_at",
    )
    fieldsets = (
        (None, {"fields": ("id", "model", "key", "title")}),
        (
            "Publishing and access",
            {
                "fields": ("status", "visibility"),
                "description": "Same rules as runs. Readers must also be able to read both runs.",
            },
        ),
        ("Runs", {"fields": ("baseline_run", "candidate_run", "bounds")}),
        ("Description", {"fields": ("description_content",)}),
        ("Results", {"fields": ("kpi_changes_display",)}),
        (
            "Provenance",
            {"fields": ("manifest_display", "created_by", "created_at", "updated_at"),
             "classes": ("collapse",)},
        ),
    )

    def has_add_permission(self, request):
        return False

    @admin.display(description="Key figure changes")
    def kpi_changes_display(self, obj: SimulationComparison):
        return _pretty_json(obj.kpi_changes())

    @admin.display(description="Package manifest")
    def manifest_display(self, obj: SimulationComparison):
        return _pretty_json(obj.manifest)


class SimulationRunnerAdminForm(forms.ModelForm):
    token = forms.CharField(
        required=False,
        widget=forms.PasswordInput(render_value=False),
        help_text="Bearer token for the runner. Leave empty to keep the current one.",
    )
    clear_token = forms.BooleanField(required=False, help_text="Remove the stored token.")

    class Meta:
        model = SimulationRunner
        fields = [
            "organization", "name", "base_url", "protocol", "result_hosts", "is_active", "max_concurrent_jobs",
            "timeout_minutes",
        ]

    def save(self, commit=True):
        runner = super().save(commit=False)
        if self.cleaned_data.get("clear_token"):
            runner.set_token("")
        elif self.cleaned_data.get("token"):
            runner.set_token(self.cleaned_data["token"])
        if commit:
            runner.save()
        return runner


@admin.register(SimulationRunner)
class SimulationRunnerAdmin(OrganizationOwnedAdminMixin, admin.ModelAdmin):
    """External services that execute runs started in TOSCA."""

    form = SimulationRunnerAdminForm
    list_display = ("name", "base_url", "protocol", "organization", "is_active", "max_concurrent_jobs", "has_token")
    list_filter = ("is_active", "protocol", "organization")
    search_fields = ("name", "base_url")
    actions = ["check_health", "sync_models"]

    @admin.display(description="Token", boolean=True)
    def has_token(self, obj: SimulationRunner) -> bool:
        return bool(obj.token_encrypted)

    @admin.action(description="Check that the selected runners answer")
    def check_health(self, request, queryset):
        import requests

        for runner in queryset:
            try:
                response = requests.get(f"{runner.base_url}/health", timeout=5)
                response.raise_for_status()
                self.message_user(request, f"{runner.name}: OK ({response.text[:200]})")
            except requests.RequestException as exc:
                self.message_user(request, f"{runner.name}: {exc}", messages.ERROR)

    @admin.action(description="Copy parameter schemas and versions from the selected runners")
    def sync_models(self, request, queryset):
        for runner in queryset:
            try:
                models = jobs.sync_runner_models(runner)
            except Exception as exc:  # one broken runner must not stop the others
                logger.exception("Syncing runner %s failed", runner.pk)
                self.message_user(request, f"{runner.name}: {str(exc) or exc.__class__.__name__}", messages.ERROR)
                continue
            names = ", ".join(f"{model.key} {model.runner_version}" for model in models) or "no matching models"
            self.message_user(request, f"{runner.name}: {names}")
            for model in models:
                for warning in getattr(model, "sync_warnings", ()):
                    self.message_user(request, f"{runner.name}: {model.key}: {warning}", messages.WARNING)

    def save_model(self, request, obj, form, change):
        # OrganizationOwnedAdminMixin would set created_by, which runners do not have.
        admin.ModelAdmin.save_model(self, request, obj, form, change)


@admin.register(SimulationJob)
class SimulationJobAdmin(OrgScopedAdminMixin, admin.ModelAdmin):
    """Background work of started runs; read-only apart from retrying failed jobs."""

    org_lookup = "runner__organization__slug"

    list_display = ("__str__", "runner", "state", "attempts", "message", "updated_at")
    list_filter = ("state", "runner")
    search_fields = ("run__key", "run__title", "comparison__key", "comparison__title", "runner_job_id")
    list_select_related = ("run", "comparison", "runner")
    actions = ["retry_jobs"]
    readonly_fields = (
        "id", "run", "comparison", "runner", "state", "attempts", "runner_job_id", "upload_path", "message", "error",
        "available_at", "locked_by", "locked_at", "dispatched_at", "started_at", "last_callback_at",
        "finished_at", "status_url", "missed_polls", "created_at", "updated_at",
    )
    fields = readonly_fields

    def has_add_permission(self, request):
        return False

    @admin.action(description="Retry the selected failed jobs")
    def retry_jobs(self, request, queryset):
        retried = 0
        for job in queryset.select_related("run", "comparison"):
            try:
                jobs.retry_job(job)
                retried += 1
            except jobs.RunSubmissionError as exc:
                self.message_user(request, f"{job.owner.key}: {exc}", messages.WARNING)
        if retried:
            self.message_user(request, f"Queued {retried} job(s) again.")


@admin.register(SimulationAsset)
class SimulationAssetAdmin(OrgScopedAdminMixin, admin.ModelAdmin):
    org_lookup = "owner_org__slug"

    list_display = ("__str__", "mime", "size", "storage_alias", "owner_org", "created_at")
    list_filter = ("storage_alias", "mime", "owner_org")
    search_fields = ("storage_path", "original_name", "sha256")
    readonly_fields = (
        "id",
        "storage_path",
        "original_name",
        "mime",
        "size",
        "sha256",
        "storage_alias",
        "owner_org",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        # Assets are immutable files; the storage lifecycle moves them, not staff.
        return False
