from __future__ import annotations

from django.core.files.storage import default_storage
from django.http import FileResponse
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from tosca_api.apps.core.image_derivatives import (
    DerivativeFormatUnavailable,
    DerivativeSourceMissing,
    UnsupportedDerivativeFormat,
    UnsupportedDerivativeSource,
    UnsupportedDerivativeWidth,
    generate_derivative,
)


class ImageDerivativeView(APIView):
    authentication_classes = []
    permission_classes = []

    @extend_schema(
        tags=["media"],
        operation_id="media_image_derivative",
        summary="Serve an optimized image derivative",
        description=(
            "Anonymous: the view has no authentication or permission classes. Reads the original from the "
            "`default` storage alias by its storage path, encodes it as WebP or AVIF (optionally resized to a "
            "fixed width), caches the result and returns the image with `Cache-Control: public, max-age=31536000, "
            "immutable`. Story payloads do not embed derivative URLs; the `src` is the storage path of a media "
            "URL, for example `geostories/<id>/hero/image.jpg`."
        ),
        parameters=[
            OpenApiParameter(
                name="src",
                description="Storage path of the original image in the `default` storage alias, for example `geostories/<id>/hero/image.jpg`.",
                required=True,
                type=str,
            ),
            OpenApiParameter(
                name="fmt",
                description="Derivative format.",
                required=True,
                type=str,
                enum=["webp", "avif"],
            ),
            OpenApiParameter(
                name="w",
                description="Optional width in pixels; without it the original size is kept.",
                required=False,
                type=int,
                enum=[480, 960, 1440, 1920],
            ),
        ],
        responses={
            200: OpenApiResponse(description="Optimized image body, `image/webp` or `image/avif`."),
            400: OpenApiResponse(
                description="`src` or `fmt` missing, unsupported format, width or source path; body `{\"detail\": \"...\"}`."
            ),
            404: OpenApiResponse(description="Original image not found."),
            501: OpenApiResponse(description="Requested encoder is unavailable."),
        },
    )
    def get(self, request, *args, **kwargs):
        source = request.query_params.get("src")
        fmt = request.query_params.get("fmt")
        width = request.query_params.get("w")

        if not source or not fmt:
            return Response(
                {"detail": "Both 'src' and 'fmt' are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            result = generate_derivative(source, fmt=fmt, width=width or None)
        except (
            UnsupportedDerivativeFormat,
            UnsupportedDerivativeSource,
            UnsupportedDerivativeWidth,
        ) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except DerivativeSourceMissing:
            return Response(
                {"detail": "Original image not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except DerivativeFormatUnavailable as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_501_NOT_IMPLEMENTED)

        response = FileResponse(
            default_storage.open(result.storage_path, "rb"),
            content_type=result.content_type,
        )
        response["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
