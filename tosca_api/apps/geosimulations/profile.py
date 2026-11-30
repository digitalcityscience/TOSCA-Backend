"""TOSCA simulation profile 1: ``x-ui`` per input, ``x-tosca`` per process.

Contract: ``docs/development/geosimulations-simulation-profile.md``; vocabulary:
``schemas/simulation-profile-1.schema.json``. Pure functions, used by the
runner sync (``ogc_runner.model_fields``), run start (``jobs.resolve_parameters``),
the facade and ``validate_simulation_contract``.

Everything here reads untrusted input (a runner's process description, a
user's parameters): declarations are schema-validated and size-capped, and
input schemas may not use ``$ref``, regular expressions or deep nesting.
"""

from __future__ import annotations

import copy
import json
import math
import sqlite3
from contextlib import closing
from functools import cache
from pathlib import Path

from django.contrib.gis.gdal import GDALException
from django.contrib.gis.geos import GEOSException, GEOSGeometry, Polygon
from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).parent / "schemas" / "simulation-profile-1.schema.json"
HARD_MAX_EDITS = 500
DEFAULT_MAX_ITEMS = 100
DEFAULT_MAX_AREA_KM2 = 4
DEFAULT_STUDY_AREA_KM2 = 100  # a study area without x-ui.maxAreaKm2 (the schema allows up to 1000)
EARTH_RADIUS_KM = 6371.0088
FORMAT_WIDGETS = {
    "date": "date",
    "date-time": "date-time",
    "geojson-geometry": "geometry",
    "geojson-feature-collection": "feature-collection",
    "ogc-bbox": "bbox",
}
TYPE_WIDGETS = {"number": "number", "integer": "integer", "string": "text", "boolean": "switch"}
SCALAR_TYPES = {"number", "integer", "string", "boolean"}
FIXED_VALUES = {"feature-select": "featureSelectValue", "feature-edits": "changeSetValue"}
# Runner-declared input schemas are validated in request workers (see _unsafe_keyword).
UNSAFE_KEYWORDS = frozenset({"pattern", "patternProperties", "propertyNames", "$ref", "$dynamicRef"})
NAME_MAPS = frozenset({"properties", "$defs", "definitions", "dependentSchemas"})
LITERAL_KEYWORDS = frozenset({"enum", "const", "default", "examples", "x-ui"})
MAX_SCHEMA_DEPTH = 12
STUDY_AREA = "study-area"
STUDY_AREA_TYPES = ("Polygon", "MultiPolygon")
EQUAL_AREA_SRID = 6933  # WGS 84 / NSIDC EASE-Grid 2.0 Global, for areas in m²


class ProfileError(ValueError):
    """The process breaks the profile; ``problems`` lists each problem."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@cache
def profile_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@cache
def _validator(definition: str) -> Draft202012Validator:
    return Draft202012Validator({**profile_schema(), "$ref": f"#/$defs/{definition}"})


def _short(message: str) -> str:
    # Messages quote the offending value first ("[...] is too long"): keep both ends.
    return message if len(message) <= 300 else f"{message[:150]} … {message[-120:]}"


def _errors(validator, instance, where: str) -> list[str]:
    found = sorted(validator.iter_errors(instance), key=lambda error: [str(part) for part in error.absolute_path])
    return [
        f"{'.'.join([where, *(str(part) for part in error.absolute_path)]).strip('.') or 'value'}: {_short(error.message)}"
        for error in found
    ]


# -- reading a process description ---------------------------------------------------


def declarations(description: dict) -> dict:
    """The process's validated ``x-tosca`` member (``{}`` without one); raises ``ProfileError``."""
    declared = description.get("x-tosca")
    if declared is None:
        return {}
    problems = _errors(_validator("xTosca"), declared, "x-tosca")
    if not problems:
        for key, field in (("outputs", "role"), ("referenceLayers", "id"), ("dataNeeds", "id"), ("dataNeeds", "input")):
            names = [item[field] for item in declared.get(key, [])]
            if len(names) != len(set(names)):
                problems.append(f"x-tosca.{key}: each {field} must be unique.")
        for layer in declared.get("referenceLayers", []):
            editable = layer.get("editable", {}).get("properties", {})
            if set(editable.get("required", [])) - set(editable.get("properties", {})):
                problems.append(f"x-tosca.referenceLayers {layer['id']!r}: required names an undeclared property.")
            if layer["idProperty"] in editable.get("properties", {}):
                problems.append(f"x-tosca.referenceLayers {layer['id']!r}: idProperty must not be editable.")
        layers = {layer["id"]: layer for layer in declared.get("referenceLayers", [])}
        for need in declared.get("dataNeeds", []):
            where = f"x-tosca.dataNeeds {need['id']!r}"
            schema = need.get("properties", {})
            if set(schema.get("required", [])) - set(schema.get("properties", {})):
                problems.append(f"{where}: required names an undeclared property.")
            if need.get("idProperty") in schema.get("properties", {}):
                problems.append(f"{where}: idProperty must not also be a property.")
            same = layers.get(need["id"])
            if same and (same["geometryType"], same["idProperty"]) != (need.get("geometryType"), need.get("idProperty")):
                problems.append(f"{where}: geometryType and idProperty must match reference layer {need['id']!r}.")
            creatable = (same or {}).get("editable", {})
            if need["kind"] == "vector" and "tosca" in need["providers"] and creatable.get("create"):
                # TOSCA exports features users create: each must get every required attribute.
                editable = creatable.get("properties", {}).get("properties", {})
                for name in schema.get("required", []):
                    if name not in editable and "default" not in schema.get("properties", {}).get(name, {}):
                        problems.append(
                            f"{where}: required attribute {name!r} is neither editable on reference layer "
                            f"{need['id']!r} nor has a default, so new features would lack it."
                        )
    if problems:
        raise ProfileError(problems)
    return declared


def widget(schema: dict) -> str | None:
    """The input's widget: ``x-ui.widget``, then ``format``, then ``enum``, then ``type`` (spec section 1)."""
    ui = schema.get("x-ui")
    if isinstance(ui, dict) and isinstance(ui.get("widget"), str):
        return ui["widget"]
    if schema.get("format") in FORMAT_WIDGETS:
        return FORMAT_WIDGETS[schema["format"]]
    if "enum" in schema:
        return "select"
    kind = schema.get("type")
    if kind == "array":
        items = schema.get("items")
        if isinstance(items, dict) and (items.get("type") in SCALAR_TYPES or "enum" in items):
            return "list"
        return None
    return TYPE_WIDGETS.get(kind) if isinstance(kind, str) else None


def _unsafe_keyword(schema: dict) -> str | None:
    """The first keyword a request worker cannot validate safely, or ``None``.

    Python's ``re`` has no timeout (``pattern``, ``patternProperties``,
    ``propertyNames``) and refs can recurse. Iterative, so deep nesting cannot
    exhaust the stack. Keys of name maps (``properties``, ``$defs``) and
    literal values (``enum``, ``default``, ...) are not keywords.
    """
    stack = [(schema, 1, "schema")]
    while stack:
        node, depth, kind = stack.pop()
        if depth > MAX_SCHEMA_DEPTH:
            return "nesting"
        if isinstance(node, list):
            stack += [(item, depth + 1, "literal" if kind == "literal" else "schema") for item in node]
        elif isinstance(node, dict):
            for key, value in node.items():
                if kind == "schema" and key in UNSAFE_KEYWORDS:
                    return key
                if kind != "schema":
                    stack.append((value, depth + 1, "literal" if kind == "literal" else "schema"))
                else:
                    child = "names" if key in NAME_MAPS else "literal" if key in LITERAL_KEYWORDS else "schema"
                    stack.append((value, depth + 1, child))
    return None


def input_schema(name: str, schema: dict, declared: dict, *, many: bool = False, warnings: list | None = None) -> dict:
    """The schema TOSCA stores for one input; raises ``ProfileError`` naming the input.

    Refuses keywords that are unsafe to validate (``_unsafe_keyword``), checks
    ``x-ui`` and ``x-ui.layer`` naming a declared reference layer, and replaces
    the value schema of ``feature-select`` / ``feature-edits`` inputs with the
    profile's fixed one. With a ``warnings`` list (a process that does not
    declare profile 1), invalid ``x-ui`` is dropped and its problems appended
    there instead of raised.
    """
    where = f"Input {name!r}"
    keyword = _unsafe_keyword(schema)
    if keyword == "nesting":
        raise ProfileError([f"{where}: the schema is nested deeper than {MAX_SCHEMA_DEPTH} levels."])
    if keyword:
        raise ProfileError([f"{where}: {keyword} is not supported in input schemas."])
    if schema.get("x-ui") is None:
        return schema
    try:
        return _with_ui(where, schema, declared, many)
    except ProfileError as exc:
        if warnings is None:
            raise
        warnings += [f"{problem} (x-ui ignored)" for problem in exc.problems]
        return {key: value for key, value in schema.items() if key != "x-ui"}


def _with_ui(where: str, schema: dict, declared: dict, many: bool) -> dict:
    ui = schema["x-ui"]
    problems = _errors(_validator("xUi"), ui, "x-ui")
    if problems:
        raise ProfileError([f"{where}: {problem}" for problem in problems])
    layers = {layer["id"]: layer for layer in declared.get("referenceLayers", [])}
    chosen = widget(schema)
    if chosen in FIXED_VALUES and "layer" not in ui:
        raise ProfileError([f"{where}: a {chosen} input needs x-ui.layer."])
    if "layer" in ui and ui["layer"] not in layers:
        raise ProfileError([f"{where}: x-ui.layer {ui['layer']!r} is not a declared reference layer."])
    if chosen not in FIXED_VALUES:
        return schema
    if many:
        raise ProfileError([f"{where}: a {chosen} input takes one value (maxOccurs 1)."])
    if chosen == "feature-edits" and not layers[ui["layer"]].get("editable"):
        raise ProfileError([f"{where}: reference layer {ui['layer']!r} is not editable."])
    fixed = copy.deepcopy(profile_schema()["$defs"][FIXED_VALUES[chosen]])
    fixed.pop("description")
    if chosen == "feature-select":
        fixed["maxItems"] = ui.get("maxItems", DEFAULT_MAX_ITEMS)
    else:
        for key in ("deleted", "updated", "created"):
            fixed["properties"][key]["maxItems"] = ui.get("maxEdits", HARD_MAX_EDITS)
    return {**fixed, **{key: schema[key] for key in ("title", "description", "x-ui") if key in schema}}


def process_extras(model) -> dict:
    """Members the facade adds to the model's process description (``x-tosca``; ``{}`` without declarations).

    The runner's ``reference.href`` stays private; ``x-ui`` already travels
    inside the input schemas (``parameter_schema``).
    """
    if not (model.expected_outputs or model.reference_layers):
        return {}
    return {"x-tosca": {"profile": 1, "outputs": model.expected_outputs, "referenceLayers": model.reference_layers}}


# -- validating run parameters ---------------------------------------------------------


def value_errors(model, parameters: dict) -> list[str]:
    """Profile rules JSON Schema cannot express, as ``"path: message"`` (spec "TOSCA validates")."""
    properties = (model.parameter_schema or {}).get("properties") or {}
    layers = {layer["id"]: layer for layer in model.reference_layers or []}
    errors: list[str] = []
    for name, value in parameters.items():
        prop = properties.get(name)
        if not isinstance(prop, dict):
            continue
        ui = prop.get("x-ui") if isinstance(prop.get("x-ui"), dict) else {}
        chosen = widget(prop)
        if chosen == "feature-edits":
            bounds = model.reference_run.bounds if model.reference_run_id else None
            errors += _change_set_errors(name, value, ui, layers.get(ui.get("layer")), bounds)
        elif chosen in ("geometry", "feature-collection") and ui.get("geometryTypes") and isinstance(value, dict):
            features = value.get("features") if isinstance(value.get("features"), list) else []
            geometries = [value] if chosen == "geometry" else [
                feature.get("geometry") if isinstance(feature, dict) else None for feature in features
            ]
            if any(not isinstance(g, dict) or g.get("type") not in ui["geometryTypes"] for g in geometries):
                errors.append(f"{name}: geometries must be of type {', '.join(ui['geometryTypes'])}.")
    name = study_area_input(model)
    if name not in parameters:
        return errors
    try:
        area = area_geometry(parameters[name])
    except ValueError as exc:
        return [*errors, f"{name}: {exc}"]
    max_area = properties[name]["x-ui"].get("maxAreaKm2", DEFAULT_STUDY_AREA_KM2)
    if area.transform(EQUAL_AREA_SRID, clone=True).area / 1e6 > max_area:
        errors.append(f"{name}: larger than {max_area} km².")
    for edits, value in parameters.items():
        box = value.get("area") if isinstance(value, dict) else None
        if widget(properties.get(edits) or {}) != "feature-edits" or not _numbers(box, 4):
            continue
        if not area.covers(Polygon.from_bbox(box)):
            errors.append(f"{edits}.area: must lie inside the study area ({name}).")
    return errors


def study_area_input(model) -> str | None:
    """The input with ``x-ui.role: "study-area"`` (at most one, checked at sync), or ``None``."""
    properties = (model.parameter_schema or {}).get("properties") or {}
    return next(
        (
            name
            for name, prop in properties.items()
            if isinstance(prop, dict) and isinstance(prop.get("x-ui"), dict) and prop["x-ui"].get("role") == STUDY_AREA
        ),
        None,
    )


def edits_inputs(model, layer_id: str) -> list[str]:
    """The ``feature-edits`` inputs that edit reference layer ``layer_id``."""
    properties = (model.parameter_schema or {}).get("properties") or {}
    return [
        name
        for name, prop in properties.items()
        if isinstance(prop, dict) and widget(prop) == "feature-edits" and prop["x-ui"].get("layer") == layer_id
    ]


def _numbers(value, count: int) -> bool:
    return (
        isinstance(value, list)
        and len(value) == count
        and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value)
    )


def area_geometry(value) -> Polygon:
    """A study area value (``{"bbox": [w, s, e, n]}`` or a GeoJSON polygon) as a valid EPSG:4326 geometry.

    Raises ``ValueError`` with a message for the user.
    """
    if isinstance(value, dict) and "bbox" in value:
        box = value["bbox"]
        if not _numbers(box, 4) or not (-180 <= box[0] < box[2] <= 180 and -90 <= box[1] < box[3] <= 90):
            raise ValueError("bbox must be [west, south, east, north] in degrees with west < east and south < north.")
        geometry = Polygon.from_bbox(box)
    else:
        try:
            geometry = GEOSGeometry(json.dumps(value))
        except (GDALException, GEOSException, ValueError, TypeError):
            raise ValueError("not a valid GeoJSON geometry.") from None
        if geometry.geom_type not in STUDY_AREA_TYPES or not geometry.valid:
            raise ValueError("must be a valid Polygon or MultiPolygon.")
        west, south, east, north = geometry.extent
        if not (-180 <= west and east <= 180 and -90 <= south and north <= 90):
            raise ValueError("coordinates must be longitude and latitude in degrees.")
    geometry.srid = 4326
    return geometry


def _area_km2(west, south, east, north) -> float:
    return (
        EARTH_RADIUS_KM**2
        * math.radians(east - west)
        * (math.sin(math.radians(north)) - math.sin(math.radians(south)))
    )


def _change_set_errors(name: str, value, ui: dict, layer: dict | None, bounds) -> list[str]:
    errors = _errors(_validator("changeSetValue"), value, name)
    if errors:
        return errors
    if layer is None:
        return [f"{name}: the input's reference layer is unknown, so edits cannot be checked."]
    west, south, east, north = value["area"]
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        return [f"{name}.area: must be [west, south, east, north] in degrees with west < east and south < north."]
    max_area = ui.get("maxAreaKm2", DEFAULT_MAX_AREA_KM2)
    if _area_km2(west, south, east, north) > max_area:
        errors.append(f"{name}.area: larger than {max_area} km².")
    if bounds and not (bounds[0] <= west and bounds[1] <= south and east <= bounds[2] and north <= bounds[3]):
        errors.append(f"{name}.area: outside the model's bounds.")
    deleted, updated, created = (value.get(key, []) for key in ("deleted", "updated", "created"))
    max_edits = min(ui.get("maxEdits", HARD_MAX_EDITS), HARD_MAX_EDITS)
    if len(deleted) + len(updated) + len(created) > max_edits:
        errors.append(f"{name}: at most {max_edits} edits per run.")
    updated_ids = [item["id"] for item in updated]
    if len(set(updated_ids)) != len(updated_ids):
        errors.append(f"{name}.updated: each id may appear only once.")
    if set(updated_ids) & set(deleted):
        errors.append(f"{name}: a feature cannot be both updated and deleted.")
    editable = layer.get("editable") or {}
    if deleted and not editable.get("delete"):
        errors.append(f"{name}.deleted: this layer does not allow deleting features.")
    if created and not editable.get("create"):
        errors.append(f"{name}.created: this layer does not allow new features.")
    allowed = editable.get("properties") or {"type": "object", "properties": {}}
    properties = Draft202012Validator({**allowed, "additionalProperties": False})
    # An update carries only the changed attributes, so "required" applies to new features only.
    changed = Draft202012Validator({**allowed, "additionalProperties": False, "required": []})
    for index, item in enumerate(updated):
        errors += _errors(changed, item["properties"], f"{name}.updated.{index}.properties")
    box = Polygon.from_bbox((west, south, east, north))
    for index, feature in enumerate(created):
        where = f"{name}.created.{index}"
        errors += _errors(properties, feature["properties"], f"{where}.properties")
        try:
            geometry = GEOSGeometry(json.dumps(feature["geometry"]))
        except (GDALException, GEOSException, ValueError, TypeError):
            errors.append(f"{where}.geometry: not a valid GeoJSON geometry.")
            continue
        if geometry.geom_type != layer["geometryType"]:
            errors.append(f"{where}.geometry: must be a {layer['geometryType']}.")
        elif not geometry.valid or not box.covers(geometry):
            errors.append(f"{where}.geometry: must be valid and lie inside the edit area.")
    return errors


# -- reference package -------------------------------------------------------------------


def reference_package_errors(layers: list[dict], package) -> list[str]:
    """Problems of a validated reference package (``packages.ValidatedPackage``) against ``referenceLayers``.

    Each layer needs a ``vector_layer`` output with ``role`` = layer id whose
    features carry the layer's ``idProperty`` attribute.
    """
    outputs = {output["role"]: output for output in package.outputs}
    errors = []
    for layer in layers:
        output = outputs.get(layer["id"])
        if output is None or output["kind"] != "vector_layer":
            errors.append(f"reference package: layer {layer['id']!r} needs a vector_layer output with that role.")
            continue
        path = package.file(output["path"])
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as connection:
            columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{output["layer"]}")')}
        if layer["idProperty"] not in columns:
            errors.append(f"reference package: layer {layer['id']!r} has no {layer['idProperty']!r} attribute.")
    return errors
