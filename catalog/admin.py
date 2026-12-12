"""Django Admin registration for all catalogue models."""

from __future__ import annotations

from django.contrib import admin

from catalog.models import (
    Country,
    Credit,
    DiscRelease,
    Genre,
    Language,
    Movie,
    Person,
    Rating,
    ReleaseDate,
    StreamingAvailability,
)


@admin.register(Genre)
class GenreAdmin(admin.ModelAdmin):
    list_display = ("tmdb_id", "name")
    search_fields = ("name",)


@admin.register(Language)
class LanguageAdmin(admin.ModelAdmin):
    list_display = ("iso_639_1", "english_name", "name")
    search_fields = ("iso_639_1", "english_name")


@admin.register(Country)
class CountryAdmin(admin.ModelAdmin):
    list_display = ("iso_3166_1", "english_name")
    search_fields = ("iso_3166_1", "english_name")


class RatingInline(admin.TabularInline):
    model = Rating
    extra = 0
    readonly_fields = ("source", "value", "raw_value", "vote_count", "fetched_at")


class DiscReleaseInline(admin.TabularInline):
    model = DiscRelease
    extra = 0


@admin.register(Movie)
class MovieAdmin(admin.ModelAdmin):
    list_display = (
        "tmdb_id",
        "english_title",
        "russian_title",
        "year",
        "status",
        "imdb_id",
        "kinopoisk_id",
        "last_synced_at",
    )
    list_filter = ("status", "year", "original_language", "genres")
    search_fields = ("english_title", "original_title", "russian_title", "imdb_id", "tmdb_id")
    filter_horizontal = ("genres", "spoken_languages")
    inlines = [RatingInline, DiscReleaseInline]


@admin.register(Person)
class PersonAdmin(admin.ModelAdmin):
    list_display = ("tmdb_id", "name", "known_for", "birthday")
    search_fields = ("name", "tmdb_id")
    list_filter = ("known_for",)


@admin.register(Credit)
class CreditAdmin(admin.ModelAdmin):
    list_display = ("movie", "person", "role", "character_name", "order")
    list_filter = ("role",)
    search_fields = ("movie__english_title", "person__name", "character_name")
    autocomplete_fields = ("movie", "person")


@admin.register(Rating)
class RatingAdmin(admin.ModelAdmin):
    list_display = ("movie", "source", "raw_value", "value", "vote_count", "fetched_at")
    list_filter = ("source", "fetched_at")
    search_fields = ("movie__english_title",)


@admin.register(ReleaseDate)
class ReleaseDateAdmin(admin.ModelAdmin):
    list_display = ("movie", "country", "release_type", "date", "certification", "source")
    list_filter = ("country", "release_type", "source")
    search_fields = ("movie__english_title",)


@admin.register(DiscRelease)
class DiscReleaseAdmin(admin.ModelAdmin):
    list_display = ("movie", "format", "hdr", "edition_name", "region", "release_date")
    list_filter = ("format", "hdr", "region")
    search_fields = ("movie__english_title", "edition_name")


@admin.register(StreamingAvailability)
class StreamingAvailabilityAdmin(admin.ModelAdmin):
    list_display = ("movie", "country", "provider_name", "availability_type", "fetched_at")
    list_filter = ("country", "availability_type", "provider_name")
    search_fields = ("movie__english_title", "provider_name")
