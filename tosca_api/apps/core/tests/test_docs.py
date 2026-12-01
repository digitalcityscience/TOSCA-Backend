import re
from pathlib import Path

from django.conf import settings
from django.urls import reverse
from rest_framework.test import APIClient
import pytest


@pytest.mark.django_db
def test_swagger_docs_accessible():
    client = APIClient()
    # /api/schema/
    response = client.get(reverse("schema"))
    assert response.status_code == 200
    assert "application/vnd.oai.openapi" in response["Content-Type"]

    # /api/docs/
    response = client.get(reverse("swagger-ui"))
    assert response.status_code == 200


def test_phase_image_schema_surfaces_are_documented(client):
    response = client.get(reverse("schema"))
    assert response.status_code == 200

    schema = response.content.decode()
    assert "hero_image_url" in schema
    assert "hero_image_alt" in schema
    assert "/api/v1/content/editorjs/upload-by-file/" in schema
    assert "/api/v1/content/editorjs/upload-by-url/" in schema
    assert "/api/v1/media/derivative/" in schema


def test_schema_includes_bearer_auth_scheme(client):
    """Regression test for issue 19: collapsing the duplicate
    SPECTACULAR_SETTINGS assignment in base.py must not drop the bearerAuth
    security scheme or the add_common_responses postprocessing hook.
    """
    response = client.get(reverse("schema"))
    assert response.status_code == 200

    schema = response.content.decode()
    assert "bearerAuth" in schema
    assert "bearerFormat: JWT" in schema


ENV_TEMPLATES = (".env.development.example", ".env.production.example")
CONFIG_REFERENCE = "docs/guides/configuration-reference.md"


def test_every_template_variable_is_in_the_configuration_reference():
    """A variable added to the env templates must be documented.

    The templates and the docs are not part of the released image, so the
    test skips there and runs from a checkout.
    """
    root = Path(settings.BASE_DIR).parent
    reference = root / CONFIG_REFERENCE
    templates = [root / name for name in ENV_TEMPLATES]
    if not reference.exists() or not all(path.exists() for path in templates):
        pytest.skip("env templates or docs are not available here")

    declared = set()
    for path in templates:
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r"^\s*#?\s*([A-Z][A-Z0-9_]*)=", line)
            if match:
                declared.add(match.group(1))

    documented = set(re.findall(r"`([A-Z][A-Z0-9_]*)`", reference.read_text(encoding="utf-8")))
    missing = sorted(declared - documented)
    assert not missing, f"Add these variables to {CONFIG_REFERENCE}: {missing}"
