"""OMDb provider adapter for IMDb, Rotten Tomatoes, and Metacritic ratings (1000 req/day guard)."""

from __future__ import annotations

from typing import Any

import httpx
from django.conf import settings

from providers.base import BaseProvider, ProviderError, normalize_rating, parse_vote_count
from providers.schemas import OMDbMovieSchema


class OMDbAdapter(BaseProvider):
    """OMDb adapter enforcing the 1,000 calls/day quota limit by design."""

    provider_name = "omdb"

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
        self.api_key = api_key if api_key is not None else settings.OMDB_API_KEY
        self.base_url = (base_url or settings.OMDB_BASE_URL).rstrip("/")
        self.daily_limit = daily_limit if daily_limit is not None else settings.OMDB_DAILY_LIMIT

    def search(self, query: str) -> list[dict[str, Any]]:
        if not self.api_key:
            raise ProviderError(self.provider_name, "OMDb API key not configured")
        payload = self._get_json(
            f"{self.base_url}/",
            "/?s=...",
            params={"s": query.strip(), "type": "movie", "apikey": self.api_key},
        )
        return payload.get("Search", []) if isinstance(payload.get("Search"), list) else []

    def get_movie(self, identifier: str, *, movie=None) -> dict[str, Any]:
        if not self.api_key:
            raise ProviderError(self.provider_name, "OMDb API key not configured")
        raw = self._get_json(
            f"{self.base_url}/",
            f"/?i={identifier}",
            params={"i": identifier, "apikey": self.api_key},
            movie=movie,
        )
        parsed = OMDbMovieSchema.model_validate(raw)
        if parsed.response.lower() != "true":
            raise ProviderError(self.provider_name, parsed.error or "Not found on OMDb")
        return parsed.model_dump(by_alias=True)

    def get_ratings(self, identifier: str, *, movie=None) -> list[dict[str, Any]]:
        if not self.api_key:
            raise ProviderError(self.provider_name, "OMDb API key not configured")
        raw = self._get_json(
            f"{self.base_url}/",
            f"/?i={identifier}",
            params={"i": identifier, "apikey": self.api_key},
            movie=movie,
        )
        parsed = OMDbMovieSchema.model_validate(raw)
        if parsed.response.lower() != "true":
            raise ProviderError(self.provider_name, parsed.error or "Not found on OMDb")

        ratings: list[dict[str, Any]] = []
        seen: set[str] = set()
        votes = parse_vote_count(parsed.imdb_votes)

        if parsed.imdb_rating:
            norm = normalize_rating("imdb", parsed.imdb_rating)
            if norm:
                ratings.append(
                    {
                        "source": "imdb",
                        "value": norm[0],
                        "raw_value": norm[1],
                        "vote_count": votes,
                    }
                )
                seen.add("imdb")

        for item in parsed.ratings:
            src = item.source.lower()
            if "rotten tomatoes" in src and "rotten_tomatoes_critics" not in seen:
                norm = normalize_rating("rotten_tomatoes_critics", item.value)
                if norm:
                    ratings.append(
                        {
                            "source": "rotten_tomatoes_critics",
                            "value": norm[0],
                            "raw_value": norm[1],
                            "vote_count": None,
                        }
                    )
                    seen.add("rotten_tomatoes_critics")
            elif "metacritic" in src and "metacritic" not in seen:
                norm = normalize_rating("metacritic", item.value)
                if norm:
                    ratings.append(
                        {
                            "source": "metacritic",
                            "value": norm[0],
                            "raw_value": norm[1],
                            "vote_count": None,
                        }
                    )
                    seen.add("metacritic")
            elif "internet movie database" in src and "imdb" not in seen:
                norm = normalize_rating("imdb", item.value)
                if norm:
                    ratings.append(
                        {
                            "source": "imdb",
                            "value": norm[0],
                            "raw_value": norm[1],
                            "vote_count": votes,
                        }
                    )
                    seen.add("imdb")

        if "metacritic" not in seen and parsed.metascore:
            norm = normalize_rating("metacritic", parsed.metascore)
            if norm:
                ratings.append(
                    {
                        "source": "metacritic",
                        "value": norm[0],
                        "raw_value": norm[1],
                        "vote_count": None,
                    }
                )
        return ratings

    def get_releases(self, identifier: Any, *, movie=None) -> list[dict[str, Any]]:
        return []
