"""OpenAPI documentation for the catalog API.

Documentation only. The views build their payloads by hand (see
``services/v1``); nothing here serializes a real response. The serializers
describe those payloads for drf-spectacular, and ``SpriteRouteSchema`` /
``StyleRouteSchema`` give each URL of a view shared by several routes its own
operation (id, summary, responses).
"""

from __future__ import annotations

import re

from drf_spectacular.openapi import AutoSchema
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse
from rest_framework import serializers

TAGS = ["catalog"]

ACCESS = (
    "Access: anonymous, no token needed. A valid Keycloak Bearer token widens what is listed "
    "(private workspaces and layers of the caller's organization; everything for a platform "
    "superadmin); an invalid token returns 401. "
    "Every response has `Vary: Authorization`; a response that shows a signed-in caller more than the "
    "public view is sent with `Cache-Control: private, no-store`. Read from the database; no call to the engine."
)
VISIBLE_LAYERS = (
    "A layer is listed only when it is published, its workspace is visible to the caller, and neither the "
    "layer, its store nor its workspace has sync state FAILED or STALE."
)

# --- Parameters -----------------------------------------------------------

PROVIDER_ID = OpenApiParameter(
    "provider_id",
    OpenApiTypes.UUID,
    OpenApiParameter.PATH,
    description=(
        "Id of an active geodata engine (the `id` returned by `GET /api/v1/catalog/providers`). "
        "An unknown or inactive engine returns 404 `Provider not found.`"
    ),
)
WORKSPACE_NAME = OpenApiParameter(
    "workspace_name",
    OpenApiTypes.STR,
    OpenApiParameter.PATH,
    description="Name of the workspace in the engine (not a UUID). It must be visible to the caller.",
)
LAYER_NAME = OpenApiParameter(
    "layer_name",
    OpenApiTypes.STR,
    OpenApiParameter.PATH,
    description="Name of the layer in the engine (not a UUID), unique within its workspace.",
)
GROUP_NAME = OpenApiParameter(
    "group_name",
    OpenApiTypes.STR,
    OpenApiParameter.PATH,
    description="Name of the layer group (not a UUID), unique within its workspace.",
)
STYLE_REF = OpenApiParameter(
    "style_ref",
    OpenApiTypes.STR,
    OpenApiParameter.PATH,
    description=(
        "Style id (UUID) or style name. A name resolves to the style of that name on this engine, "
        "preferring the default engine and then the most recently updated style."
    ),
)
SPRITE_ID = OpenApiParameter(
    "sprite_id", OpenApiTypes.UUID, OpenApiParameter.PATH, description="Id of a valid sprite of this engine."
)
CONTENT_HASH = OpenApiParameter(
    "content_hash",
    OpenApiTypes.STR,
    OpenApiParameter.PATH,
    description=(
        "Content hash of the current sprite revision (64 hex characters, as in the `sprites` entries "
        "of a layer group and in the `sprite` URL of a style). An outdated hash returns 404."
    ),
)
LEGEND_VERSION = OpenApiParameter(
    "v",
    OpenApiTypes.STR,
    OpenApiParameter.QUERY,
    required=False,
    description="Legend content hash. Cache buster only; the server ignores it.",
)


def header(name: str, description: str, codes: list[int]) -> OpenApiParameter:
    return OpenApiParameter(
        name, OpenApiTypes.STR, OpenApiParameter.HEADER, response=codes, description=description
    )


# --- Documentation-only serializers ---------------------------------------


class CatalogErrorSchema(serializers.Serializer):
    detail = serializers.CharField(help_text="Reason, for example `Layer not found.`")


class ProviderSchema(serializers.Serializer):
    id = serializers.UUIDField(help_text="Engine id; the value for `{provider_id}` in every other catalog path.")
    name = serializers.CharField(help_text="Display name of the engine.")
    base_url = serializers.CharField(
        help_text=(
            "Public URL of the engine, for WMS, WMTS and other map service requests. "
            "Never the internal connection URL. Map tiles and features are requested from here, not from TOSCA."
        )
    )


class HrefNameSchema(serializers.Serializer):
    name = serializers.CharField(help_text="Name in the engine.")
    href = serializers.URLField(help_text="Absolute URL of the next catalog endpoint for this item.")


class WorkspaceListInnerSchema(serializers.Serializer):
    workspace = HrefNameSchema(many=True, help_text="Visible workspaces. `href` is the workspace's layer list.")


class WorkspaceListSchema(serializers.Serializer):
    workspaces = WorkspaceListInnerSchema()


class LayerListInnerSchema(serializers.Serializer):
    layer = HrefNameSchema(many=True, help_text="Visible layers. `href` is the layer info URL.")


class GroupSummarySchema(serializers.Serializer):
    id = serializers.UUIDField(help_text="Layer group id.")
    name = serializers.CharField(help_text="Group name, unique within its workspace.")
    title = serializers.CharField(help_text="Display title; the name when no title is set.")
    description = serializers.CharField(allow_blank=True, help_text="Plain-text description.")
    description_content = serializers.JSONField(help_text="Description as an Editor.js document (`{blocks: [...]}`).")
    composition = serializers.ChoiceField(
        choices=["RASTER", "VECTOR", "MIXED"], help_text="Data types of the members."
    )
    member_count = serializers.IntegerField(help_text="Number of members.")
    has_legend = serializers.BooleanField(help_text="True when the group has an uploaded legend image.")
    legend_stale = serializers.BooleanField(help_text="True when the legend no longer matches the current members.")
    warnings = serializers.ListField(
        child=serializers.CharField(), help_text="Non-blocking publishing warnings, for example member ordering."
    )
    href = serializers.URLField(help_text="Absolute URL of the group detail.")


class GroupListInnerSchema(serializers.Serializer):
    group = GroupSummarySchema(many=True)


class LayerListSchema(serializers.Serializer):
    layers = LayerListInnerSchema()
    groups = GroupListInnerSchema(
        required=False, help_text="Present only when at least one layer group is visible to the caller."
    )


class DefaultStyleSchema(serializers.Serializer):
    name = serializers.CharField(help_text="Style name.")
    href = serializers.URLField(help_text="Absolute URL of the style endpoint.")
    assignmentId = serializers.UUIDField(
        allow_null=True,
        help_text="Id of the active default style assignment; null when the layer has none (name and href then come from the engine).",
    )
    styleLayerIds = serializers.ListField(
        child=serializers.CharField(), help_text="Rule ids of the style that this layer uses."
    )
    format = serializers.CharField(allow_null=True, help_text="Style format, `mbstyle` or `sld`; null without an assignment.")


# The payload key is literally "@class", which is not a Python identifier.
LayerResourceRefSchema = type(
    "LayerResourceRefSchema",
    (serializers.Serializer,),
    {
        "@class": serializers.ChoiceField(
            choices=["featureType", "coverage"], help_text="`coverage` for rasters, `featureType` for vectors."
        ),
        "name": serializers.CharField(),
        "href": serializers.URLField(help_text="Absolute URL of the layer resource detail."),
    },
)


class LayerInfoInnerSchema(serializers.Serializer):
    name = serializers.CharField(help_text="Layer name.")
    type = serializers.ChoiceField(choices=["RASTER", "VECTOR"], help_text="`RASTER` for GeoTIFF stores, otherwise `VECTOR`.")
    defaultStyle = DefaultStyleSchema()
    styles = serializers.JSONField(
        required=False,
        help_text="Additional styles; copied from the engine when it is reachable, otherwise absent.",
    )
    resource = LayerResourceRefSchema()
    attribution = serializers.JSONField(help_text="`{logoWidth, logoHeight}`; copied from the engine when reachable.")
    dateCreated = serializers.DateTimeField(help_text="UTC, ISO 8601.")
    dateModified = serializers.DateTimeField(help_text="UTC, ISO 8601.")


class LayerInfoSchema(serializers.Serializer):
    layer = LayerInfoInnerSchema()


class BoundingBoxSchema(serializers.Serializer):
    minx = serializers.FloatField()
    maxx = serializers.FloatField()
    miny = serializers.FloatField()
    maxy = serializers.FloatField()
    crs = serializers.CharField(help_text="For example `EPSG:4326`.")


class NamedHrefSchema(serializers.Serializer):
    name = serializers.CharField()
    href = serializers.CharField(allow_blank=True)


StoreRefSchema = type(
    "StoreRefSchema",
    (serializers.Serializer,),
    {
        "@class": serializers.ChoiceField(
            choices=["dataStore", "coverageStore"], help_text="`dataStore` for vectors, `coverageStore` for rasters."
        ),
        "name": serializers.CharField(help_text="Store name."),
        "href": serializers.CharField(allow_blank=True),
    },
)


class ResourceBodySchema(serializers.Serializer):
    """Fields TOSCA always sets; the engine's own attributes pass through unchanged next to them."""

    name = serializers.CharField(help_text="Layer name.")
    nativeName = serializers.CharField(help_text="Table name.")
    namespace = NamedHrefSchema(help_text="`name` is the workspace name.")
    title = serializers.CharField(help_text="Layer title; the name when no title is set.")
    abstract = serializers.CharField(required=False, help_text="Plain description. Vector layers only.")
    description = serializers.CharField(required=False, help_text="Plain description. Raster layers only.")
    description_content = serializers.JSONField(help_text="Description as an Editor.js document.")
    nativeCRS = serializers.CharField(help_text="`EPSG:<srid>` unless the engine reports another value.")
    srs = serializers.CharField(help_text="`EPSG:<srid>` unless the engine reports another value.")
    nativeBoundingBox = BoundingBoxSchema(help_text="All zeros when the engine could not be reached.")
    latLonBoundingBox = BoundingBoxSchema(help_text="All zeros when the engine could not be reached.")
    store = StoreRefSchema()
    attributes = serializers.JSONField(
        required=False, help_text="Vector layers only: `{attribute: [...]}`, the attribute list."
    )


class LayerResourceSchema(serializers.Serializer):
    featureType = ResourceBodySchema(required=False, help_text="Present for vector layers.")
    coverage = ResourceBodySchema(required=False, help_text="Present for raster layers.")


class ProviderRefSchema(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    base_url = serializers.CharField(help_text="Public URL of the engine; map tiles are requested from here.")


class WorkspaceRefSchema(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()


class GroupLegendSchema(serializers.Serializer):
    url = serializers.URLField(help_text="Legend image URL, ending in `?v=<content_hash>`.")
    content_hash = serializers.CharField(help_text="Hash of the legend image.")
    stale = serializers.BooleanField(help_text="True when the legend no longer matches the current members.")


class MemberStyleAssignmentSchema(serializers.Serializer):
    id = serializers.UUIDField()
    style_id = serializers.UUIDField()
    style_layer_ids = serializers.ListField(child=serializers.CharField(), help_text="Style rule ids of the assignment.")


class GroupMemberSchema(serializers.Serializer):
    id = serializers.UUIDField(help_text="Member id.")
    layer_id = serializers.UUIDField()
    name = serializers.CharField(help_text="Layer name.")
    title = serializers.CharField(help_text="Display title of the member in the group.")
    layer_title = serializers.CharField(help_text="Title of the layer itself.")
    source_alias = serializers.CharField(help_text="Author-chosen alias that names the member's source.")
    source_key = serializers.CharField(
        help_text="Key into `sources`. Repeated render passes of one vector layer share one source."
    )
    order = serializers.IntegerField(help_text="Position in the group, drawn bottom to top.")
    data_type = serializers.ChoiceField(choices=["RASTER", "VECTOR"])
    geometry_type = serializers.CharField(help_text="Geometry type of the layer.")
    style_assignment = MemberStyleAssignmentSchema(help_text="The style pinned to this member.")
    render_layer_ids = serializers.JSONField(help_text="Ids of the MapLibre layers rendered for this member.")
    effective_style_layer_ids = serializers.ListField(
        child=serializers.CharField(), help_text="Style rule ids actually used for this member."
    )
    resource_href = serializers.URLField(help_text="Absolute URL of the layer resource detail.")


class GroupStyleEntrySchema(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    title = serializers.CharField()
    format = serializers.ChoiceField(choices=["mbstyle", "sld"])
    content_hash = serializers.CharField()
    sprite_id = serializers.UUIDField(allow_null=True)
    href = serializers.URLField(help_text="Absolute URL of the style endpoint.")


class GroupSpriteEntrySchema(serializers.Serializer):
    id = serializers.UUIDField()
    url = serializers.URLField(
        help_text="Hashed sprite URL without extension. Pass it to MapLibre as `sprite`; it appends `.json`, `.png` or `@2x.*`."
    )
    content_hash = serializers.CharField()


class GroupDetailInnerSchema(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    title = serializers.CharField(help_text="Display title; the name when no title is set.")
    description = serializers.CharField(allow_blank=True)
    description_content = serializers.JSONField(help_text="Editor.js document.")
    composition = serializers.ChoiceField(choices=["RASTER", "VECTOR", "MIXED"], help_text="Data types of the members.")
    legend = GroupLegendSchema(allow_null=True, help_text="Null when the group has no legend.")
    warnings = serializers.ListField(
        child=serializers.CharField(), help_text="Non-blocking ordering warnings, for example a raster member above other members."
    )
    workspace = WorkspaceRefSchema()
    provider = ProviderRefSchema()
    members = GroupMemberSchema(many=True, help_text="Members in draw order.")
    sources = serializers.DictField(
        child=serializers.JSONField(),
        help_text=(
            "MapLibre sources by `source_key`. Vector: `{type: 'vector', tiles, bounds?}` (WMTS vector tiles from the engine, "
            "for MBStyle styled vector layers; `bounds` is the WGS84 extent when known). Raster: "
            "`{type: 'raster', tiles, tileSize}` (tiled WMS from the engine, for rasters and SLD styled layers)."
        ),
    )
    layers = serializers.ListField(
        child=serializers.DictField(child=serializers.JSONField()),
        help_text=(
            "MapLibre render layers in draw order. Raster layers have id `member-<member_id>`. Vector layers are copies of the "
            "selected style rules with `source` and `source-layer` set. Each has `metadata` with `tosca:member-id` and `tosca:style-id`."
        ),
    )
    styles = serializers.DictField(child=GroupStyleEntrySchema(), help_text="Styles used by the members, by style id.")
    sprites = serializers.DictField(child=GroupSpriteEntrySchema(), help_text="Sprites used by the styles, by sprite id.")


class GroupDetailSchema(serializers.Serializer):
    group = GroupDetailInnerSchema()


class StyleProviderSchema(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    engine_type = serializers.CharField(help_text="Engine type, for example `geoserver`.")


class StyleSummarySchema(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField(help_text="Style name.")
    qualified_name = serializers.CharField(help_text="Name including the workspace for workspace styles.")
    title = serializers.CharField(allow_blank=True)
    description = serializers.CharField(allow_blank=True)
    format = serializers.ChoiceField(choices=["mbstyle", "sld"], help_text="Content type: MBStyle JSON or SLD XML.")
    scope = serializers.ChoiceField(choices=["global", "workspace"])
    provider = StyleProviderSchema()
    workspace = WorkspaceRefSchema(allow_null=True, help_text="Null for global styles.")
    validation_state = serializers.CharField(help_text="`UNKNOWN`, `VALID` or `INVALID`. Only valid styles are listed.")
    remote_state = serializers.CharField(
        help_text="Sync state on the engine: `LOCAL_ONLY`, `SYNCED`, `FAILED`, `UNSUPPORTED` or `DELETED`."
    )
    content_hash = serializers.CharField(help_text="SHA-256 of the style content.")
    sprite_asset_id = serializers.UUIDField(allow_null=True, help_text="Sprite used by the style, or null.")


class MbStyleSchema(serializers.Serializer):
    """MapLibre style document; the schema lists only what TOSCA adds."""

    sprite = serializers.URLField(
        required=False, help_text="Present when the style has a sprite: absolute URL of the hashed sprite stem, without extension."
    )


# --- Examples -------------------------------------------------------------

_ENGINE = "3f7c0e2a-5b1d-4c8e-9a47-2d6f81b0c3e5"
_BASE = f"https://tosca.example/api/v1/catalog/providers/{_ENGINE}"

GROUP_EXAMPLE = OpenApiExample(
    "Layer group with one vector member",
    response_only=True,
    value={
        "group": {
            "id": "1b6a4c2e-8d3f-4e75-a1b9-0c5d7e9f2a31",
            "name": "mobility",
            "title": "Mobility",
            "description": "",
            "description_content": {"blocks": []},
            "composition": "VECTOR",
            "legend": {"url": f"{_BASE}/workspaces/city/groups/mobility/legend?v=ab12", "content_hash": "ab12", "stale": False},
            "warnings": [],
            "workspace": {"id": "7a2d9c40-1e5b-4f63-8b0a-9d4c6e1f3a52", "name": "city"},
            "provider": {"id": _ENGINE, "name": "Main GeoServer", "base_url": "https://geoserver.tosca.example/geoserver"},
            "members": [
                {
                    "id": "c93e5a17-6b2d-4d08-a3f4-1e7b9c0d2a64",
                    "layer_id": "5d1f8b36-2a4c-4e97-b6d0-3c8a1f9e7b25",
                    "name": "public_roads",
                    "title": "Roads",
                    "layer_title": "Public roads",
                    "source_alias": "roads",
                    "source_key": "roads",
                    "order": 0,
                    "data_type": "VECTOR",
                    "geometry_type": "LINESTRING",
                    "style_assignment": {
                        "id": "c2a4e8d1-7f3b-4a96-8c15-0b9d6e2f4a73",
                        "style_id": "8d1e3f5a-9c2b-4d74-a0e6-5b7c1d8f2a39",
                        "style_layer_ids": [],
                    },
                    "render_layer_ids": ["roads-line"],
                    "effective_style_layer_ids": ["roads-line"],
                    "resource_href": f"{_BASE}/workspaces/city/resources/public_roads",
                }
            ],
            "sources": {
                "roads": {
                    "type": "vector",
                    "tiles": [
                        "https://geoserver.tosca.example/geoserver/gwc/service/wmts?REQUEST=GetTile&SERVICE=WMTS&VERSION=1.0.0"
                        "&LAYER=city%3Apublic_roads&STYLE=&TILEMATRIX=EPSG%3A900913%3A{z}&TILEMATRIXSET=EPSG%3A900913"
                        "&TILECOL={x}&TILEROW={y}&FORMAT=application%2Fvnd.mapbox-vector-tile"
                    ],
                    "bounds": [13.0, 52.3, 13.8, 52.7],
                }
            },
            "layers": [
                {
                    "id": "roads-line",
                    "type": "line",
                    "source": "roads",
                    "source-layer": "public_roads",
                    "metadata": {
                        "tosca:member-id": "c93e5a17-6b2d-4d08-a3f4-1e7b9c0d2a64",
                        "tosca:style-id": "8d1e3f5a-9c2b-4d74-a0e6-5b7c1d8f2a39",
                    },
                }
            ],
            "styles": {
                "8d1e3f5a-9c2b-4d74-a0e6-5b7c1d8f2a39": {
                    "id": "8d1e3f5a-9c2b-4d74-a0e6-5b7c1d8f2a39",
                    "name": "roads",
                    "title": "Roads",
                    "format": "mbstyle",
                    "content_hash": "e3b0c442",
                    "sprite_id": None,
                    "href": f"{_BASE}/styles/8d1e3f5a-9c2b-4d74-a0e6-5b7c1d8f2a39",
                }
            },
            "sprites": {},
        }
    },
)

LAYER_INFO_EXAMPLE = OpenApiExample(
    "Vector layer",
    response_only=True,
    value={
        "layer": {
            "name": "public_roads",
            "type": "VECTOR",
            "defaultStyle": {
                "name": "roads",
                "href": f"{_BASE}/styles/8d1e3f5a-9c2b-4d74-a0e6-5b7c1d8f2a39",
                "assignmentId": "c2a4e8d1-7f3b-4a96-8c15-0b9d6e2f4a73",
                "styleLayerIds": [],
                "format": "mbstyle",
            },
            "resource": {
                "@class": "featureType",
                "name": "public_roads",
                "href": f"{_BASE}/workspaces/city/resources/public_roads",
            },
            "attribution": {"logoWidth": 0, "logoHeight": 0},
            "dateCreated": "2026-04-30T10:30:00Z",
            "dateModified": "2026-05-02T08:00:00Z",
        }
    },
)


# --- Schema classes for views that serve several routes -------------------


class _RouteSchema(AutoSchema):
    """Per-route operation docs. Subclasses return the extend_schema-style kwargs of ``self.path``."""

    def route(self) -> dict:
        raise NotImplementedError

    def get_operation_id(self):
        return self.route()["operation_id"]

    def get_summary(self):
        return self.route()["summary"]

    def get_description(self):
        return self.route()["description"]

    def get_tags(self):
        return TAGS

    def get_override_parameters(self):
        return self.route()["parameters"]

    def get_response_serializers(self):
        return self.route()["responses"]

    def get_examples(self):
        return self.route().get("examples", [])


class StyleRouteSchema(_RouteSchema):
    def route(self):
        if self.path.endswith("{style_ref}"):
            return {
                "operation_id": "catalog_provider_style_retrieve",
                "summary": "Get a style",
                "description": (
                    ACCESS
                    + " Styles are visible when they are global, in a public workspace, or in a workspace of the caller's "
                    "organization; only valid styles are served. The body depends on the style format: `mbstyle` returns a "
                    "JSON style document (with `sprite` set to the hashed sprite stem URL when the style has a sprite); `sld` "
                    "returns XML as `application/vnd.ogc.sld+xml`. A request for an SLD style whose `Accept` header names "
                    "`application/json` but neither XML nor `*/*` returns 406."
                ),
                "parameters": [PROVIDER_ID, STYLE_REF],
                "responses": {
                    (200, "application/json"): OpenApiResponse(MbStyleSchema, description="MBStyle JSON style document."),
                    (200, "application/vnd.ogc.sld+xml"): OpenApiResponse(OpenApiTypes.STR, description="SLD style document."),
                    401: OpenApiResponse(CatalogErrorSchema, description="Invalid or expired Bearer token."),
                    404: OpenApiResponse(CatalogErrorSchema, description="`Provider not found.` or `Style not found.`"),
                    406: OpenApiResponse(CatalogErrorSchema, description="`SLD styles are not available as JSON.`"),
                },
            }
        return {
            "operation_id": "catalog_provider_style_list",
            "summary": "List styles of an engine",
            "description": (
                ACCESS
                + " Lists valid styles of the engine that are global, in a public workspace, or in a workspace of the "
                "caller's organization. Not paginated."
            ),
            "parameters": [PROVIDER_ID],
            "responses": {
                200: OpenApiResponse(StyleSummarySchema(many=True), description="Style summaries."),
                401: OpenApiResponse(CatalogErrorSchema, description="Invalid or expired Bearer token."),
                404: OpenApiResponse(CatalogErrorSchema, description="`Provider not found.`"),
            },
        }


class SpriteRouteSchema(_RouteSchema):
    """Eight asset routes: {1x, 2x} x {json, png} x {unhashed redirect, hashed asset}."""

    def route(self):
        path = self.path
        if re.search(r"/sprites/\{sprite_id\}(/\{content_hash\})?$", path):
            hashed = "{content_hash}" in path
            return {
                "operation_id": "catalog_provider_sprite_stem_retrieve" + ("_hashed" if hashed else ""),
                "summary": "Sprite URL stem (always 404)",
                "description": (
                    "Not a resource: this extensionless URL is what MapLibre receives as `sprite`, and it appends "
                    "`.json`, `.png`, `@2x.json` or `@2x.png`. Requesting the stem itself returns 404 "
                    "`Append .json or .png to the sprite URL.`"
                ),
                "parameters": [PROVIDER_ID, SPRITE_ID] + ([CONTENT_HASH] if hashed else []),
                "responses": {404: OpenApiResponse(CatalogErrorSchema, description="`Append .json or .png to the sprite URL.`")},
            }
        hashed = "{content_hash}" in path
        ratio = "2x" if "@2x" in path else "1x"
        is_json = path.endswith(".json")
        kind = "index" if is_json else "image"
        media = "application/json" if is_json else "image/png"
        op = f"catalog_provider_sprite_{'json' if is_json else 'png'}_{ratio}" + ("_hashed" if hashed else "_redirect")
        common = (
            "Sprites are served for valid sprites of active engines. "
            "MapLibre sprite sheet; a sprite is addressed by stem URL (see the sprite stem) plus extension."
        )
        if not hashed:
            return {
                "operation_id": op,
                "summary": f"Redirect to the current sprite {kind} ({ratio})",
                "description": (
                    f"Access: anonymous. {common} Answers 302 with `Location` set to the hashed route of the current "
                    f"revision and `Cache-Control: no-cache`; follow it to get the {kind}. "
                    "Clients normally never call this route: styles and layer groups already carry the hashed stem."
                ),
                "parameters": [PROVIDER_ID, SPRITE_ID, header("Location", "Hashed route of the current revision.", [302])],
                "responses": {
                    302: OpenApiResponse(description="Redirect to the hashed route of the current sprite revision."),
                    404: OpenApiResponse(CatalogErrorSchema, description="`Sprite not found.` (unknown, invalid, or of another engine)"),
                },
            }
        body = OpenApiTypes.OBJECT if is_json else OpenApiTypes.BINARY
        fallback = " The 2x route returns the 1x asset when the sprite has no 2x image." if ratio == "2x" else ""
        return {
            "operation_id": op,
            "summary": f"Get a sprite {kind} ({ratio}, hashed)",
            "description": (
                f"Access: anonymous. {common} Returns the {'MapLibre sprite index' if is_json else 'sprite sheet image'} "
                f"with `ETag` set to the content hash and `Cache-Control: public, max-age=31536000, immutable`; the URL "
                f"changes when the sprite changes, so clients may cache it forever. An outdated hash returns 404.{fallback}"
            ),
            "parameters": [
                PROVIDER_ID,
                SPRITE_ID,
                CONTENT_HASH,
                header("ETag", "Quoted sprite content hash.", [200]),
                header("Cache-Control", "`public, max-age=31536000, immutable`", [200]),
            ],
            "responses": {
                (200, media): OpenApiResponse(body, description="Sprite index (MapLibre format)." if is_json else "Sprite sheet PNG."),
                404: OpenApiResponse(
                    CatalogErrorSchema,
                    description="`Sprite not found.`, `Sprite revision not found.` or `Sprite image not found.`",
                ),
            },
        }
