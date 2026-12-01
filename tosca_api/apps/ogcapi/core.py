"""What every OGC API part needs: exceptions, links, paging, Keycloak-only auth, the role gate, throttles,
and the conformance / landing-link registry that parts add to (``register``).

Everything answers 404 while ``GEOSIMULATIONS_OGC_API_ENABLED`` is off; only Keycloak Bearer
tokens carrying ``GEOSIMULATIONS_OGC_API_ROLE`` get in.
"""

from __future__ import annotations

import math
from http import HTTPStatus
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from django.urls import reverse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import APIException, NotFound, ParseError, PermissionDenied, Throttled
from rest_framework.parsers import JSONParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from tosca_api.apps.authentication.backends import KeycloakTokenAuthentication
from tosca_api.apps.ogcapi import schema
from tosca_api.apps.organizations.permissions import get_request_org_context

TAG = "OGC API - Processes"
DEFAULT_LIMIT, MAX_LIMIT = 10, 100
REL = "http://www.opengis.net/def/rel/ogc/1.0/"
OPENAPI_TYPE = "application/vnd.oai.openapi+json;version=3.0"
JSON_OBJECT = OpenApiTypes.OBJECT

#: ``type`` of exceptions without a part-specific URI: the HTTP status semantics (RFC 9110).
STATUS_TYPES = {
    400: "https://www.rfc-editor.org/rfc/rfc9110#section-15.5.1",
    401: "https://www.rfc-editor.org/rfc/rfc9110#section-15.5.2",
    403: "https://www.rfc-editor.org/rfc/rfc9110#section-15.5.4",
    404: "https://www.rfc-editor.org/rfc/rfc9110#section-15.5.5",
    406: "https://www.rfc-editor.org/rfc/rfc9110#section-15.5.7",
    409: "https://www.rfc-editor.org/rfc/rfc9110#section-15.5.10",
    415: "https://www.rfc-editor.org/rfc/rfc9110#section-15.5.16",
    429: "https://www.rfc-editor.org/rfc/rfc6585#section-4",
    500: "https://www.rfc-editor.org/rfc/rfc9110#section-15.6.1",
}

# -- registry -------------------------------------------------------------------

CONFORMANCE_CLASSES: list[str] = []
#: ``(rel, url name, title)`` of each part's entry points on the landing page.
LANDING_LINKS: list[tuple[str, str, str]] = []


def register(*, conformance: list[str], links: list[tuple[str, str, str]]) -> None:
    """Add a part's conformance classes and landing links (idempotent)."""
    CONFORMANCE_CLASSES.extend(item for item in conformance if item not in CONFORMANCE_CLASSES)
    LANDING_LINKS.extend(item for item in links if item not in LANDING_LINKS)


# -- links and exceptions -------------------------------------------------------


def link(href: str, rel: str, *, type: str = "application/json", title: str | None = None) -> dict:
    data = {"href": href, "rel": rel, "type": type}
    if title:
        data["title"] = title
    return data


def exception_body(status: int, *, title: str, detail: str | None = None, type: str | None = None, **extra) -> dict:
    """The OGC exception document (RFC 7807 shaped); ``type`` is the only required member."""
    body = {"type": type or STATUS_TYPES.get(status, STATUS_TYPES[500]), "title": title, "status": status}
    if detail:
        body["detail"] = detail
    return {**body, **extra}


class OgcError(APIException):
    """An error the API raises on purpose; ``detail`` is written for clients."""

    def __init__(self, status_code: int, title: str, detail: str | None = None, *, type: str | None = None,
                 headers: dict | None = None, **extra):
        super().__init__(detail or title)
        self.status_code = status_code
        self.title, self.problem_type, self.headers, self.extra = title, type, headers or {}, extra


def ogc_exception_handler(exc, context):
    """Every error as the OGC exception JSON; unexpected exceptions stay with Django's 500 (no text echoed)."""
    if isinstance(exc, Http404):
        exc = NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = PermissionDenied()
    if not isinstance(exc, APIException):
        return None
    headers = {}
    if isinstance(exc, OgcError):
        title, detail, problem_type, extra = exc.title, str(exc.detail), exc.problem_type, exc.extra
        headers.update(exc.headers)
    else:
        title, detail, problem_type, extra = HTTPStatus(exc.status_code).phrase, str(exc.detail), None, {}
        if isinstance(exc, ParseError):
            detail = "The request body is not valid JSON."
        if isinstance(exc, Throttled) and exc.wait is not None:
            headers["Retry-After"] = str(math.ceil(exc.wait))
        if auth_header := getattr(exc, "auth_header", None):
            headers["WWW-Authenticate"] = auth_header
    body = exception_body(exc.status_code, title=str(title), detail=detail, type=problem_type, **extra)
    return Response(body, status=exc.status_code, headers=headers)


# -- access ---------------------------------------------------------------------


class HasOgcRole(BasePermission):
    """The token carries ``GEOSIMULATIONS_OGC_API_ROLE`` (a platform-exempt role does not replace it)."""

    message = "This API requires the simulation API role."

    def has_permission(self, request, view) -> bool:
        roles, _org_slug, _exempt = get_request_org_context(request)
        return settings.GEOSIMULATIONS_OGC_API_ROLE in roles


class OgcExecuteThrottle(UserRateThrottle):
    scope = "ogc_execute"


class OgcStatusThrottle(UserRateThrottle):
    scope = "ogc_status"


class OgcApiView(APIView):
    authentication_classes = [KeycloakTokenAuthentication]
    permission_classes = [IsAuthenticated, HasOgcRole]
    renderer_classes = [JSONRenderer]
    parser_classes = [JSONParser]
    throttle_classes = [OgcStatusThrottle]

    def initial(self, request, *args, **kwargs):
        if not settings.GEOSIMULATIONS_OGC_API_ENABLED:
            raise Http404
        super().initial(request, *args, **kwargs)

    def get_exception_handler(self):
        return ogc_exception_handler

    def url(self, name: str, **kwargs) -> str:
        return self.request.build_absolute_uri(reverse(name, kwargs=kwargs))

    def page_links(self, offset: int, limit: int, *, has_next: bool) -> list[dict]:
        """``self`` and, when more follow, ``next`` for the current query string."""
        params = self.request.query_params.copy()
        links = [link(self.request.build_absolute_uri(), "self")]
        if has_next:
            params["limit"], params["offset"] = limit, offset + limit
            href = self.request.build_absolute_uri(self.request.path) + "?" + urlencode(params)
            links.append(link(href, "next"))
        return links

    def paging(self) -> tuple[int, int]:
        try:
            limit = int(self.request.query_params.get("limit", DEFAULT_LIMIT))
            offset = int(self.request.query_params.get("offset", 0))
        except ValueError:
            limit = offset = -1
        if not (1 <= limit <= MAX_LIMIT and offset >= 0):
            raise OgcError(400, "Invalid paging parameters", f"'limit' must be 1 to {MAX_LIMIT}, 'offset' 0 or more.")
        return limit, offset


# -- landing page and conformance -----------------------------------------------


class LandingView(OgcApiView):
    @extend_schema(
        tags=[TAG],
        summary="OGC API landing page",
        description=f"Entry point of the OGC API - Processes facade: links to the API definition, conformance, processes and jobs. {schema.PART1}\n\n{schema.ACCESS}",
        operation_id="ogcapi_landing",
        responses={200: schema.LandingPageSerializer, **schema.ERR_AUTH},
    )
    def get(self, request):
        return Response(
            {
                "title": "TOSCA simulations (OGC API - Processes)",
                "description": "Run TOSCA simulation models through OGC API - Processes 1.0.",
                "links": [
                    link(self.url("ogcapi-landing"), "self", title="This document"),
                    link(
                        request.build_absolute_uri(reverse("schema")) + "?format=json",
                        "service-desc",
                        type=OPENAPI_TYPE,
                        title="API definition (all TOSCA endpoints; this API is tagged '" + TAG + "')",
                    ),
                    link(self.url("ogcapi-conformance"), REL + "conformance", title="Conformance"),
                    *(link(self.url(name), rel, title=title) for rel, name, title in LANDING_LINKS),
                ],
            }
        )


class ConformanceView(OgcApiView):
    @extend_schema(
        tags=[TAG],
        summary="Conformance classes",
        description=f"The OGC API - Processes conformance classes the API implements. {schema.PART1}\n\n{schema.ACCESS}",
        operation_id="ogcapi_conformance",
        responses={200: schema.ConformanceSerializer, **schema.ERR_AUTH},
    )
    def get(self, request):
        return Response({"conformsTo": CONFORMANCE_CLASSES})
