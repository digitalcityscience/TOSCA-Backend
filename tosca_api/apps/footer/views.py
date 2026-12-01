from __future__ import annotations

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from tosca_api.apps.footer.models import Footer
from tosca_api.apps.footer.serializers import (
    PublishedFooterDocumentSerializer,
    PublishedFooterSerializer,
    serialize_published_document,
    serialize_published_footer,
)


_IF_NONE_MATCH = OpenApiParameter(
    "If-None-Match",
    OpenApiTypes.STR,
    OpenApiParameter.HEADER,
    description='`ETag` of an earlier response, `"footer-<footer_id>-<version>"`. A match answers 304.',
)


def _published_footer() -> Footer | None:
    return Footer.objects.filter(is_published=True).first()


def _cache_headers(footer: Footer) -> dict[str, str]:
    return {
        "Cache-Control": "no-cache",
        "ETag": f'"footer-{footer.pk}-{footer.publication_version}"',
    }


def _not_modified(request, footer: Footer) -> Response | None:
    headers = _cache_headers(footer)
    if request.headers.get("If-None-Match") == headers["ETag"]:
        return Response(status=304, headers=headers)
    return None


class PublishedFooterView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["footer"],
        summary="Get the published footer",
        description=(
            "Anonymous. Returns the single published footer snapshot: logos and document links, without document "
            "content (fetch each document by slug). When no footer is published the body is `{\"footer\": null}` "
            "with no `ETag`. Sends `Cache-Control: no-cache` and an `ETag` that changes with every publish; send it "
            "back in `If-None-Match` to get an empty `304`."
        ),
        parameters=[_IF_NONE_MATCH],
        responses={
            200: OpenApiResponse(
                response=PublishedFooterSerializer,
                description="The published footer, or `{\"footer\": null}` when nothing is published.",
            ),
            304: OpenApiResponse(description="`If-None-Match` matches the current `ETag`; empty body."),
        },
    )
    def get(self, request):
        footer = _published_footer()
        if footer is None:
            return Response({"footer": None}, headers={"Cache-Control": "no-cache"})
        if response := _not_modified(request, footer):
            return response
        return Response(
            serialize_published_footer(footer, request),
            headers=_cache_headers(footer),
        )


class PublishedFooterDocumentView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["footer"],
        summary="Get a footer document",
        description=(
            "Anonymous. Returns one document of the published footer with its Editor.js `content`. `If-None-Match` "
            "is compared before the slug is looked up, so a matching `ETag` answers `304` for any slug. Answers 404 "
            "when no footer is published or the slug is not in the published footer."
        ),
        parameters=[
            OpenApiParameter(
                "slug",
                OpenApiTypes.STR,
                OpenApiParameter.PATH,
                description="Document slug, from `documents[].slug` of the footer response.",
            ),
            _IF_NONE_MATCH,
        ],
        responses={
            200: PublishedFooterDocumentSerializer,
            304: OpenApiResponse(description="`If-None-Match` matches the current `ETag`; empty body."),
            404: OpenApiResponse(
                description="No footer is published, or the slug is not in the published footer."
            ),
        },
    )
    def get(self, request, slug: str):
        footer = get_object_or_404(Footer, is_published=True)
        if response := _not_modified(request, footer):
            return response
        document = serialize_published_document(footer, slug, request)
        if document is None:
            raise NotFound("This document is not available in the published footer.")
        return Response(document, headers=_cache_headers(footer))
