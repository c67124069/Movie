"""Offline tests for all 4 adapters, OMDb quota guard, idempotent enrich, and timeout handling."""

from __future__ import annotations

from datetime import date

import httpx
import pytest
from django.urls import reverse

from catalog.models import (
    Credit,
    DiscRelease,
    Movie,
    Rating,
    ReleaseDate,
    StreamingAvailability,
)
from providers.base import QuotaExceededError
from providers.discs import DiscReleaseAdapter
from providers.kinopoisk import KinopoiskAdapter
from providers.omdb import OMDbAdapter
from providers.tmdb import TMDBAdapter
from sync.models import ProviderCall
from sync.services import enrich_movie

RECORDED_TMDB_JSON = {
    "id": 157336,
    "imdb_id": "tt0816692",
    "original_title": "Interstellar",
    "title": "Interstellar",
    "overview": "A team of explorers travel through a wormhole in space.",
    "tagline": "Mankind was born on Earth. It was never meant to die here.",
    "release_date": "2014-11-05",
    "runtime": 169,
    "original_language": "en",
    "status": "Released",
    "poster_path": "/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg",
    "backdrop_path": "/xJHokMbljvjADYdit5fK5VQsXEG.jpg",
    "popularity": 180.5,
    "vote_average": 8.4,
    "vote_count": 35000,
    "genres": [{"id": 12, "name": "Adventure"}, {"id": 878, "name": "Science Fiction"}],
    "spoken_languages": [{"iso_639_1": "en", "english_name": "English", "name": "English"}],
    "credits": {
        "cast": [
            {"id": 10297, "name": "Matthew McConaughey", "character": "Cooper", "order": 0},
            {"id": 1813, "name": "Anne Hathaway", "character": "Brand", "order": 1},
        ],
        "crew": [
            {"id": 525, "name": "Christopher Nolan", "job": "Director"},
            {"id": 527, "name": "Jonathan Nolan", "job": "Writer"},
        ],
    },
    "release_dates": {
        "results": [
            {
                "iso_3166_1": "US",
                "release_dates": [
                    {"release_date": "2014-11-07T00:00:00.000Z", "type": 3, "certification": "PG-13"},
                    {"release_date": "2015-03-31T00:00:00.000Z", "type": 5, "certification": "PG-13"},
                ],
            }
        ]
    },
    "watch/providers": {
        "results": {
            "US": {"flatrate": [{"provider_name": "Paramount Plus"}]},
            "RU": {"flatrate": [{"provider_name": "Kinopoisk HD"}]},
        }
    },
    "videos": {
        "results": [{"key": "zSWdZVtXT7E", "site": "YouTube", "type": "Trailer", "official": True}]
    },
    "translations": {
        "translations": [
            {"iso_639_1": "ru", "data": {"title": "Интерстеллар", "overview": "Русское описание."}}
        ]
    },
}

RECORDED_OMDB_JSON = {
    "Response": "True",
    "imdbRating": "8.7",
    "imdbVotes": "2,100,000",
    "Metascore": "74",
    "Ratings": [
        {"Source": "Internet Movie Database", "Value": "8.7/10"},
        {"Source": "Rotten Tomatoes", "Value": "73%"},
        {"Source": "Metacritic", "Value": "74/100"},
    ],
}

RECORDED_KP_JSON = {
    "docs": [
        {
            "id": 258687,
            "name": "Интерстеллар",
            "description": "Фантастический фильм Кристофера Нолана.",
            "rating": {"kp": 8.63},
            "votes": {"kp": 920000},
        }
    ]
}

RECORDED_BLURAY_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item>
    <title>Interstellar 4K UHD Steelbook Dolby Vision Blu-ray</title>
    <link>https://www.blu-ray.com/movies/Interstellar-4K-Blu-ray/184776/</link>
    <description>4K UHD Dolby Vision Dolby Atmos</description>
    <pubDate>Tue, 19 Dec 2017 00:00:00 GMT</pubDate>
  </item>
</channel></rss>
"""


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.django_db
def test_all_four_adapters_with_recorded_responses() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.themoviedb.org":
            return httpx.Response(200, json=RECORDED_TMDB_JSON)
        if req.url.host == "www.omdbapi.com":
            return httpx.Response(200, json=RECORDED_OMDB_JSON)
        if req.url.host == "api.poiskkino.dev":
            return httpx.Response(200, json=RECORDED_KP_JSON)
        if req.url.host == "www.blu-ray.com":
            return httpx.Response(200, text=RECORDED_BLURAY_RSS)
        return httpx.Response(404)

    with _mock_client(handler) as client:
        tmdb = TMDBAdapter(client, read_access_token="fake")
        omdb = OMDbAdapter(client, api_key="fake", daily_limit=1000)
        kp = KinopoiskAdapter(client, api_key="fake", daily_limit=200)
        discs = DiscReleaseAdapter(client)

        t_data = tmdb.get_movie(157336)
        assert t_data["imdb_id"] == "tt0816692"
        assert t_data["trailer_youtube_key"] == "zSWdZVtXT7E"
        assert len(t_data["credits"]) == 4

        o_ratings = omdb.get_ratings("tt0816692")
        assert {r["source"] for r in o_ratings} == {"imdb", "rotten_tomatoes_critics", "metacritic"}

        k_data = kp.get_movie("tt0816692")
        assert k_data["kinopoisk_id"] == 258687
        assert k_data["ratings"][0]["value"] == 86.3

        d_items = discs.get_releases("Interstellar")
        assert len(d_items) == 1
        assert d_items[0]["format"] == "4K UHD"
        assert d_items[0]["hdr"] == "Dolby Vision"
        assert d_items[0]["edition_name"] == "Steelbook"


@pytest.mark.django_db
def test_omdb_daily_quota_guard() -> None:
    ProviderCall.objects.create(provider="omdb", endpoint="/", status_code=200)
    ProviderCall.objects.create(provider="omdb", endpoint="/", status_code=200)

    def handler(_req: httpx.Request) -> httpx.Response:
        raise AssertionError("Network must NOT be called once daily quota is reached")

    with _mock_client(handler) as client:
        omdb = OMDbAdapter(client, api_key="fake", daily_limit=2)
        with pytest.raises(QuotaExceededError):
            omdb.get_ratings("tt0816692")


@pytest.mark.django_db
def test_idempotent_enrich_run_twice_same_row_counts() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.themoviedb.org":
            return httpx.Response(200, json=RECORDED_TMDB_JSON)
        if req.url.host == "www.omdbapi.com":
            return httpx.Response(200, json=RECORDED_OMDB_JSON)
        if req.url.host == "api.poiskkino.dev":
            return httpx.Response(200, json=RECORDED_KP_JSON)
        if req.url.host == "www.blu-ray.com":
            return httpx.Response(200, text=RECORDED_BLURAY_RSS)
        return httpx.Response(404)

    movie = Movie.objects.create(
        tmdb_id=157336, original_title="Interstellar", english_title="Interstellar"
    )
    with _mock_client(handler) as client:
        adapters = dict(
            tmdb=TMDBAdapter(client, read_access_token="fake"),
            omdb=OMDbAdapter(client, api_key="fake", daily_limit=1000),
            kinopoisk=KinopoiskAdapter(client, api_key="fake", daily_limit=200),
            discs=DiscReleaseAdapter(client),
        )
        enrich_movie(movie, force=True, **adapters)
        counts_first = (
            Movie.objects.count(),
            Credit.objects.count(),
            Rating.objects.count(),
            ReleaseDate.objects.count(),
            DiscRelease.objects.count(),
            StreamingAvailability.objects.count(),
        )
        assert counts_first == (1, 4, 5, 2, 1, 2)

        # Running enrich a second time must keep all row counts identical
        enrich_movie(movie, force=True, **adapters)
        counts_second = (
            Movie.objects.count(),
            Credit.objects.count(),
            Rating.objects.count(),
            ReleaseDate.objects.count(),
            DiscRelease.objects.count(),
            StreamingAvailability.objects.count(),
        )
        assert counts_second == counts_first


@pytest.mark.django_db
def test_provider_timeout_yields_not_available_not_500(client) -> None:
    def timeout_handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.themoviedb.org":
            return httpx.Response(200, json=RECORDED_TMDB_JSON)
        if req.url.host == "www.omdbapi.com":
            raise httpx.ReadTimeout("Simulated OMDb timeout")
        if req.url.host == "api.poiskkino.dev":
            raise httpx.ConnectTimeout("Simulated Kinopoisk timeout")
        if req.url.host == "www.blu-ray.com":
            raise httpx.ReadTimeout("Simulated Blu-ray timeout")
        return httpx.Response(404)

    movie = Movie.objects.create(
        tmdb_id=157336, original_title="Interstellar", english_title="Interstellar", year=2014
    )
    with _mock_client(timeout_handler) as http_client:
        omdb = OMDbAdapter(http_client, api_key="fake", timeout=0.05)
        omdb.max_retries = 0
        kp = KinopoiskAdapter(http_client, api_key="fake", timeout=0.05)
        kp.max_retries = 0
        discs = DiscReleaseAdapter(http_client, timeout=0.05)
        discs.max_retries = 0

        res = enrich_movie(
            movie,
            tmdb=TMDBAdapter(http_client, read_access_token="fake"),
            omdb=omdb,
            kinopoisk=kp,
            discs=discs,
            force=True,
        )
        assert len(res["errors"]) >= 2

    # Movie page must render 200 OK showing "not available" for missing sources
    resp = client.get(reverse("catalog:movie_detail", args=[157336]))
    assert resp.status_code == 200
    body = resp.content.decode("utf-8")
    assert "Interstellar" in body
    assert "not available" in body.lower()
