"""Context processor exposing user country, language, and provider preferences to all templates."""

from __future__ import annotations

from django.conf import settings
from django.utils import translation

from library.models import UserSettings


def user_preferences(request) -> dict:
    preferred_country = settings.DEFAULT_COUNTRY
    fallback_chain = list(settings.COUNTRY_FALLBACK_CHAIN)
    user_settings_obj = None

    if getattr(request, "user", None) and request.user.is_authenticated:
        user_settings_obj, _ = UserSettings.objects.get_or_create(user=request.user)
        preferred_country = user_settings_obj.preferred_country
        fallback_chain = user_settings_obj.country_fallback_order()

    current_lang = translation.get_language() or "en"
    return {
        "preferred_country": preferred_country,
        "country_fallback_chain": fallback_chain,
        "user_kino_settings": user_settings_obj,
        "current_lang": current_lang,
    }
