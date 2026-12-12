"""Sync status page: job history, daily provider quotas, and 'Run now' actions."""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from providers.base import provider_calls_today
from sync.models import ProviderCall, SyncJob
from sync.services import enqueue_job, execute_job


def sync_status_view(request):
    jobs = SyncJob.objects.select_related("target_movie").order_by("-created_at", "-id")[:50]
    recent_calls = ProviderCall.objects.select_related("movie").order_by("-called_at")[:25]

    omdb_used = provider_calls_today("omdb")
    kp_used = provider_calls_today("kinopoisk")
    tmdb_used = provider_calls_today("tmdb")
    discs_used = provider_calls_today("discs")

    quotas = [
        {
            "name": "TMDB",
            "used": tmdb_used,
            "limit": None,
            "pct": min(100, int(tmdb_used / 5)) if tmdb_used else 0,
        },
        {
            "name": "OMDb",
            "used": omdb_used,
            "limit": settings.OMDB_DAILY_LIMIT,
            "pct": min(100, int((omdb_used / max(1, settings.OMDB_DAILY_LIMIT)) * 100)),
        },
        {
            "name": "Kinopoisk",
            "used": kp_used,
            "limit": settings.KINOPOISK_DAILY_LIMIT,
            "pct": min(100, int((kp_used / max(1, settings.KINOPOISK_DAILY_LIMIT)) * 100)),
        },
        {
            "name": "Discs (Blu-ray.com)",
            "used": discs_used,
            "limit": None,
            "pct": min(100, discs_used * 5) if discs_used else 0,
        },
    ]

    runnable_jobs = [
        (SyncJob.JobType.NOW_PLAYING, _("Sync Now Playing & Popular")),
        (SyncJob.JobType.UPCOMING, _("Sync Upcoming Releases")),
        (SyncJob.JobType.REFRESH_RATINGS, _("Refresh Recent & Library Ratings")),
        (SyncJob.JobType.REFRESH_DISCS, _("Refresh 4K / Blu-ray Discs")),
    ]

    return render(
        request,
        "sync/status.html",
        {
            "jobs": jobs,
            "recent_calls": recent_calls,
            "quotas": quotas,
            "runnable_jobs": runnable_jobs,
        },
    )


@require_POST
def trigger_job_view(request, job_type: str):
    valid_types = {choice[0] for choice in SyncJob.JobType.choices}
    if job_type not in valid_types:
        messages.error(request, _("Unknown sync job type."))
        return redirect("sync:status")

    job = enqueue_job(job_type)
    if request.POST.get("immediate") == "1":
        job.status = SyncJob.Status.RUNNING
        job.save(update_fields=["status"])
        execute_job(job)
        messages.success(
            request,
            _("Job #%(id)s (%(type)s) finished with status: %(status)s.")
            % {"id": job.id, "type": job.job_type, "status": job.status},
        )
    else:
        messages.success(
            request,
            _("Job #%(id)s (%(type)s) queued for the background worker.")
            % {"id": job.id, "type": job.job_type},
        )
    return redirect("sync:status")
