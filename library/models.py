"""Per-user library models: Watchlist/Watched, OwnedDisc, Collections, Settings."""

from __future__ import annotations

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from catalog.models import DiscRelease, Movie


class UserSettings(models.Model):
    """Per-user preferences for country, interface language, and enabled providers."""

    COUNTRY_CHOICES = [
        ("UZ", "Uzbekistan (UZ)"),
        ("RU", "Russia (RU)"),
        ("US", "United States (US)"),
        ("GB", "United Kingdom (GB)"),
        ("DE", "Germany (DE)"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="kino_settings"
    )
    preferred_country = models.CharField(max_length=4, choices=COUNTRY_CHOICES, default="UZ")
    interface_language = models.CharField(
        max_length=8, choices=settings.LANGUAGES, default="en"
    )
    enable_tmdb = models.BooleanField(default=True)
    enable_omdb = models.BooleanField(default=True)
    enable_kinopoisk = models.BooleanField(default=True)
    enable_discs = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "User settings"

    def __str__(self) -> str:
        return f"Settings({self.user.username}: {self.preferred_country}, {self.interface_language})"

    def country_fallback_order(self) -> list[str]:
        """Return preferred country followed by RU, then US (deduplicated)."""
        order = [self.preferred_country.upper(), "RU", "US"]
        return list(dict.fromkeys(order))


class LibraryEntry(models.Model):
    """User's status, rating, date, favourite flag, and notes for a movie."""

    class State(models.TextChoices):
        WATCHLIST = "watchlist", "Watchlist"
        WATCHED = "watched", "Watched"
        DROPPED = "dropped", "Dropped"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="library_entries"
    )
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="library_entries")
    state = models.CharField(max_length=16, choices=State.choices, default=State.WATCHLIST)
    my_rating = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    watched_on = models.DateField(null=True, blank=True)
    is_favourite = models.BooleanField(default=False)
    notes = models.TextField(blank=True, default="")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-added_at"]
        verbose_name_plural = "Library entries"
        constraints = [
            models.UniqueConstraint(fields=["user", "movie"], name="uq_library_user_movie")
        ]

    def __str__(self) -> str:
        return f"{self.user.username} — {self.movie} ({self.state})"


class OwnedDisc(models.Model):
    """Physical media owned by a user."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owned_discs"
    )
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="owned_by")
    format = models.CharField(
        max_length=16, choices=DiscRelease.Format.choices, default=DiscRelease.Format.UHD_4K
    )
    hdr = models.CharField(
        max_length=24, choices=DiscRelease.HDR.choices, default=DiscRelease.HDR.DOLBY_VISION
    )
    edition = models.CharField(max_length=160, blank=True, default="Standard")
    purchased_on = models.DateField(null=True, blank=True)
    price = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["-purchased_on", "-id"]

    def __str__(self) -> str:
        return f"{self.user.username}: {self.movie} [{self.format} / {self.hdr}]"


class Collection(models.Model):
    """Custom user movie collection (optionally public/shareable with OG preview)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="collections"
    )
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True, default="")
    is_public = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["user", "name"], name="uq_collection_user_name")
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.user.username})"


class CollectionItem(models.Model):
    """Ordered movie inside a Collection with optional note."""

    collection = models.ForeignKey(Collection, on_delete=models.CASCADE, related_name="items")
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="in_collections")
    order = models.PositiveIntegerField(default=1)
    note = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["collection", "movie"], name="uq_collection_item_unique"
            )
        ]

    def __str__(self) -> str:
        return f"{self.collection.name} #{self.order}: {self.movie}"
