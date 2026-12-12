"""URL routes for Sync status dashboard and 'Run now' triggers."""

from __future__ import annotations

from django.urls import path

from sync import views

app_name = "sync"

urlpatterns = [
    path("", views.sync_status_view, name="status"),
    path("run/<str:job_type>/", views.trigger_job_view, name="run_job"),
]
