"""Idempotent sync engine, job locking, crash recovery, and provider orchestration."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from catalog.models import (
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
from library.models import LibraryEntry, UserSettings
from providers.base import ProviderError, QuotaExceededError
from providers.discs import DiscReleaseAdapter
from providers.kinopoisk import KinopoiskAdapter
from providers.omdb import OMDbAdapter
from providers.tmdb import TMDBAdapter
from sync.models import ProviderCall, SyncJob

logger = logging.getLogger(__name__)

STALE_JOB_MINUTES = 15


def is_cache_fresh(movie: Movie) -> bool:
    if not movie.last_synced_at:
        return False
    return (timezone.now() - movie.last_synced_at) < timedelta(
        hours=settings.PROVIDER_CACHE_HOURS
    )


def append_ratings_idempotent(
    movie: Movie,
    rating_items: list[dict[str, Any]],
    *,
    dedup_hours: int | None = None,
) -> int:
    """Append historical rating rows without duplicating identical recent fetches."""
    hours = dedup_hours if dedup_hours is not None else settings.PROVIDER_CACHE_HOURS
    cutoff = timezone.now() - timedelta(hours=hours)
    created = 0
    for item in rating_items:
        latest = (
            Rating.objects.filter(movie=movie, source=item["source"])
            .order_by("-fetched_at", "-id")
            .first()
        )
        if latest and latest.fetched_at >= cutoff and latest.raw_value == item["raw_value"]:
            continue
        Rating.objects.create(
            movie=movie,
            source=item["source"],
            value=item["value"],
            raw_value=item["raw_value"],
            vote_count=item.get("vote_count"),
            fetched_at=timezone.now(),
        )
        created += 1
    return created


def _enabled_providers_flags() -> dict[str, bool]:
    """Read global provider toggles (defaults all True unless disabled by settings)."""
    qs = UserSettings.objects.all()
    if not qs.exists():
        return {"tmdb": True, "omdb": True, "kinopoisk": True, "discs": True}
    first = qs.first()
    return {
        "tmdb": first.enable_tmdb if first else True,
        "omdb": first.enable_omdb if first else True,
        "kinopoisk": first.enable_kinopoisk if first else True,
        "discs": first.enable_discs if first else True,
    }


def enrich_movie(
    movie: Movie,
    *,
    tmdb: TMDBAdapter | None = None,
    omdb: OMDbAdapter | None = None,
    kinopoisk: KinopoiskAdapter | None = None,
    discs: DiscReleaseAdapter | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Enrich a Movie across all 4 providers independently & idempotently.

    One failing, timed-out, or quota-exhausted provider never blocks the others.
    """
    if not force and is_cache_fresh(movie):
        return {"skipped_cache": True, "errors": [], "calls": 0}

    calls_before = ProviderCall.objects.count()
    flags = _enabled_providers_flags()
    errors: list[str] = []

    tmdb_adapter = tmdb or TMDBAdapter()
    omdb_adapter = omdb or OMDbAdapter()
    kp_adapter = kinopoisk or KinopoiskAdapter()
    disc_adapter = discs or DiscReleaseAdapter()

    try:
        # Step 1: TMDB (details, credits, releases, streaming, trailer, TMDB rating)
        if flags["tmdb"]:
            try:
                data = tmdb_adapter.get_movie(movie.tmdb_id, movie=movie)
                with transaction.atomic():
                    if data["imdb_id"] and not Movie.objects.exclude(pk=movie.pk).filter(
                        imdb_id=data["imdb_id"]
                    ).exists():
                        movie.imdb_id = data["imdb_id"]
                    movie.original_title = data["original_title"] or movie.original_title
                    movie.english_title = data["english_title"] or movie.english_title
                    if data["russian_title"] and not movie.russian_title:
                        movie.russian_title = data["russian_title"]
                    movie.year = data["year"] or movie.year
                    movie.runtime = data["runtime"] or movie.runtime
                    movie.original_language = data["original_language"] or movie.original_language
                    movie.overview = data["overview"] or movie.overview
                    if data["overview_ru"] and not movie.overview_ru:
                        movie.overview_ru = data["overview_ru"]
                    movie.tagline = data["tagline"] or movie.tagline
                    movie.status = data["status"] or movie.status
                    movie.poster_path = data["poster_path"] or movie.poster_path
                    movie.backdrop_path = data["backdrop_path"] or movie.backdrop_path
                    movie.popularity = data["popularity"]
                    movie.trailer_youtube_key = (
                        data["trailer_youtube_key"] or movie.trailer_youtube_key
                    )
                    movie.last_synced_at = timezone.now()
                    movie.save()

                    genre_objs = [
                        Genre.objects.update_or_create(
                            tmdb_id=g["tmdb_id"], defaults={"name": g["name"]}
                        )[0]
                        for g in data["genres"]
                    ]
                    if genre_objs:
                        movie.genres.set(genre_objs)

                    lang_objs = [
                        Language.objects.update_or_create(
                            iso_639_1=lg["iso_639_1"],
                            defaults={
                                "english_name": lg["english_name"],
                                "name": lg["name"],
                            },
                        )[0]
                        for lg in data["spoken_languages"]
                    ]
                    if lang_objs:
                        movie.spoken_languages.set(lang_objs)

                    for cr in data["credits"]:
                        person, _ = Person.objects.update_or_create(
                            tmdb_id=cr["person_tmdb_id"],
                            defaults={
                                "name": cr["name"],
                                "photo_path": cr["photo_path"],
                                "known_for": cr["known_for"],
                            },
                        )
                        Credit.objects.update_or_create(
                            movie=movie,
                            person=person,
                            role=cr["role"],
                            character_name=cr["character_name"],
                            defaults={"order": cr["order"]},
                        )

                    for rel in data["releases"]:
                        ReleaseDate.objects.update_or_create(
                            movie=movie,
                            country=rel["country"],
                            release_type=rel["release_type"],
                            date=rel["date"],
                            defaults={
                                "certification": rel["certification"],
                                "source": rel["source"],
                            },
                        )

                    for st in data["streaming"]:
                        StreamingAvailability.objects.update_or_create(
                            movie=movie,
                            country=st["country"],
                            provider_name=st["provider_name"],
                            availability_type=st["availability_type"],
                            defaults={"fetched_at": timezone.now()},
                        )

                    append_ratings_idempotent(movie, data["ratings"])
            except ProviderError as exc:
                logger.warning("TMDB enrich failed for %s: %s", movie.tmdb_id, exc)
                errors.append(str(exc))

        # Step 2: OMDb (IMDb, Rotten Tomatoes, Metacritic — strict 1000/day guard)
        if flags["omdb"] and movie.imdb_id and omdb_adapter.api_key:
            try:
                omdb_ratings = omdb_adapter.get_ratings(movie.imdb_id, movie=movie)
                append_ratings_idempotent(movie, omdb_ratings)
            except QuotaExceededError as exc:
                logger.info("OMDb quota deferred for %s: %s", movie.tmdb_id, exc)
                errors.append(str(exc))
            except ProviderError as exc:
                logger.warning("OMDb enrich failed for %s: %s", movie.tmdb_id, exc)
                errors.append(str(exc))

        # Step 3: Kinopoisk (KP rating + Russian title & overview)
        if flags["kinopoisk"] and kp_adapter.api_key:
            try:
                kp_data = kp_adapter.get_movie(
                    movie.imdb_id or movie.tmdb_id, tmdb_id=movie.tmdb_id, movie=movie
                )
                update_fields: list[str] = []
                if kp_data["kinopoisk_id"] and not Movie.objects.exclude(pk=movie.pk).filter(
                    kinopoisk_id=kp_data["kinopoisk_id"]
                ).exists():
                    movie.kinopoisk_id = kp_data["kinopoisk_id"]
                    update_fields.append("kinopoisk_id")
                if kp_data["russian_title"]:
                    movie.russian_title = kp_data["russian_title"]
                    update_fields.append("russian_title")
                if kp_data["overview_ru"]:
                    movie.overview_ru = kp_data["overview_ru"]
                    update_fields.append("overview_ru")
                if update_fields:
                    movie.save(update_fields=update_fields)
                append_ratings_idempotent(movie, kp_data["ratings"])
            except QuotaExceededError as exc:
                logger.info("Kinopoisk quota deferred for %s: %s", movie.tmdb_id, exc)
                errors.append(str(exc))
            except ProviderError as exc:
                logger.warning("Kinopoisk enrich failed for %s: %s", movie.tmdb_id, exc)
                errors.append(str(exc))

        # Step 4: Physical disc releases (Blu-ray.com RSS + TMDB physical baseline)
        if flags["discs"]:
            try:
                disc_items = disc_adapter.get_releases(movie.english_title, movie=movie)
                for disc in disc_items:
                    DiscRelease.objects.update_or_create(
                        movie=movie,
                        format=disc["format"],
                        hdr=disc["hdr"],
                        region=disc["region"],
                        edition_name=disc["edition_name"],
                        defaults={
                            "audio_formats": disc["audio_formats"],
                            "release_date": disc["release_date"],
                            "source_url": disc["source_url"],
                            "fetched_at": timezone.now(),
                        },
                    )
            except ProviderError as exc:
                logger.warning("Disc enrich failed for %s: %s", movie.tmdb_id, exc)
                errors.append(str(exc))

    finally:
        if tmdb is None:
            tmdb_adapter.close()
        if omdb is None:
            omdb_adapter.close()
        if kinopoisk is None:
            kp_adapter.close()
        if discs is None:
            disc_adapter.close()

    calls_made = max(0, ProviderCall.objects.count() - calls_before)
    return {"skipped_cache": False, "errors": errors, "calls": calls_made}


def enqueue_job(job_type: str, target_movie: Movie | None = None) -> SyncJob:
    """Enqueue a SyncJob without duplicating an already queued/running identical job."""
    existing = SyncJob.objects.filter(
        job_type=job_type,
        target_movie=target_movie,
        status__in=[SyncJob.Status.QUEUED, SyncJob.Status.RUNNING],
    ).first()
    if existing:
        return existing
    return SyncJob.objects.create(job_type=job_type, target_movie=target_movie)


def recover_stale_jobs() -> int:
    """Reset jobs stuck in RUNNING state after a worker crash back to QUEUED."""
    cutoff = timezone.now() - timedelta(minutes=STALE_JOB_MINUTES)
    return SyncJob.objects.filter(
        status=SyncJob.Status.RUNNING,
        started_at__lt=cutoff,
    ).update(status=SyncJob.Status.QUEUED, started_at=None)


def claim_next_job() -> SyncJob | None:
    """Atomically lock and claim the oldest queued job so it never runs twice."""
    with transaction.atomic():
        job = (
            SyncJob.objects.select_for_update()
            .filter(status=SyncJob.Status.QUEUED)
            .order_by("created_at", "id")
            .first()
        )
        if job is None:
            return None
        job.status = SyncJob.Status.RUNNING
        job.started_at = timezone.now()
        job.save(update_fields=["status", "started_at"])
        return job


def _sync_shelf_from_tmdb(list_name: str, regions: list[str], *, limit_per_region: int = 10) -> int:
    adapter = TMDBAdapter()
    queued_count = 0
    try:
        for reg in dict.fromkeys(regions):
            stubs = adapter.fetch_list(list_name, region=reg)[:limit_per_region]
            for stub in stubs:
                movie, created = Movie.objects.get_or_create(
                    tmdb_id=stub["tmdb_id"],
                    defaults={
                        "original_title": stub["original_title"],
                        "english_title": stub["english_title"],
                        "year": stub["year"],
                        "overview": stub["overview"],
                        "poster_path": stub["poster_path"],
                        "backdrop_path": stub.get("backdrop_path", ""),
                        "popularity": stub["popularity"],
                        "original_language": stub["original_language"],
                        "status": (
                            Movie.Status.ANNOUNCED
                            if list_name == "upcoming"
                            else Movie.Status.RELEASED
                        ),
                    },
                )
                if created or not is_cache_fresh(movie):
                    enqueue_job(SyncJob.JobType.ENRICH_MOVIE, target_movie=movie)
                    queued_count += 1
    finally:
        adapter.close()
    return queued_count


def execute_job(job: SyncJob) -> SyncJob:
    """Run a claimed SyncJob and persist status, errors, and provider call count."""
    calls_before = ProviderCall.objects.count()
    user_countries = list(
        UserSettings.objects.values_list("preferred_country", flat=True).distinct()
    )
    regions = list(dict.fromkeys([*user_countries, settings.DEFAULT_COUNTRY, "US"]))

    try:
        if job.job_type == SyncJob.JobType.NOW_PLAYING:
            _sync_shelf_from_tmdb("now_playing", regions)
            _sync_shelf_from_tmdb("popular", ["US"], limit_per_region=8)

        elif job.job_type == SyncJob.JobType.UPCOMING:
            _sync_shelf_from_tmdb("upcoming", regions)

        elif job.job_type == SyncJob.JobType.ENRICH_MOVIE and job.target_movie:
            res = enrich_movie(job.target_movie, force=True)
            if res["errors"]:
                job.error = "; ".join(res["errors"])

        elif job.job_type == SyncJob.JobType.REFRESH_RATINGS:
            cutoff_90d = timezone.now().date() - timedelta(days=90)
            library_movie_ids = LibraryEntry.objects.values_list("movie_id", flat=True)
            targets = Movie.objects.filter(
                Q(release_dates__date__gte=cutoff_90d) | Q(id__in=library_movie_ids)
            ).distinct()[:40]
            omdb = OMDbAdapter()
            kp = KinopoiskAdapter()
            errs: list[str] = []
            try:
                for mv in targets:
                    if mv.imdb_id and omdb.api_key:
                        try:
                            append_ratings_idempotent(
                                mv, omdb.get_ratings(mv.imdb_id, movie=mv), dedup_hours=1
                            )
                        except QuotaExceededError as exc:
                            errs.append(str(exc))
                            break
                        except ProviderError as exc:
                            errs.append(str(exc))
                    if kp.api_key:
                        try:
                            kp_res = kp.get_movie(mv.imdb_id or mv.tmdb_id, tmdb_id=mv.tmdb_id, movie=mv)
                            append_ratings_idempotent(mv, kp_res["ratings"], dedup_hours=1)
                        except QuotaExceededError as exc:
                            errs.append(str(exc))
                            break
                        except ProviderError as exc:
                            errs.append(str(exc))
            finally:
                omdb.close()
                kp.close()
            if errs:
                job.error = "; ".join(errs[:5])

        elif job.job_type == SyncJob.JobType.REFRESH_DISCS:
            cutoff_12m = timezone.now().date() - timedelta(days=365)
            has_4k_ids = DiscRelease.objects.filter(format=DiscRelease.Format.UHD_4K).values_list(
                "movie_id", flat=True
            )
            targets = (
                Movie.objects.filter(
                    release_dates__release_type=ReleaseDate.ReleaseType.THEATRICAL,
                    release_dates__date__gte=cutoff_12m,
                )
                .exclude(id__in=has_4k_ids)
                .distinct()[:30]
            )
            discs = DiscReleaseAdapter()
            try:
                for mv in targets:
                    for d in discs.get_releases(mv.english_title, movie=mv):
                        DiscRelease.objects.update_or_create(
                            movie=mv,
                            format=d["format"],
                            hdr=d["hdr"],
                            region=d["region"],
                            edition_name=d["edition_name"],
                            defaults={
                                "audio_formats": d["audio_formats"],
                                "release_date": d["release_date"],
                                "source_url": d["source_url"],
                                "fetched_at": timezone.now(),
                            },
                        )
            finally:
                discs.close()

        job.status = SyncJob.Status.DONE
    except Exception as exc:
        logger.exception("SyncJob %s (%s) failed", job.id, job.job_type)
        job.status = SyncJob.Status.FAILED
        job.error = str(exc)
    finally:
        job.finished_at = timezone.now()
        job.provider_calls_made = max(0, ProviderCall.objects.count() - calls_before)
        job.save(update_fields=["status", "finished_at", "error", "provider_calls_made"])

    return job
