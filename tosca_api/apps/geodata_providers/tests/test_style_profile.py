import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest
from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory
from jsonschema import Draft202012Validator

from tosca_api.apps.geodata_providers.admin import StyleAdmin, StyleAdminForm
from tosca_api.apps.geodata_providers.models import GeodataEngine, Style
from tosca_api.apps.geodata_providers.services.commands.style_validation_service import (
    StyleValidationService,
)
from tosca_api.apps.geodata_providers.style_profile import SCHEMA_PATH, profile_warnings

DOCS = Path(__file__).resolve().parents[4] / "docs" / "api" / "style-profile.md"


def style(metadata=None, layer_metadata=None):
    layer = {"id": "noise-fill", "type": "fill"}
    if layer_metadata is not None:
        layer["metadata"] = layer_metadata
    document = {"version": 8, "layers": [layer]}
    if metadata is not None:
        document["metadata"] = metadata
    return document


def test_schema_is_a_valid_draft_2020_12_schema():
    Draft202012Validator.check_schema(json.loads(SCHEMA_PATH.read_text()))


def test_documented_example_has_no_warnings():
    example = re.search(r"```json\n(.*?)```", DOCS.read_text(), re.S).group(1)
    assert profile_warnings(json.loads(example)) == []


def test_style_without_tosca_keys_has_no_warnings():
    assert profile_warnings(style({"other": 1}, {"title": "x"})) == []
    assert profile_warnings([]) == []


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        (
            style({"tosca:attributes": [{"name": "a"}, {"name": ""}]}),
            "metadata.tosca:attributes[1].name: must be a non-empty string",
        ),
        (
            style({"tosca:attributes": [{"labels": {}}]}),
            "metadata.tosca:attributes[0]: missing required field name",
        ),
        (
            style({"tosca:attributes": [{"name": "a", "labels": {"en": 1}}]}),
            "metadata.tosca:attributes[0].labels.en: must be of type string",
        ),
        (
            style({"tosca:attributes": "name"}),
            "metadata.tosca:attributes: must be of type array",
        ),
        (
            style(layer_metadata={"tosca:legend-label": ""}),
            "layers[0] (id noise-fill) metadata.tosca:legend-label: must be a non-empty string",
        ),
        (
            style({"tosca:attribute": []}),
            "metadata.tosca:attribute: unknown tosca: key (typo?)",
        ),
        (
            style(layer_metadata={"tosca:legend": "x"}),
            "layers[0] (id noise-fill) metadata.tosca:legend: unknown tosca: key (typo?)",
        ),
        (
            style(layer_metadata={"tosca:style-id": "7"}),
            "layers[0] (id noise-fill) metadata.tosca:style-id: set by the backend, which overwrites a hand-written value",
        ),
        (
            style({"tosca:attributes": [{"name": "a"}, {"name": "a"}]}),
            "metadata.tosca:attributes: duplicate name 'a'",
        ),
    ],
)
def test_warning_names_its_location(document, expected):
    assert profile_warnings(document) == [expected]


def test_style_with_warnings_is_still_valid():
    content = json.dumps(style({"tosca:attributes": "broken"}))
    result = StyleValidationService.validate(content=content, style_format="mbstyle")
    assert result["valid"] is True
    assert result["errors"] == []
    assert len(result["warnings"]) == 1


@pytest.fixture
def save_style(db):
    user = User.objects.create_user(username="styler", password="x")
    engine = GeodataEngine.objects.create(
        name="Profile Engine", base_url="http://example.com/geoserver",
        public_url="http://example.com/geoserver", admin_username="a",
        admin_password="b", is_active=True, created_by=user,
    )

    def save(document, name):
        form = StyleAdminForm(data={
            "geodata_engine": str(engine.pk), "name": name, "title": name,
            "format": "mbstyle", "file_name": f"{name}.json",
            "file_content": json.dumps(document),
        })
        assert form.is_valid(), form.errors
        request = RequestFactory().post("/admin/")
        request.user = user
        request.session = {}
        request._messages = FallbackStorage(request)
        model_admin = StyleAdmin(Style, AdminSite())
        with patch.object(StyleAdmin, "_sync_remote_if_supported"):
            model_admin.save_model(request, form.save(commit=False), form, False)
        return [str(m) for m in get_messages(request)]

    return save


def test_admin_save_with_malformed_attributes_saves_and_warns(save_style):
    messages_ = save_style(style({"tosca:attributes": [{"name": ""}]}), "broken")
    assert Style.objects.filter(name="broken", validation_state="VALID").exists()
    assert len(messages_) == 1
    assert "Style profile 1" in messages_[0]
    assert "metadata.tosca:attributes[0].name" in messages_[0]


def test_admin_save_caps_the_listed_warnings(save_style):
    messages_ = save_style(style({f"tosca:typo{i}": 1 for i in range(13)}), "many")
    assert "and 3 more" in messages_[0]


def test_admin_save_without_tosca_keys_adds_no_message(save_style):
    assert save_style(style(), "plain") == []
