"""SyncJob queue/history and ProviderCall quota tracking models."""

from __future__ import annotations

from django.db import models
from django.utils import timezone

from catalog.models import Movie


class SyncJob(models.Model):
    """Represents a queued, running, completed, or failed background sync task."""

    class JobType(models.TextChoices):
        NOW_PLAYING = "now_playing", "Now Playing"
        UPCOMING = "upcoming", "Upcoming"
        ENRICH_MOVIE = "enrich_movie", "Enrich Movie"
        REFRESH_RATINGS = "refresh_ratings", "Refresh Ratings"
        REFRESH_DISCS = "refresh_discs", "Refresh Discs"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    job_type = models.CharField(max_length=32, choices=JobType.choices, db_index=True)
    target_movie = models.ForeignKey(
        Movie, on_delete=models.SET_NULL, null=True, blank=True, related_name="sync_jobs"
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.QUEUED, db_index=True
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    provider_calls_made = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        target = f" ({self.target_movie})" if self.target_movie else ""
        return f"[{self.status}] {self.job_type}{target}"


class ProviderCall(models.Model):
    """Logs every external API HTTP call for daily quota enforcement and monitoring."""

    class Provider(models.TextChoices):
        TMDB = "tmdb", "TMDB"
        OMDB = "omdb", "OMDb"
        KINOPOISK = "kinopoisk", "Kinopoisk"
        DISCS = "discs", "Discs"

    provider = models.CharField(max_length=24, choices=Provider.choices, db_index=True)
    endpoint = models.CharField(max_length=255)
    movie = models.ForeignKey(
        Movie, on_delete=models.SET_NULL, null=True, blank=True, related_name="provider_calls"
    )
    status_code = models.IntegerField(null=True, blank=True)
    duration_ms = models.PositiveIntegerField(default=0)
    called_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-called_at", "-id"]
        indexes = [
            models.Index(fields=["provider", "-called_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.provider} {self.endpoint} -> {self.status_code} ({self.duration_ms}ms)"
