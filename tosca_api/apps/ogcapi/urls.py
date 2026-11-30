from django.urls import path

from . import core
from .processes import views as processes

urlpatterns = [
    path("ogcapi/", core.LandingView.as_view(), name="ogcapi-landing"),
    path("ogcapi/conformance", core.ConformanceView.as_view(), name="ogcapi-conformance"),
    path("ogcapi/processes", processes.ProcessListView.as_view(), name="ogcapi-processes"),
    path("ogcapi/processes/<str:process_id>", processes.ProcessView.as_view(), name="ogcapi-process"),
    path(
        "ogcapi/processes/<str:process_id>/execution",
        processes.ExecutionView.as_view(),
        name="ogcapi-execution",
    ),
    path("ogcapi/jobs", processes.JobListView.as_view(), name="ogcapi-jobs"),
    path("ogcapi/jobs/<str:job_id>", processes.JobView.as_view(), name="ogcapi-job"),
    path("ogcapi/jobs/<str:job_id>/results", processes.JobResultsView.as_view(), name="ogcapi-job-results"),
]
