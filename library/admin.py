"""Django Admin registration for library models."""

from __future__ import annotations

from django.contrib import admin

from library.models import Collection, CollectionItem, LibraryEntry, OwnedDisc, UserSettings


@admin.register(UserSettings)
class UserSettingsAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "preferred_country",
        "interface_language",
        "enable_tmdb",
        "enable_omdb",
        "enable_kinopoisk",
        "enable_discs",
    )
    list_filter = ("preferred_country", "interface_language")


@admin.register(LibraryEntry)
class LibraryEntryAdmin(admin.ModelAdmin):
    list_display = ("user", "movie", "state", "my_rating", "watched_on", "is_favourite", "added_at")
    list_filter = ("state", "is_favourite", "my_rating")
    search_fields = ("user__username", "movie__english_title", "notes")


@admin.register(OwnedDisc)
class OwnedDiscAdmin(admin.ModelAdmin):
    list_display = ("user", "movie", "format", "hdr", "edition", "purchased_on", "price")
    list_filter = ("format", "hdr")
    search_fields = ("user__username", "movie__english_title", "edition")


class CollectionItemInline(admin.TabularInline):
    model = CollectionItem
    extra = 0


@admin.register(Collection)
class CollectionAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "is_public", "created_at")
    list_filter = ("is_public",)
    search_fields = ("name", "user__username")
    inlines = [CollectionItemInline]


@admin.register(CollectionItem)
class CollectionItemAdmin(admin.ModelAdmin):
    list_display = ("collection", "order", "movie", "note")
    list_filter = ("collection",)
