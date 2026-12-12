"""Kinopoisk / PoiskKino v1.4 provider adapter (KP rating + Russian title & overview)."""

from __future__ import annotations

from typing import Any

import httpx
from django.conf import settings

from providers.base import BaseProvider, ProviderError, normalize_rating
from providers.schemas import KinopoiskSearchSchema


class KinopoiskAdapter(BaseProvider):
    """Adapter for PoiskKino (kinopoisk.dev) v1.4 API with daily quota guard."""

    provider_name = "kinopoisk"

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        daily_limit: int | None = None,
        timeout: float | None = None,
    ) -> None:
        super().__init__(client, timeout=timeout)
        self.api_key = api_key if api_key is not None else settings.KINOPOISK_API_KEY
        self.base_url = (base_url or settings.KINOPOISK_BASE_URL).rstrip("/")
        self.daily_limit = (
            daily_limit if daily_limit is not None else settings.KINOPOISK_DAILY_LIMIT
        )

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise ProviderError(self.provider_name, "Kinopoisk API key not configured")
        return {"X-API-KEY": self.api_key, "Accept": "application/json"}

    def search(self, query: str) -> list[dict[str, Any]]:
        payload = self._get_json(
            f"{self.base_url}/v1.4/movie/search",
            "/v1.4/movie/search",
            params={"query": query.strip(), "limit": "5"},
            headers=self._headers(),
        )
        parsed = KinopoiskSearchSchema.model_validate(payload)
        return [doc.model_dump() for doc in parsed.docs]

    def get_movie(
        self,
        identifier: str | int,
        *,
        tmdb_id: int | None = None,
        movie=None,
    ) -> dict[str, Any]:
        params: dict[str, str] = {"limit": "1"}
        if isinstance(identifier, str) and identifier.startswith("tt"):
            params["externalId.imdb"] = identifier
        elif tmdb_id is not None:
            params["externalId.tmdb"] = str(tmdb_id)
        else:
            params["externalId.tmdb"] = str(identifier)

        raw = self._get_json(
            f"{self.base_url}/v1.4/movie",
            "/v1.4/movie",
            params=params,
            headers=self._headers(),
            movie=movie,
        )
        parsed = KinopoiskSearchSchema.model_validate(raw)
        if not parsed.docs:
            return {"kinopoisk_id": None, "russian_title": "", "overview_ru": "", "ratings": []}

        doc = parsed.docs[0]
        ratings: list[dict[str, Any]] = []
        if doc.rating and doc.rating.kp and doc.rating.kp > 0:
            norm = normalize_rating("kinopoisk", doc.rating.kp)
            if norm:
                ratings.append(
                    {
                        "source": "kinopoisk",
                        "value": norm[0],
                        "raw_value": norm[1],
                        "vote_count": doc.votes.kp if doc.votes else None,
                    }
                )

        return {
            "kinopoisk_id": doc.id,
            "russian_title": doc.name or "",
            "overview_ru": doc.description or doc.shortDescription or "",
            "ratings": ratings,
        }

    def get_ratings(self, identifier: Any, *, movie=None) -> list[dict[str, Any]]:
        return self.get_movie(identifier, movie=movie)["ratings"]

    def get_releases(self, identifier: Any, *, movie=None) -> list[dict[str, Any]]:
        return []
