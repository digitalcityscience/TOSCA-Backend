"""
EditorJS image authoring endpoints for feature-owned content.

Two upload routes match the ``@editorjs/image`` contract:

- ``POST /api/v1/content/editorjs/upload-by-file/`` — multipart, field ``image``
- ``POST /api/v1/content/editorjs/upload-by-url/`` — JSON ``{"url": "..."}``

A third route lists previously uploaded images so the admin UI can offer a
"select existing" picker:

- ``GET /api/v1/content/editorjs/media/``

All success bodies follow ``{"success": 1, "file": {"url", "mime", "width",
"height"}}``; failure bodies use ``{"success": 0, "error": "<msg>"}`` so the
EditorJS image tool can surface the message inline.
"""

from __future__ import annotations

import io
import ipaddress
import logging
import socket
import uuid
from typing import Iterable, Tuple
from urllib.parse import urlparse

import requests
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.storage import storages
from django.core.files.uploadedfile import SimpleUploadedFile
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework import status
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.pagination import LimitOffsetPagination
from django.db.models import Q
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from tosca_api.apps.core.image_policy import (
    MAX_FILE_SIZE_BYTES,
    validate_inline_image,
)
from tosca_api.apps.core.models import MediaAsset
from tosca_api.apps.organizations.permissions import get_request_org_context


logger = logging.getLogger(__name__)

_UPLOAD_SUBDIR = "geocontext/editorjs"
_DOWNLOAD_TIMEOUT_SECONDS = 5
_MAX_REDIRECTS = 1
_ALLOWED_REMOTE_SCHEMES = {"http", "https"}
_BLOCKED_URL_MESSAGE = "Remote URL resolves to a private or internal address."



class EditorJSUploadThrottle(UserRateThrottle):
    """Rate-limit the (expensive) EditorJS upload endpoints per user."""

    scope = "editorjs_upload"


class EditorJSMediaThrottle(UserRateThrottle):
    """Rate-limit the EditorJS media picker listing per user."""

    scope = "editorjs_media"


class EditorJSMediaPagination(LimitOffsetPagination):
    default_limit = 100
    max_limit = 100


_E401 = OpenApiResponse(description="Missing or invalid credentials.")
_E429 = OpenApiResponse(
    description="Rate limit exceeded for the caller (uploads 30 per minute, media listing 120 per minute by default)."
)


def _storage_for_alias(alias: str):
    return storages[alias]


_UPLOAD_SUCCESS_SERIALIZER = inline_serializer(
    name="EditorJSImageUploadSuccess",
    fields={
        "success": serializers.IntegerField(help_text="Always 1."),
        "file": inline_serializer(
            name="EditorJSImageFile",
            fields={
                "url": serializers.URLField(
                    help_text="Absolute URL of the stored image. In S3 mode it is presigned and short-lived."
                ),
                "mime": serializers.CharField(help_text="`image/jpeg`, `image/png` or `image/webp`."),
                "width": serializers.IntegerField(help_text="Width in pixels."),
                "height": serializers.IntegerField(help_text="Height in pixels."),
            },
            help_text="The stored image, in the shape Editor.js expects.",
        ),
    },
)
_UPLOAD_FAILURE_SERIALIZER = inline_serializer(
    name="EditorJSImageUploadFailure",
    fields={
        "success": serializers.IntegerField(help_text="Always 0."),
        "error": serializers.CharField(help_text="Message the Editor.js image tool shows inline."),
    },
)
_UPLOAD_BY_FILE_REQUEST_SERIALIZER = inline_serializer(
    name="EditorJSImageUploadByFileRequest",
    fields={
        "image": serializers.ImageField(
            help_text="Image file: JPEG, PNG or WebP, at most 8 MB, 200 to 6000 pixels per side. The legacy field name `file` is also accepted."
        )
    },
)
_UPLOAD_BY_URL_REQUEST_SERIALIZER = inline_serializer(
    name="EditorJSImageUploadByUrlRequest",
    fields={
        "url": serializers.URLField(
            help_text=(
                "Public http or https URL of the image to download and store. Same-origin URLs and URLs that "
                "resolve to private or internal addresses are refused; at most one redirect is followed."
            )
        )
    },
)
_MEDIA_LIBRARY_SERIALIZER = inline_serializer(
    name="EditorJSImageMediaLibrary",
    fields={
        "count": serializers.IntegerField(help_text="Total number of images visible to the caller."),
        "next": serializers.URLField(allow_null=True, help_text="URL of the next page, or null."),
        "previous": serializers.URLField(allow_null=True, help_text="URL of the previous page, or null."),
        "results": serializers.ListField(
            child=inline_serializer(
                name="EditorJSImageMediaItem",
                fields={
                    "url": serializers.URLField(
                        help_text="Absolute URL of the image. In S3 mode it is presigned and short-lived."
                    ),
                    "mime": serializers.CharField(help_text="Media type of the image."),
                    "width": serializers.IntegerField(help_text="Width in pixels."),
                    "height": serializers.IntegerField(help_text="Height in pixels."),
                    "name": serializers.CharField(help_text="Original file name, or the stored file name."),
                },
            ),
            help_text="Images of this page; at most 100 per page.",
        )
    },
)


def _absolute_url(
    request, storage_path: str, *, alias: str = MediaAsset.StorageAlias.PUBLIC
) -> str:
    # Under the s3 backend, every alias (default/media_public/media_archive)
    # produces a presigned Garage URL: Django is the only party that can mint
    # a usable URL, whether the asset is private (authorization-gated) or
    # public/published (publication-state-gated) -- Garage itself rejects
    # anonymous GETs on all three buckets. Under the filesystem backend
    # (local dev/tests) there is no signing at all. build_absolute_uri leaves
    # an already-absolute URL intact.
    logger.info("media_url.generate alias=%s path=%s", alias, storage_path)
    return request.build_absolute_uri(_storage_for_alias(alias).url(storage_path))


def _failure(message: str, *, http_status: int = status.HTTP_400_BAD_REQUEST) -> Response:
    return Response({"success": 0, "error": message}, status=http_status)


def _validation_error_message(exc: DjangoValidationError) -> str:
    if hasattr(exc, "message_dict"):
        parts: list[str] = []
        for messages in exc.message_dict.values():
            parts.extend(messages)
        return "; ".join(parts) or "Image rejected by validation policy."
    return "; ".join(exc.messages) or "Image rejected by validation policy."


def _store_validated_upload(file_obj, *, request, original_name: str | None = None) -> Response:
    """Validate, persist, and return the EditorJS success response.

    Security tickets S2: this upload has no owning Campaign/GeoStory yet --
    the image isn't embedded in any saved feature content until the
    author saves the story/event, so ``media_paths.resolve_entity`` has
    nothing to resolve against at this point (it matches on hero_image /
    embedded content references, neither of which exist yet). Every upload
    therefore lands in the **private** (``default``) alias unconditionally;
    once it's linked, ``core.media_lifecycle`` promotes it to the public
    alias iff the owning campaign is public AND the owning entity is
    published (the S2 truth table, ticket 13/14). Previously this always
    used ``media_public`` regardless of the eventual owning campaign's
    visibility -- the confirmed S2 root cause.
    """
    try:
        mime, (width, height) = validate_inline_image(file_obj)
    except DjangoValidationError as exc:
        return _failure(_validation_error_message(exc))

    extension = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
    }.get(mime, "")
    filename = f"{uuid.uuid4().hex}{extension or _suffix_from_name(original_name)}"
    relative_path = f"{_UPLOAD_SUBDIR}/{uuid.uuid4()}/{filename}"

    if hasattr(file_obj, "seek"):
        file_obj.seek(0)
    alias = MediaAsset.StorageAlias.DEFAULT
    storage = _storage_for_alias(alias)
    storage_path = storage.save(relative_path, file_obj)
    try:
        uploader = request.user if getattr(request.user, "_meta", None) else None
        MediaAsset.objects.create(
            storage_path=storage_path,
            original_name=original_name or "",
            mime=mime,
            width=width,
            height=height,
            size=storage.size(storage_path),
            uploader=uploader,
            storage_alias=alias,
        )
    except Exception:
        # Object storage and the database cannot share a transaction. Compensate
        # a failed metadata write so an upload never leaves an invisible S3
        # object behind. Preserve the original exception if cleanup also fails;
        # the reconciliation command can report and recover that rare case.
        try:
            storage.delete(storage_path)
        except Exception:
            logger.exception(
                "media_upload.rollback_failed alias=%s path=%s", alias, storage_path
            )
        raise

    return Response(
        {
            "success": 1,
            "file": {
                "url": _absolute_url(request, storage_path, alias=alias),
                "mime": mime,
                "width": width,
                "height": height,
            },
        }
    )


def _suffix_from_name(name: str | None) -> str:
    if not name or "." not in name:
        return ""
    suffix = name.rsplit(".", 1)[-1].lower()
    return f".{suffix}" if suffix.isalnum() and len(suffix) <= 5 else ""


class EditorJSImageUploadByFileView(APIView):
    """``@editorjs/image`` ``byFile`` endpoint."""

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]
    throttle_classes = [EditorJSUploadThrottle]

    @extend_schema(
        tags=["content"],
        summary="Upload an Editor.js image file",
        description=(
            "Authenticated; rate-limited per user. Multipart upload for the `@editorjs/image` `byFile` contract. "
            "The image is validated (JPEG, PNG or WebP, at most 8 MB, 200 to 6000 pixels per side) and stored "
            "privately; it becomes public only when the story or event that embeds it is published in a public "
            "campaign. Failures use `{\"success\": 0, \"error\": \"...\"}`. The same operation is also served "
            "at the deprecated alias `/api/v1/geocontext/editorjs/upload-by-file/`."
        ),
        request={"multipart/form-data": _UPLOAD_BY_FILE_REQUEST_SERIALIZER},
        responses={
            200: OpenApiResponse(
                response=_UPLOAD_SUCCESS_SERIALIZER,
                examples=[
                    OpenApiExample(
                        "Uploaded",
                        value={
                            "success": 1,
                            "file": {
                                "url": "https://example.test/media/geocontext/editorjs/context/image.png",
                                "mime": "image/png",
                                "width": 800,
                                "height": 600,
                            },
                        },
                    )
                ],
            ),
            400: OpenApiResponse(
                response=_UPLOAD_FAILURE_SERIALIZER,
                description="No file, or the image was rejected by the image policy.",
            ),
            401: _E401,
            429: _E429,
        },
    )
    def post(self, request, *args, **kwargs):
        # ``@editorjs/image`` defaults the multipart field name to ``image``;
        # accept legacy ``file`` for resilience.
        upload = request.FILES.get("image") or request.FILES.get("file")
        if upload is None:
            return _failure("No file uploaded.")
        return _store_validated_upload(upload, request=request, original_name=upload.name)


class EditorJSImageUploadByUrlView(APIView):
    """``@editorjs/image`` ``byUrl`` endpoint — downloads and rehosts."""

    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]
    throttle_classes = [EditorJSUploadThrottle]

    @extend_schema(
        tags=["content"],
        summary="Upload an Editor.js image from a remote URL",
        description=(
            "Authenticated; rate-limited per user. For the `@editorjs/image` `byUrl` contract: the server downloads "
            "the image (5 second timeout, 8 MB cap) and stores it like an uploaded file, privately until the "
            "embedding content is published in a public campaign. Failures use `{\"success\": 0, \"error\": "
            "\"...\"}`. The same operation is also served at the deprecated alias "
            "`/api/v1/geocontext/editorjs/upload-by-url/`."
        ),
        request=_UPLOAD_BY_URL_REQUEST_SERIALIZER,
        responses={
            200: OpenApiResponse(response=_UPLOAD_SUCCESS_SERIALIZER),
            400: OpenApiResponse(
                response=_UPLOAD_FAILURE_SERIALIZER,
                description="Missing or disallowed URL, failed download, or the image was rejected by the image policy.",
            ),
            401: _E401,
            429: _E429,
        },
        examples=[
            OpenApiExample(
                "Remote upload request",
                value={"url": "https://remote.example.test/photos/inline.webp"},
                request_only=True,
            ),
            OpenApiExample(
                "Uploaded remote image",
                value={
                    "success": 1,
                    "file": {
                        "url": "https://example.test/media/geocontext/editorjs/context/inline.webp",
                        "mime": "image/webp",
                        "width": 960,
                        "height": 640,
                    },
                },
                response_only=True,
            ),
        ],
    )
    def post(self, request, *args, **kwargs):
        url = (request.data or {}).get("url")
        if not isinstance(url, str) or not url.strip():
            return _failure("Missing 'url'.")

        parsed = urlparse(url)
        if parsed.scheme not in _ALLOWED_REMOTE_SCHEMES:
            return _failure(f"URL scheme '{parsed.scheme}' is not allowed.")

        # Block self-rehost loops: same-origin URLs would just copy our own
        # files. Authors can paste them but the right path is the picker.
        if _is_same_origin(parsed, request):
            return _failure("Same-origin URLs are not accepted; use the picker.")

        try:
            content, original_name = _download_with_caps(url)
        except _DownloadError as exc:
            return _failure(str(exc))

        # Wrap downloaded bytes as an UploadedFile so the validator sees a
        # familiar interface.
        wrapped = SimpleUploadedFile(
            name=original_name or "remote-image",
            content=content,
            content_type="application/octet-stream",
        )
        return _store_validated_upload(wrapped, request=request, original_name=original_name)


class EditorJSImageLibraryView(APIView):
    """List previously uploaded EditorJS images for the admin picker."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [EditorJSMediaThrottle]
    pagination_class = EditorJSMediaPagination

    @extend_schema(
        tags=["content"],
        summary="List uploaded Editor.js images",
        description=(
            "Authenticated; rate-limited per user. Lists previously uploaded Editor.js images for a "
            "\"select existing\" picker. Callers see their own uploads plus images of their organization; "
            "platform-exempt roles see all. Uses limit/offset pagination. The same operation is also served at "
            "the deprecated alias `/api/v1/geocontext/editorjs/media/`."
        ),
        parameters=[
            OpenApiParameter(
                "limit",
                OpenApiTypes.INT,
                OpenApiParameter.QUERY,
                description="Page size, 1 to 100; default 100.",
            ),
            OpenApiParameter(
                "offset",
                OpenApiTypes.INT,
                OpenApiParameter.QUERY,
                description="Number of images to skip; default 0.",
            ),
        ],
        responses={200: _MEDIA_LIBRARY_SERIALIZER, 401: _E401, 429: _E429},
    )
    def get(self, request, *args, **kwargs):
        prefix = f"{_UPLOAD_SUBDIR}/"
        assets = MediaAsset.objects.filter(storage_path__startswith=prefix)
        # Only the caller's own uploads and their organization's images: the
        # library hands out working (presigned) links, so another
        # organization's draft/private images must never be listed.
        _roles, org_slug, exempt = get_request_org_context(request)
        if not exempt:
            visible = Q(uploader=request.user)
            if org_slug:
                visible |= Q(owner_org__slug=org_slug) | Q(campaign__organization__slug=org_slug)
            assets = assets.filter(visible)
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(assets, request, view=self)
        items = list(_list_existing_uploads(request, assets=page))
        return paginator.get_paginated_response(items)


def _list_existing_uploads(request, *, assets: Iterable[MediaAsset]) -> Iterable[dict]:
    for asset in assets:
        yield {
            "url": _absolute_url(request, asset.storage_path, alias=asset.storage_alias),
            "mime": asset.mime,
            "width": asset.width,
            "height": asset.height,
            "name": asset.original_name or asset.storage_path.rsplit("/", 1)[-1],
        }


def _is_same_origin(parsed_url, request) -> bool:
    request_host = request.get_host().split(":")[0]
    return (parsed_url.hostname or "").lower() == request_host.lower()


class _DownloadError(Exception):
    pass


def _ip_is_blocked(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        # Unparseable address — treat as unsafe rather than let it through.
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def _resolve_host_ips(host: str) -> list[str]:
    """Resolve a hostname to every address it maps to (IPv4 and IPv6)."""
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def _assert_public_url(url: str) -> None:
    """Reject URLs that target loopback, private, link-local, or reserved hosts.

    Blocks the cloud metadata endpoint (169.254.169.254) and SSRF into internal
    services. Direct IP literals are checked without DNS; hostnames are resolved
    and every returned address must be public. A hostname that cannot be
    resolved is left to fail at connection time — it cannot reach an internal
    target on its own.
    """
    host = urlparse(url).hostname
    if not host:
        raise _DownloadError("Remote URL has no host.")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if _ip_is_blocked(str(literal)):
            raise _DownloadError(_BLOCKED_URL_MESSAGE)
        return
    try:
        resolved = _resolve_host_ips(host)
    except OSError:
        return
    if any(_ip_is_blocked(ip) for ip in resolved):
        raise _DownloadError(_BLOCKED_URL_MESSAGE)


def _download_with_caps(url: str) -> Tuple[bytes, str]:
    """Stream-download with SSRF, size, timeout, and redirect caps."""
    # Redirects are followed by hand so that every hop is validated *before*
    # it is requested: with automatic redirects an intermediate hop to an
    # internal host would already have been called (blind SSRF) by the time
    # only the final URL was checked.
    current = url
    for _hop in range(_MAX_REDIRECTS + 1):
        scheme = urlparse(current).scheme
        if scheme not in _ALLOWED_REMOTE_SCHEMES:
            raise _DownloadError(f"Redirect target uses disallowed scheme '{scheme}'.")
        _assert_public_url(current)
        try:
            resp = requests.get(
                current,
                stream=True,
                timeout=_DOWNLOAD_TIMEOUT_SECONDS,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            logger.info("Remote image download failed: %s", exc)
            raise _DownloadError("Download failed.") from exc
        if not resp.is_redirect:
            break
        location = resp.headers.get("Location", "")
        resp.close()
        if not location:
            raise _DownloadError("Remote URL redirected without a target.")
        current = requests.compat.urljoin(current, location)
    else:
        raise _DownloadError("Too many redirects on remote URL.")
    if resp.status_code != 200:
        raise _DownloadError(f"Remote URL returned status {resp.status_code}.")

    buf = io.BytesIO()
    received = 0
    for chunk in resp.iter_content(chunk_size=64 * 1024):
        if not chunk:
            continue
        received += len(chunk)
        if received > MAX_FILE_SIZE_BYTES:
            raise _DownloadError(f"Remote file exceeds {MAX_FILE_SIZE_BYTES} bytes.")
        buf.write(chunk)

    name_guess = urlparse(url).path.rsplit("/", 1)[-1] or "remote-image"
    return buf.getvalue(), name_guess
