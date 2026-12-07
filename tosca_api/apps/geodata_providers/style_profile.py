"""Style profile 1: warnings for the ``tosca:`` metadata keys of an MBStyle document.

Contract: ``docs/api/style-profile.md``; vocabulary: ``schemas/style-profile-1.schema.json``.
Warnings only: a style with problems is still saved and served.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).parent / "schemas" / "style-profile-1.schema.json"
DOCUMENT_KEYS = frozenset({"tosca:attributes"})
BACKEND_KEYS = ("tosca:member-id", "tosca:style-id", "tosca:scene-layer-id", "tosca:layer-id", "tosca:role")
LAYER_KEYS = frozenset({"tosca:legend-label", *BACKEND_KEYS})


@cache
def _validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))


def _layer_prefix(index: int, layer) -> str:
    layer_id = layer.get("id") if isinstance(layer, dict) else None
    suffix = f" (id {layer_id[:40]})" if isinstance(layer_id, str) else ""
    return f"layers[{index}]{suffix}"


def _path(parts) -> str:
    text = ""
    for part in parts:
        text += f"[{part}]" if isinstance(part, int) else f".{part}" if text else str(part)
    return text


def _describe(error) -> str:
    # Own wording: the library message would echo the offending value.
    if error.validator == "required":
        return "missing required field " + ", ".join(map(str, error.validator_value))
    if error.validator == "minLength":
        return "must be a non-empty string"
    if error.validator == "enum":
        return "must be one of " + ", ".join(map(str, error.validator_value))
    return f"must be of type {error.validator_value}"


def _unknown_keys(metadata: dict, known: frozenset, where: str) -> list[str]:
    return [
        f"{where}.{key}: unknown tosca: key (typo?)"
        for key in metadata
        if isinstance(key, str) and key.startswith("tosca:") and key not in known
    ]


def profile_warnings(document: dict) -> list[str]:
    """Return short messages for every way ``document`` breaks style profile 1."""
    if not isinstance(document, dict):
        return []
    warnings = []
    for error in sorted(_validator().iter_errors(document), key=lambda e: _path(e.absolute_path)):
        parts = list(error.absolute_path)
        if parts[:1] == ["layers"] and len(parts) > 1:
            layers = document["layers"]
            where = _layer_prefix(parts[1], layers[parts[1]]) + " " + _path(parts[2:])
        else:
            where = _path(parts)
        warnings.append(f"{where}: {_describe(error)}")

    metadata = document.get("metadata")
    if isinstance(metadata, dict):
        warnings += _unknown_keys(metadata, DOCUMENT_KEYS, "metadata")
        attributes = metadata.get("tosca:attributes")
        if isinstance(attributes, list):
            names = [a["name"] for a in attributes if isinstance(a, dict) and isinstance(a.get("name"), str)]
            for name in sorted({n for n in names if names.count(n) > 1}):
                warnings.append(f"metadata.tosca:attributes: duplicate name '{name[:40]}'")

    layers = document.get("layers")
    for index, layer in enumerate(layers if isinstance(layers, list) else []):
        layer_metadata = layer.get("metadata") if isinstance(layer, dict) else None
        if not isinstance(layer_metadata, dict):
            continue
        where = f"{_layer_prefix(index, layer)} metadata"
        warnings += _unknown_keys(layer_metadata, LAYER_KEYS, where)
        warnings += [
            f"{where}.{key}: set by the backend, which overwrites a hand-written value"
            for key in BACKEND_KEYS
            if key in layer_metadata
        ]
    return warnings
