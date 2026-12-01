from __future__ import annotations

from django.core.files.storage import default_storage
from drf_spectacular.utils import OpenApiExample, extend_schema_serializer
from rest_framework import serializers

from tosca_api.apps.core.editorjs import render_content_media_urls
from tosca_api.apps.footer.models import Footer


def _absolute_url(request, path: str) -> str:
    url = default_storage.url(path)
    return request.build_absolute_uri(url) if request is not None else url


def serialize_published_footer(footer: Footer, request=None) -> dict:
    snapshot = footer.published_snapshot or {}
    return {
        "id": str(footer.pk),
        "name": footer.name,
        "version": footer.publication_version,
        "published_at": footer.published_at,
        "logos": [
            {
                **logo,
                "url": _absolute_url(request, logo["image"]),
            }
            for logo in snapshot.get("logos", [])
        ],
        # Content is served per document so the footer payload stays small
        # however many documents are published.
        "documents": [
            {key: value for key, value in document.items() if key != "content"}
            for document in snapshot.get("documents", [])
        ],
    }


def serialize_published_document(footer: Footer, slug: str, request=None) -> dict | None:
    snapshot = footer.published_snapshot or {}
    document = next(
        (item for item in snapshot.get("documents", []) if item["slug"] == slug),
        None,
    )
    if document is None:
        return None
    return {
        **document,
        "content": render_content_media_urls(document["content"], request),
    }


class PublishedFooterLogoSerializer(serializers.Serializer):
    id = serializers.UUIDField(help_text="Logo id.")
    image = serializers.CharField(help_text="Storage path of the image file.")
    url = serializers.URLField(help_text="Absolute URL of the image.")
    alt_text = serializers.CharField(help_text="Alternative text.")
    destination_url = serializers.CharField(
        allow_blank=True, help_text="Link target, or an empty string when the logo is not a link."
    )
    display_order = serializers.IntegerField(help_text="Position among the logos, ascending.")


class PublishedFooterDocumentLinkSerializer(serializers.Serializer):
    id = serializers.UUIDField(help_text="Document id.")
    title = serializers.CharField(help_text="Document title.")
    slug = serializers.SlugField(
        help_text="Value for `{slug}` in `GET /api/v1/footer/documents/{slug}/`."
    )
    path = serializers.CharField(help_text="`/` followed by the slug; the route a client may use for the page.")
    display_order = serializers.IntegerField(help_text="Position among the documents, ascending.")


@extend_schema_serializer(
    examples=[
        OpenApiExample(
            "Footer document",
            value={
                "id": "9b2d6a3e-5f1c-7a40-8b22-0c1d2e3f4a5b",
                "title": "Privacy",
                "slug": "privacy",
                "path": "/privacy",
                "display_order": 0,
                "content": {"blocks": [{"type": "paragraph", "data": {"text": "How we handle data."}}]},
            },
            response_only=True,
        )
    ]
)
class PublishedFooterDocumentSerializer(PublishedFooterDocumentLinkSerializer):
    content = serializers.DictField(
        help_text="Editor.js document (`{blocks: [...]}`) with media URLs resolved to absolute URLs."
    )


@extend_schema_serializer(
    examples=[
        OpenApiExample(
            "Published footer",
            value={
                "id": "5c1c0f6a-2b7d-7e11-9a33-4d5e6f708192",
                "name": "Global",
                "version": 4,
                "published_at": "2026-06-01T09:00:00Z",
                "logos": [
                    {
                        "id": "0a7e3c1d-8b24-7f65-a190-2b3c4d5e6f70",
                        "image": "footer/5c1c0f6a/logos/partner.png",
                        "url": "https://tosca.example/media/footer/5c1c0f6a/logos/partner.png",
                        "alt_text": "Partner",
                        "destination_url": "",
                        "display_order": 0,
                    }
                ],
                "documents": [
                    {
                        "id": "9b2d6a3e-5f1c-7a40-8b22-0c1d2e3f4a5b",
                        "title": "Privacy",
                        "slug": "privacy",
                        "path": "/privacy",
                        "display_order": 0,
                    }
                ],
            },
            response_only=True,
        )
    ]
)
class PublishedFooterSerializer(serializers.Serializer):
    """The published footer snapshot. Documents carry no `content`; fetch each by slug."""

    id = serializers.UUIDField(help_text="Footer id.")
    name = serializers.CharField(help_text="Footer name.")
    version = serializers.IntegerField(help_text="Publication counter; increases with every publish.")
    published_at = serializers.DateTimeField(help_text="Time of the publish that produced this snapshot.")
    logos = PublishedFooterLogoSerializer(many=True, help_text="Logos sorted by `display_order`.")
    documents = PublishedFooterDocumentLinkSerializer(
        many=True, help_text="Document links sorted by `display_order`, without content."
    )
