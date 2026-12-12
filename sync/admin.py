"""Django Admin registration for sync models."""

from __future__ import annotations

from django.contrib import admin

from sync.models import ProviderCall, SyncJob


@admin.register(SyncJob)
class SyncJobAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "job_type",
        "target_movie",
        "status",
        "provider_calls_made",
        "created_at",
        "started_at",
        "finished_at",
    )
    list_filter = ("job_type", "status", "created_at")
    search_fields = ("target_movie__english_title", "error")


@admin.register(ProviderCall)
class ProviderCallAdmin(admin.ModelAdmin):
    list_display = ("id", "provider", "endpoint", "movie", "status_code", "duration_ms", "called_at")
    list_filter = ("provider", "status_code", "called_at")
    search_fields = ("endpoint", "movie__english_title")
