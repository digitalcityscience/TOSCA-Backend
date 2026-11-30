"""Client for runners that speak OGC API – Processes, Part 1: Core 1.0 (OGC 18-062r2).

All HTTP to ``ogc-api-processes`` runners lives here; ``jobs.py`` decides what
happens to the job. Design: ``docs/development/geosimulations-ogc-api-processes-design.md``.

Nothing a runner answers is trusted. Every URL is checked before a request:
http(s) only, on the runner's ``base_url`` origin, or (package downloads only)
on one of its ``result_hosts``. The runner's Bearer token goes to the
``base_url`` origin only. Redirects are followed by hand and checked the same
way; bodies are read with a size cap. Error texts name no URL.

Every exchange has a wall-clock budget (``JSON_DEADLINE_SECONDS``, or the
download budget for packages): a runner that trickles bytes cannot hold a
worker, or the runner row locked during dispatch, longer than that plus one
socket read timeout.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from time import monotonic
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import requests
import urllib3
from django.conf import settings
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from . import data_needs, profile
from .packages import PackageLimits

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 5
READ_TIMEOUT_SECONDS = 30
JSON_DEADLINE_SECONDS = 30  # describe, execute, status, results document
DOWNLOAD_DEADLINE_SECONDS = 20 * 60  # capped below the worker's lock timeout, see _download_budget
REFERENCE_DEADLINE_SECONDS = 2 * 60  # the reference download runs inside a sync (an admin request)
CHUNK_BYTES = 64 * 1024
MAX_JSON_BYTES = 1024 * 1024
MAX_REDIRECTS = 3
RESERVED_INPUTS = frozenset({"tosca_seed", "tosca_run", "tosca_upload"})
PACKAGE_MEDIA_TYPES = ("application/vnd.tosca.simulation-package+zip", "application/zip")
DEFAULT_PORTS = {"http": 80, "https": 443}
UNFETCHABLE = "The runner pointed to a link TOSCA does not fetch."


class RunnerError(Exception):
    """A definite problem with the runner's answer; the job (or the sync) fails."""


class TemporaryRunnerError(Exception):
    """Network error, timeout or an error status worth asking again later."""


class JobUnknown(Exception):
    """The runner answered ``404`` for the job's status."""


# -- URLs and requests ------------------------------------------------------------


def _origin(url: str) -> tuple[str, str, int | None]:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "", "", None
    scheme = parts.scheme.lower()
    return scheme, (parts.hostname or "").lower(), port or DEFAULT_PORTS.get(scheme)


def on_runner_origin(runner, url: str) -> bool:
    """Whether ``url`` has the scheme, host and port of the runner's ``base_url``."""
    return _origin(url) == _origin(runner.base_url) and bool(_origin(url)[1])


def _join(base: str, reference: str) -> str:
    """``urljoin`` for links a runner sent; an unparsable one is a ``RunnerError``."""
    try:
        joined = urljoin(base, reference)
        urlsplit(joined).port  # noqa: B018 - raises ValueError for a bad port or IPv6 literal
    except ValueError:
        raise RunnerError(UNFETCHABLE) from None
    return joined


def on_result_host(runner, url: str, hosts) -> bool:
    """Whether ``url`` is on one of ``hosts`` (``host`` or ``host:port`` entries).

    An entry without a port allows only the default port of the URL's scheme.
    The scheme must be https unless the runner itself is reached over plain
    http (development).
    """
    scheme, host, port = _origin(url)
    if not host or (scheme != "https" and _origin(runner.base_url)[0] != "http"):
        return False
    for entry in hosts:
        if not isinstance(entry, str):
            continue
        name, sep, entry_port = entry.strip().lower().partition(":")
        if sep and not entry_port.isdigit():
            continue
        if name == host and port == (int(entry_port) if sep else DEFAULT_PORTS.get(scheme)):
            return True
    return False


def _check_url(runner, url: str, hosts) -> None:
    scheme, host, _ = _origin(url)
    try:
        username = urlsplit(url).username
    except ValueError:
        raise RunnerError(UNFETCHABLE) from None
    if (
        scheme not in ("http", "https")
        or not host
        or username is not None
        or any(char in url for char in "\\ \t\r\n")
    ):
        raise RunnerError(UNFETCHABLE)
    if not (on_runner_origin(runner, url) or on_result_host(runner, url, hosts)):
        logger.warning("Runner %s pointed to a host that is not allowed: %s", runner.pk, host)
        raise RunnerError("The runner pointed to a host that is not allowed for it.")


def _json_deadline() -> float:
    return monotonic() + JSON_DEADLINE_SECONDS


def _download_budget() -> float:
    """Seconds a package download may take: 20 minutes, at most two thirds of the worker's lock timeout."""
    lock_timeout = settings.GEOSIMULATIONS_WORKER["lock_timeout_seconds"]
    return min(DOWNLOAD_DEADLINE_SECONDS, lock_timeout * 2 / 3)


def _open(runner, url: str, *, deadline: float, method="GET", hosts=(), accept="application/json", body=None,
          headers=None):
    """Send one request (streamed); ``GET`` redirects are followed on the same allow-list.

    ``deadline`` (``time.monotonic()``) bounds the whole exchange, redirects included.
    """
    for _ in range(MAX_REDIRECTS + 1):
        _check_url(runner, url, hosts)
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TemporaryRunnerError("The runner took too long to answer.")
        sent = {"Accept": accept, **(headers or {})}
        token = runner.get_token() if on_runner_origin(runner, url) else ""
        if token:
            sent["Authorization"] = f"Bearer {token}"
        try:
            response = requests.request(
                method,
                url,
                json=body,
                headers=sent,
                timeout=(min(CONNECT_TIMEOUT_SECONDS, remaining), min(READ_TIMEOUT_SECONDS, remaining)),
                allow_redirects=False,
                stream=True,
            )
        except requests.RequestException as exc:
            logger.warning("Runner %s: %s %s failed: %s", runner.pk, method, _without_query(url), exc.__class__.__name__)
            raise TemporaryRunnerError(f"Could not reach the runner ({exc.__class__.__name__}).") from None
        if method != "GET" or not response.is_redirect:
            return response
        location = response.headers.get("Location", "")
        response.close()
        url = _join(url, location)
    raise RunnerError("The runner redirected too often.")


def _without_query(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return "[unparsable link]"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _expect_ok(response) -> None:
    if response.status_code == 200:
        return
    response.close()
    if response.status_code >= 500 or response.status_code in (408, 429):
        raise TemporaryRunnerError(f"The runner answered HTTP {response.status_code}.")
    raise RunnerError(f"The runner answered HTTP {response.status_code}.")


def _chunks(response, deadline: float, too_long: str):
    """The body in pieces of at most ``CHUNK_BYTES``, each returned as soon as it arrives.

    ``read1`` (not ``iter_content``, which waits for a full chunk) lets the
    deadline be checked after every piece, so a trickle cannot stretch it.
    """
    raw = response.raw
    try:
        while True:
            if monotonic() > deadline:
                raise TemporaryRunnerError(too_long)
            if isinstance(raw, urllib3.response.BaseHTTPResponse):
                chunk = raw.read1(CHUNK_BYTES, decode_content=True)
            else:  # file-like stand-ins
                chunk = raw.read(CHUNK_BYTES)
            if not chunk:
                return
            yield chunk
    except (requests.RequestException, urllib3.exceptions.HTTPError, OSError) as exc:
        raise TemporaryRunnerError(f"The runner's answer broke off ({exc.__class__.__name__}).") from None


def _read_json(response, deadline: float):
    body = bytearray()
    with response:
        for chunk in _chunks(response, deadline, "The runner took too long to answer."):
            body.extend(chunk)
            if len(body) > MAX_JSON_BYTES:
                raise RunnerError("The runner's answer is too large.")
    try:
        return json.loads(body)
    except ValueError:
        raise RunnerError("The runner did not answer with JSON.") from None


def _save(response, target: Path, limit: int, deadline: float) -> None:
    """Stream the body to ``target``, refusing more than ``limit`` bytes."""
    with response:
        declared = response.headers.get("Content-Length", "")
        if declared.isdigit() and int(declared) > limit:
            raise RunnerError(f"The package is larger than {limit} bytes.")
        size = 0
        with target.open("wb") as handle:
            for chunk in _chunks(response, deadline, "Downloading the package took too long."):
                size += len(chunk)
                if size > limit:
                    raise RunnerError(f"The package is larger than {limit} bytes.")
                handle.write(chunk)


# -- processes --------------------------------------------------------------------


def describe_process(runner, process_id: str) -> dict | None:
    """``GET /processes/{id}``; ``None`` when the runner does not offer it."""
    deadline = _json_deadline()
    response = _open(runner, f"{runner.base_url}/processes/{quote(process_id, safe='')}", deadline=deadline)
    if response.status_code == 404:
        response.close()
        return None
    _expect_ok(response)
    description = _read_json(response, deadline)
    if not isinstance(description, dict):
        raise RunnerError("The process description is not a JSON object.")
    return description


def _by_id(items) -> dict:
    # Core 1.0 uses a map; some servers still send a list of {"id": ...}.
    if isinstance(items, list):
        return {item.get("id"): item for item in items if isinstance(item, dict)}
    return items if isinstance(items, dict) else {}


def _many(max_occurs) -> bool:
    return max_occurs == "unbounded" or (isinstance(max_occurs, int) and max_occurs > 1)


def _package_output(outputs: dict) -> str:
    for media_type in PACKAGE_MEDIA_TYPES:
        for name, spec in outputs.items():
            schema = spec.get("schema") if isinstance(spec, dict) else None
            if isinstance(schema, dict) and schema.get("contentMediaType") == media_type:
                return name
    if len(outputs) != 1:
        return ""
    # A single output is taken as the package unless it declares another media type.
    name, spec = next(iter(outputs.items()))
    schema = spec.get("schema") if isinstance(spec, dict) else None
    declared = schema.get("contentMediaType") if isinstance(schema, dict) else None
    return "" if declared else name


def model_fields(description: dict, warnings: list | None = None) -> dict:
    """``SimulationModel`` fields for a process description; raises ``RunnerError`` listing every problem.

    Each input becomes a property of ``parameter_schema``, required unless
    ``minOccurs: 0``, an array when ``maxOccurs > 1``. ``tosca_*`` inputs are
    TOSCA's own (seed, run, upload target) and stay out of the schema. A
    process that does not declare ``x-tosca.profile`` keeps syncing with
    invalid ``x-ui`` dropped; those problems are appended to ``warnings``.
    """
    problems = []
    if "async-execute" not in (description.get("jobControlOptions") or []):
        problems.append("The process does not offer asynchronous execution.")
    try:
        extensions = profile.declarations(description)
    except profile.ProfileError as exc:
        problems += exc.problems
        extensions = {}
    claimed = description.get("x-tosca")
    lenient = not (isinstance(claimed, dict) and "profile" in claimed)
    warnings = [] if warnings is None else warnings
    properties, required, defaults, declared = {}, [], {}, {}
    for name, spec in _by_id(description.get("inputs")).items():
        if not isinstance(name, str) or not isinstance(spec, dict):
            problems.append("The process has an invalid input description.")
            continue
        min_occurs, max_occurs = spec.get("minOccurs", 1), spec.get("maxOccurs", 1)
        if not (isinstance(min_occurs, int) and min_occurs >= 0) or not (
            max_occurs == "unbounded" or (isinstance(max_occurs, int) and max_occurs >= 1)
        ):
            problems.append(f"Input {name!r} has invalid minOccurs / maxOccurs.")
            continue
        declared[name] = max_occurs
        if name.startswith("tosca_"):
            if name not in RESERVED_INPUTS:
                problems.append(f"Input {name!r} uses the reserved tosca_ prefix.")
            continue
        schema = spec.get("schema") if isinstance(spec.get("schema"), dict) else {}
        try:
            # Keeps ``format`` and ``x-ui``; profile inputs get their fixed value schema.
            schema = profile.input_schema(
                name, schema, extensions, many=_many(max_occurs), warnings=warnings if lenient else None
            )
        except profile.ProfileError as exc:
            problems += exc.problems
            continue
        if _many(max_occurs):
            prop = {"type": "array", "items": schema}
            if min_occurs:
                prop["minItems"] = min_occurs
            if isinstance(max_occurs, int):
                prop["maxItems"] = max_occurs
        else:
            prop = dict(schema)
            if "default" in schema:
                defaults[name] = schema["default"]
        for key in ("title", "description"):
            if isinstance(spec.get(key), str) and key not in prop:
                prop[key] = spec[key]
        properties[name] = prop
        if min_occurs:
            required.append(name)
    problems += _data_need_problems(extensions, description, properties, required, defaults, warnings)
    # The run form shows parameters in "x-order" (jsonb does not keep key order):
    # the order in which the process lists its inputs.
    parameter_schema = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
        "x-order": list(properties),
    }
    if required:
        parameter_schema["required"] = required
    if not problems:
        try:
            Draft202012Validator.check_schema(parameter_schema)
        except SchemaError as exc:
            problems.append(f"The process inputs are not a valid JSON Schema: {exc.message}")

    push = "tosca_upload" in declared
    package_output = _package_output(_by_id(description.get("outputs")))
    if not push and not package_output:
        problems.append("The process has no tosca_upload input and no recognisable package output.")
    if problems:
        error = RunnerError("; ".join(problems))
        error.problems = problems
        raise error
    return {
        "parameter_schema": parameter_schema,
        "default_parameters": defaults,
        "runner_version": str(description.get("version") or "")[:50],
        "transfer_mode": "push" if push else "pull",
        "accepts_seed": "tosca_seed" in declared,
        "package_output": package_output[:100],
        "package_transmission": "reference" if "reference" in (description.get("outputTransmission") or []) else "value",
        "process_inputs": declared,
        "expected_outputs": extensions.get("outputs", []),
        "reference_layers": extensions.get("referenceLayers", []),
        "data_needs": extensions.get("dataNeeds", []),
    }


def _data_need_problems(extensions, description, properties, required, defaults, warnings) -> list[str]:
    """Check ``x-tosca.dataNeeds`` and the study area; drop each need's input from the user's schema.

    The input of a data need only ever carries TOSCA's link (data-needs addendum
    section 1), so it is never shown or accepted from a user.
    """
    problems = []
    inputs = _by_id(description.get("inputs"))
    for need in extensions.get("dataNeeds", []):
        name = need["input"]
        spec = inputs.get(name) if isinstance(inputs.get(name), dict) else {}
        schema = spec.get("schema") if isinstance(spec.get("schema"), dict) else {}
        if (
            name.startswith("tosca_")
            or schema.get("type") != "string"
            or not isinstance(schema.get("contentMediaType"), str)
            or _many(spec.get("maxOccurs", 1))
        ):
            problems.append(
                f"x-tosca.dataNeeds {need['id']!r}: input {name!r} must be a declared string input "
                "with contentMediaType that takes one value."
            )
        properties.pop(name, None)
        defaults.pop(name, None)
        if name in required:
            required.remove(name)
        if need["kind"] != "vector" and "tosca" in need["providers"]:
            warnings.append(f"Data need {need['id']!r}: TOSCA cannot provide {need['kind']} data yet.")
        elif "tosca" in need["providers"] and data_needs.delivery_format(need) is None:
            message = (f"x-tosca.dataNeeds {need['id']!r}: TOSCA delivers none of the formats {need['formats']} "
                       f"(it delivers {data_needs.GPKG_TYPE}, and {data_needs.GEOJSON_TYPE} when crs lists CRS84).")
            (problems if need["providers"] == ["tosca"] else warnings).append(message)
    areas = [
        name for name, prop in properties.items()
        if isinstance(prop.get("x-ui"), dict) and prop["x-ui"].get("role") == profile.STUDY_AREA
    ]
    if len(areas) > 1:
        problems.append("At most one input may have x-ui.role study-area.")
    for name in areas:
        prop = properties[name]
        types = set(prop["x-ui"].get("geometryTypes", profile.STUDY_AREA_TYPES))
        if not (
            prop.get("format") == "ogc-bbox"
            or (prop.get("format") == "geojson-geometry" and types <= set(profile.STUDY_AREA_TYPES))
        ):
            problems.append(f"Input {name!r}: a study area is an ogc-bbox or a Polygon geojson-geometry, one value.")
    return problems


# -- execution ----------------------------------------------------------------------


def _qualified(value):
    # A bare object would read as a qualified value or a link, a bare array as
    # several values of one input.
    return {"value": value} if isinstance(value, (dict, list)) else value


def execute_request(job, *, upload: dict | None = None, data: dict | None = None) -> dict:
    """The body of ``POST /processes/{id}/execution`` for a run job.

    ``upload`` (push) is the presigned PUT target; it is sent as
    ``tosca_upload: {"value": {"url", ...}}``, never as a top-level ``href``,
    which a server would try to ``GET``. ``data`` maps the inputs of data
    needs TOSCA provides to ``{"href", "type"}`` links (inputs by reference);
    the edits of those needs are already applied to the data, so their
    ``feature-edits`` inputs are not sent.
    """
    run = job.run
    model = run.model
    declared = model.process_inputs or {}
    data = data or {}
    applied = {
        name
        for need in model.data_needs or []
        if need["input"] in data
        for name in profile.edits_inputs(model, need["id"])
    }
    inputs = {}
    for name, value in run.parameters.items():
        if name.startswith("tosca_") or name in applied or name in data:
            continue
        if isinstance(value, list) and _many(declared.get(name, 1)):
            inputs[name] = [_qualified(item) for item in value]
        else:
            inputs[name] = _qualified(value)
    if "tosca_seed" in declared and run.seed is not None:
        inputs["tosca_seed"] = run.seed
    if "tosca_run" in declared:
        inputs["tosca_run"] = {"value": {"key": run.key, "title": run.title, "job_id": str(job.pk)}}
    if "tosca_upload" in declared and upload is not None:
        inputs["tosca_upload"] = {"value": upload}
    inputs.update(data)
    body = {"inputs": inputs, "response": "document"}
    if model.transfer_mode == "pull" and model.package_output:
        body["outputs"] = {model.package_output: {"transmissionMode": model.package_transmission}}
        if model.package_transmission == "value":
            # A by-value package comes back as the bytes themselves, streamed
            # into storage, instead of base64 inside a JSON document.
            body["response"] = "raw"
    return body


def execute(job, body: dict) -> tuple[str, str]:
    """Start the job asynchronously; returns its status URL and the runner's job id.

    ``TemporaryRunnerError`` when the runner could not be reached in time or
    answered ``408``, ``429`` or ``5xx`` (nothing ran, so it can be sent
    again); ``RunnerError`` when it refused the job for good (other ``4xx``) or
    answered in a way that may have run the process, which must not be retried.
    """
    runner = job.runner
    url = f"{runner.base_url}/processes/{quote(job.run.model.key, safe='')}/execution"
    deadline = _json_deadline()
    response = _open(runner, url, deadline=deadline, method="POST", body=body, headers={"Prefer": "respond-async"})
    status = response.status_code
    if status == 200:
        response.close()
        raise RunnerError("The runner ran the process synchronously instead of accepting an asynchronous job.")
    if not 200 <= status < 300:
        response.close()
        if 400 <= status < 500 and status not in (408, 429):
            raise RunnerError(f"The runner refused the job (HTTP {status}).")
        raise TemporaryRunnerError(f"The runner answered HTTP {status}.")
    location = response.headers.get("Location", "")
    if status != 201 or not location:
        response.close()
        raise RunnerError(f"The runner answered HTTP {status} without a job location.")
    try:
        status_url = _join(runner.base_url + "/", location)
    except RunnerError:
        response.close()
        raise RunnerError("The runner's job location is not a valid link.") from None
    if not on_runner_origin(runner, status_url):
        response.close()
        logger.warning("Runner %s returned a job location off its origin: %s", runner.pk, _without_query(status_url))
        raise RunnerError("The runner's job location is not on the runner's own address.")
    # The job exists at the runner now; a broken or slow body must not make
    # TOSCA send it again, so the id falls back to the location's last segment.
    try:
        info = _read_json(response, deadline)
    except (RunnerError, TemporaryRunnerError) as exc:
        logger.warning(
            "Runner %s: could not read the execute answer for %s (%s); using its location",
            runner.pk,
            _without_query(status_url),
            exc,
        )
        info = {}
    job_id = info.get("jobID") if isinstance(info, dict) else None
    if not isinstance(job_id, str) or not job_id:
        job_id = urlsplit(status_url).path.rstrip("/").rsplit("/", 1)[-1]
    return status_url[:1000], job_id[:255]


def job_status(job) -> dict:
    """The job's ``statusInfo`` (``GET`` its status URL); ``{}`` when the answer is no object.

    Raises ``JobUnknown`` on ``404`` and ``TemporaryRunnerError`` on other errors.
    """
    deadline = _json_deadline()
    response = _open(job.runner, job.status_url, deadline=deadline)
    if response.status_code == 404:
        response.close()
        raise JobUnknown
    if response.status_code != 200:
        response.close()
        raise TemporaryRunnerError(f"The runner answered HTTP {response.status_code}.")
    try:
        info = _read_json(response, deadline)
    except RunnerError as exc:
        raise TemporaryRunnerError(str(exc)) from None
    return info if isinstance(info, dict) else {}


def _results_url(status_url: str) -> str:
    try:
        parts = urlsplit(status_url)
    except ValueError:
        raise RunnerError(UNFETCHABLE) from None
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") + "/results", "", ""))


def fetch_reference(runner, href: str, target: Path) -> None:
    """Download a process's reference package (``x-tosca.reference.href``) to ``target``.

    Same size rule as result pulls, but a short budget of its own, and the
    link (and every redirect) must stay on the runner's own origin: no result hosts.
    """
    url = _join(runner.base_url + "/", href)
    if not on_runner_origin(runner, url):
        raise RunnerError("The reference package is not on the runner's own address.")
    deadline = monotonic() + REFERENCE_DEADLINE_SECONDS
    response = _open(runner, url, deadline=deadline, accept="*/*")
    _expect_ok(response)
    _save(response, target, PackageLimits.from_settings().max_package_bytes, deadline)


def fetch_package(job, target: Path) -> None:
    """Download a successful pull job's package to ``target``.

    By value the bytes come from ``/results`` (``raw``); by reference
    ``/results`` names an ``href`` on the runner's origin or a result host.
    A refused href (expired signature) is asked for again once. The whole
    transfer has one download budget; each results document also has the
    JSON budget.
    """
    runner, model = job.runner, job.run.model
    limit = PackageLimits.from_settings().max_package_bytes
    results = _results_url(job.status_url)
    deadline = monotonic() + _download_budget()
    if model.package_transmission != "reference":
        response = _open(runner, results, deadline=deadline, accept="*/*")
        _expect_ok(response)
        if "json" in response.headers.get("Content-Type", ""):
            response.close()
            raise RunnerError("The runner sent a JSON document instead of the package.")
        _save(response, target, limit, deadline)
        return
    for attempt in range(2):
        document_deadline = min(deadline, _json_deadline())
        response = _open(runner, results, deadline=document_deadline)
        _expect_ok(response)
        document = _read_json(response, document_deadline)
        output = document.get(model.package_output) if isinstance(document, dict) else None
        href = output.get("href") if isinstance(output, dict) else None
        if not isinstance(href, str) or not href:
            raise RunnerError("The runner's results do not link the package.")
        response = _open(runner, _join(results, href), deadline=deadline, hosts=runner.result_hosts or (), accept="*/*")
        if response.status_code in (401, 403) and attempt == 0:
            response.close()
            continue
        _expect_ok(response)
        _save(response, target, limit, deadline)
        return
