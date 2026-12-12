"""TMDB provider adapter (primary catalogue, credits, releases, watch providers, trailers)."""

from __future__ import annotations

from datetime import date
from typing import Any

import httpx
from django.conf import settings

from providers.base import BaseProvider, ProviderError, normalize_rating
from providers.schemas import (
    TMDBCastSchema,
    TMDBCrewSchema,
    TMDBMovieSchema,
    TMDBPersonSchema,
    TMDBVideoSchema,
)

TMDB_RELEASE_TYPE_MAP: dict[int, str] = {
    1: "premiere",
    2: "theatrical",
    3: "theatrical",
    4: "digital",
    5: "physical",
    6: "tv",
}

TMDB_CREW_JOB_MAP: dict[str, str] = {
    "Director": "director",
    "Screenplay": "writer",
    "Writer": "writer",
    "Story": "writer",
    "Producer": "producer",
    "Original Music Composer": "composer",
    "Director of Photography": "cinematographer",
}

TMDB_STATUS_MAP: dict[str, str] = {
    "Rumored": "announced",
    "Planned": "announced",
    "In Production": "in_production",
    "Post Production": "in_production",
    "Released": "released",
}


def _parse_date(raw: str | None) -> date | None:
    if not raw or len(raw) < 10:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _parse_year(raw: str | None) -> int | None:
    if not raw or len(raw) < 4:
        return None
    try:
        return int(raw[:4])
    except ValueError:
        return None


class TMDBAdapter(BaseProvider):
    """Primary catalogue adapter for The Movie Database (TMDB) v3 API."""

    provider_name = "tmdb"
    daily_limit = None

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        api_key: str | None = None,
        read_access_token: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
    ) -> None:
        super().__init__(client, timeout=timeout)
        self.api_key = api_key if api_key is not None else settings.TMDB_API_KEY
        self.read_access_token = (
            read_access_token if read_access_token is not None else settings.TMDB_READ_ACCESS_TOKEN
        )
        self.base_url = (base_url or settings.TMDB_BASE_URL).rstrip("/")

    def _auth(self) -> tuple[dict[str, str], dict[str, str]]:
        headers = {"Accept": "application/json"}
        params: dict[str, str] = {}
        if self.read_access_token:
            headers["Authorization"] = f"Bearer {self.read_access_token}"
        elif self.api_key:
            params["api_key"] = self.api_key
        else:
            raise ProviderError(self.provider_name, "TMDB credentials not configured")
        return headers, params

    def search(self, query: str) -> list[dict[str, Any]]:
        headers, params = self._auth()
        params.update({"query": query.strip(), "language": "en-US", "include_adult": "false"})
        payload = self._get_json(
            f"{self.base_url}/search/movie",
            "/search/movie",
            params=params,
            headers=headers,
        )
        return [
            {
                "tmdb_id": int(r["id"]),
                "english_title": r.get("title") or r.get("original_title") or "",
                "original_title": r.get("original_title") or "",
                "year": _parse_year(r.get("release_date")),
                "overview": r.get("overview") or "",
                "poster_path": r.get("poster_path") or "",
                "popularity": float(r.get("popularity") or 0.0),
                "original_language": r.get("original_language") or "",
            }
            for r in payload.get("results", [])
            if isinstance(r, dict) and "id" in r
        ]

    def fetch_list(
        self, list_name: str, *, region: str = "US", page: int = 1
    ) -> list[dict[str, Any]]:
        """Fetch now_playing, upcoming, or popular movie stubs for a region."""
        headers, params = self._auth()
        params.update({"language": "en-US", "region": region.upper(), "page": str(page)})
        payload = self._get_json(
            f"{self.base_url}/movie/{list_name}",
            f"/movie/{list_name}",
            params=params,
            headers=headers,
        )
        return [
            {
                "tmdb_id": int(r["id"]),
                "english_title": r.get("title") or r.get("original_title") or "",
                "original_title": r.get("original_title") or "",
                "year": _parse_year(r.get("release_date")),
                "overview": r.get("overview") or "",
                "poster_path": r.get("poster_path") or "",
                "backdrop_path": r.get("backdrop_path") or "",
                "popularity": float(r.get("popularity") or 0.0),
                "original_language": r.get("original_language") or "",
            }
            for r in payload.get("results", [])
            if isinstance(r, dict) and "id" in r
        ]

    def get_movie(self, identifier: int, *, movie=None) -> dict[str, Any]:
        headers, params = self._auth()
        params.update(
            {
                "language": "en-US",
                "append_to_response": "credits,release_dates,watch/providers,videos,translations",
            }
        )
        raw = self._get_json(
            f"{self.base_url}/movie/{identifier}",
            f"/movie/{identifier}",
            params=params,
            headers=headers,
            movie=movie,
        )
        data = TMDBMovieSchema.model_validate(raw)

        # Russian translation fallback from TMDB
        russian_title = ""
        overview_ru = ""
        for tr in data.translations.get("translations", []):
            if isinstance(tr, dict) and tr.get("iso_639_1") == "ru":
                tr_data = tr.get("data") or {}
                russian_title = str(tr_data.get("title") or "")
                overview_ru = str(tr_data.get("overview") or "")
                break

        # Top 10 cast + key crew (all directors, writers, producers, composers, cinematographers)
        cast_items = sorted(
            [TMDBCastSchema.model_validate(c) for c in data.credits.get("cast", [])],
            key=lambda x: x.order,
        )[:10]
        credits: list[dict[str, Any]] = [
            {
                "person_tmdb_id": c.id,
                "name": c.name,
                "photo_path": c.profile_path or "",
                "known_for": c.known_for_department or "Acting",
                "role": "actor",
                "character_name": c.character[:255],
                "order": idx,
            }
            for idx, c in enumerate(cast_items)
        ]

        seen_crew: set[tuple[int, str]] = set()
        for raw_crew in data.credits.get("crew", []):
            cm = TMDBCrewSchema.model_validate(raw_crew)
            mapped_role = TMDB_CREW_JOB_MAP.get(cm.job)
            if mapped_role and (cm.id, mapped_role) not in seen_crew:
                seen_crew.add((cm.id, mapped_role))
                credits.append(
                    {
                        "person_tmdb_id": cm.id,
                        "name": cm.name,
                        "photo_path": cm.profile_path or "",
                        "known_for": cm.known_for_department or mapped_role.title(),
                        "role": mapped_role,
                        "character_name": "",
                        "order": 0 if mapped_role == "director" else 1,
                    }
                )

        # YouTube trailer (bonus feature)
        videos = [TMDBVideoSchema.model_validate(v) for v in data.videos.get("results", [])]
        yt_vids = [v for v in videos if v.site.lower() == "youtube" and v.key]
        chosen_vid = (
            next((v for v in yt_vids if v.type.lower() == "trailer" and v.official), None)
            or next((v for v in yt_vids if v.type.lower() == "trailer"), None)
            or next((v for v in yt_vids if v.type.lower() == "teaser"), None)
        )

        # Release dates
        releases: list[dict[str, Any]] = []
        for country_block in data.release_dates.get("results", []):
            if not isinstance(country_block, dict):
                continue
            iso = str(country_block.get("iso_3166_1") or "").upper()[:4]
            if not iso:
                continue
            for rel in country_block.get("release_dates", []):
                if not isinstance(rel, dict):
                    continue
                rel_date = _parse_date(rel.get("release_date"))
                rel_type = TMDB_RELEASE_TYPE_MAP.get(int(rel.get("type") or 0))
                if rel_date and rel_type:
                    releases.append(
                        {
                            "country": iso,
                            "release_type": rel_type,
                            "date": rel_date,
                            "certification": str(rel.get("certification") or "")[:32],
                            "source": "tmdb",
                        }
                    )

        # Watch providers (streaming availability by country; JustWatch attribution required)
        streaming: list[dict[str, Any]] = []
        watch_results = data.watch_providers.get("results", {})
        if isinstance(watch_results, dict):
            for iso, block in watch_results.items():
                if not isinstance(block, dict):
                    continue
                code = str(iso).upper()[:4]
                for av_type in ("flatrate", "free", "rent", "buy"):
                    for prov in block.get(av_type, []):
                        if isinstance(prov, dict) and prov.get("provider_name"):
                            streaming.append(
                                {
                                    "country": code,
                                    "provider_name": str(prov["provider_name"])[:120],
                                    "availability_type": av_type,
                                }
                            )

        # TMDB Rating
        ratings: list[dict[str, Any]] = []
        if data.vote_average and data.vote_average > 0:
            norm = normalize_rating("tmdb", data.vote_average)
            if norm:
                ratings.append(
                    {
                        "source": "tmdb",
                        "value": norm[0],
                        "raw_value": norm[1],
                        "vote_count": data.vote_count,
                    }
                )

        return {
            "tmdb_id": data.id,
            "imdb_id": data.imdb_id or None,
            "original_title": data.original_title,
            "english_title": data.title or data.original_title,
            "russian_title": russian_title,
            "year": _parse_year(data.release_date),
            "runtime": data.runtime if data.runtime and data.runtime > 0 else None,
            "original_language": data.original_language,
            "spoken_languages": [
                {
                    "iso_639_1": lg.iso_639_1,
                    "english_name": lg.english_name or lg.iso_639_1,
                    "name": lg.name,
                }
                for lg in data.spoken_languages
                if lg.iso_639_1
            ],
            "overview": data.overview,
            "overview_ru": overview_ru,
            "tagline": data.tagline,
            "status": TMDB_STATUS_MAP.get(data.status, "released"),
            "poster_path": data.poster_path or "",
            "backdrop_path": data.backdrop_path or "",
            "popularity": data.popularity,
            "trailer_youtube_key": chosen_vid.key if chosen_vid else "",
            "genres": [{"tmdb_id": g.id, "name": g.name} for g in data.genres],
            "credits": credits,
            "releases": releases,
            "streaming": streaming,
            "ratings": ratings,
        }

    def get_ratings(self, identifier: int, *, movie=None) -> list[dict[str, Any]]:
        return self.get_movie(identifier, movie=movie)["ratings"]

    def get_releases(self, identifier: int, *, movie=None) -> list[dict[str, Any]]:
        return self.get_movie(identifier, movie=movie)["releases"]

    def get_person(self, person_tmdb_id: int) -> dict[str, Any]:
        """Fetch full person bio and filmography credits from TMDB."""
        headers, params = self._auth()
        params.update({"language": "en-US", "append_to_response": "movie_credits"})
        raw = self._get_json(
            f"{self.base_url}/person/{person_tmdb_id}",
            f"/person/{person_tmdb_id}",
            params=params,
            headers=headers,
        )
        person = TMDBPersonSchema.model_validate(raw)
        filmography: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        for entry in (
            person.movie_credits.get("cast", []) + person.movie_credits.get("crew", [])
        ):
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            mid = int(entry["id"])
            if mid in seen_ids:
                continue
            seen_ids.add(mid)
            filmography.append(
                {
                    "tmdb_id": mid,
                    "english_title": entry.get("title") or entry.get("original_title") or "",
                    "original_title": entry.get("original_title") or "",
                    "year": _parse_year(entry.get("release_date")),
                    "poster_path": entry.get("poster_path") or "",
                    "popularity": float(entry.get("popularity") or 0.0),
                    "original_language": entry.get("original_language") or "",
                }
            )
        filmography.sort(key=lambda m: m["popularity"], reverse=True)
        return {
            "tmdb_id": person.id,
            "name": person.name,
            "biography": person.biography,
            "birthday": _parse_date(person.birthday),
            "place_of_birth": person.place_of_birth or "",
            "photo_path": person.profile_path or "",
            "known_for": person.known_for_department or "",
            "filmography": filmography,
        }
