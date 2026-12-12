"""Django Admin registration for Telegram bot bonus models."""

from __future__ import annotations

from django.contrib import admin

from tgbot.models import TelegramAlert, TelegramSubscriber


@admin.register(TelegramAlert)
class TelegramAlertAdmin(admin.ModelAdmin):
    list_display = ("chat_id", "movie", "alert_type", "country", "is_active", "notified_at")
    list_filter = ("alert_type", "country", "is_active")


@admin.register(TelegramSubscriber)
class TelegramSubscriberAdmin(admin.ModelAdmin):
    list_display = ("chat_id", "username", "weekly_digest", "created_at")
    list_filter = ("weekly_digest",)
