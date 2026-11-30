"""Data needs (``x-tosca.dataNeeds``): TOSCA layers that provide a process's data.

Contract: ``docs/development/geosimulations-simulation-data-needs.md``. An admin binds a
PostGIS ``Layer`` to a need (``SimulationDataBinding``). For each run TOSCA
then exports the layer (attributes renamed and values mapped, clipped to the
study area, the run's edits applied) as a GeoPackage that the runner fetches
through an expiring link, and it builds the model's reference run from it.

Security: column names come only from the binding and are checked against the
table's real columns; identifiers are quoted by psycopg (``sql.Identifier``)
and values are query parameters. Every query runs on a connection of its own
with the store's stored credentials, read-only (never Django's connection,
whose rights are the application's). The database password goes to psycopg
in-process, never onto a command line: ``ogr2ogr`` only converts a local
GeoJSON file. Queries run with a statement timeout, the export with a deadline
(``export_budget_seconds``) and a size cap. Links are never logged.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import sqlite3
import subprocess
import tempfile
from contextlib import closing, contextmanager
from decimal import Decimal
from pathlib import Path
from time import monotonic

import psycopg
from django.conf import settings
from django.utils import timezone
from psycopg import sql

from tosca_api.apps.catalog_api.services.v1.visibility_service import ANONYMOUS, CatalogViewer, visible_to
from tosca_api.apps.geodata_providers.models import Layer

from . import profile, storage

logger = logging.getLogger(__name__)

GPKG_TYPE = "application/geopackage+sqlite3"
GEOJSON_TYPE = "application/geo+json"
FORMATS = {GPKG_TYPE: ".gpkg", GEOJSON_TYPE: ".geojson"}  # what TOSCA delivers for vector data: file extension
CRS84 = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
EPSG_CRS = re.compile(r"http://www\.opengis\.net/def/crs/EPSG/0/([1-9][0-9]{0,5})")
EXPORT_ALIAS = "default"
STATEMENT_TIMEOUT_MS = 5 * 60 * 1000
MAX_ENUM_VALUES = 1000
GEOJSON_FACTOR = 2  # the intermediate GeoJSON may be this many times the size cap
BOUND_VERSION = "bound-"  # reference_version of a reference run built from bindings
INTEGER_TYPES = {"smallint", "integer", "bigint"}
COLUMN_TYPES = {
    "integer": INTEGER_TYPES,
    "number": INTEGER_TYPES | {"numeric", "real", "double precision"},
    "boolean": {"boolean"},
}


class DataExportError(Exception):
    """Reading or exporting bound data failed; the message is safe to show to the run's owner."""


def export_budget_seconds() -> float:
    """Wall-clock budget of one job's whole export (queries, conversion, upload).

    Half the worker's ``lock_timeout_seconds``: a job whose export ran out
    its budget is still locked by its worker, so no other worker claims and
    sends it meanwhile.
    """
    return settings.GEOSIMULATIONS_WORKER["lock_timeout_seconds"] / 2


def provided_by_tosca(need: dict) -> bool:
    """Whether TOSCA may provide the need (only ``vector`` data in a format TOSCA produces is built)."""
    return need.get("kind") == "vector" and "tosca" in need.get("providers", []) and delivery_format(need) is not None


def delivery_format(need: dict) -> str | None:
    """The first of the need's ``formats`` TOSCA produces (default GeoPackage); ``None`` when none.

    GeoJSON is only produced in CRS84 (RFC 7946), so only when the need's ``crs`` lists CRS84.
    """
    crs = need.get("crs", [CRS84])
    return next(
        (kind for kind in need.get("formats", [GPKG_TYPE]) if kind == GPKG_TYPE or (kind == GEOJSON_TYPE and CRS84 in crs)),
        None,
    )


def _srid(uri: str) -> int:
    """The SRID of a validated OGC CRS URI; CRS84 is SRID 4326 with longitude / latitude axis order."""
    if uri == CRS84:
        return 4326
    match = EPSG_CRS.fullmatch(uri)
    if not match or not 1 <= int(match[1]) <= 999999:
        raise ValueError(f"Unsupported CRS {uri!r}.")
    return int(match[1])


def delivery_srid(need: dict, layer_srid: int) -> int:
    """The delivery system: the layer's own when the need lists it, else the need's first (default CRS84)."""
    if delivery_format(need) == GEOJSON_TYPE:
        return 4326
    srids = [_srid(uri) for uri in need.get("crs", [CRS84])]
    return layer_srid if layer_srid in srids else srids[0]


def _needs(model) -> dict:
    return {need["id"]: need for need in model.data_needs or []}


def active_bindings(model) -> list:
    """Valid bindings of needs TOSCA may provide: TOSCA provides exactly these."""
    needs = [key for key, need in _needs(model).items() if provided_by_tosca(need)]
    if not needs:
        return []
    return list(
        model.data_bindings.filter(is_valid=True, need_id__in=needs).select_related("layer__store").order_by("need_id")
    )


def missing_bindings(model) -> list[str]:
    """Needs only TOSCA may provide (``providers: ["tosca"]``) without a valid binding: no run can start."""
    only_tosca = [need["id"] for need in model.data_needs or [] if need.get("providers") == ["tosca"]]
    if not only_tosca:
        return []
    bound = {binding.need_id for binding in active_bindings(model)}
    return [key for key in only_tosca if key not in bound]


def _stamp_list(bindings) -> list:
    return [[b.need_id, str(b.pk), b.updated_at.isoformat(), b.layer.updated_at.isoformat()] for b in bindings]


def _stamps(bindings) -> str:
    return hashlib.sha256(json.dumps(_stamp_list(bindings)).encode()).hexdigest()[:16]


def data_version(model) -> str:
    """What distinguishes the model's data for reuse (``params_hash``): ``reference_version``, plus the
    bindings and bound layers TOSCA provides from. Without such bindings it is ``reference_version`` alone;
    with them a fixed-length digest over the full reference version and the bindings' stamps."""
    bindings = active_bindings(model) if model.data_needs else []
    if not bindings:
        return model.reference_version
    stamped = json.dumps([model.reference_version, _stamp_list(bindings)])
    return "data-" + hashlib.sha256(stamped.encode()).hexdigest()


def created_feature_errors(model, parameters: dict) -> list[str]:
    """New features (``created`` of a change set) of a need TOSCA provides must carry every required
    attribute the need has no ``default`` for (checked at run start)."""
    errors = []
    needs = _needs(model)
    for binding in active_bindings(model) if needs else []:
        schema = needs[binding.need_id].get("properties") or {}
        defaults = {name for name, prop in schema.get("properties", {}).items() if "default" in prop}
        required = set(schema.get("required", [])) - defaults
        for name in profile.edits_inputs(model, binding.need_id):
            value = parameters.get(name)
            created = value.get("created") if isinstance(value, dict) else None
            for index, feature in enumerate(created if isinstance(created, list) else []):
                properties = feature.get("properties") if isinstance(feature, dict) else None
                if isinstance(properties, dict) and (missing := sorted(required - set(properties))):
                    errors.append(f"{name}.created.{index}.properties: missing required attribute(s) {', '.join(missing)}.")
    return errors


# -- the bound table ---------------------------------------------------------------------


@contextmanager
def _database(store, timeout_ms: int = STATEMENT_TIMEOUT_MS):
    """A read-only psycopg connection to the store's database with the store's own stored credentials.

    Always a connection of its own, whatever database the store names: Django's
    connection has the application's rights. Statements time out after ``timeout_ms``.
    """
    if store.store_type != store.StoreType.POSTGIS:
        raise DataExportError("The bound layer is not in a PostGIS store.")
    try:
        password = store.decrypted_password
    except ValueError:
        password = ""
    if not password:
        raise DataExportError("The bound layer's store has no usable password; set the store's credentials.")
    try:
        own_connection = psycopg.connect(
            host=store.host,
            port=store.port or 5432,
            dbname=store.database,
            user=store.username,
            password=password,
            connect_timeout=10,
            application_name="tosca-data-export",
            options=f"-c statement_timeout={int(timeout_ms)} -c default_transaction_read_only=on",
        )
    except psycopg.Error as exc:
        logger.warning("Data binding: cannot connect to store %s (%s)", store.pk, exc.__class__.__name__)
        raise DataExportError("Cannot connect to the bound layer's database.") from None
    with closing(own_connection):
        yield own_connection


def _table(layer):
    return sql.Identifier(layer.store.schema or "public", layer.table_name)


def _columns(conn, layer) -> dict[str, str]:
    """``{column: data type}``; geometry columns have the type ``geometry``."""
    rows = conn.execute(
        "SELECT column_name, CASE WHEN udt_name = 'geometry' THEN 'geometry' ELSE data_type END "
        "FROM information_schema.columns WHERE table_schema = %s AND table_name = %s",
        (layer.store.schema or "public", layer.table_name),
    ).fetchall()
    return dict(rows)


def binding_errors(binding) -> list[str]:
    """Every problem of a binding, checked against the declaration and the real table (spec section 2)."""
    model, layer = binding.model, binding.layer
    need = _needs(model).get(binding.need_id)
    if need is None:
        return [f"The process declares no data need {binding.need_id!r}."]
    if not provided_by_tosca(need):
        return [f"TOSCA cannot provide data need {need['id']!r} ({need['kind']}, providers {need['providers']}, "
                f"formats {need.get('formats', [GPKG_TYPE])})."]
    if errors := access_errors(model, layer):
        return errors
    errors = _map_errors(binding, need)
    if errors:
        return errors
    try:
        with _database(layer.store) as conn:
            return _table_errors(conn, binding, need)
    except DataExportError as exc:
        return [str(exc)]
    except psycopg.Error as exc:
        logger.warning("Data binding %s: checking the table failed: %s", binding.pk, exc)
        return [f"Checking the layer's table failed ({exc.__class__.__name__})."]


def access_errors(model, layer) -> list[str]:
    """Whether the model's audience may see the layer (its reference layer shows the whole of it).

    The model's organization must read the layer; a model visible beyond its
    organization only binds layers that are public and published.
    """
    if not Layer.objects.filter(visible_to(CatalogViewer(org_slug=model.organization.slug)), pk=layer.pk).exists():
        return ["The model's organization may not read this layer."]
    if model.visibility != model.Visibility.ORGANIZATION and not Layer.objects.filter(
        visible_to(ANONYMOUS), pk=layer.pk, publishing_state=Layer.PublishingState.PUBLISHED
    ).exists():
        return ["The model is visible beyond its organization, so the layer must be public and published."]
    return []


def _map_errors(binding, need) -> list[str]:
    schema = need.get("properties") or {}
    declared = schema.get("properties", {})
    attributes, value_maps = binding.attribute_map, binding.value_maps
    if not isinstance(attributes, dict) or not all(isinstance(column, str) and column for column in attributes.values()):
        return ['Attribute map: write {"attribute": "column", ...}.']
    if not isinstance(value_maps, dict):
        return ['Value maps: write {"attribute": {"map": {"layer value": "allowed value"}, "default": ...}, ...}.']
    errors = []
    if unknown := sorted(set(attributes) - set(declared)):
        errors.append(f"Attribute map: the data need has no attribute {', '.join(unknown)}.")
    if missing := sorted(set(schema.get("required", [])) - set(attributes)):
        errors.append(f"Attribute map: required attribute(s) {', '.join(missing)} need a column.")
    if extra := sorted(set(value_maps) - set(attributes)):
        errors.append(f"Value maps: {', '.join(extra)} is not in the attribute map.")
    for name in set(attributes) & set(declared):
        enum, value_map = declared[name].get("enum"), value_maps.get(name)
        if enum is None:
            if value_map is not None:
                errors.append(f"Value maps: {name!r} has no enum, so it takes no value map.")
            continue
        if value_map is None:  # no map: the layer's values must already be allowed ones
            continue
        if not (isinstance(value_map, dict) and isinstance(value_map.get("map"), dict) and set(value_map) <= {"map", "default"}):
            errors.append(f'Value maps: {name!r} takes {{"map": {{"layer value": "allowed value"}}, "default": ...}}.')
            continue
        targets = [*value_map["map"].values(), *([value_map["default"]] if "default" in value_map else [])]
        if bad := [value for value in targets if value not in enum]:
            errors.append(f"Value maps: {name!r} maps to {bad[:5]}, which its enum does not allow.")
    return errors


def _table_errors(conn, binding, need) -> list[str]:
    layer, attributes = binding.layer, binding.attribute_map
    declared = (need.get("properties") or {}).get("properties", {})
    columns = _columns(conn, layer)
    if not columns:
        return [f"Table {layer.store.schema or 'public'}.{layer.table_name} does not exist or cannot be read."]
    errors = []
    if columns.get(layer.geometry_column) != "geometry":
        errors.append(f"Column {layer.geometry_column!r} is not a geometry column.")
    checks = [
        ("The id column", binding.id_column, None),
        *((f"Attribute {name!r}", column, declared[name]["type"]) for name, column in attributes.items()),
    ]
    for label, column, kind in checks:
        if column not in columns:
            errors.append(f"{label}: the table has no column {column!r}.")
        elif columns[column] == "geometry":
            errors.append(f"{label}: column {column!r} is a geometry column.")
        elif kind in COLUMN_TYPES and columns[column] not in COLUMN_TYPES[kind]:
            errors.append(f"{label} is of type {kind}, but column {column!r} is {columns[column]}.")
    if errors:
        return errors
    table, geometry, key = _table(layer), sql.Identifier(layer.geometry_column), sql.Identifier(binding.id_column)
    found = [row[0] for row in conn.execute(sql.SQL("SELECT DISTINCT GeometryType({}) FROM {} LIMIT 10").format(geometry, table))]
    if found and found != [need["geometryType"].upper()]:
        shown = ", ".join(str(kind or "empty") for kind in found)
        errors.append(f"The layer holds {shown} geometries; the data need asks for {need['geometryType']}.")
    srids = [row[0] for row in conn.execute(
        sql.SQL("SELECT DISTINCT ST_SRID({g}) FROM {t} WHERE {g} IS NOT NULL LIMIT 2").format(g=geometry, t=table)
    )]
    if srids == [0] or len(srids) > 1:
        errors.append("The layer's geometries need one coordinate reference system (SRID), not "
                      f"{', '.join(str(srid) for srid in srids)}.")
    elif srids:
        # The delivery system must be known to the database and reachable from the layer's.
        target = delivery_srid(need, srids[0])
        known = conn.execute(
            sql.SQL("SELECT CASE WHEN EXISTS (SELECT 1 FROM spatial_ref_sys WHERE srid = %(s)s) THEN "
                    "(SELECT ST_Transform(ST_Envelope({g}), %(s)s) IS NOT NULL FROM {t} WHERE {g} IS NOT NULL LIMIT 1) "
                    "ELSE false END").format(g=geometry, t=table),
            {"s": target},
        ).fetchone()[0]
        if not known:
            errors.append(f"The database cannot transform the layer from EPSG:{srids[0]} to EPSG:{target}, "
                          "the data need's delivery system.")
    total, filled, distinct = conn.execute(
        sql.SQL("SELECT count(*), count({key}), count(DISTINCT {key}) FROM {table}").format(key=key, table=table)
    ).fetchone()
    if filled < total:
        errors.append(f"The id column {binding.id_column!r} is empty for {total - filled} feature(s).")
    if distinct < filled:
        errors.append(f"The id column {binding.id_column!r} is not unique.")
    for name in attributes:
        enum = declared[name].get("enum")
        if enum is None:
            continue
        value_map = binding.value_maps.get(name)
        # Without a map the layer's values must be allowed ones as they are: compare typed values.
        as_text = value_map is not None or declared[name]["type"] == "string"
        value_map = value_map or {"map": {}}
        values = [
            row[0]
            for row in conn.execute(
                sql.SQL("SELECT DISTINCT {}" + ("::text" if as_text else "") + " FROM {} LIMIT %s").format(
                    sql.Identifier(attributes[name]), table
                ),
                (MAX_ENUM_VALUES + 1,),
            )
        ]
        if len(values) > MAX_ENUM_VALUES:
            errors.append(f"Attribute {name!r}: column {attributes[name]!r} has more than {MAX_ENUM_VALUES} values.")
        elif "default" not in value_map and (
            unmapped := [v for v in values if v not in value_map["map"] and v not in enum]
        ):
            errors.append(f"Value maps: {name!r} does not map the layer value(s) {unmapped[:10]} (or set a default).")
    return errors


# -- export ------------------------------------------------------------------------------


def _plain(value):
    return float(value) if isinstance(value, Decimal) else str(value)


def _remaining(deadline: float) -> float:
    left = deadline - monotonic()
    if left <= 0:
        raise DataExportError("The export took too long; choose a smaller study area.")
    return left


def export(
    binding, need: dict, target: Path, *, layer_name: str, area=None, edits=(), deadline=None, new_ids="tosca-new-",
    delivered: bool = False,
) -> None:
    """Write the bound layer to ``target``: a GeoPackage with one layer ``layer_name`` in CRS84.

    Attributes get the need's names and mapped values; ``area`` (EPSG:4326,
    from ``profile.area_geometry``) keeps the features that intersect it plus
    ``bufferM``; ``edits`` are validated change sets (``spec.md``) applied in
    order; created features get the need's defaults and the ids
    ``{new_ids}1``, ``{new_ids}2``, ... Everything must finish before
    ``deadline`` (``monotonic()``; default: ``export_budget_seconds`` from now).
    ``delivered`` (the runner's copy): the need's ``crs``, ``formats`` and
    ``maxBytes`` apply instead (``delivery_srid``, ``delivery_format``); a
    GeoJSON ``target`` is the file TOSCA writes anyway. Raises ``DataExportError``.
    """
    deadline = deadline or monotonic() + export_budget_seconds()
    try:
        _export(binding, need, target, layer_name, area, edits, deadline, new_ids, delivered)
    except psycopg.Error as exc:
        logger.warning("Data binding %s: export query failed: %s", binding.pk, exc)
        if isinstance(exc, psycopg.errors.QueryCanceled):
            raise DataExportError("The export took too long; choose a smaller study area.") from None
        raise DataExportError(f"Reading the bound layer failed ({exc.__class__.__name__}).") from None
    except (OSError, sqlite3.Error) as exc:
        logger.warning("Data binding %s: writing the export failed: %s", binding.pk, exc)
        raise DataExportError(f"Writing the export failed ({exc.__class__.__name__}).") from None


def _export(binding, need, target, layer_name, area, edits, deadline, new_ids, delivered) -> None:
    layer, value_maps = binding.layer, binding.value_maps
    schema = need.get("properties") or {}
    declared = schema.get("properties", {})
    defaults = {name: prop["default"] for name, prop in declared.items() if "default" in prop}
    attributes = list(binding.attribute_map.items())
    table, geometry = _table(layer), sql.Identifier(layer.geometry_column)
    selected = [sql.SQL("{}::text").format(sql.Identifier(binding.id_column))]
    for name, column in attributes:
        as_text = declared[name]["type"] == "string" or name in value_maps
        selected.append(sql.SQL("{}::text" if as_text else "{}").format(sql.Identifier(column)))
    # Features without a geometry cannot be simulated or drawn; they are left out.
    query = sql.SQL("SELECT {}, ST_AsGeoJSON(ST_Transform({g}, %s::int), 9) FROM {} WHERE NOT ST_IsEmpty({g})").format(
        sql.SQL(", ").join(selected), table, g=geometry
    )
    id_property = need["idProperty"]
    deleted, updated, created = set(), {}, []
    for change in edits:
        deleted |= set(change.get("deleted", []))
        # The id is never taken from a change set.
        updated.update({
            item["id"]: {key: value for key, value in item["properties"].items() if key != id_property}
            for item in change.get("updated", [])
        })
        created += change.get("created", [])
    cap = settings.GEOSIMULATIONS_DATA_EXPORT_MAX_BYTES
    media_type = delivery_format(need) if delivered else GPKG_TYPE
    if delivered and "maxBytes" in need:
        cap = min(int(need["maxBytes"]), cap)
    too_large = f"The exported data is larger than {cap} bytes; choose a smaller study area."
    seen, exported, written = set(), set(), 0
    # The GeoJSON TOSCA writes is the delivered file itself, or the source of the GeoPackage.
    source = target.with_suffix(".geojson")
    limit = cap if media_type == GEOJSON_TYPE else cap * GEOJSON_FACTOR
    timeout_ms = min(STATEMENT_TIMEOUT_MS, _remaining(deadline) * 1000)
    with _database(layer.store, timeout_ms) as conn, source.open("w", encoding="utf-8") as out:
        srid = conn.execute(
            sql.SQL("SELECT ST_SRID({g}) FROM {t} WHERE {g} IS NOT NULL LIMIT 1").format(g=geometry, t=table)
        ).fetchone()
        srid = srid[0] if srid else 4326
        # An integer from a validated CRS URI (``_srid``), sent as a parameter.
        output_srid = delivery_srid(need, srid) if delivered else 4326
        params = [output_srid]
        if area is not None:
            shape = "ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)"
            if need.get("bufferM"):
                shape = f"ST_Buffer({shape}::geography, %s::float8)::geometry"
            query += sql.SQL(" AND ST_Intersects({}, ST_Transform(" + shape + ", %s::int))").format(geometry)
            params += [area.json, *([float(need["bufferM"])] if need.get("bufferM") else []), srid]
        out.write('{"type":"FeatureCollection","features":[\n')

        def write(geojson: str, properties: dict) -> None:
            nonlocal written
            line = ("," if written else "") + '{"type":"Feature","geometry":' + geojson
            line += ',"properties":' + json.dumps(properties, default=_plain) + "}\n"
            written += len(line)  # ASCII (json.dumps escapes the rest), so characters are bytes
            if written > limit:
                raise DataExportError(too_large)
            out.write(line)

        with conn.cursor(name=f"tosca_export_{secrets.token_hex(4)}") as cursor:
            cursor.itersize = 2000
            cursor.execute(query, params)
            for count, (key, *values, geojson) in enumerate(cursor):
                if count % 1000 == 0:
                    _remaining(deadline)
                if created:
                    exported.add(key)
                if key in deleted or key in updated:
                    seen.add(key)
                if geojson is None or key in deleted:
                    continue
                properties = {id_property: key}
                for (name, _column), value in zip(attributes, values, strict=True):
                    enum = declared[name].get("enum")
                    value_map = value_maps.get(name) or ({"map": {}} if enum else None)
                    if value_map is not None:
                        if value in value_map["map"]:
                            value = value_map["map"][value]
                        elif enum and value in enum:
                            pass  # already an allowed value
                        elif "default" in value_map:
                            value = value_map["default"]
                        else:
                            raise DataExportError(
                                f"The bound layer has a value of {name!r} the binding does not map; "
                                "an administrator must update the binding."
                            )
                    properties[name] = value
                properties.update(updated.get(key, {}))
                write(geojson, properties)
        if missing := sorted((deleted | set(updated)) - seen):
            raise DataExportError(f"Edited feature(s) not in the exported data: {', '.join(missing[:5])}.")
        required = schema.get("required", [])
        for index, feature in enumerate(created, 1):
            new_id = f"{new_ids}{index}"
            if new_id in exported:
                raise DataExportError(f"The id {new_id!r} of a new feature is already taken in the bound layer.")
            properties = {**defaults, **feature["properties"], id_property: new_id}
            if missing := [name for name in required if name not in properties]:
                raise DataExportError(f"A new feature lacks the required attribute(s) {', '.join(missing)}.")
            geojson = json.dumps(feature["geometry"])
            if output_srid != 4326:  # created features come from the map, in CRS84
                geojson = conn.execute(
                    "SELECT ST_AsGeoJSON(ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), %s::int), 9)",
                    (geojson, output_srid),
                ).fetchone()[0]
            write(geojson, properties)
        out.write("]}\n")
    if media_type == GEOJSON_TYPE:
        source.replace(target)  # same path when ``target`` ends in .geojson
    else:
        # GeoPackage stores x = longitude, y = latitude for EPSG:4326 too, so CRS84 needs no axis swap.
        _ogr2ogr(
            ["-f", "GPKG", str(target), str(source), "-nln", layer_name, "-nlt", need["geometryType"].upper(),
             *(["-a_srs", f"EPSG:{int(output_srid)}"] if output_srid != 4326 else [])],
            timeout=_remaining(deadline),
        )
        source.unlink()
    if target.stat().st_size > cap:
        raise DataExportError(too_large)


def _ogr2ogr(arguments: list[str], *, timeout: float) -> None:
    try:
        completed = subprocess.run(["ogr2ogr", *arguments], capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise DataExportError("Writing the GeoPackage took too long.") from None
    if completed.returncode != 0:
        logger.warning("ogr2ogr failed: %s", (completed.stderr or completed.stdout).strip()[-500:])
        raise DataExportError("Writing the GeoPackage failed.")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def export_path(job, need_id: str, media_type: str = GPKG_TYPE) -> str:
    return f"geosimulations/_exports/{job.pk}/{need_id}{FORMATS[media_type]}"


def _current(job, bindings) -> bool:
    """Whether ``job.data_exports`` holds a stored export of exactly these bindings as they are now."""
    records = {record["need"]: record for record in job.data_exports or []}
    return len(records) == len(bindings) and all(
        records.get(b.need_id, {}).get("path") and records[b.need_id].get("stamp") == _stamps([b]) for b in bindings
    )


def _record(job) -> None:
    """Commit ``job.data_exports`` on its own; a job deleted meanwhile has its files removed."""
    from .models import SimulationJob

    if not SimulationJob.objects.filter(pk=job.pk).update(data_exports=job.data_exports):
        remove_exports(job)
        raise DataExportError("The run was deleted.")


def _withdraw(model, binding, errors: list[str]) -> None:
    """The binding is no longer allowed: mark it invalid (a new ``updated_at``) and drop its reference layer."""
    binding.is_valid, binding.validation_message = False, "\n".join(errors)
    binding.save(update_fields=["is_valid", "validation_message", "updated_at"])
    try:
        rebuild_reference(model)
    except Exception:  # the binding is invalid already; the next recheck tries again
        logger.exception("Dropping the reference layer of %s failed", model.key)


def export_for_job(job) -> None:
    """Export every need TOSCA provides for the job's run (the worker, before ``jobs.dispatch``).

    Runs outside any transaction: each step commits on its own. The access
    rules (``access_errors``) are checked again first. An export still
    current (same bindings, files stored) is reused. Each file's path is
    committed on ``job.data_exports`` before it is uploaded, so cleanup always
    finds it. Queries, conversion and upload share one budget
    (``export_budget_seconds``). Raises ``DataExportError``.
    """
    run, model = job.run, job.run.model
    if missing := missing_bindings(model):
        raise DataExportError(f"No valid data binding for {', '.join(missing)}.")
    bindings = active_bindings(model)
    for binding in bindings:
        if errors := access_errors(model, binding.layer):
            _withdraw(model, binding, errors)
            raise DataExportError(f"The data binding of {binding.need_id!r} is no longer allowed; an administrator must fix it.")
    if _current(job, bindings):
        return
    remove_exports(job)  # an outdated export
    needs = _needs(model)
    job.data_exports = [
        {"need": b.need_id, "type": (kind := delivery_format(needs[b.need_id])), "path": export_path(job, b.need_id, kind)}
        for b in bindings
    ]
    _record(job)
    if not bindings:
        return
    deadline = monotonic() + export_budget_seconds()
    study = profile.study_area_input(model)
    area = profile.area_geometry(run.parameters[study]) if study in run.parameters else None  # checked at start
    with tempfile.TemporaryDirectory(prefix="geosim-export-") as staging:
        for binding, record in zip(bindings, job.data_exports, strict=True):
            need = needs[binding.need_id]
            edits = [
                run.parameters[name]
                for name in profile.edits_inputs(model, need["id"])
                if isinstance(run.parameters.get(name), dict)
            ]
            path = Path(staging) / f"{need['id']}{FORMATS[record['type']]}"
            export(binding, need, path, layer_name=need["id"], area=area, edits=edits, deadline=deadline,
                   new_ids=f"tosca-new-{job.pk}-", delivered=True)
            _remaining(deadline)
            record["path"] = storage.upload_file(EXPORT_ALIAS, record["path"], path, content_type=record["type"])
            record.update(sha256=_sha256(path), bytes=path.stat().st_size, stamp=_stamps([binding]))
            _record(job)
            _remaining(deadline)


def inputs_for_job(job) -> dict | None:
    """The process inputs ``{input: {"href", "type"}}`` of the job's current export (``export_for_job``).

    ``None`` when the bindings changed since the export (export again).
    Links are valid for the runner's timeout.
    """
    model = job.run.model
    if missing := missing_bindings(model):
        raise DataExportError(f"No valid data binding for {', '.join(missing)}.")
    bindings = active_bindings(model)
    if not bindings:
        return {}
    if not _current(job, bindings):
        return None
    needs, records = _needs(model), {record["need"]: record for record in job.data_exports}
    expires_in = job.runner.timeout_minutes * 60
    return {
        needs[b.need_id]["input"]: {
            "href": storage.presigned_download_url(EXPORT_ALIAS, records[b.need_id]["path"], expires_in=expires_in),
            "type": records[b.need_id].get("type", GPKG_TYPE),
        }
        for b in bindings
    }


def remove_exports(job) -> None:
    """Delete the job's exported files (best effort); checksums and sizes stay. The caller saves the job."""
    for record in job.data_exports or []:
        if not record.get("path"):
            continue
        try:
            storage.delete(EXPORT_ALIAS, record["path"])
            record["path"] = ""
        except Exception:
            logger.exception("Could not remove a data export of simulation job %s", job.pk)


# -- reference run -------------------------------------------------------------------------


def reference_bindings(model) -> list:
    layers = {layer["id"] for layer in model.reference_layers or []}
    return [binding for binding in active_bindings(model) if binding.need_id in layers]


def rebuild_reference(model) -> None:
    """Build the model's reference run from its valid bindings of reference layers.

    They win over ``x-tosca.reference``; without any, a reference run built
    from bindings is dropped (the next runner sync fetches the runner's).
    Nothing happens while the reference run is built from the bindings as they are.
    """
    from . import jobs

    bindings = reference_bindings(model)
    if not bindings:
        if model.reference_version.startswith(BOUND_VERSION):
            jobs.drop_reference_run(model)
        return
    version = BOUND_VERSION + _stamps(bindings)
    if model.reference_version == version and model.reference_run_id:
        return
    needs = _needs(model)
    with tempfile.TemporaryDirectory(prefix="geosim-bound-reference-") as staging:
        root = Path(staging)
        outputs = []
        for binding in bindings:
            need = needs[binding.need_id]
            layer_name = re.sub(r"\W", "_", need["id"])
            layer_name = f"_{layer_name}" if layer_name[0].isdigit() else layer_name
            path = root / f"{layer_name}.gpkg"
            export(binding, need, path, layer_name=layer_name)
            with closing(sqlite3.connect(path)) as gpkg:
                srid = gpkg.execute("SELECT srs_id FROM gpkg_geometry_columns WHERE table_name = ?", (layer_name,))
                srid = srid.fetchone()[0]
            outputs.append({
                "role": need["id"], "kind": "vector_layer", "title": need["title"], "path": path.name,
                "layer": layer_name, "geometry_type": need["geometryType"], "srid": srid,
            })
        now = timezone.now()
        manifest = {
            "format": "tosca-simulation-package",
            "format_version": 1,
            "model": {"key": model.key, "version": model.runner_version or "reference", "title": "Reference data"},
            "run": {
                "key": f"reference-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}",
                "title": "Reference data",
                "parameters": {},
                "time": {"start": now.isoformat(), "end": now.isoformat(), "timezone": "UTC"},
            },
            "outputs": outputs,
            "files": {output["path"]: f"sha256:{_sha256(root / output['path'])}" for output in outputs},
            "provenance": {"source": "TOSCA data bindings"},
        }
        (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        layers = [{"id": b.need_id, "idProperty": needs[b.need_id]["idProperty"]} for b in bindings]
        jobs.install_reference_run(model, root, version, layers)


def recheck(model, *, touch: bool = False) -> None:
    """Check every binding of the model again and keep the reference run in step.

    ``touch`` ("data changed"): each binding gets a new ``updated_at``, so
    finished runs are no longer reused, and the reference run is rebuilt.
    Otherwise (runner sync) a binding gets a new ``updated_at`` only when it
    turned valid or invalid. The reference run follows the bindings
    (``rebuild_reference``: rebuilt, dropped, or left as it is).
    """
    for binding in model.data_bindings.select_related("layer__store"):
        errors = binding_errors(binding)
        was_valid = binding.is_valid
        binding.is_valid, binding.validation_message = not errors, "\n".join(errors)
        if touch or binding.is_valid != was_valid:
            binding.save()
        else:
            type(binding).objects.filter(pk=binding.pk).update(validation_message=binding.validation_message)
    rebuild_reference(model)
