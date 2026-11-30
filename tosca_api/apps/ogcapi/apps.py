from django.apps import AppConfig


class OgcApiConfig(AppConfig):
    name = "tosca_api.apps.ogcapi"
    verbose_name = "OGC API"

    def ready(self) -> None:
        from . import processes  # noqa: F401  (registers its conformance classes and landing links)
