from django.db.models import Prefetch, Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import permissions, viewsets
from rest_framework.pagination import CursorPagination
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser

from tosca_api.apps.organizations.permissions import (
    CampaignScopedPermission,
    get_request_org_context,
)

from .models import GeoStory, GeoStorySceneLayer
from .serializers import (
    GeoStoryDetailSerializer,
    GeoStoryListSerializer,
    GeoStoryWriteSerializer,
)


class GeoStoryCursorPagination(CursorPagination):
    """Cursor pagination for GeoStory list."""

    page_size = 20
    ordering = "-created_at"


STORY_ID = "4a7b90a6-31bd-4b84-9bc0-9a94d61b4d15"
CAMPAIGN_ID = "b0c2d2d5-cd1d-49db-8f4d-a56e37798e80"
SCENE_ID = "01a116c0-9106-74eb-848d-08ffc801ac7f"
LAYER_ID = "01a000f4-9348-7723-99c1-34505ba1049c"
STYLE_ID = "019ff030-61af-7256-9bd9-9698b8c40d55"
SCENE_LAYER_ID = "01a116c0-910f-76c4-9ebe-8183b676143b"
PROVIDER_ID = "01a00000-0000-7000-8000-000000000001"
SOURCE_KEY = f"vector-{LAYER_ID}"

_STORY_PARAMETER = OpenApiParameter(
    "id",
    OpenApiTypes.UUID,
    OpenApiParameter.PATH,
    description="Story id.",
)
_CURSOR_PARAMETER = OpenApiParameter(
    "cursor",
    OpenApiTypes.STR,
    OpenApiParameter.QUERY,
    description="Opaque cursor from `next` or `previous` of a previous page. Pages hold 20 stories, newest first.",
)
_CAMPAIGN_PARAMETER = OpenApiParameter(
    "campaign_id",
    OpenApiTypes.UUID,
    OpenApiParameter.QUERY,
    description="Only stories of this campaign. Applied on top of the visibility rules.",
)

_WRITE_BODY = {
    "title": "Waterfront adaptation",
    "summary": "A story about planned public-space changes.",
    "about_author": "Urban planner living in Altona.",
    "content": {
        "blocks": [
            {"type": "paragraph", "data": {"text": "The waterfront changes in three steps."}},
            {"type": "mapScene", "data": {"scene_id": SCENE_ID}},
        ]
    },
    "hero_image_alt": "A waterfront promenade with new tree planting.",
    "status": "draft",
    "campaign": CAMPAIGN_ID,
}
_WRITE_RESPONSE = {
    "id": STORY_ID,
    **_WRITE_BODY,
    "hero_image": None,
    "author": 42,
    "created_at": "2026-04-30T10:30:00Z",
    "updated_at": "2026-04-30T10:30:00Z",
}

_DETAIL_EXAMPLE = {
    "id": STORY_ID,
    "title": "Waterfront adaptation",
    "summary": "A story about planned public-space changes.",
    "about_author": "Urban planner living in Altona.",
    "content": {
        "blocks": [
            {"type": "mapScene", "data": {"scene_id": SCENE_ID}},
            {"type": "paragraph", "data": {"text": "The waterfront changes in three steps."}},
        ]
    },
    "hero_image_url": "https://tosca.example/media/geostories/story/hero/image.jpg",
    "hero_image_alt": "A waterfront promenade with new tree planting.",
    "status": "published",
    "campaign": CAMPAIGN_ID,
    "scenes": [
        {
            "id": SCENE_ID,
            "order": 0,
            "title": "Overview",
            "caption": "",
            "camera": {
                "center": [10.03086, 53.56882],
                "zoom": 13.4,
                "bearing": -20.0,
                "pitch": 45.0,
                "bounds": [9.9, 53.5, 10.1, 53.6],
            },
            "transition": {"type": "fly", "duration_ms": 1500},
            "layers": [
                {
                    "id": SCENE_LAYER_ID,
                    "layer": {
                        "id": LAYER_ID,
                        "name": "StatGebiet",
                        "workspace": {"id": "01a00000-0000-7000-8000-000000000002", "name": "Adipositas"},
                        "geometry_type": "MultiPolygon",
                        "srid": 4326,
                        "bounds": [9.727, 53.394, 10.334, 53.743],
                        "published_url": None,
                        "is_public": True,
                        "publishing_state": "published",
                        "sync_state": "in_sync",
                        "provider": {
                            "id": PROVIDER_ID,
                            "name": "Main GeoServer",
                            "base_url": "https://geoserver.tosca.example/geoserver",
                        },
                    },
                    "style_assignment": {
                        "id": "01a00000-0000-7000-8000-000000000003",
                        "style_id": STYLE_ID,
                        "name": "index-class",
                        "qualified_name": "Adipositas:index-class",
                        "role": "default",
                        "format": "mbstyle",
                        "style_layer_ids": ["index-class-low"],
                    },
                    "render_layer_ids": ["index-class-low"],
                    "source_key": SOURCE_KEY,
                    "display_order": 0,
                    "opacity": 1.0,
                    "features": {"mode": "all", "attribute": None, "ids": []},
                }
            ],
            "render_layers": [
                {
                    "id": f"scene-layer-{SCENE_LAYER_ID}/index-class-low",
                    "type": "fill",
                    "source": SOURCE_KEY,
                    "source-layer": "StatGebiet",
                    "filter": ["==", ["get", "Indexklass"], 1],
                    "paint": {"fill-color": "#E6537A", "fill-opacity": 1},
                    "metadata": {
                        "tosca:member-id": SCENE_LAYER_ID,
                        "tosca:scene-layer-id": SCENE_LAYER_ID,
                        "tosca:layer-id": LAYER_ID,
                        "tosca:style-id": STYLE_ID,
                    },
                }
            ],
            "legend": [
                {
                    "scene_layer_id": SCENE_LAYER_ID,
                    "layer_id": LAYER_ID,
                    "title": "StatGebiet",
                    "data_type": "VECTOR",
                    "rendering": "vector-tiles",
                    "style": {"id": STYLE_ID, "title": "index-class"},
                    "graphic_url": "https://geoserver.tosca.example/geoserver/wms?SERVICE=WMS&REQUEST=GetLegendGraphic&LAYER=Adipositas%3AStatGebiet",
                }
            ],
            "simulation": None,
        }
    ],
    "map": {
        "sources": {
            SOURCE_KEY: {
                "type": "vector",
                "tiles": ["https://geoserver.tosca.example/geoserver/gwc/service/wmts?REQUEST=GetTile&LAYER=Adipositas%3AStatGebiet&TILEMATRIX=EPSG:900913:{z}&TILECOL={x}&TILEROW={y}"],
                "bounds": [9.727, 53.394, 10.334, 53.743],
            }
        },
        "styles": {
            STYLE_ID: {
                "id": STYLE_ID,
                "name": "index-class",
                "title": "index-class",
                "format": "mbstyle",
                "content_hash": "3f2a9c",
                "sprite_id": None,
                "href": f"https://tosca.example/api/v1/catalog/providers/{PROVIDER_ID}/styles/{STYLE_ID}",
            }
        },
        "sprites": {},
    },
    "layers": [],
    "feature_links": [
        {
            "id": "01a00000-0000-7000-8000-000000000004",
            "target_content_type": 31,
            "target_object_id": "01a00000-0000-7000-8000-000000000005",
            "target_type": "event",
            "link_type": "related",
        }
    ],
    "created_at": "2026-04-30T10:30:00Z",
    "updated_at": "2026-10-08T09:12:00Z",
}

_LIST_EXAMPLE = {
    "id": STORY_ID,
    "title": "Waterfront adaptation",
    "summary": "A story about planned public-space changes.",
    "about_author": "Urban planner living in Altona.",
    "hero_image_url": "https://tosca.example/media/geostories/story/hero/image.jpg",
    "hero_image_alt": "A waterfront promenade with new tree planting.",
    "campaign": CAMPAIGN_ID,
    "created_at": "2026-04-30T10:30:00Z",
}

_VISIBILITY = (
    "Visibility: anonymous callers and callers without an organization see published stories of public campaigns. "
    "Authenticated callers also see every story of their own organization's campaigns, whatever its status. "
    "Platform-exempt roles (superadmin) see all stories. A GeoStory has no visibility field of its own; a "
    "private campaign keeps its stories private. Stories outside the caller's visibility answer 404."
)
_WRITE_ACCESS = (
    "Requires an authenticated user with the Django model permission for the action, derived from the caller's "
    "role in the story's organization, and a role in the organization that owns the story's campaign. A "
    "`campaign` outside the caller's organization fails with 400 on that field (exempt roles may use any). "
    "Send JSON, or multipart form data when uploading `hero_image`. Scenes are not writable here."
)
_ERRORS_WRITE = {
    400: OpenApiResponse(description="Invalid payload; field errors keyed by field name, for example `campaign`, `hero_image_alt` or `content`."),
    401: OpenApiResponse(description="Missing or invalid credentials."),
    403: OpenApiResponse(description="The caller lacks the model permission or an organization role."),
}


@extend_schema_view(
    list=extend_schema(
        tags=["geostories"],
        summary="List GeoStories",
        description=(
            "Slim story cards, newest first, with cursor pagination (20 per page). Anonymous access is allowed. "
            + _VISIBILITY
        ),
        parameters=[_CAMPAIGN_PARAMETER, _CURSOR_PARAMETER],
        responses={200: GeoStoryListSerializer},
        examples=[OpenApiExample("GeoStory card", value=_LIST_EXAMPLE, response_only=True)],
    ),
    retrieve=extend_schema(
        tags=["geostories"],
        summary="Retrieve a GeoStory",
        description=(
            "Full story: Editor.js content, ordered scenes, the shared `map` block and feature links. Anonymous "
            "access is allowed. Everything needed to draw the map is embedded; no catalog or GeoServer lookups are "
            "needed. Layers that are no longer public or published are omitted from scenes and map. Media URLs are "
            "presigned and short-lived in S3 mode; fetch the story again when one answers 403. "
            + _VISIBILITY
        ),
        parameters=[_STORY_PARAMETER],
        responses={
            200: GeoStoryDetailSerializer,
            404: OpenApiResponse(description="Unknown story, or a story outside the caller's visibility."),
        },
        examples=[OpenApiExample("GeoStory detail", value=_DETAIL_EXAMPLE, response_only=True)],
    ),
    create=extend_schema(
        tags=["geostories"],
        summary="Create a GeoStory",
        description="Creates a story; the author is the caller. " + _WRITE_ACCESS,
        request=GeoStoryWriteSerializer,
        responses={201: OpenApiResponse(response=GeoStoryWriteSerializer), **_ERRORS_WRITE},
        examples=[
            OpenApiExample("New draft story", value=_WRITE_BODY, request_only=True),
            OpenApiExample("Created story", value=_WRITE_RESPONSE, response_only=True, status_codes=["201"]),
        ],
    ),
    update=extend_schema(
        tags=["geostories"],
        summary="Replace a GeoStory",
        description="Replaces the writable fields of a story. " + _WRITE_ACCESS,
        parameters=[_STORY_PARAMETER],
        request=GeoStoryWriteSerializer,
        responses={
            200: OpenApiResponse(response=GeoStoryWriteSerializer),
            **_ERRORS_WRITE,
            404: OpenApiResponse(description="Unknown story, or a story outside the caller's visibility."),
        },
        examples=[
            OpenApiExample("Replacement story", value=_WRITE_BODY, request_only=True),
            OpenApiExample("Updated story", value=_WRITE_RESPONSE, response_only=True, status_codes=["200"]),
        ],
    ),
    partial_update=extend_schema(
        tags=["geostories"],
        summary="Update a GeoStory",
        description="Changes the fields sent and leaves the others. " + _WRITE_ACCESS,
        parameters=[_STORY_PARAMETER],
        request=GeoStoryWriteSerializer,
        responses={
            200: OpenApiResponse(response=GeoStoryWriteSerializer),
            **_ERRORS_WRITE,
            404: OpenApiResponse(description="Unknown story, or a story outside the caller's visibility."),
        },
        examples=[
            OpenApiExample("Publish a story", value={"status": "published"}, request_only=True),
            OpenApiExample("Updated story", value={**_WRITE_RESPONSE, "status": "published"}, response_only=True, status_codes=["200"]),
        ],
    ),
    destroy=extend_schema(
        tags=["geostories"],
        summary="Delete a GeoStory",
        description="Deletes a story with its scenes. Requires the delete model permission and an organization role, as for writes.",
        parameters=[_STORY_PARAMETER],
        responses={
            204: OpenApiResponse(description="Deleted."),
            401: OpenApiResponse(description="Missing or invalid credentials."),
            403: OpenApiResponse(description="The caller lacks the model permission or an organization role."),
            404: OpenApiResponse(description="Unknown story, or a story outside the caller's visibility."),
        },
    ),
)
class GeoStoryViewSet(viewsets.ModelViewSet):
    """
    API endpoint for GeoStory operations.

    - **List**: Returns published stories with slim payload.
    - **Retrieve**: Returns full story with nested context, layers, links.
    - **Create/Update/Delete**: Requires authentication.

    Supports filtering by `campaign_id` query parameter.
    """

    queryset = GeoStory.objects.all()
    permission_classes = [permissions.DjangoModelPermissionsOrAnonReadOnly, CampaignScopedPermission]
    pagination_class = GeoStoryCursorPagination
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_serializer_class(self):
        """
        Return appropriate serializer based on action.
        - list: GeoStoryListSerializer (slim)
        - retrieve: GeoStoryDetailSerializer (full nested)
        - create/update/delete: GeoStorySerializer (write capable)
        """
        if self.action == "list":
            return GeoStoryListSerializer
        if self.action == "retrieve":
            return GeoStoryDetailSerializer
        return GeoStoryWriteSerializer

    def get_queryset(self):
        """
        Filter queryset based on action and parameters.

        - Anonymous: published/public content only.
        - Authenticated: published content from any org, plus unpublished/
          archived content of the caller's own org (security tickets S1 --
          this is the real tenant boundary; ``CampaignScopedPermission``
          deliberately passes SAFE methods through).
        - Filter by campaign_id if provided.
        - Optimize queries with select_related/prefetch_related.
        """
        queryset = super().get_queryset()
        queryset = self._scope_by_visibility(queryset)

        # Filter by campaign_id if provided
        campaign_id = self.request.query_params.get("campaign_id")
        if campaign_id:
            queryset = queryset.filter(campaign_id=campaign_id)

        # Optimize queries for detail view
        if self.action == "retrieve":
            queryset = queryset.select_related("campaign", "author")
            queryset = queryset.prefetch_related(
                "scenes__simulation__run__model",
                Prefetch(
                    "scenes__scene_layers",
                    queryset=GeoStorySceneLayer.objects.select_related(
                        "layer__store",
                        "layer__workspace__geodata_engine",
                        "style_assignment__style__workspace",
                        "style_assignment__style__sprite_asset",
                    ),
                )
            )

        # Optimize queries for list view
        if self.action == "list":
            queryset = queryset.select_related("campaign")

        return queryset

    def _scope_by_visibility(self, queryset):
        """Org-scope unpublished/archived rows; published rows stay public.

        Cross-org draft/archived stories must never enter the queryset (so
        retrieve returns 404, not a permission 403). Superadmin/staff-exempt
        token roles bypass the org scope entirely, same as elsewhere in the
        org permission layer.
        """
        user = self.request.user
        if not (user and user.is_authenticated):
            return queryset.published()

        _roles, org_slug, exempt = get_request_org_context(self.request)
        if exempt:
            return queryset
        if not org_slug:
            return queryset.published()
        return queryset.filter(
            Q(pk__in=GeoStory.objects.published().values("pk"))
            | Q(campaign__organization__slug=org_slug)
        )

    def perform_create(self, serializer):
        """Set the author to the current user."""
        serializer.save(author=self.request.user)
