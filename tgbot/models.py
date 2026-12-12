"""Telegram bot subscription models for 4K disc / streaming alerts & weekly digest."""

from __future__ import annotations

from django.db import models

from catalog.models import Movie


class TelegramAlert(models.Model):
    """Per-chat notification subscription for a movie's 4K disc or streaming release."""

    class AlertType(models.TextChoices):
        DISC_4K = "4k_disc", "4K UHD Disc"
        STREAMING = "streaming", "Streaming Availability"

    chat_id = models.BigIntegerField(db_index=True)
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="telegram_alerts")
    alert_type = models.CharField(max_length=20, choices=AlertType.choices)
    country = models.CharField(max_length=4, default="UZ")
    is_active = models.BooleanField(default=True, db_index=True)
    notified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["chat_id", "movie", "alert_type", "country"],
                name="uq_tgalert_chat_movie_type_country",
            )
        ]

    def __str__(self) -> str:
        return f"TG {self.chat_id}: {self.movie} ({self.alert_type}/{self.country})"


class TelegramSubscriber(models.Model):
    """Telegram user opted into the weekly new-releases digest."""

    chat_id = models.BigIntegerField(unique=True)
    username = models.CharField(max_length=128, blank=True, default="")
    weekly_digest = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"TG {self.chat_id} (@{self.username})"
