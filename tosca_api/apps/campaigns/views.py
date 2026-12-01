from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import permissions, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import CursorPagination

from tosca_api.apps.organizations.permissions import (
    OrgScopedPermission,
    ViewGatedModelPermissions,
    org_scoped_queryset,
    resolve_write_organization,
)

from .models import Campaign
from .serializers import (
    CampaignDetailSerializer,
    CampaignListSerializer,
    CampaignWriteSerializer,
)


class StandardCursorPagination(CursorPagination):
    """
    Standard cursor pagination for avoiding offset scanning.
    """
    page_size = 20
    ordering = "-created_at"


_CAMPAIGN_ID = "b0c2d2d5-cd1d-49db-8f4d-a56e37798e80"
_CAMPAIGN_EXAMPLE = {
    "id": _CAMPAIGN_ID,
    "title": "Waterfront 2030",
    "summary": "Public-space changes along the river.",
    "status": "active",
    "visibility": "public",
    "created_by": 42,
    "created_at": "2026-04-30T10:30:00Z",
    "updated_at": "2026-04-30T10:30:00Z",
}
_CAMPAIGN_BODY = {
    "title": "Waterfront 2030",
    "summary": "Public-space changes along the river.",
    "status": "draft",
    "visibility": "private",
}
_SCOPE = (
    "Requires an authenticated user with the Django model permission for the action and a role in an "
    "organization. Campaigns belong to one organization: callers see and change the campaigns of their own "
    "organization only; platform-exempt roles (superadmin) see all. A campaign of another organization "
    "answers 404, as if it did not exist."
)
_ID = OpenApiParameter("id", OpenApiTypes.UUID, OpenApiParameter.PATH, description="Campaign id.")
_CURSOR = OpenApiParameter(
    "cursor",
    OpenApiTypes.STR,
    OpenApiParameter.QUERY,
    description="Opaque cursor from `next` or `previous` of a previous page. Pages hold 20 campaigns, newest first.",
)
_E401 = OpenApiResponse(description="Missing or invalid credentials.")
_E403 = OpenApiResponse(description="The caller lacks the model permission or a role in an organization.")
_E404 = OpenApiResponse(description="Unknown campaign, or a campaign of another organization.")
_E400 = OpenApiResponse(description="Invalid payload; field errors keyed by field name.")


@extend_schema_view(
    list=extend_schema(
        tags=["campaigns"],
        summary="List campaigns",
        description="Campaigns of the caller's organization, newest first, with cursor pagination. " + _SCOPE,
        parameters=[_CURSOR],
        responses={200: CampaignListSerializer, 401: _E401, 403: _E403},
        examples=[OpenApiExample("Campaign", value=_CAMPAIGN_EXAMPLE, response_only=True)],
    ),
    retrieve=extend_schema(
        tags=["campaigns"],
        summary="Retrieve a campaign",
        description=_SCOPE,
        parameters=[_ID],
        responses={200: CampaignDetailSerializer, 401: _E401, 403: _E403, 404: _E404},
        examples=[OpenApiExample("Campaign", value=_CAMPAIGN_EXAMPLE, response_only=True)],
    ),
    create=extend_schema(
        tags=["campaigns"],
        summary="Create a campaign",
        description=(
            "Creates a campaign owned by the caller's organization and records the caller as creator. Platform-exempt "
            "roles without an organization of their own must send `organization` (slug or id) in the body, which is "
            "not part of the documented fields; without a resolvable organization the request fails with 400. "
            + _SCOPE
        ),
        request=CampaignWriteSerializer,
        responses={201: CampaignWriteSerializer, 400: _E400, 401: _E401, 403: _E403},
        examples=[
            OpenApiExample("New campaign", value=_CAMPAIGN_BODY, request_only=True),
            OpenApiExample("Created campaign", value=_CAMPAIGN_EXAMPLE, response_only=True, status_codes=["201"]),
        ],
    ),
    update=extend_schema(
        tags=["campaigns"],
        summary="Replace a campaign",
        description=_SCOPE,
        parameters=[_ID],
        request=CampaignWriteSerializer,
        responses={200: CampaignWriteSerializer, 400: _E400, 401: _E401, 403: _E403, 404: _E404},
        examples=[
            OpenApiExample("Replacement campaign", value=_CAMPAIGN_BODY, request_only=True),
            OpenApiExample("Updated campaign", value=_CAMPAIGN_EXAMPLE, response_only=True, status_codes=["200"]),
        ],
    ),
    partial_update=extend_schema(
        tags=["campaigns"],
        summary="Update a campaign",
        description="Changes the fields sent and leaves the others. " + _SCOPE,
        parameters=[_ID],
        request=CampaignWriteSerializer,
        responses={200: CampaignWriteSerializer, 400: _E400, 401: _E401, 403: _E403, 404: _E404},
        examples=[
            OpenApiExample("Activate a campaign", value={"status": "active"}, request_only=True),
            OpenApiExample("Updated campaign", value=_CAMPAIGN_EXAMPLE, response_only=True, status_codes=["200"]),
        ],
    ),
    destroy=extend_schema(
        tags=["campaigns"],
        summary="Delete a campaign",
        description=(
            "Deletes the campaign and, by cascade, the events, event series, GeoStories and feedback that belong "
            "to it. " + _SCOPE
        ),
        parameters=[_ID],
        responses={204: OpenApiResponse(description="Deleted."), 401: _E401, 403: _E403, 404: _E404},
    ),
)
class CampaignViewSet(viewsets.ModelViewSet):
    """
    API endpoint that allows campaigns to be viewed or edited.
    """
    queryset = Campaign.objects.all()
    serializer_class = CampaignDetailSerializer
    permission_classes = [permissions.IsAuthenticated, ViewGatedModelPermissions, OrgScopedPermission]
    pagination_class = StandardCursorPagination

    def get_queryset(self):
        return org_scoped_queryset(self.request, Campaign.objects.all())

    def get_serializer_class(self):
        if self.action == "list":
            return CampaignListSerializer
        if self.action in ["create", "update", "partial_update"]:
            return CampaignWriteSerializer
        return CampaignDetailSerializer

    def perform_create(self, serializer):
        """Set the creator and owning organization to the current user's."""
        organization = resolve_write_organization(self.request)
        if organization is None:
            raise ValidationError({"organization": "Could not determine an organization for this campaign."})
        serializer.save(created_by=self.request.user, organization=organization)
