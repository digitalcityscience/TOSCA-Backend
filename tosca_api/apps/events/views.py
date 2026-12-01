from django.db.models import Count, Prefetch, Q

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import permissions, status, views, viewsets
from rest_framework.decorators import action
from rest_framework.mixins import CreateModelMixin, RetrieveModelMixin, UpdateModelMixin
from rest_framework.pagination import CursorPagination
from rest_framework.response import Response

from tosca_api.apps.organizations.permissions import (
    CampaignScopedPermission,
    get_request_org_context,
)

from .filters import apply_event_filters
from .models import Event, EventSeries, EventTerm, EventType, TaxonomyDimension, TaxonomyTerm
from .serializers import (
    FILTER_HELP,
    BBoxSerializer,
    EventFeatureCollectionSerializer,
    EventMapResponseSerializer,
    EventTaxonomyDimensionRegistrySerializer,
    EventTaxonomyRegistrySerializer,
    EventTypeRegistrySerializer,
    EventWriteSerializer,
    EventDetailSerializer,
    EventGeoSerializer,
    EventListSerializer,
    EventMapOnlineSerializer,
    EventSeriesOccurrenceSerializer,
    EventSeriesPreviewResponseSerializer,
    EventSeriesResponseSerializer,
    EventSeriesWriteSerializer,
    GeometryFilterSerializer,
)
from .services import serialize_occurrence_specs
from .services import get_base_template_event


# =============================================================================
# OpenAPI documentation
# =============================================================================

_UUID_EXAMPLE_EVENT = "0198f3c2-5a1e-7c0a-9d3b-1b6f4d2a8e10"
_UUID_EXAMPLE_CAMPAIGN = "0198f3a0-1c2d-7e4f-8a9b-3c5d7e9f1a2b"
_UUID_EXAMPLE_TYPE = "0198f3a4-6b7c-7d8e-9f01-2a3b4c5d6e7f"
_UUID_EXAMPLE_SERIES = "0198f3b1-2c3d-7e4f-8091-a2b3c4d5e6f7"

_SCOPE_NOTE = (
    "Visibility: anonymous callers and callers without an organization see only events with "
    "status `published` and visibility `public` in a campaign whose visibility is public. "
    "Organization members also see every event of their own organization's campaigns in any "
    "status. Platform-exempt callers see all events. An event outside the caller's scope is "
    "a 404."
)

_FILTER_NOTE = (
    "All given filters must match (AND). `include_past=false` and `start_after` both apply. "
    "`status` defaults to `published` for every caller. Callers without organization scope "
    "are always forced to `status=published` and `visibility=public`, whatever the query "
    "string says."
)


def _param(name, type_, *, enum=None, **kwargs):
    return OpenApiParameter(
        name=name,
        type=type_,
        location=OpenApiParameter.QUERY,
        required=False,
        description=FILTER_HELP[name],
        enum=enum,
        **kwargs,
    )


def _filter_parameters(*, with_bbox: bool) -> list:
    params = [
        _param("campaign_id", OpenApiTypes.UUID),
        _param("event_type_id", OpenApiTypes.UUID),
        _param("profile_key", OpenApiTypes.STR),
        _param("dimension_id", OpenApiTypes.UUID),
        _param("term_id", OpenApiTypes.UUID),
        _param("dimension_code", OpenApiTypes.STR),
        _param("term_code", OpenApiTypes.STR),
        _param("include_past", OpenApiTypes.BOOL, default=False),
        _param("start_after", OpenApiTypes.DATETIME),
        _param("start_before", OpenApiTypes.DATETIME),
        _param("status", OpenApiTypes.STR, enum=["draft", "published", "cancelled"], default="published"),
        _param("visibility", OpenApiTypes.STR, enum=["public", "private"]),
    ]
    if with_bbox:
        params.append(_param("bbox", OpenApiTypes.STR))
    return params


_CURSOR_PARAM = OpenApiParameter(
    name="cursor",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.QUERY,
    required=False,
    description=(
        "Opaque pagination cursor. Take it from the `next` or `previous` URL of the previous "
        "page. The page size is fixed at 20 and the response has no `count`."
    ),
)

def _path_id(what: str) -> OpenApiParameter:
    return OpenApiParameter(
        name="id",
        type=OpenApiTypes.UUID,
        location=OpenApiParameter.PATH,
        description=f"UUID of the {what}.",
    )


_ERR_400 = OpenApiResponse(
    description=(
        "Invalid payload or query. Body maps field names to lists of messages; rules that span "
        "several fields appear under `non_field_errors`."
    )
)
_ERR_401 = OpenApiResponse(description="Missing or invalid Bearer token. Body: `{\"detail\": \"...\"}`.")
_ERR_403 = OpenApiResponse(
    description="The token lacks a sufficient role in the organization that owns the campaign. Body: `{\"detail\": \"...\"}`."
)
_ERR_404 = OpenApiResponse(
    description="The event or series does not exist or is outside the caller's scope. Body: `{\"detail\": \"...\"}`."
)

_POINT = {"type": "Point", "coordinates": [13.41, 52.52]}

_EVENT_DETAIL_EXAMPLE = {
    "id": _UUID_EXAMPLE_EVENT,
    "title": "Stress management in everyday life",
    "summary": "Eight-week course on coping with stress.",
    "campaign": _UUID_EXAMPLE_CAMPAIGN,
    "event_type": _UUID_EXAMPLE_TYPE,
    "start_datetime": "2026-06-12T17:00:00Z",
    "end_datetime": "2026-06-12T19:00:00Z",
    "location_mode": "physical",
    "location": _POINT,
    "venue_address": "Example Street 4, 10115 Berlin",
    "district": "Mitte",
    "online_url": "",
    "online_platform": "",
    "access_notes": "",
    "provider_name": "Example Health Insurance",
    "provider_address": "Example Avenue 28, 10117 Berlin",
    "provider_phone": "+49 30 1234567",
    "provider_email": "contact@provider.example",
    "provider_social": "",
    "provider_url": "https://provider.example/courses",
    "language": ["de", "en"],
    "language_note": "",
    "lead_name": "Alex Example (fitness trainer)",
    "external_url": "",
    "series": {
        "id": _UUID_EXAMPLE_SERIES,
        "name": "Stress management course, May 2026",
        "occurrence_index": 3,
        "total_occurrences": 8,
        "is_exception": False,
        "original_start_datetime": None,
        "previous_occurrence": {"id": "0198f3c2-5a1e-7c0a-9d3b-1b6f4d2a8e0f", "start_datetime": "2026-06-05T17:00:00Z"},
        "next_occurrence": {"id": "0198f3c2-5a1e-7c0a-9d3b-1b6f4d2a8e11", "start_datetime": "2026-06-19T17:00:00Z"},
    },
    "status": "published",
    "visibility": "public",
    "effective_visibility": "public",
    "organizer": 17,
    "content": {"blocks": []},
    "content_override": None,
    "content_source": "series",
    "profile_key": "public_health",
    "profile": {
        "target_age_note": "35-50",
        "registration": "required",
        "short_notice_possible": False,
        "cost_amount_eur": "40.00",
        "reduced_amount_eur": None,
        "subsidy_program": "",
        "transit_note": "Subway station Example Square",
        "insurance_eligible": True,
        "referral_required": False,
    },
    "taxonomy_assignments": [
        {
            "dimension_id": "0198f3a8-0001-7000-8000-000000000001",
            "dimension_code": "organization_type",
            "dimension_label": "Organization type",
            "selection_mode": "single",
            "profile_key": "public_health",
            "term_ids": ["0198f3a8-0002-7000-8000-000000000002"],
            "terms": [
                {
                    "id": "0198f3a8-0002-7000-8000-000000000002",
                    "code": "health_insurance",
                    "label": "Health insurance",
                    "parent_id": None,
                    "is_active": True,
                }
            ],
        }
    ],
    "layers": [],
    "feature_links": [],
    "created_at": "2026-04-30T10:30:00Z",
    "updated_at": "2026-04-30T12:00:00Z",
}

_EVENT_WRITE_EXAMPLE = {
    "title": "Stress management in everyday life",
    "summary": "Eight-week course on coping with stress.",
    "campaign": _UUID_EXAMPLE_CAMPAIGN,
    "event_type": _UUID_EXAMPLE_TYPE,
    "start_datetime": "2026-06-12T17:00:00Z",
    "end_datetime": "2026-06-12T19:00:00Z",
    "location_mode": "physical",
    "location": _POINT,
    "venue_address": "Example Street 4, 10115 Berlin",
    "provider_email": "contact@provider.example",
    "language": ["de"],
    "status": "published",
    "taxonomy_assignments": [
        {
            "dimension_id": "0198f3a8-0001-7000-8000-000000000001",
            "term_ids": ["0198f3a8-0002-7000-8000-000000000002"],
        }
    ],
    "profile": {"registration": "required", "cost_amount_eur": "40.00"},
}

_SERIES_WRITE_EXAMPLE = {
    "campaign": _UUID_EXAMPLE_CAMPAIGN,
    "event_type": _UUID_EXAMPLE_TYPE,
    "name": "Stress management course, May 2026",
    "series_mode": "recurring",
    "recurrence_type": "weekly",
    "start_date": "2026-05-08",
    "occurrence_count": 8,
    "interval": 1,
    "by_weekday": ["friday"],
    "start_time": "17:00:00",
    "end_time": "19:00:00",
    "timezone": "Europe/Berlin",
    "title": "Stress management in everyday life",
    "summary": "Eight-week course on coping with stress.",
    "location_mode": "physical",
    "location": _POINT,
    "provider_email": "contact@provider.example",
    "status": "published",
}

_SERIES_RESPONSE_EXAMPLE = {
    "id": _UUID_EXAMPLE_SERIES,
    "campaign": _UUID_EXAMPLE_CAMPAIGN,
    "event_type": _UUID_EXAMPLE_TYPE,
    "name": "Stress management course, May 2026",
    "default_content": {"blocks": []},
    "series_mode": "recurring",
    "recurrence_type": "weekly",
    "start_date": "2026-05-08",
    "end_date": None,
    "occurrence_count": 8,
    "interval": 1,
    "start_time": "17:00:00",
    "end_time": "19:00:00",
    "timezone": "Europe/Berlin",
    "taxonomy_assignments": [],
    "occurrences": [
        {
            "id": _UUID_EXAMPLE_EVENT,
            "occurrence_index": 0,
            "occurrence_date": "2026-05-08",
            "is_exception": False,
            "start_datetime": "2026-05-08T15:00:00Z",
            "end_datetime": "2026-05-08T17:00:00Z",
            "original_start_datetime": "2026-05-08T15:00:00Z",
            "title": "Stress management in everyday life",
        }
    ],
}

_WITHIN_EXAMPLE = {
    "geometry": {
        "type": "Polygon",
        "coordinates": [[[13.3, 52.5], [13.5, 52.5], [13.5, 52.6], [13.3, 52.6], [13.3, 52.5]]],
    },
    "campaign_id": _UUID_EXAMPLE_CAMPAIGN,
    "include_past": False,
    "start_after": "2026-06-01T00:00:00Z",
    "start_before": "2026-07-01T00:00:00Z",
}

_FEATURE_COLLECTION_EXAMPLE = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "id": _UUID_EXAMPLE_EVENT,
            "geometry": _POINT,
            "properties": {
                "title": "Stress management in everyday life",
                "summary": "Eight-week course on coping with stress.",
                "campaign": _UUID_EXAMPLE_CAMPAIGN,
                "event_type": _UUID_EXAMPLE_TYPE,
                "start_datetime": "2026-06-12T17:00:00Z",
                "end_datetime": "2026-06-12T19:00:00Z",
                "location_mode": "physical",
                "status": "published",
                "visibility": "public",
                "effective_visibility": "public",
                "series_id": None,
                "series_name": "",
                "occurrence_index": None,
                "total_occurrences": None,
                "is_exception": False,
                "profile_key": "public_health",
                "taxonomy_assignments": [],
            },
        }
    ],
}

_PAGE_EXAMPLE = {
    "next": "https://tosca.example/api/v1/events/?cursor=cD0yMDI2LTA2LTEy",
    "previous": None,
    "results": [
        {
            "id": _UUID_EXAMPLE_EVENT,
            "title": "Stress management in everyday life",
            "summary": "Eight-week course on coping with stress.",
            "campaign": _UUID_EXAMPLE_CAMPAIGN,
            "event_type": _UUID_EXAMPLE_TYPE,
            "start_datetime": "2026-06-12T17:00:00Z",
            "end_datetime": "2026-06-12T19:00:00Z",
            "location_mode": "physical",
            "status": "published",
            "visibility": "public",
            "effective_visibility": "public",
            "series_id": _UUID_EXAMPLE_SERIES,
            "series_name": "Stress management course, May 2026",
            "occurrence_index": 3,
            "total_occurrences": 8,
            "is_exception": False,
            "profile_key": "public_health",
            "taxonomy_assignments": [
                {
                    "dimension_code": "field_of_action",
                    "dimension_label": "Field of action",
                    "terms": [{"code": "sport_bewegung", "label": "Sports and physical activity"}],
                }
            ],
            "created_at": "2026-04-30T10:30:00Z",
        }
    ],
}

_WRITE_ACCESS = (
    "Access: Bearer token required. The caller needs a role of writer level or higher in the "
    "organization that owns the campaign, and the `campaign` in the payload must belong to "
    "that organization. Platform-exempt callers are not restricted to one organization."
)

_EVENT_WRITE_RULES = (
    "Rules: `location_mode` decides the required location fields (physical: `location`; "
    "online: `online_url` or `online_platform`, `location` null; hybrid: both; "
    "by_arrangement and home_visit: `location` null). Publishing (`status=published`) needs "
    "a `summary` and at least one of `provider_phone`, `provider_email`, `provider_social`, "
    "`provider_url`; the error for the contact rule is keyed `provider_phone`. `language_note` "
    "is allowed only with language `other`. `visibility` is read-only and ignored. Editing a "
    "series-bound event so that it differs from the series template sets `is_exception` and "
    "stores the former start in `original_start_datetime`."
)


class EventCursorPagination(CursorPagination):
    """Cursor pagination for events, ordered by start_datetime."""

    page_size = 20
    ordering = "start_datetime"


@extend_schema(
    tags=["event-types"],
    summary="List event types",
    description=(
        "Access: anonymous. Returns the active event types ordered by label, as a plain "
        "array (not paginated). Use `id` as `event_type` in event and series payloads and "
        "`profile_key` to decide which profile block and taxonomy dimensions apply."
    ),
    responses={200: EventTypeRegistrySerializer(many=True)},
)
class EventTypeRegistryView(views.APIView):
    """Public read-only event-type registry."""

    permission_classes = [permissions.AllowAny]

    def get(self, request):
        event_types = EventType.objects.filter(is_active=True).order_by("label")
        serializer = EventTypeRegistrySerializer(event_types, many=True)
        return Response(serializer.data)


@extend_schema(
    tags=["event-taxonomy"],
    summary="List taxonomy dimensions and terms",
    description=(
        "Access: anonymous. Returns the active taxonomy dimensions with their active terms. "
        "Without `profile_key` only global dimensions (empty profile key) are returned; with "
        "it, the global dimensions plus the dimensions of that profile. An unknown "
        "`profile_key` is not an error. Dimensions are ordered by sort order then label; "
        "terms by parent, sort order, then label. Codes are stable across installations, "
        "ids are not."
    ),
    parameters=[
        OpenApiParameter(
            name="profile_key",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            required=False,
            description=(
                "Profile key, for example `public_health`. Includes the dimensions of that "
                "profile next to the global ones. Empty or omitted: global dimensions only."
            ),
        )
    ],
    responses={200: EventTaxonomyRegistrySerializer},
)
class EventTaxonomyRegistryView(views.APIView):
    """Public read-only taxonomy registry for user-facing event filters."""

    permission_classes = [permissions.AllowAny]

    def get(self, request):
        profile_key = (request.query_params.get("profile_key") or "").strip()
        profile_filter = Q(profile_key="")
        if profile_key:
            profile_filter |= Q(profile_key=profile_key)

        dimensions = (
            TaxonomyDimension.objects.filter(is_active=True)
            .filter(profile_filter)
            .prefetch_related(
                Prefetch(
                    "terms",
                    queryset=TaxonomyTerm.objects.filter(is_active=True).order_by(
                        "parent_id",
                        "sort_order",
                        "label",
                    ),
                )
            )
            .order_by("sort_order", "label")
        )
        serializer = EventTaxonomyDimensionRegistrySerializer(dimensions, many=True)
        return Response({"profile_key": profile_key, "dimensions": serializer.data})


@extend_schema_view(
    list=extend_schema(
        tags=["events"],
        summary="List events",
        description=(
            "Access: anonymous, token optional. Cursor-paginated list ordered by "
            "`start_datetime`; page size 20, no `count`. By default only upcoming events "
            "with status `published` are returned (`include_past=false`).\n\n"
            + _SCOPE_NOTE
            + "\n\n"
            + _FILTER_NOTE
            + " The `bbox` parameter is ignored here; use the map endpoint for spatial queries."
        ),
        parameters=[_CURSOR_PARAM, *_filter_parameters(with_bbox=False)],
        responses={200: EventListSerializer(many=True), 400: _ERR_400},
        examples=[OpenApiExample("Page of events", value=_PAGE_EXAMPLE, response_only=True)],
    ),
    retrieve=extend_schema(
        tags=["events"],
        summary="Retrieve an event",
        description=(
            "Access: anonymous, token optional. Returns the full event: location, provider "
            "contact, effective content, series navigation, profile block, taxonomy "
            "assignments, layers and feature links.\n\n"
            + _SCOPE_NOTE
        ),
        parameters=[_path_id("event")],
        responses={200: EventDetailSerializer, 404: _ERR_404},
        examples=[OpenApiExample("Event detail", value=_EVENT_DETAIL_EXAMPLE, response_only=True)],
    ),
    create=extend_schema(
        tags=["events"],
        summary="Create an event",
        description=_WRITE_ACCESS + "\n\n" + _EVENT_WRITE_RULES + " The organizer is set from the token.",
        request=EventWriteSerializer,
        responses={201: EventWriteSerializer, 400: _ERR_400, 401: _ERR_401, 403: _ERR_403},
        examples=[OpenApiExample("Publish an event", value=_EVENT_WRITE_EXAMPLE, request_only=True)],
    ),
    update=extend_schema(
        tags=["events"],
        summary="Replace an event",
        parameters=[_path_id("event")],
        description=_WRITE_ACCESS + "\n\n" + _EVENT_WRITE_RULES,
        request=EventWriteSerializer,
        responses={200: EventWriteSerializer, 400: _ERR_400, 401: _ERR_401, 403: _ERR_403, 404: _ERR_404},
        examples=[OpenApiExample("Replace an event", value=_EVENT_WRITE_EXAMPLE, request_only=True)],
    ),
    partial_update=extend_schema(
        tags=["events"],
        summary="Update an event",
        parameters=[_path_id("event")],
        description=(
            _WRITE_ACCESS
            + "\n\n"
            + _EVENT_WRITE_RULES
            + " An omitted `taxonomy_assignments` leaves the assignments unchanged and an "
            "empty list clears them. The response carries the writable fields without "
            "`taxonomy_assignments`, `layers` and `profile`; read the event again for those."
        ),
        request=EventWriteSerializer,
        responses={200: EventWriteSerializer, 400: _ERR_400, 401: _ERR_401, 403: _ERR_403, 404: _ERR_404},
        examples=[
            OpenApiExample(
                "Cancel an event",
                value={"status": "cancelled"},
                request_only=True,
            )
        ],
    ),
    destroy=extend_schema(
        tags=["events"],
        summary="Delete an event",
        parameters=[_path_id("event")],
        description=_WRITE_ACCESS,
        responses={204: OpenApiResponse(description="Deleted."), 401: _ERR_401, 403: _ERR_403, 404: _ERR_404},
    ),
)
class EventViewSet(viewsets.ModelViewSet):
    """
    API endpoint for Event operations.

    ## Read Endpoints

    ### Calendar / chronological list
    ```
    GET /api/v1/events/
    GET /api/v1/events/?campaign_id=<uuid>&start_after=<...>&start_before=<...>
    ```
    Always paginated JSON ordered by start_datetime. Accepts the shared
    filter contract documented in BBoxSerializer (campaign_id, event_type_id,
    dimension_id, term_id, include_past, start_after, start_before, status,
    visibility). The `bbox` parameter is ignored here; use `/events/map/`
    for the spatial response.

    ### Map response
    ```
    GET /api/v1/events/map/?bbox=min_lon,min_lat,max_lon,max_lat
    ```
    Returns `{spatial_events: FeatureCollection, online_events: [...]}`.
    Spatial bucket contains mapped physical/hybrid events; online bucket
    contains online, by_arrangement, and home_visit events.

    ### Polygon filter
    ```
    POST /api/v1/events/within/
    { "geometry": {GeoJSON Polygon/MultiPolygon}, ... }
    ```
    Returns events whose geometry is inside the supplied polygon as a
    GeoJSON FeatureCollection.
    """

    queryset = Event.objects.all()
    permission_classes = [permissions.DjangoModelPermissionsOrAnonReadOnly, CampaignScopedPermission]
    pagination_class = EventCursorPagination

    def get_permissions(self):
        if self.action == "within":
            return [permissions.AllowAny()]
        return super().get_permissions()

    def _is_privileged_reader(self) -> bool:
        """True when the caller may see non-published events: platform-exempt,
        or an org member (their own org's drafts/private, per
        ``_apply_visibility_scope``). Org-context based (security tickets
        ticket 02) -- no longer a raw ``user.is_staff`` read, which let any
        DJANGO_STAFF user (even with no org role) see every org's drafts."""
        user = self.request.user
        if not (user and user.is_authenticated):
            return False
        _roles, org_slug, exempt = get_request_org_context(self.request)
        return exempt or bool(org_slug)

    def _apply_visibility_scope(self, queryset):
        """Tenant-scope non-published rows, mirroring
        ``GeoStoryViewSet._scope_by_visibility``: exempt -> unscoped;
        authenticated org member -> published/public from any org plus their
        own org's drafts/private; everyone else -> published/public only."""
        user = self.request.user
        if not (user and user.is_authenticated):
            return queryset.published_public()

        _roles, org_slug, exempt = get_request_org_context(self.request)
        if exempt:
            return queryset
        if not org_slug:
            return queryset.published_public()
        return queryset.filter(
            Q(pk__in=Event.objects.published_public().values("pk"))
            | Q(campaign__organization__slug=org_slug)
        )

    def _coerce_public_filters(self, filters: dict) -> dict:
        if not self._is_privileged_reader():
            filters["status"] = Event.Status.PUBLISHED
            filters["visibility"] = Event.Visibility.PUBLIC
        return filters

    @staticmethod
    def _with_taxonomy_prefetch(queryset):
        return queryset.prefetch_related(
            Prefetch(
                "event_terms",
                queryset=EventTerm.objects.select_related("term__dimension"),
            )
        )

    def get_serializer_class(self):
        if self.action == "list":
            return EventListSerializer
        if self.action == "map_v2":
            return EventMapOnlineSerializer
        if self.action == "retrieve":
            return EventDetailSerializer
        if self.action == "within":
            return EventGeoSerializer
        return EventWriteSerializer

    def get_queryset(self):
        queryset = self._apply_visibility_scope(super().get_queryset())

        if self.action == "list":
            bbox_serializer = BBoxSerializer(data=self.request.query_params)
            bbox_serializer.is_valid(raise_exception=True)
            validated_filters = dict(bbox_serializer.validated_data)
            # bbox is accepted on /events/map/ only; ignore it here so list
            # results never silently change shape based on query params.
            validated_filters.pop("bbox", None)
            validated_filters["spatial_geometry"] = None
            validated_filters = self._coerce_public_filters(validated_filters)

            queryset = apply_event_filters(queryset, filters=validated_filters)

        if self.action == "retrieve":
            queryset = queryset.select_related(
                "campaign",
                "event_type",
                "series",
                "organizer",
            )
            queryset = queryset.prefetch_related(
                "eventlayer_set__layer__workspace",
                "feature_links_source__target_content_type",
                Prefetch(
                    "series__events",
                    queryset=Event.objects.only(
                        "id",
                        "series_id",
                        "occurrence_index",
                        "start_datetime",
                    ).order_by("occurrence_index", "start_datetime"),
                ),
            )
        else:
            queryset = queryset.select_related("campaign", "event_type", "series")
            queryset = queryset.annotate(series_total_occurrences=Count("series__events"))
            queryset = self._with_taxonomy_prefetch(queryset)

        return queryset

    def perform_create(self, serializer):
        """Set the organizer to the current user."""
        serializer.save(organizer=self.request.user)

    @extend_schema(
        tags=["events"],
        summary="Events for a map view",
        description=(
            "Access: anonymous, token optional. Not paginated, ordered by `start_datetime`. "
            "The body has two buckets: `spatial_events` (GeoJSON FeatureCollection of physical "
            "and hybrid events that have a location; with `bbox`, only features inside the "
            "box) and `online_events` (online, by_arrangement and home_visit events, never "
            "removed by `bbox`).\n\n"
            + _SCOPE_NOTE
            + "\n\n"
            + _FILTER_NOTE
        ),
        parameters=_filter_parameters(with_bbox=True),
        responses={200: EventMapResponseSerializer, 400: _ERR_400},
        examples=[
            OpenApiExample(
                "Map response",
                value={"spatial_events": _FEATURE_COLLECTION_EXAMPLE, "online_events": []},
                response_only=True,
            )
        ],
    )
    @action(detail=False, methods=["get"], url_path="map")
    def map_v2(self, request):
        """
        Return the dedicated map response with separate spatial and online buckets.
        """
        bbox_serializer = BBoxSerializer(data=request.query_params)
        bbox_serializer.is_valid(raise_exception=True)
        filters = dict(bbox_serializer.validated_data)
        filters["spatial_geometry"] = filters.pop("bbox", None)
        filters = self._coerce_public_filters(filters)

        base_queryset = self._apply_visibility_scope(
            Event.objects.all()
            .select_related("campaign", "event_type", "series")
            .annotate(series_total_occurrences=Count("series__events"))
        )
        base_queryset = self._with_taxonomy_prefetch(base_queryset)
        queryset = apply_event_filters(base_queryset, filters=filters).order_by(
            "start_datetime"
        )

        spatial_queryset = queryset.filter(
            location_mode__in=[Event.LocationMode.PHYSICAL, Event.LocationMode.HYBRID],
            location__isnull=False,
        )
        online_queryset = queryset.filter(
            location_mode__in=[
                Event.LocationMode.ONLINE,
                Event.LocationMode.BY_ARRANGEMENT,
                Event.LocationMode.HOME_VISIT,
            ],
        )

        spatial_events = EventGeoSerializer(spatial_queryset, many=True).data
        online_events = EventMapOnlineSerializer(online_queryset, many=True).data
        return Response(
            {
                "spatial_events": spatial_events,
                "online_events": online_events,
            }
        )

    @extend_schema(
        tags=["events"],
        summary="Events inside a polygon",
        description=(
            "Access: anonymous, token optional. Returns the events inside the given Polygon or "
            "MultiPolygon as a GeoJSON FeatureCollection ordered by `start_datetime`; not "
            "paginated. The other body fields are the same filters as the list query "
            "parameters. Events with location mode online, by_arrangement or home_visit "
            "match every polygon and are returned as features with `geometry: null`. "
            "Although it is a POST, it changes nothing.\n\n"
            + _SCOPE_NOTE
            + "\n\n"
            + _FILTER_NOTE.replace("query string", "request body")
        ),
        request=GeometryFilterSerializer,
        responses={200: EventFeatureCollectionSerializer, 400: _ERR_400},
        examples=[
            OpenApiExample("Polygon filter", value=_WITHIN_EXAMPLE, request_only=True),
            OpenApiExample("Feature collection", value=_FEATURE_COLLECTION_EXAMPLE, response_only=True),
        ],
    )
    @action(detail=False, methods=["post"], url_path="within")
    def within(self, request):
        """
        Filter events within a given geometry (Polygon/MultiPolygon).

        Returns GeoJSON FeatureCollection of events with location inside the geometry.

        Request body:
        {
            "geometry": {GeoJSON Polygon or MultiPolygon},
            "campaign_id": "uuid (optional)",
            "include_past": false,
            "start_after": "datetime (optional)",
            "start_before": "datetime (optional)",
            "status": "published"
        }
        """
        filter_serializer = GeometryFilterSerializer(data=request.data)
        filter_serializer.is_valid(raise_exception=True)
        data = dict(filter_serializer.validated_data)
        data["spatial_geometry"] = data.pop("geometry")
        data = self._coerce_public_filters(data)

        base_queryset = self._apply_visibility_scope(
            Event.objects.all().annotate(series_total_occurrences=Count("series__events"))
        )
        base_queryset = self._with_taxonomy_prefetch(base_queryset)
        queryset = apply_event_filters(base_queryset, filters=data)
        queryset = queryset.order_by("start_datetime").select_related(
            "campaign",
            "event_type",
            "series",
        )

        # Serialize as GeoJSON
        serializer = EventGeoSerializer(queryset, many=True)
        return Response(serializer.data)


_SERIES_RULES = (
    "A series is a recurrence definition plus an event template; every occurrence is a real "
    "event created from the template. `manual_batch` series list their dates in "
    "`explicit_dates` (required, unique); `recurring` series generate them from the "
    "recurrence fields. A definition that yields no occurrences is rejected. The campaign "
    "and event type cannot change once occurrences exist."
)


@extend_schema_view(
    create=extend_schema(
        tags=["event-series"],
        summary="Create an event series",
        description=(
            _WRITE_ACCESS.replace("writer level or higher", "any")
            + " Saves the series and all its occurrences in one transaction.\n\n"
            + _SERIES_RULES
        ),
        request=EventSeriesWriteSerializer,
        responses={
            201: EventSeriesResponseSerializer,
            400: _ERR_400,
            401: _ERR_401,
            403: _ERR_403,
        },
        examples=[
            OpenApiExample("Weekly series", value=_SERIES_WRITE_EXAMPLE, request_only=True),
            OpenApiExample("Created series", value=_SERIES_RESPONSE_EXAMPLE, response_only=True),
        ],
    ),
    retrieve=extend_schema(
        tags=["event-series"],
        summary="Retrieve an event series",
        description=(
            "Access: anonymous, token optional. Returns the series with its current "
            "occurrences. Anonymous callers and callers without an organization see only "
            "series that have a published, public event; organization members also see the "
            "series of their own organization's campaigns; platform-exempt callers see all. "
            "A series outside that scope is a 404. A series that has no usable base "
            "occurrence (no events left to template taxonomy from) returns 409."
        ),
        parameters=[_path_id("event series")],
        responses={
            200: EventSeriesResponseSerializer,
            404: _ERR_404,
            409: OpenApiResponse(
                description=(
                    "The series has no usable base occurrence or template. "
                    "Body: `{\"detail\": \"...\"}`."
                )
            ),
        },
        examples=[OpenApiExample("Series", value=_SERIES_RESPONSE_EXAMPLE, response_only=True)],
    ),
    update=extend_schema(
        tags=["event-series"],
        summary="Replace an event series",
        description=(
            _WRITE_ACCESS.replace("writer level or higher", "any")
            + " Re-applies the series template to future occurrences that are not "
            "exceptions.\n\n"
            + _SERIES_RULES
        ),
        parameters=[_path_id("event series")],
        request=EventSeriesWriteSerializer,
        responses={
            200: EventSeriesResponseSerializer,
            400: _ERR_400,
            401: _ERR_401,
            403: _ERR_403,
            404: _ERR_404,
        },
    ),
    partial_update=extend_schema(
        tags=["event-series"],
        summary="Update an event series",
        description=(
            _WRITE_ACCESS.replace("writer level or higher", "any")
            + " Re-applies the series template to future occurrences that are not "
            "exceptions.\n\n"
            + _SERIES_RULES
        ),
        parameters=[_path_id("event series")],
        request=EventSeriesWriteSerializer,
        responses={
            200: EventSeriesResponseSerializer,
            400: _ERR_400,
            401: _ERR_401,
            403: _ERR_403,
            404: _ERR_404,
        },
        examples=[
            OpenApiExample("Change the time", value={"start_time": "18:00:00", "end_time": "20:00:00"}, request_only=True)
        ],
    ),
)
class EventSeriesViewSet(
    CreateModelMixin,
    UpdateModelMixin,
    RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Preview, create, and update event series with generated occurrences."""

    queryset = EventSeries.objects.all().select_related(
        "campaign",
        "event_type",
        "created_by",
    )
    # security tickets ticket 04: was IsAuthenticatedOrReadOnly, which let any
    # authenticated user (READER included) create/update a series -- the
    # admin already requires WRITER+ (has_perm() -> TOSCA_PERMISSION_MODELS),
    # so DRF must enforce the same capability ladder instead of disagreeing
    # with it.
    permission_classes = [permissions.DjangoModelPermissionsOrAnonReadOnly, CampaignScopedPermission]

    def get_queryset(self):
        """Tenant-scope like ``EventViewSet._apply_visibility_scope``: exempt
        sees everything; an org member also sees their own org's series
        (via any event's campaign); everyone else sees only series with a
        published/public event (security tickets ticket 02 -- was a raw
        ``user.is_staff`` read)."""
        queryset = super().get_queryset()
        user = self.request.user
        if not (user and user.is_authenticated):
            return queryset.filter(events__in=Event.objects.published_public()).distinct()

        _roles, org_slug, exempt = get_request_org_context(self.request)
        if exempt:
            return queryset
        if not org_slug:
            return queryset.filter(events__in=Event.objects.published_public()).distinct()
        return queryset.filter(
            Q(events__in=Event.objects.published_public()) | Q(campaign__organization__slug=org_slug)
        ).distinct()

    def get_serializer_class(self):
        if self.action == "retrieve":
            return EventSeriesResponseSerializer
        return EventSeriesWriteSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        series = serializer.save()
        response_serializer = EventSeriesResponseSerializer(series)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, *args, **kwargs):
        series = self.get_object()
        if get_base_template_event(series) is None:
            return Response(
                {
                    "detail": (
                        "This series has no usable base occurrence/template for taxonomy hydration."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        response_serializer = EventSeriesResponseSerializer(series)
        return Response(response_serializer.data)

    def partial_update(self, request, *args, **kwargs):
        series = self.get_object()
        serializer = self.get_serializer(series, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        series = serializer.save()
        response_serializer = EventSeriesResponseSerializer(series)
        return Response(response_serializer.data)

    @extend_schema(
        tags=["event-series"],
        summary="Preview the occurrences of a series",
        description=(
            _WRITE_ACCESS.replace("writer level or higher", "any")
            + " Validates the payload exactly like create and returns the occurrences it "
            "would generate, without saving anything. Occurrences in a preview have no `id`."
        ),
        request=EventSeriesWriteSerializer,
        responses={
            200: EventSeriesPreviewResponseSerializer,
            400: _ERR_400,
            401: _ERR_401,
            403: _ERR_403,
        },
        examples=[OpenApiExample("Weekly series", value=_SERIES_WRITE_EXAMPLE, request_only=True)],
    )
    @action(detail=False, methods=["post"], url_path="preview")
    def preview(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        occurrences = serialize_occurrence_specs(serializer.validated_data["_occurrences"])
        response_serializer = EventSeriesOccurrenceSerializer(occurrences, many=True)
        return Response({"occurrences": response_serializer.data})
