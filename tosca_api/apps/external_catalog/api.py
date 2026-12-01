"""Public catalog API for external services and categories (ticket 04).

Mounted under ``/api/v1/catalog/`` beside the provider-scoped routes. Read
only and anonymous-friendly: the default authentication classes still run,
so a Keycloak Bearer token (or an admin session) makes ``PRIVATE`` rows
visible. Django serves metadata only; the browser fetches features and
observations straight from the external services.
"""

from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import api_schema
from .models import Category, CategoryItem, ExternalService
from .visibility import ExternalCatalogVisibilityService as Visibility


_ACCESS = (
    "Access: anonymous, no token needed. A valid Keycloak Bearer token (or admin session) also lists rows with "
    "visibility PRIVATE; an invalid token returns 401. This controls only what TOSCA lists: the remote data stays "
    "publicly reachable, and TOSCA serves metadata only. Clients load features and observations from the remote "
    "service's `base_url` directly. Not paginated."
)
_UNAUTHORIZED = OpenApiResponse(api_schema.NotFoundSchema, description="Invalid or expired Bearer token.")

_CATEGORY_EXAMPLE = OpenApiExample(
    "OGC API Features item",
    response_only=True,
    value={
        "slug": "environment",
        "title": "Environment",
        "description": "",
        "items": [
            {
                "id": "6d0a3c8e-4b17-4f92-a5d1-7e2b9c0f3a84",
                "title": "Air quality",
                "description": "",
                "service": "berlin-ogc",
                "service_type": "ogc_api_features",
                "ogc": {"dataset_id": "air", "dataset_title": "Air quality", "collection_id": "stations"},
                "defaults": {"properties": [], "filter": []},
                "style": {"color": "#3388ff"},
                "loading": {"min_zoom": 12.0},
                "availability": {"state": "OK", "feature_count": 1200, "checked_at": "2026-06-01T09:00:00+00:00"},
            }
        ],
    },
)


def _authenticated(request) -> bool:
    return bool(request.user and request.user.is_authenticated)


def service_payload(service: ExternalService) -> dict:
    payload = {
        "id": str(service.pk),
        "slug": service.slug,
        "service_type": service.service_type,
        "title": service.title,
        "base_url": service.base_url,
        "attribution": service.attribution,
        "capabilities": {
            "show_uncurated": service.show_uncurated,
            "full_load": service.allow_full_load,
            "live_updates": service.allow_live_updates,
            "server_filters": service.allow_server_filters,
            "max_features": service.max_features,
        },
    }
    if service.service_type == ExternalService.ServiceType.SENSORTHINGS:
        payload["mqtt_url"] = service.mqtt_url
    return payload


def item_payload(item: CategoryItem) -> dict:
    service = item.service
    payload = {
        "id": str(item.pk),
        "title": item.title,
        "description": item.description,
        "service": service.slug,
        "service_type": service.service_type,
    }
    if service.service_type == ExternalService.ServiceType.SENSORTHINGS:
        payload["sensorthings"] = {
            "service_name": item.sta_service_name,
            "layer_name": item.sta_layer_name,
        }
    else:
        payload["ogc"] = {
            "dataset_id": item.ogc_dataset_id,
            "dataset_title": item.dataset_title,
            "collection_id": item.ogc_collection_id,
        }
        payload["defaults"] = {"properties": item.default_properties, "filter": item.default_filter}
    payload["style"] = {"color": item.color}
    payload["loading"] = {"min_zoom": float(item.min_zoom) if item.min_zoom is not None else None}
    payload["availability"] = {
        "state": item.availability_state,
        "feature_count": item.feature_count,
        "checked_at": item.last_checked_at.isoformat() if item.last_checked_at else None,
    }
    return payload


class ExternalServiceListView(APIView):
    """Every listed service with its capabilities."""

    permission_classes = [AllowAny]

    @extend_schema(
        tags=["catalog: external"],
        summary="External services and their capabilities",
        description=(
            _ACCESS + " Lists active services ordered by `title`, then `slug`. SensorThings services also carry `mqtt_url`."
        ),
        responses={200: api_schema.ExternalServiceSchema(many=True), 401: _UNAUTHORIZED},
    )
    def get(self, request):
        services = Visibility.services(authenticated=_authenticated(request))
        return Response([service_payload(service) for service in services])


class ExternalCategoryListView(APIView):
    """Sidebar list of listed categories (no items)."""

    permission_classes = [AllowAny]

    @extend_schema(
        tags=["catalog: external"],
        summary="Curated external categories (sidebar list)",
        description=(
            _ACCESS + " A category is listed only when it is active and has at least one listed item; ordered by "
            "`display_order`, then `title`."
        ),
        responses={200: api_schema.ExternalCategorySummarySchema(many=True), 401: _UNAUTHORIZED},
    )
    def get(self, request):
        categories = Visibility.categories(authenticated=_authenticated(request))
        return Response(
            [
                {
                    "slug": category.slug,
                    "title": category.title,
                    "description": category.description,
                    "display_order": category.display_order,
                    "item_count": category.visible_item_count,
                }
                for category in categories
            ]
        )


class ExternalCategoryDetailView(APIView):
    """One listed category with everything the map needs for its items."""

    permission_classes = [AllowAny]

    @extend_schema(
        tags=["catalog: external"],
        summary="One external category with its items",
        description=(
            _ACCESS + " An item is listed only when its category and its service are listed; items are ordered by "
            "`display_order`, then `title`. `ogc` and `defaults` appear on `ogc_api_features` items, `sensorthings` on "
            "`sensorthings` items instead."
        ),
        parameters=[
            OpenApiParameter("slug", OpenApiTypes.STR, OpenApiParameter.PATH, description="Category slug, from the category list.")
        ],
        examples=[_CATEGORY_EXAMPLE],
        responses={
            200: api_schema.ExternalCategoryDetailSchema,
            401: _UNAUTHORIZED,
            404: OpenApiResponse(api_schema.NotFoundSchema, description="`Category not found.` (unknown, inactive or not listed)"),
        },
    )
    def get(self, request, slug: str):
        try:
            category = Visibility.category(slug=slug, authenticated=_authenticated(request))
        except Category.DoesNotExist as exc:
            raise NotFound("Category not found.") from exc
        return Response(
            {
                "slug": category.slug,
                "title": category.title,
                "description": category.description,
                "items": [item_payload(item) for item in category.visible_items],
            }
        )
