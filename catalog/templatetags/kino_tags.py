"""Custom template filters for localized movie titles and compact rating lookups."""

from __future__ import annotations

from django import template

register = template.Library()


@register.filter
def localized_title(movie, lang_code: str = "en") -> str:
    return movie.title_for_language(lang_code or "en")


@register.filter
def localized_overview(movie, lang_code: str = "en") -> str:
    return movie.overview_for_language(lang_code or "en")


@register.filter
def dict_get(mapping, key):
    if isinstance(mapping, dict):
        return mapping.get(key)
    return None
