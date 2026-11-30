"""OGC API – Processes part: registers its conformance classes and landing links with core."""

from tosca_api.apps.ogcapi import core

from .mapping import CONFORMANCE_CLASSES

core.register(
    conformance=CONFORMANCE_CLASSES,
    links=[
        (core.REL + "processes", "ogcapi-processes", "Processes"),
        (core.REL + "job-list", "ogcapi-jobs", "Jobs"),
    ],
)
