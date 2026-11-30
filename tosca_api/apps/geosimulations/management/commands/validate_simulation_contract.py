"""Report every simulation profile 1 problem of a process description (and optionally a package).

Runner authors run it before registering a runner::

    manage.py validate_simulation_contract --process http://runner:5000/processes/bike
    manage.py validate_simulation_contract --process process.json --package run.zip

A package that holds every declared reference layer is checked as the
reference package, any other as a run package. Exit code 1 on any problem.
"""

from __future__ import annotations

import json
from pathlib import Path

import requests
from django.core.management.base import BaseCommand, CommandError

from tosca_api.apps.geosimulations import ogc_runner, profile
from tosca_api.apps.geosimulations.packages import PackageValidationError, open_package


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--process", required=True, help="Process description: URL or JSON file")
        parser.add_argument("--package", help="Simulation package (.zip) to check against the declarations")

    def handle(self, *args, **options):
        description = _load(options["process"])
        problems = process_problems(description)
        if options["package"]:
            problems += package_problems(description, Path(options["package"]))
        for problem in problems:
            self.stdout.write(f"- {problem}")
        if problems:
            raise CommandError(f"{len(problems)} problem(s).")
        self.stdout.write("No problems found.")


def _load(source: str) -> dict:
    try:
        if source.startswith(("http://", "https://")):
            with requests.get(
                source, headers={"Accept": "application/json"}, timeout=(5, 30), allow_redirects=False, stream=True
            ) as response:
                if response.status_code != 200:
                    note = " (redirects are not followed)" if response.is_redirect else ""
                    raise CommandError(f"The process URL answered HTTP {response.status_code}{note}.")
                body = b""
                for chunk in response.iter_content(64 * 1024):
                    body += chunk
                    if len(body) > ogc_runner.MAX_JSON_BYTES:
                        raise CommandError("The process description is too large.")
            description = json.loads(body)
        else:
            description = json.loads(Path(source).read_text(encoding="utf-8"))
    except (OSError, ValueError, requests.RequestException) as exc:
        raise CommandError(f"Could not read the process description: {exc}") from None
    if not isinstance(description, dict):
        raise CommandError("The process description is not a JSON object.")
    return description


def process_problems(description: dict) -> list[str]:
    """Every problem the runner sync would report, plus the x-ui it would drop (as problems here)."""
    warnings = []
    try:
        ogc_runner.model_fields(description, warnings)
    except ogc_runner.RunnerError as exc:
        return [*getattr(exc, "problems", [str(exc)]), *warnings]
    return warnings


def package_problems(description: dict, path: Path) -> list[str]:
    try:
        with open_package(path) as package:
            try:
                declared = profile.declarations(description)
            except profile.ProfileError:
                return []  # already reported
            outputs = {output["role"]: output for output in package.outputs}
            layers = declared.get("referenceLayers", [])
            if layers and all(layer["id"] in outputs for layer in layers):
                # The runner sync's check, plus the declared geometry type.
                return profile.reference_package_errors(layers, package) + [
                    f"reference package: layer {layer['id']!r} must be a {layer['geometryType']} vector_layer."
                    for layer in layers
                    if outputs[layer["id"]].get("geometry_type") != layer["geometryType"]
                ]
    except PackageValidationError as exc:
        return [f"package: {issue}" for issue in exc.issues]
    problems = []
    for expected in declared.get("outputs", []):
        found = outputs.get(expected["role"])
        if found is None and expected.get("required"):
            problems.append(f"package: required output {expected['role']!r} is missing.")
        elif found is not None and found["kind"] != expected["kind"]:
            problems.append(f"package: output {expected['role']!r} is a {found['kind']}, declared {expected['kind']}.")
    return problems
