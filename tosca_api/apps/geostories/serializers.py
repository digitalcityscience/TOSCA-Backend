import copy
from zoneinfo import ZoneInfo

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ObjectDoesNotExist
from django.utils import timezone
from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import (
    extend_schema_field,
    inline_serializer,
)
from rest_framework import serializers

from tosca_api.apps.core.image_policy import validate_hero_image
from tosca_api.apps.core.editorjs import render_content_media_urls
from tosca_api.apps.featurelinks.models import FeatureLink
from tosca_api.apps.geodata_providers.api.serializers import (
    LayerSummarySerializer,
)

from .models import GeoStory, GeoStoryResultPresentation, GeoStoryScene, GeoStorySceneLayer
from .scene_manifest import (
    build_scene_legend,
    build_scene_render_layers,
    build_story_map,
    source_key,
    visible_scene_layers,
)


HERO_IMAGE_URL_HELP = (
    "Absolute URL of the hero image, or null. In S3 mode the URL is presigned and short-lived. "
    "Derivative URLs are not embedded; see `GET /api/v1/media/derivative/`."
)


def _absolute_hero_image_url(obj: GeoStory, request) -> str | None:
    """Resolve hero image storage value into an absolute URL when possible."""
    if not obj.hero_image:
        return None
    url = obj.hero_image.url
    if request is not None:
        return request.build_absolute_uri(url)
    return url


# =============================================================================
# Schema types (documentation only)
#
# The structures below are assembled by ``SerializerMethodField``s and helper
# functions as plain dicts. These serializers and factories are never used to
# build a response; they only describe the shapes in the OpenAPI schema. The
# factories return a fresh serializer per use, because a serializer instance
# cannot be attached to two parents.
# =============================================================================


_INLINE_CLASSES: dict = {}


def _inline(name, fields, **kwargs):
    """``inline_serializer`` that builds each named class once, so reuse yields one component."""
    cls = _INLINE_CLASSES.get(name)
    if cls is None:
        cls = _INLINE_CLASSES[name] = type(inline_serializer(name=name, fields=fields))
    return cls(**kwargs)


class GeoStoryStyleAssignmentSerializer(serializers.Serializer):
    id = serializers.UUIDField(help_text="Style assignment id (layer plus pinned style).")
    style_id = serializers.UUIDField(help_text="Id of the style; the key into `map.styles`.")
    name = serializers.CharField(help_text="Style name inside its workspace.")
    qualified_name = serializers.CharField(help_text="Workspace-qualified style name, `<workspace>:<style>`.")
    role = serializers.CharField(help_text="Role of the assignment on the layer, for example `default`.")
    format = serializers.CharField(
        help_text="Style format: `sld` (drawn by GeoServer as WMS images) or `mbstyle` (drawn in the browser from vector tiles)."
    )
    style_layer_ids = serializers.ListField(
        child=serializers.CharField(),
        help_text="MBStyle layer ids selected by the assignment; empty for SLD styles.",
    )


class GeoStoryProviderRefSerializer(serializers.Serializer):
    id = serializers.UUIDField(help_text="Provider (GeoServer engine) id, for provider-scoped catalog lookups.")
    name = serializers.CharField(help_text="Provider name.")
    base_url = serializers.CharField(help_text="Public base URL of the provider, without a trailing slash.")


class GeoStoryFeatureSelectionSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(
        choices=GeoStorySceneLayer.FeatureMode.values,
        help_text=(
            "`all` draws every feature; `only` draws only the selected ones; `highlight` draws all and adds an "
            "overlay on the selected ones. `only` and `highlight` apply to vector-tile layers only."
        ),
    )
    attribute = serializers.CharField(
        allow_null=True, help_text="Feature attribute whose values are listed in `ids`; null when unset."
    )
    ids = serializers.ListField(child=serializers.JSONField(), help_text="Attribute values of the selected features.")


class GeoStoryCameraSerializer(serializers.Serializer):
    center = serializers.ListField(
        child=serializers.FloatField(),
        min_length=2,
        max_length=2,
        allow_null=True,
        help_text="`[lng, lat]` in WGS84; null when the scene fits the map to its layers.",
    )
    zoom = serializers.FloatField(allow_null=True, help_text="Map zoom, 0 to 24; null when unset.")
    bearing = serializers.FloatField(help_text="Map bearing in degrees, -180 to 180.")
    pitch = serializers.FloatField(help_text="Map pitch in degrees, 0 to 85.")
    bounds = serializers.ListField(
        child=serializers.FloatField(),
        min_length=4,
        max_length=4,
        allow_null=True,
        help_text="Captured viewport `[west, south, east, north]` in WGS84; null when unset.",
    )


class GeoStoryTransitionSerializer(serializers.Serializer):
    type = serializers.ChoiceField(
        choices=GeoStoryScene.Transition.values,
        help_text="How the map moves to this scene: `fly` (MapLibre `flyTo`), `ease` (`easeTo`) or `jump` (`jumpTo`).",
    )
    duration_ms = serializers.IntegerField(help_text="Transition duration in milliseconds, at most 10000.")


def _render_layer_schema(**kwargs):
    return _inline(
        name="GeoStoryRenderLayer",
        fields={
            "id": serializers.CharField(help_text="MapLibre layer id; unique across the whole story."),
            "type": serializers.CharField(
                help_text="MapLibre layer type, for example `fill`, `line`, `circle`, `symbol` or `raster`."
            ),
            "source": serializers.CharField(help_text="Key into `map.sources`."),
            "source-layer": serializers.CharField(
                required=False, help_text="Vector-tile layer name; vector-tile layers only."
            ),
            "filter": serializers.JSONField(
                required=False,
                help_text="MapLibre filter expression, with any `only` feature selection already merged in.",
            ),
            "paint": serializers.DictField(
                required=False, help_text="MapLibre paint properties with the scene opacity already applied."
            ),
            "layout": serializers.DictField(required=False, help_text="MapLibre layout properties."),
            "minzoom": serializers.FloatField(required=False, help_text="Minimum zoom from the style rule."),
            "maxzoom": serializers.FloatField(required=False, help_text="Maximum zoom from the style rule."),
            "metadata": serializers.DictField(
                help_text=(
                    "`tosca:member-id` and `tosca:scene-layer-id` (the scene layer this render layer belongs to), "
                    "`tosca:layer-id`, `tosca:style-id`, and `tosca:role` = `highlight` on highlight overlays."
                )
            ),
        },
        **kwargs,
    )


def _legend_entry_schema(**kwargs):
    return _inline(
        name="GeoStoryLegendEntry",
        fields={
            "scene_layer_id": serializers.UUIDField(help_text="Scene layer this entry describes."),
            "layer_id": serializers.UUIDField(help_text="Catalog layer id."),
            "title": serializers.CharField(help_text="Layer title, or its name when it has none."),
            "data_type": serializers.ChoiceField(choices=["VECTOR", "RASTER"], help_text="Kind of layer data."),
            "rendering": serializers.ChoiceField(
                choices=["vector-tiles", "wms"],
                help_text="`vector-tiles` for MBStyle styles on vector layers, `wms` for everything else.",
            ),
            "style": _inline(
                name="GeoStoryLegendStyle",
                fields={
                    "id": serializers.UUIDField(help_text="Style id."),
                    "title": serializers.CharField(help_text="Style title, or its name when it has none."),
                },
                help_text="Style the layer is drawn with.",
            ),
            "graphic_url": serializers.CharField(help_text="GeoServer `GetLegendGraphic` PNG for the layer and style."),
        },
        **kwargs,
    )


def _map_schema(**kwargs):
    source = _inline(
        name="GeoStoryMapSource",
        fields={
            "type": serializers.ChoiceField(choices=["vector", "raster"], help_text="MapLibre source type."),
            "tiles": serializers.ListField(
                child=serializers.CharField(), help_text="Absolute GeoServer tile URL templates."
            ),
            "bounds": serializers.ListField(
                child=serializers.FloatField(),
                required=False,
                help_text="WGS84 extent `[west, south, east, north]`; vector sources only, when GeoServer reported one.",
            ),
            "tileSize": serializers.IntegerField(
                required=False, help_text="Tile size in pixels; raster (WMS) sources only."
            ),
        },
    )
    style = _inline(
        name="GeoStoryMapStyle",
        fields={
            "id": serializers.UUIDField(help_text="Style id."),
            "name": serializers.CharField(help_text="Style name."),
            "title": serializers.CharField(help_text="Style title, or its name when it has none."),
            "format": serializers.CharField(help_text="`sld` or `mbstyle`."),
            "content_hash": serializers.CharField(help_text="Hash of the style content, for cache validation."),
            "sprite_id": serializers.UUIDField(
                allow_null=True, help_text="Sprite sheet the style uses, a key into `map.sprites`; null if none."
            ),
            "href": serializers.CharField(help_text="Absolute URL of the catalog style endpoint."),
        },
    )
    sprite = _inline(
        name="GeoStoryMapSprite",
        fields={
            "id": serializers.UUIDField(help_text="Sprite sheet id."),
            "url": serializers.CharField(
                help_text="Absolute sprite URL stem (without `.json`, `.png` or `@2x`), versioned by hash."
            ),
            "content_hash": serializers.CharField(help_text="Hash of the sprite sheet."),
        },
    )
    return _inline(
        name="GeoStoryMap",
        fields={
            "sources": serializers.DictField(
                child=source,
                help_text="MapLibre sources keyed `vector-<layer_id>` or `wms-<layer_id>-<style_id>`.",
            ),
            "styles": serializers.DictField(child=style, help_text="Styles in use, keyed by style id."),
            "sprites": serializers.DictField(child=sprite, help_text="Sprite sheets in use, keyed by sprite id."),
        },
        **kwargs,
    )


def _simulation_output_schema(**kwargs):
    return _inline(
        name="GeoStorySimulationOutput",
        fields={
            "id": serializers.UUIDField(help_text="Output id."),
            "role": serializers.CharField(help_text="Role of the output in its run."),
            "kind": serializers.ChoiceField(
                choices=["vector_layer", "trips", "table", "image"],
                help_text="Output kind; decides which of the optional fields are present.",
            ),
            "title": serializers.CharField(help_text="Output title."),
            "display_order": serializers.IntegerField(help_text="Position among the run's outputs."),
            "url": serializers.CharField(
                required=False, help_text="Presigned, short-lived file URL (outputs backed by a file)."
            ),
            "url_expires_at": serializers.DateTimeField(
                required=False,
                allow_null=True,
                help_text="Expiry of `url`; null when the URL does not expire. Shared by every URL in one response.",
            ),
            "source_layer": serializers.CharField(required=False, help_text="Vector-tile layer name (`vector_layer`)."),
            "geometry_type": serializers.CharField(required=False, allow_null=True, help_text="Geometry type (`vector_layer`)."),
            "minzoom": serializers.FloatField(required=False, allow_null=True, help_text="Minimum zoom (`vector_layer`)."),
            "maxzoom": serializers.FloatField(required=False, allow_null=True, help_text="Maximum zoom (`vector_layer`)."),
            "bounds": serializers.ListField(
                child=serializers.FloatField(), required=False, allow_null=True, help_text="WGS84 extent (`vector_layer`)."
            ),
            "features": serializers.JSONField(required=False, allow_null=True, help_text="Feature summary (`vector_layer`)."),
            "style": serializers.ListField(
                child=serializers.DictField(), required=False, help_text="MapLibre layer specifications (`vector_layer`)."
            ),
            "legend": serializers.JSONField(required=False, allow_null=True, help_text="Legend definition (`vector_layer`)."),
            "size": serializers.IntegerField(required=False, help_text="File size in bytes (`trips`)."),
            "sha256": serializers.CharField(required=False, help_text="File checksum (`trips`)."),
            "metadata": serializers.DictField(
                required=False, help_text="Replay file metadata such as agent count and encoding (`trips`)."
            ),
            "data": serializers.JSONField(required=False, help_text="Normalized dataset (`table`)."),
            "views": serializers.JSONField(required=False, help_text="Default views of the dataset (`table`)."),
            "mime": serializers.CharField(required=False, help_text="Media type (`image`)."),
        },
        **kwargs,
    )


def _model_ref_schema(name: str, **kwargs):
    return _inline(
        name=name,
        fields={
            "id": serializers.UUIDField(help_text="Simulation model id."),
            "title": serializers.CharField(help_text="Simulation model title."),
        },
        **kwargs,
    )


def _simulation_schema(**kwargs):
    return _inline(
        name="GeoStorySimulation",
        fields={
            "display_order": serializers.IntegerField(
                help_text=(
                    "Position of the simulation group in the scene's bottom-to-top stack; differs from every "
                    "catalog layer's `display_order`."
                )
            ),
            "run": _inline(
                name="GeoStorySimulationRun",
                fields={
                    "id": serializers.UUIDField(help_text="Simulation run id."),
                    "title": serializers.CharField(help_text="Run title."),
                    "model": _model_ref_schema("GeoStorySimulationModelRef", help_text="Simulation model of the run."),
                },
                help_text="Simulation run shown in the scene.",
            ),
            "time": _inline(
                name="GeoStorySimulationTime",
                fields={
                    "start": serializers.DateTimeField(
                        allow_null=True, help_text="Run start, ISO 8601 in the run's time zone."
                    ),
                    "end": serializers.DateTimeField(
                        allow_null=True, help_text="Run end, ISO 8601 in the run's time zone."
                    ),
                    "timezone": serializers.CharField(
                        help_text="IANA time zone of the run, for example `Europe/Berlin`."
                    ),
                },
                help_text="Run time span, in the run's time zone.",
            ),
            "bounds": serializers.ListField(
                child=serializers.FloatField(),
                allow_null=True,
                help_text=(
                    "WGS84 extent of the run `[west, south, east, north]`; a scene with an all-null camera and no "
                    "catalog layers fits to it."
                ),
            ),
            "labels": serializers.DictField(
                help_text="Display labels from the run manifest, keyed by category then value, each a map of language to text."
            ),
            "map_outputs": _simulation_output_schema(
                many=True, help_text="Map layers of the run shown in this scene, ordered by `display_order`."
            ),
            "replay": _inline(
                name="GeoStorySimulationReplay",
                fields={
                    "output": _simulation_output_schema(help_text="The run's `trips` output."),
                    "start_s": serializers.FloatField(
                        help_text="Window start in seconds since `time.start`, the replay's time base."
                    ),
                    "end_s": serializers.FloatField(help_text="Window end in seconds since `time.start`."),
                    "playback_rate": serializers.FloatField(help_text="Simulated seconds per real second."),
                    "loop": serializers.BooleanField(help_text="Whether the window loops."),
                },
                allow_null=True,
                help_text="Replay window; null when the scene shows only map layers.",
            ),
        },
        **kwargs,
    )


def _presentation_schema(**kwargs):
    return _inline(
        name="GeoStoryPresentation",
        fields={
            "id": serializers.UUIDField(help_text="Presentation id; equals the block's `presentation_id`."),
            "caption": serializers.CharField(help_text="Caption; falls back to the output title."),
            "view": serializers.DictField(
                help_text=(
                    "View definition: `type` (`table`, `metric_grid`, `bar_chart` or `line_chart`), `version` and the "
                    "view's configuration."
                )
            ),
            "source": _inline(
                name="GeoStoryPresentationSource",
                fields={
                    "type": serializers.ChoiceField(
                        choices=["run", "comparison"], help_text="Whether the output belongs to a run or a comparison."
                    ),
                    "id": serializers.UUIDField(help_text="Run or comparison id."),
                    "title": serializers.CharField(help_text="Run or comparison title."),
                    "model": _model_ref_schema("GeoStoryPresentationModelRef", help_text="Simulation model of the run or comparison."),
                },
                help_text="Run or comparison the output belongs to.",
            ),
            "output": _simulation_output_schema(
                help_text="The structured output, in the same shape as scene simulation outputs."
            ),
        },
        **kwargs,
    )


def _content_schema(**kwargs):
    block = _inline(
        name="GeoStoryContentBlock",
        fields={
            "id": serializers.CharField(required=False, help_text="Editor.js block id, when present."),
            "type": serializers.ChoiceField(
                choices=[
                    "paragraph",
                    "header",
                    "list",
                    "quote",
                    "delimiter",
                    "code",
                    "image",
                    "mapScene",
                    "simulationResult",
                ],
                help_text="Block type.",
            ),
            "data": _inline(
                name="GeoStoryContentBlockData",
                fields={
                    "scene_id": serializers.UUIDField(
                        required=False, help_text="`mapScene` blocks: id of the scene this block anchors."
                    ),
                    "presentation_id": serializers.UUIDField(
                        required=False, help_text="`simulationResult` blocks: id of the result presentation."
                    ),
                    "presentation": _presentation_schema(
                        required=False,
                        allow_null=True,
                        help_text=(
                            "`simulationResult` blocks in responses: the expanded presentation, or null when its "
                            "run or comparison is no longer shown in this story."
                        ),
                    ),
                },
                help_text=(
                    "Block data. Other block types carry their Editor.js data, for example `text` for `paragraph`; "
                    "`image` blocks carry `file` (`url`, `mime`, `width`, `height`), `caption`, `alt`, `withBorder`, "
                    "`withBackground` and `stretched`."
                ),
            ),
        },
        many=True,
        help_text="Editor.js blocks in reading order.",
    )
    return _inline(name="GeoStoryContent", fields={"blocks": block}, **kwargs)


# =============================================================================
# Nested Serializers (for Detail view)
# =============================================================================


def _style_assignment_payload(assignment) -> dict | None:
    if assignment is None:
        return None
    style = assignment.style
    return {
        "id": str(assignment.id),
        "style_id": str(style.id),
        "name": style.name,
        "qualified_name": style.qualified_name,
        "role": assignment.role,
        "format": style.format,
        "style_layer_ids": assignment.style_layer_ids,
    }


class SceneLayerSummarySerializer(LayerSummarySerializer):
    """Layer summary plus its provider, for provider-scoped catalog and legend lookups."""

    provider = serializers.SerializerMethodField(
        help_text="Provider (GeoServer engine) hosting the layer."
    )

    class Meta(LayerSummarySerializer.Meta):
        fields = [*LayerSummarySerializer.Meta.fields, "provider"]
        read_only_fields = fields

    @extend_schema_field(GeoStoryProviderRefSerializer)
    def get_provider(self, obj) -> dict:
        engine = obj.workspace.geodata_engine
        return {
            "id": str(engine.id),
            "name": engine.name,
            "base_url": engine.public_url.rstrip("/"),
        }


class GeoStorySceneLayerSerializer(serializers.ModelSerializer):
    """A layer rendered in a scene, with its pinned style and feature selection."""

    layer = SceneLayerSummarySerializer(
        read_only=True,
        help_text="Catalog layer summary, including its provider for provider-scoped catalog lookups.",
    )
    style_assignment = serializers.SerializerMethodField(
        help_text="Pinned style assignment; null for rows migrated without a style."
    )
    render_layer_ids = serializers.SerializerMethodField(
        help_text="MBStyle layer ids drawn for this layer in this scene (scene override, else the assignment's selection)."
    )
    source_key = serializers.SerializerMethodField(
        help_text="Key into the story's `map.sources`; null when the layer has no style."
    )
    features = serializers.SerializerMethodField(help_text="Feature selection for this layer.")

    class Meta:
        model = GeoStorySceneLayer
        fields = [
            "id",
            "layer",
            "style_assignment",
            "render_layer_ids",
            "source_key",
            "display_order",
            "opacity",
            "features",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Scene layer id; matches `metadata[\"tosca:member-id\"]` of its render layers."},
            "display_order": {"help_text": "Position in the scene's bottom-to-top layer stack; 0 is bottom."},
            "opacity": {"help_text": "Layer opacity, 0 to 1; already applied to the scene's `render_layers`."},
        }

    @extend_schema_field(GeoStoryStyleAssignmentSerializer(allow_null=True))
    def get_style_assignment(self, obj) -> dict | None:
        return _style_assignment_payload(obj.style_assignment)

    def get_render_layer_ids(self, obj) -> list[str]:
        return obj.effective_style_layer_ids

    def get_source_key(self, obj) -> str | None:
        """Key into the story's ``map.sources``; null when the layer has no style."""
        return source_key(obj) if obj.style_assignment_id else None

    @extend_schema_field(GeoStoryFeatureSelectionSerializer)
    def get_features(self, obj) -> dict:
        return {
            "mode": obj.feature_mode,
            "attribute": obj.feature_id_attribute or None,
            "ids": obj.feature_ids,
        }


class GeoStorySceneSerializer(serializers.ModelSerializer):
    """A captured map state; ``camera.center`` is null when the map fits its layers."""

    camera = serializers.SerializerMethodField(help_text="Camera of the scene.")
    transition = serializers.SerializerMethodField(help_text="How the map moves to this scene.")
    layers = serializers.SerializerMethodField(
        help_text=(
            "Catalog layers drawn in the scene, bottom to top. Layers that are no longer public or published "
            "are omitted."
        )
    )
    render_layers = serializers.SerializerMethodField(
        help_text=(
            "MapLibre layer specifications, bottom to top, over the story's `map.sources`. Use paint and filters "
            "as given."
        )
    )
    legend = serializers.SerializerMethodField(help_text="Legend entries, top-most layer first.")
    simulation = serializers.SerializerMethodField(
        help_text=(
            "GeoSimulations run shown in the scene; null when the scene has none, or when the run or its "
            "simulation model is no longer published."
        )
    )

    class Meta:
        model = GeoStoryScene
        fields = [
            "id",
            "order",
            "title",
            "caption",
            "camera",
            "transition",
            "layers",
            "render_layers",
            "legend",
            "simulation",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Scene id; the value of `scene_id` in `mapScene` blocks."},
            "order": {"help_text": "Position of the scene in the story, ascending; the lowest is shown first."},
            "title": {"help_text": "Scene title."},
            "caption": {"help_text": "Plain-text caption."},
        }

    @extend_schema_field(GeoStoryCameraSerializer)
    def get_camera(self, obj) -> dict:
        has_center = obj.center_lng is not None and obj.center_lat is not None
        return {
            "center": [obj.center_lng, obj.center_lat] if has_center else None,
            "zoom": obj.zoom,
            "bearing": obj.bearing,
            "pitch": obj.pitch,
            "bounds": obj.bounds,
        }

    @extend_schema_field(GeoStoryTransitionSerializer)
    def get_transition(self, obj) -> dict:
        return {"type": obj.transition, "duration_ms": obj.duration_ms}

    @extend_schema_field(GeoStorySceneLayerSerializer(many=True))
    def get_layers(self, obj) -> list:
        return GeoStorySceneLayerSerializer(visible_scene_layers(obj), many=True).data

    @extend_schema_field(_render_layer_schema(many=True))
    def get_render_layers(self, obj) -> list:
        """MapLibre layers for this scene, bottom to top, over the story's ``map.sources``."""
        return build_scene_render_layers(obj)

    @extend_schema_field(_legend_entry_schema(many=True))
    def get_legend(self, obj) -> list:
        return build_scene_legend(obj)

    @extend_schema_field(_simulation_schema(allow_null=True))
    def get_simulation(self, obj) -> dict | None:
        """A GeoSimulation run shown in the scene, in the simulation API's output shapes.

        ``None`` when the scene has none, or when its run is no longer public.
        """
        try:
            simulation = obj.simulation
        except ObjectDoesNotExist:
            return None
        if not simulation.is_shown_in_story:
            return None
        from tosca_api.apps.geosimulations.models import SimulationOutput
        from tosca_api.apps.geosimulations.serializers import SimulationOutputSerializer

        run = simulation.run
        context = {"request": self.context.get("request"), "now": self.context.get("now") or timezone.now()}
        zone = ZoneInfo(run.timezone)
        map_outputs = [
            output for output in simulation.map_outputs.select_related("asset").order_by("display_order")
        ]
        replay = None
        trips = run.outputs.filter(kind=SimulationOutput.Kind.TRIPS).select_related("asset").first()
        if simulation.show_replay and trips is not None:
            replay = {
                "output": SimulationOutputSerializer(trips, context=context).data,
                "start_s": simulation.replay_start_s or 0,
                "end_s": simulation.replay_end_s if simulation.replay_end_s is not None else run.duration_seconds,
                "playback_rate": simulation.playback_rate,
                "loop": simulation.loop,
            }
        return {
            "display_order": simulation.display_order,
            "run": {
                "id": str(run.pk),
                "title": run.title,
                "model": {"id": str(run.model_id), "title": run.model.title},
            },
            "time": {
                "start": run.time_start.astimezone(zone).isoformat() if run.time_start else None,
                "end": run.time_end.astimezone(zone).isoformat() if run.time_end else None,
                "timezone": run.timezone,
            },
            "bounds": run.bounds,
            "labels": (run.manifest or {}).get("labels", {}),
            "map_outputs": SimulationOutputSerializer(map_outputs, many=True, context=context).data,
            "replay": replay,
        }


class FeatureLinkSerializer(serializers.ModelSerializer):
    """
    Serializer for outgoing FeatureLinks.
    Shows target info for navigation.
    """

    target_type = serializers.SerializerMethodField(
        help_text="Model name of the target, for example `geostory`, `event` or `geofeedback`."
    )

    class Meta:
        model = FeatureLink
        fields = ["id", "target_content_type", "target_object_id", "target_type", "link_type"]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Feature link id."},
            "target_content_type": {"help_text": "Content type id of the target; use `target_type` for the name."},
            "target_object_id": {"help_text": "Id of the target object; fetch it from the target type's endpoint."},
            "link_type": {"help_text": "Kind of link."},
        }

    def get_target_type(self, obj) -> str:
        """Return human-readable target type (e.g. 'geostory')."""
        return obj.target_content_type.model


# =============================================================================
# GeoStory Serializers
# =============================================================================


class GeoStoryListSerializer(serializers.ModelSerializer):
    """
    Slim serializer for GeoStory list view.
    Optimized for fast loading of story cards.
    """

    hero_image_url = serializers.SerializerMethodField(help_text=HERO_IMAGE_URL_HELP)

    class Meta:
        model = GeoStory
        fields = [
            "id",
            "title",
            "summary",
            "about_author",
            "hero_image_url",
            "hero_image_alt",
            "campaign",
            "created_at",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Story id."},
            "title": {"help_text": "Headline."},
            "summary": {"help_text": "Short introduction."},
            "about_author": {"help_text": "Public author transparency note."},
            "hero_image_alt": {"help_text": "Alternative text for the hero image."},
            "campaign": {"help_text": "Id of the campaign the story belongs to."},
            "created_at": {"help_text": "Creation time."},
        }

    def get_hero_image_url(self, obj) -> str | None:
        return _absolute_hero_image_url(obj, self.context.get("request"))


class GeoStoryResultPresentationSerializer(serializers.BaseSerializer):
    """One validated structured result embedded by an EditorJS story block."""

    def to_representation(self, presentation: GeoStoryResultPresentation) -> dict:
        from tosca_api.apps.geosimulations.serializers import SimulationOutputSerializer

        output = presentation.output
        owner = output.owner
        return {
            "id": str(presentation.pk),
            "caption": presentation.caption or output.title,
            "view": presentation.view,
            "source": {
                "type": "run" if output.run_id else "comparison",
                "id": str(owner.pk),
                "title": owner.title,
                "model": {"id": str(owner.model_id), "title": owner.model.title},
            },
            "output": SimulationOutputSerializer(output, context=self.context).data,
        }


class GeoStoryDetailSerializer(serializers.ModelSerializer):
    """
    Full GeoStory: content, scenes, shared map block and feature links.

    ``layers`` is deprecated: it lists the distinct layer/style pairs across
    all scenes for clients that predate scenes.
    """

    scenes = serializers.SerializerMethodField(
        help_text="Ordered map scenes: camera, catalog layers, render layers, legend and optional simulation."
    )
    map = serializers.SerializerMethodField(
        help_text=(
            "Sources, styles and sprites shared by every scene. Everything needed to draw the map is embedded; no "
            "catalog or GeoServer lookups are required."
        )
    )
    layers = serializers.SerializerMethodField(
        help_text=(
            "Deprecated. The distinct layer and style pairs across all scenes, for clients that predate scenes."
        ),
    )
    feature_links = serializers.SerializerMethodField(
        help_text="Outgoing links to other objects: ids and target types only."
    )
    hero_image_url = serializers.SerializerMethodField(help_text=HERO_IMAGE_URL_HELP)
    content = serializers.SerializerMethodField(
        help_text=(
            "Editor.js document. `mapScene` blocks anchor scenes; `simulationResult` blocks carry the expanded "
            "`presentation`. Inline image URLs are refreshed on every read."
        )
    )

    class Meta:
        model = GeoStory
        fields = [
            "id",
            "title",
            "summary",
            "about_author",
            "content",
            "hero_image_url",
            "hero_image_alt",
            "status",
            "campaign",
            "scenes",
            "map",
            "layers",
            "feature_links",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Story id."},
            "title": {"help_text": "Headline."},
            "summary": {"help_text": "Short introduction."},
            "about_author": {"help_text": "Public author transparency note."},
            "hero_image_alt": {"help_text": "Alternative text for the hero image."},
            "status": {"help_text": "Publication status: `draft`, `published` or `archived`."},
            "campaign": {"help_text": "Id of the campaign the story belongs to."},
            "created_at": {"help_text": "Creation time."},
            "updated_at": {"help_text": "Last update time."},
        }

    def get_hero_image_url(self, obj) -> str | None:
        return _absolute_hero_image_url(obj, self.context.get("request"))

    @extend_schema_field(_content_schema())
    def get_content(self, obj) -> dict:
        content = render_content_media_urls(obj.content, self.context.get("request"))
        presentations = {
            str(item.pk): item
            for item in obj.result_presentations.select_related(
                "output__asset",
                "story__campaign",
                "output__run__model",
                "output__comparison__model",
            )
            if item.is_shown_in_story
        }
        context = {"request": self.context.get("request"), "now": timezone.now()}
        for block in content.get("blocks", []):
            if block.get("type") != "simulationResult":
                continue
            data = block.get("data") or {}
            presentation = presentations.get(data.get("presentation_id"))
            data["presentation"] = (
                GeoStoryResultPresentationSerializer(presentation, context=context).data
                if presentation is not None
                else None
            )
            block["data"] = data
        return content

    @extend_schema_field(GeoStorySceneSerializer(many=True))
    def get_scenes(self, obj) -> list:
        # One timestamp per response, so every presigned URL reports the same expiry.
        context = {"request": self.context.get("request"), "now": timezone.now()}
        return GeoStorySceneSerializer(obj.scenes.all(), many=True, context=context).data

    @extend_schema_field(_map_schema())
    def get_map(self, obj) -> dict:
        """Sources, styles and sprites shared by every scene's ``render_layers``."""
        return build_story_map(request=self.context.get("request"), scenes=obj.scenes.all())

    @extend_schema_field(
        _inline(
            name="GeoStoryLegacyLayer",
            many=True,
            fields={
                "layer": SceneLayerSummarySerializer(help_text="Layer summary."),
                "style_assignment": GeoStoryStyleAssignmentSerializer(allow_null=True, help_text="Pinned style."),
                "display_order": serializers.IntegerField(help_text="Position in the list, from 0."),
            },
        )
    )
    def get_layers(self, obj) -> list:
        layers = []
        seen = set()
        for scene in obj.scenes.all():
            for scene_layer in visible_scene_layers(scene):
                key = (scene_layer.layer_id, scene_layer.style_assignment_id)
                if key in seen:
                    continue
                seen.add(key)
                layers.append(
                    {
                        "layer": LayerSummarySerializer(scene_layer.layer).data,
                        "style_assignment": _style_assignment_payload(
                            scene_layer.style_assignment
                        ),
                        "display_order": len(layers),
                    }
                )
        return layers

    @extend_schema_field(FeatureLinkSerializer(many=True))
    def get_feature_links(self, obj) -> list:
        """
        Return outgoing feature links (where this story is the source).
        """
        geostory_ct = ContentType.objects.get_for_model(GeoStory)
        links = FeatureLink.objects.filter(
            source_content_type=geostory_ct,
            source_object_id=obj.id,
        ).select_related("target_content_type")
        return FeatureLinkSerializer(links, many=True).data


class GeoStoryWriteSerializer(serializers.ModelSerializer):
    """
    Writable GeoStory fields. Map scenes are authored in the Django admin only and are not writable here;
    a `layers` field in a write payload is ignored.
    """

    class Meta:
        model = GeoStory
        fields = [
            "id",
            "title",
            "summary",
            "about_author",
            "content",
            "hero_image",
            "hero_image_alt",
            "status",
            "campaign",
            "author",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "author", "created_at", "updated_at"]
        extra_kwargs = {
            "id": {"help_text": "Story id."},
            "title": {"help_text": "Headline."},
            "summary": {"help_text": "Short introduction."},
            "about_author": {"help_text": "Public author transparency note."},
            "content": {
                "help_text": (
                    "Editor.js document. `mapScene` anchors must reference this story's scenes, each at most once; "
                    "each `simulationResult` block must reference a presentation of this story, once."
                )
            },
            "hero_image": {
                "help_text": "Hero image upload; send multipart form data. Requires `hero_image_alt`."
            },
            "hero_image_alt": {"help_text": "Alternative text; required whenever `hero_image` is set."},
            "status": {"help_text": "Publication status: `draft`, `published` or `archived`."},
            "campaign": {
                "help_text": (
                    "Id of the campaign the story belongs to. It must belong to the caller's organization "
                    "(exempt roles may use any); otherwise the request fails with 400 on this field."
                )
            },
            "author": {"help_text": "Id of the author; set to the caller on create."},
            "created_at": {"help_text": "Creation time."},
            "updated_at": {"help_text": "Last update time."},
        }

    def validate(self, attrs):
        """Invoke model clean() for DB-level validation."""
        campaign = attrs.get("campaign")
        if campaign is None and self.instance is not None:
            campaign = self.instance.campaign
        request = self.context.get("request")
        if request is not None:
            from tosca_api.apps.organizations.permissions import (
                validate_campaign_organization,
            )

            if not validate_campaign_organization(request, campaign):
                raise serializers.ValidationError(
                    {"campaign": "Campaign does not belong to your organization."}
                )

        # Route any incoming hero image upload through the hero tier of the
        # shared image policy before model-level checks run. Validation is
        # read-only — the underlying file bytes are not mutated.
        hero_image = attrs.get("hero_image")
        if hero_image is not None and hasattr(hero_image, "read"):
            try:
                validate_hero_image(hero_image)
            except DjangoValidationError as exc:
                detail = (
                    exc.message_dict
                    if hasattr(exc, "message_dict")
                    else {"hero_image": exc.messages}
                )
                raise serializers.ValidationError(
                    {"hero_image": detail.get("image", detail)}
                ) from exc

        if self.instance:
            instance = copy.copy(self.instance)
            for attr, value in attrs.items():
                setattr(instance, attr, value)
        else:
            instance = GeoStory(**attrs)

        try:
            instance.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["content"] = render_content_media_urls(instance.content, self.context.get("request"))
        return data
