"""Core catalogue, ratings (append-only), release dates, disc & streaming models."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone


class Genre(models.Model):
    """Reference genre data from TMDB."""

    tmdb_id = models.IntegerField(unique=True)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Language(models.Model):
    """Reference language data from TMDB."""

    iso_639_1 = models.CharField(max_length=10, unique=True)
    english_name = models.CharField(max_length=100)
    name = models.CharField(max_length=100, blank=True, default="")

    class Meta:
        ordering = ["english_name"]

    def __str__(self) -> str:
        return f"{self.english_name} ({self.iso_639_1})"


class Country(models.Model):
    """Reference country data from TMDB."""

    iso_3166_1 = models.CharField(max_length=4, unique=True)
    english_name = models.CharField(max_length=120)

    class Meta:
        ordering = ["english_name"]
        verbose_name_plural = "Countries"

    def __str__(self) -> str:
        return f"{self.english_name} ({self.iso_3166_1})"


class Movie(models.Model):
    """Global movie record aggregated from TMDB, OMDb, Kinopoisk, and disc sources."""

    class Status(models.TextChoices):
        ANNOUNCED = "announced", "Announced"
        IN_PRODUCTION = "in_production", "In Production"
        RELEASED = "released", "Released"

    tmdb_id = models.IntegerField(unique=True, db_index=True)
    imdb_id = models.CharField(max_length=32, unique=True, null=True, blank=True, db_index=True)
    kinopoisk_id = models.IntegerField(unique=True, null=True, blank=True, db_index=True)

    original_title = models.CharField(max_length=512)
    english_title = models.CharField(max_length=512, db_index=True)
    russian_title = models.CharField(max_length=512, blank=True, default="", db_index=True)

    year = models.PositiveSmallIntegerField(null=True, blank=True, db_index=True)
    runtime = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Minutes")
    original_language = models.CharField(max_length=10, blank=True, default="", db_index=True)
    spoken_languages = models.ManyToManyField(Language, blank=True, related_name="movies")

    overview = models.TextField(blank=True, default="")
    overview_ru = models.TextField(blank=True, default="")
    tagline = models.CharField(max_length=512, blank=True, default="")
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.RELEASED)

    poster_path = models.CharField(max_length=255, blank=True, default="")
    backdrop_path = models.CharField(max_length=255, blank=True, default="")
    local_poster_path = models.CharField(max_length=255, blank=True, default="")

    popularity = models.FloatField(default=0.0, db_index=True)
    trailer_youtube_key = models.CharField(max_length=32, blank=True, default="")
    genres = models.ManyToManyField(Genre, blank=True, related_name="movies")

    created_at = models.DateTimeField(auto_now_add=True)
    last_synced_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-popularity", "-year", "english_title"]

    def __str__(self) -> str:
        yr = f" ({self.year})" if self.year else ""
        return f"{self.english_title or self.original_title}{yr}"

    def title_for_language(self, lang_code: str = "en") -> str:
        """Return localized title: interface language -> English -> original."""
        if lang_code.startswith("ru") and self.russian_title:
            return self.russian_title
        return self.english_title or self.original_title

    def overview_for_language(self, lang_code: str = "en") -> str:
        if lang_code.startswith("ru") and self.overview_ru:
            return self.overview_ru
        return self.overview or self.overview_ru

    @property
    def poster_url(self) -> str:
        if self.local_poster_path:
            return f"{settings.MEDIA_URL}{self.local_poster_path}"
        if self.poster_path:
            return f"{settings.TMDB_IMAGE_BASE}/w500{self.poster_path}"
        return ""

    @property
    def backdrop_url(self) -> str:
        if self.backdrop_path:
            return f"{settings.TMDB_IMAGE_BASE}/w1280{self.backdrop_path}"
        return ""

    @property
    def runtime_display(self) -> str:
        if not self.runtime:
            return ""
        hours, mins = divmod(self.runtime, 60)
        return f"{hours}h {mins}m" if hours else f"{mins}m"

    def latest_ratings(self) -> dict[str, Rating]:
        """Return most recent Rating row per source."""
        result: dict[str, Rating] = {}
        for rating in self.ratings.all().order_by("-fetched_at", "-id"):
            if rating.source not in result:
                result[rating.source] = rating
        return result


class Person(models.Model):
    """Cast or crew member from TMDB."""

    tmdb_id = models.IntegerField(unique=True, db_index=True)
    name = models.CharField(max_length=255, db_index=True)
    photo_path = models.CharField(max_length=255, blank=True, default="")
    known_for = models.CharField(max_length=100, blank=True, default="")
    biography = models.TextField(blank=True, default="")
    birthday = models.DateField(null=True, blank=True)
    place_of_birth = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def photo_url(self) -> str:
        if self.photo_path:
            return f"{settings.TMDB_IMAGE_BASE}/w300{self.photo_path}"
        return ""


class Credit(models.Model):
    """Association between a Movie and a Person with role and billing order."""

    class Role(models.TextChoices):
        ACTOR = "actor", "Actor"
        DIRECTOR = "director", "Director"
        WRITER = "writer", "Writer"
        PRODUCER = "producer", "Producer"
        COMPOSER = "composer", "Composer"
        CINEMATOGRAPHER = "cinematographer", "Cinematographer"

    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="credits")
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="credits")
    role = models.CharField(max_length=32, choices=Role.choices, db_index=True)
    character_name = models.CharField(max_length=255, blank=True, default="")
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["movie", "person", "role", "character_name"],
                name="uq_credit_movie_person_role_char",
            )
        ]

    def __str__(self) -> str:
        return f"{self.person.name} ({self.role}) — {self.movie}"


class Rating(models.Model):
    """Append-only historical rating record normalised to 0–100."""

    class Source(models.TextChoices):
        IMDB = "imdb", "IMDb"
        RT_CRITICS = "rotten_tomatoes_critics", "Rotten Tomatoes (Critics)"
        RT_AUDIENCE = "rotten_tomatoes_audience", "Rotten Tomatoes (Audience)"
        METACRITIC = "metacritic", "Metacritic"
        KINOPOISK = "kinopoisk", "Kinopoisk"
        TMDB = "tmdb", "TMDB"

    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="ratings")
    source = models.CharField(max_length=40, choices=Source.choices, db_index=True)
    value = models.FloatField(help_text="Normalised to 0–100 scale")
    raw_value = models.CharField(max_length=32, help_text='Original display value e.g. "8.4/10"')
    vote_count = models.IntegerField(null=True, blank=True)
    fetched_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-fetched_at", "-id"]
        indexes = [
            models.Index(fields=["movie", "source", "-fetched_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.movie} | {self.source}: {self.raw_value} ({self.value})"


class ReleaseDate(models.Model):
    """Country-specific release timeline entry."""

    class ReleaseType(models.TextChoices):
        PREMIERE = "premiere", "Premiere"
        THEATRICAL = "theatrical", "Theatrical"
        DIGITAL = "digital", "Digital"
        PHYSICAL = "physical", "Physical"
        TV = "tv", "TV"

    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="release_dates")
    country = models.CharField(max_length=4, db_index=True)
    release_type = models.CharField(max_length=20, choices=ReleaseType.choices, db_index=True)
    date = models.DateField(db_index=True)
    certification = models.CharField(max_length=32, blank=True, default="")
    source = models.CharField(max_length=32, default="tmdb")

    class Meta:
        ordering = ["date", "country"]
        constraints = [
            models.UniqueConstraint(
                fields=["movie", "country", "release_type", "date"],
                name="uq_release_movie_country_type_date",
            )
        ]

    def __str__(self) -> str:
        return f"{self.movie} [{self.country}] {self.release_type} {self.date}"


class DiscRelease(models.Model):
    """Physical disc edition metadata (DVD / Blu-ray / 4K UHD & HDR formats)."""

    class Format(models.TextChoices):
        DVD = "DVD", "DVD"
        BLURAY = "Blu-ray", "Blu-ray"
        UHD_4K = "4K UHD", "4K UHD"

    class HDR(models.TextChoices):
        NONE = "none", "None (SDR)"
        HDR10 = "HDR10", "HDR10"
        HDR10_PLUS = "HDR10+", "HDR10+"
        DOLBY_VISION = "Dolby Vision", "Dolby Vision"

    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="disc_releases")
    format = models.CharField(max_length=16, choices=Format.choices, db_index=True)
    hdr = models.CharField(max_length=24, choices=HDR.choices, default=HDR.NONE)
    audio_formats = models.CharField(max_length=255, blank=True, default="")
    region = models.CharField(max_length=32, blank=True, default="Region Free")
    release_date = models.DateField(null=True, blank=True, db_index=True)
    edition_name = models.CharField(max_length=160, blank=True, default="Standard")
    source_url = models.URLField(blank=True, default="")
    fetched_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-release_date", "format"]
        constraints = [
            models.UniqueConstraint(
                fields=["movie", "format", "hdr", "region", "edition_name"],
                name="uq_disc_movie_format_hdr_region_edition",
            )
        ]

    def __str__(self) -> str:
        return f"{self.movie} — {self.format} ({self.hdr}, {self.edition_name})"


class StreamingAvailability(models.Model):
    """Legal streaming provider availability by country (from TMDB / JustWatch)."""

    class AvailabilityType(models.TextChoices):
        FLATRATE = "flatrate", "Subscription"
        RENT = "rent", "Rent"
        BUY = "buy", "Buy"
        FREE = "free", "Free"

    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="streaming_options")
    country = models.CharField(max_length=4, db_index=True)
    provider_name = models.CharField(max_length=120)
    availability_type = models.CharField(
        max_length=20, choices=AvailabilityType.choices, db_index=True
    )
    fetched_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["country", "availability_type", "provider_name"]
        verbose_name_plural = "Streaming availabilities"
        constraints = [
            models.UniqueConstraint(
                fields=["movie", "country", "provider_name", "availability_type"],
                name="uq_streaming_movie_country_provider_type",
            )
        ]

    def __str__(self) -> str:
        return f"{self.movie} [{self.country}] {self.provider_name} ({self.availability_type})"
