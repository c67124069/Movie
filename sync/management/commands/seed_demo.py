"""Load the offline 150+ movie demo fixture without calling any external API."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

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


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _parse_dt(raw: str | None) -> datetime:
    if raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt if timezone.is_aware(dt) else timezone.make_aware(dt)
        except ValueError:
            pass
    return timezone.now()


class Command(BaseCommand):
    help = "Load offline demo fixture (150+ movies with credits, ratings, releases, discs, streaming)."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--if-empty",
            action="store_true",
            help="Skip loading if the catalogue already contains movies.",
        )
        parser.add_argument(
            "--fixture",
            type=str,
            default=str(Path(settings.BASE_DIR) / "fixtures" / "seed_movies.json"),
            help="Path to the JSON fixture file.",
        )

    def handle(self, *args, **options) -> None:
        if options["if_empty"] and Movie.objects.exists():
            self.stdout.write("Catalogue already populated; skipping seed_demo.")
            return

        fixture_path = Path(options["fixture"])
        if not fixture_path.exists():
            self.stderr.write(self.style.ERROR(f"Fixture not found: {fixture_path}"))
            return

        payload = json.loads(fixture_path.read_text(encoding="utf-8"))

        with transaction.atomic():
            # Reference tables
            for c in payload.get("countries", []):
                Country.objects.update_or_create(
                    iso_3166_1=c["iso_3166_1"],
                    defaults={"english_name": c["english_name"]},
                )
            for lg in payload.get("languages", []):
                Language.objects.update_or_create(
                    iso_639_1=lg["iso_639_1"],
                    defaults={
                        "english_name": lg["english_name"],
                        "name": lg.get("name", ""),
                    },
                )
            for g in payload.get("genres", []):
                Genre.objects.update_or_create(
                    tmdb_id=g["tmdb_id"], defaults={"name": g["name"]}
                )

            genre_map = {g.tmdb_id: g for g in Genre.objects.all()}
            lang_map = {lg.iso_639_1: lg for lg in Language.objects.all()}

            movies_loaded = 0
            for item in payload.get("movies", []):
                movie, _ = Movie.objects.update_or_create(
                    tmdb_id=item["tmdb_id"],
                    defaults={
                        "imdb_id": item.get("imdb_id") or None,
                        "kinopoisk_id": item.get("kinopoisk_id") or None,
                        "original_title": item.get("original_title", ""),
                        "english_title": item.get("english_title", ""),
                        "russian_title": item.get("russian_title", ""),
                        "year": item.get("year"),
                        "runtime": item.get("runtime"),
                        "original_language": item.get("original_language", "en"),
                        "overview": item.get("overview", ""),
                        "overview_ru": item.get("overview_ru", ""),
                        "tagline": item.get("tagline", ""),
                        "status": item.get("status", Movie.Status.RELEASED),
                        "poster_path": item.get("poster_path", ""),
                        "backdrop_path": item.get("backdrop_path", ""),
                        "popularity": float(item.get("popularity", 0.0)),
                        "trailer_youtube_key": item.get("trailer_youtube_key", ""),
                        "last_synced_at": _parse_dt(item.get("last_synced_at")),
                    },
                )

                m_genres = [genre_map[gid] for gid in item.get("genre_ids", []) if gid in genre_map]
                if m_genres:
                    movie.genres.set(m_genres)

                m_langs = [
                    lang_map[code] for code in item.get("spoken_languages", []) if code in lang_map
                ]
                if m_langs:
                    movie.spoken_languages.set(m_langs)

                for cr in item.get("credits", []):
                    person, _ = Person.objects.update_or_create(
                        tmdb_id=cr["person_tmdb_id"],
                        defaults={
                            "name": cr["name"],
                            "photo_path": cr.get("photo_path", ""),
                            "known_for": cr.get("known_for", "Acting"),
                            "biography": cr.get("biography", ""),
                        },
                    )
                    Credit.objects.update_or_create(
                        movie=movie,
                        person=person,
                        role=cr["role"],
                        character_name=cr.get("character_name", "")[:255],
                        defaults={"order": cr.get("order", 0)},
                    )

                for r in item.get("ratings", []):
                    fetched_at = _parse_dt(r.get("fetched_at"))
                    if not Rating.objects.filter(
                        movie=movie,
                        source=r["source"],
                        raw_value=r["raw_value"],
                        fetched_at=fetched_at,
                    ).exists():
                        Rating.objects.create(
                            movie=movie,
                            source=r["source"],
                            value=float(r["value"]),
                            raw_value=r["raw_value"],
                            vote_count=r.get("vote_count"),
                            fetched_at=fetched_at,
                        )

                for rel in item.get("release_dates", []):
                    d = _parse_date(rel.get("date"))
                    if d:
                        ReleaseDate.objects.update_or_create(
                            movie=movie,
                            country=rel["country"],
                            release_type=rel["release_type"],
                            date=d,
                            defaults={
                                "certification": rel.get("certification", ""),
                                "source": rel.get("source", "tmdb"),
                            },
                        )

                for disc in item.get("disc_releases", []):
                    DiscRelease.objects.update_or_create(
                        movie=movie,
                        format=disc["format"],
                        hdr=disc.get("hdr", "none"),
                        region=disc.get("region", "Region Free"),
                        edition_name=disc.get("edition_name", "Standard"),
                        defaults={
                            "audio_formats": disc.get("audio_formats", ""),
                            "release_date": _parse_date(disc.get("release_date")),
                            "source_url": disc.get("source_url", ""),
                            "fetched_at": timezone.now(),
                        },
                    )

                for st in item.get("streaming", []):
                    StreamingAvailability.objects.update_or_create(
                        movie=movie,
                        country=st["country"],
                        provider_name=st["provider_name"],
                        availability_type=st["availability_type"],
                        defaults={"fetched_at": timezone.now()},
                    )

                movies_loaded += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {movies_loaded} movies offline "
                f"(People: {Person.objects.count()}, Ratings: {Rating.objects.count()}, "
                f"Discs: {DiscRelease.objects.count()}, Streaming: {StreamingAvailability.objects.count()})."
            )
        )
