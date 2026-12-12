"""Views for Home shelves, Browse/Search, Movie page, Person page, and Compare."""

from __future__ import annotations

import json
import logging
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from catalog.models import (
    Credit,
    DiscRelease,
    Genre,
    Movie,
    Person,
    Rating,
    ReleaseDate,
    StreamingAvailability,
)
from library.forms import LibraryEntryForm, OwnedDiscForm
from library.models import Collection, LibraryEntry, UserSettings
from providers.base import ProviderError
from providers.tmdb import TMDBAdapter
from sync.models import SyncJob
from sync.services import enqueue_job

logger = logging.getLogger(__name__)


def _attach_compact_ratings(movies) -> list[Movie]:
    """Attach .rating_map dict (latest Rating per source) to each movie in memory."""
    movie_list = list(movies)
    for m in movie_list:
        rmap: dict[str, Rating] = {}
        for r in sorted(m.ratings.all(), key=lambda x: (x.fetched_at, x.id), reverse=True):
            if r.source not in rmap:
                rmap[r.source] = r
        m.rating_map = rmap
    return movie_list


def _user_country_chain(request) -> list[str]:
    if request.user.is_authenticated:
        us, _ = UserSettings.objects.get_or_create(user=request.user)
        return us.country_fallback_order()
    return list(settings.COUNTRY_FALLBACK_CHAIN)


def home_view(request):
    """Home page: 4 required shelves + bonus personalised recommendation shelf."""
    today = timezone.now().date()
    base_qs = Movie.objects.prefetch_related("ratings", "genres", "disc_releases")

    # Shelf 1: In cinemas now (theatrical releases in last 120 days, fallback to most popular)
    in_cinemas_qs = (
        base_qs.filter(
            release_dates__release_type=ReleaseDate.ReleaseType.THEATRICAL,
            release_dates__date__gte=today - timedelta(days=120),
            release_dates__date__lte=today,
        )
        .distinct()
        .order_by("-popularity")[:8]
    )
    in_cinemas = _attach_compact_ratings(in_cinemas_qs)
    if len(in_cinemas) < 4:
        in_cinemas = _attach_compact_ratings(
            base_qs.filter(status=Movie.Status.RELEASED).order_by("-popularity")[:8]
        )

    # Shelf 2: New on digital
    new_digital_qs = (
        base_qs.filter(
            release_dates__release_type=ReleaseDate.ReleaseType.DIGITAL,
            release_dates__date__lte=today,
        )
        .distinct()
        .order_by("-release_dates__date", "-popularity")[:8]
    )
    new_digital = _attach_compact_ratings(new_digital_qs)

    # Shelf 3: New on disc (4K UHD / Blu-ray)
    new_disc_qs = (
        base_qs.filter(disc_releases__isnull=False)
        .distinct()
        .order_by("-disc_releases__release_date", "-popularity")[:8]
    )
    new_disc = _attach_compact_ratings(new_disc_qs)

    # Shelf 4: Coming soon
    coming_soon_qs = (
        base_qs.filter(
            Q(status__in=[Movie.Status.ANNOUNCED, Movie.Status.IN_PRODUCTION])
            | Q(release_dates__date__gt=today)
        )
        .distinct()
        .order_by("-popularity")[:8]
    )
    coming_soon = _attach_compact_ratings(coming_soon_qs)

    # Bonus: Personalised Recommendation shelf ("Because you rated X 9/10")
    rec_anchor = None
    recommendations: list[Movie] = []
    if request.user.is_authenticated:
        top_entry = (
            LibraryEntry.objects.filter(user=request.user, my_rating__gte=7)
            .select_related("movie")
            .prefetch_related("movie__genres")
            .order_by("-my_rating", "-added_at")
            .first()
        )
        if top_entry:
            rec_anchor = top_entry
            seen_ids = set(
                LibraryEntry.objects.filter(user=request.user).values_list("movie_id", flat=True)
            )
            anchor_genres = list(top_entry.movie.genres.values_list("id", flat=True))
            if anchor_genres:
                recommendations = _attach_compact_ratings(
                    base_qs.filter(genres__id__in=anchor_genres)
                    .exclude(id__in=seen_ids)
                    .distinct()
                    .order_by("-popularity")[:6]
                )

    return render(
        request,
        "catalog/home.html",
        {
            "in_cinemas": in_cinemas,
            "new_digital": new_digital,
            "new_disc": new_disc,
            "coming_soon": coming_soon,
            "rec_anchor": rec_anchor,
            "recommendations": recommendations,
            "total_movies": Movie.objects.count(),
        },
    )


def browse_view(request):
    """Browse & search catalogue with multi-language title search, rich filters, sorting & pagination."""
    country_chain = _user_country_chain(request)
    active_country = request.GET.get("country", country_chain[0]).upper()

    q = request.GET.get("q", "").strip()
    genre_id = request.GET.get("genre", "").strip()
    year_from = request.GET.get("year_from", "").strip()
    year_to = request.GET.get("year_to", "").strip()
    orig_lang = request.GET.get("lang", "").strip()
    min_imdb = request.GET.get("min_imdb", "").strip()
    has_4k = request.GET.get("has_4k") == "1"
    on_streaming = request.GET.get("streaming") == "1"
    sort = request.GET.get("sort", "popularity")

    # Annotate latest IMDb and Kinopoisk normalized values (0-100) for filtering & sorting
    latest_imdb_sq = (
        Rating.objects.filter(movie=OuterRef("pk"), source=Rating.Source.IMDB)
        .order_by("-fetched_at", "-id")
        .values("value")[:1]
    )
    latest_kp_sq = (
        Rating.objects.filter(movie=OuterRef("pk"), source=Rating.Source.KINOPOISK)
        .order_by("-fetched_at", "-id")
        .values("value")[:1]
    )

    qs = (
        Movie.objects.annotate(
            imdb_score=Subquery(latest_imdb_sq),
            kp_score=Subquery(latest_kp_sq),
        )
        .prefetch_related("ratings", "genres", "disc_releases")
    )

    if q:
        qs = qs.filter(
            Q(english_title__icontains=q)
            | Q(original_title__icontains=q)
            | Q(russian_title__icontains=q)
        )
    if genre_id.isdigit():
        qs = qs.filter(genres__id=int(genre_id))
    if year_from.isdigit():
        qs = qs.filter(year__gte=int(year_from))
    if year_to.isdigit():
        qs = qs.filter(year__lte=int(year_to))
    if orig_lang:
        qs = qs.filter(original_language__iexact=orig_lang)
    if min_imdb:
        try:
            # Accept either 0-10 (e.g. 7.5) or 0-100 (e.g. 75)
            val = float(min_imdb)
            threshold = val * 10.0 if val <= 10.0 else val
            qs = qs.filter(imdb_score__gte=threshold)
        except ValueError:
            pass
    if has_4k:
        qs = qs.filter(disc_releases__format=DiscRelease.Format.UHD_4K)
    if on_streaming:
        qs = qs.filter(streaming_options__country=active_country)

    qs = qs.distinct()

    if sort == "release_date":
        qs = qs.order_by("-year", "-popularity")
    elif sort == "imdb":
        qs = qs.order_by("-imdb_score", "-popularity")
    elif sort == "kinopoisk":
        qs = qs.order_by("-kp_score", "-popularity")
    else:
        qs = qs.order_by("-popularity", "-year")

    paginator = Paginator(qs, 24)
    page_obj = paginator.get_page(request.GET.get("page"))
    _attach_compact_ratings(page_obj.object_list)

    # Distinct original languages available in catalogue
    languages = (
        Movie.objects.exclude(original_language="")
        .values_list("original_language", flat=True)
        .distinct()
        .order_by("original_language")
    )

    # Preserve query params without page for pagination links
    params_no_page = request.GET.copy()
    params_no_page.pop("page", None)

    return render(
        request,
        "catalog/browse.html",
        {
            "page_obj": page_obj,
            "genres": Genre.objects.all(),
            "languages": languages,
            "active_country": active_country,
            "filters": {
                "q": q,
                "genre": genre_id,
                "year_from": year_from,
                "year_to": year_to,
                "lang": orig_lang,
                "min_imdb": min_imdb,
                "has_4k": has_4k,
                "streaming": on_streaming,
                "sort": sort,
            },
            "querystring": params_no_page.urlencode(),
        },
    )


@require_POST
def import_from_tmdb_search(request):
    """Allow searching TMDB live for a film not yet in the local DB and queuing enrichment."""
    query = request.POST.get("q", "").strip()
    if not query:
        return redirect("catalog:browse")

    adapter = TMDBAdapter()
    try:
        hits = adapter.search(query)[:5]
        if not hits:
            messages.warning(request, _("No matches found on TMDB for that title."))
            return redirect(f"/browse/?q={query}")
        first = hits[0]
        movie, _ = Movie.objects.get_or_create(
            tmdb_id=first["tmdb_id"],
            defaults={
                "original_title": first["original_title"],
                "english_title": first["english_title"],
                "year": first["year"],
                "overview": first["overview"],
                "poster_path": first["poster_path"],
                "popularity": first["popularity"],
                "original_language": first["original_language"],
            },
        )
        enqueue_job(SyncJob.JobType.ENRICH_MOVIE, target_movie=movie)
        messages.success(
            request,
            _("Imported from TMDB and queued enrichment job. Ratings & discs will populate shortly."),
        )
        return redirect("catalog:movie_detail", tmdb_id=movie.tmdb_id)
    except ProviderError:
        messages.warning(
            request,
            _("TMDB is currently unavailable — showing local catalogue results instead."),
        )
        return redirect(f"/browse/?q={query}")
    finally:
        adapter.close()


def movie_detail_view(request, tmdb_id: int):
    """Full Movie Page: multi-language titles, cast/crew, ratings panel + IMDb chart, timeline, discs, streaming, trailer, library actions."""
    movie = get_object_or_404(
        Movie.objects.prefetch_related(
            "genres",
            "spoken_languages",
            "ratings",
            "credits__person",
            "release_dates",
            "disc_releases",
            "streaming_options",
        ),
        tmdb_id=tmdb_id,
    )
    country_chain = _user_country_chain(request)

    # Credits split into directors, writers, and cast
    all_credits = list(movie.credits.all().order_by("order", "id"))
    directors = [c for c in all_credits if c.role == Credit.Role.DIRECTOR]
    writers = [c for c in all_credits if c.role == Credit.Role.WRITER]
    cast_members = [c for c in all_credits if c.role == Credit.Role.ACTOR][:10]

    # Ratings panel (all 5 core sources side by side; missing -> None rendered as "not available")
    latest_map = movie.latest_ratings()
    rating_sources = [
        ("imdb", "IMDb", latest_map.get(Rating.Source.IMDB)),
        ("rotten_tomatoes_critics", "Rotten Tomatoes", latest_map.get(Rating.Source.RT_CRITICS)),
        ("metacritic", "Metacritic", latest_map.get(Rating.Source.METACRITIC)),
        ("kinopoisk", "Kinopoisk", latest_map.get(Rating.Source.KINOPOISK)),
        ("tmdb", "TMDB", latest_map.get(Rating.Source.TMDB)),
    ]

    # IMDb rating history for Chart.js
    imdb_history = list(
        movie.ratings.filter(source=Rating.Source.IMDB).order_by("fetched_at", "id")
    )
    imdb_hist_labels = [r.fetched_at.strftime("%Y-%m-%d") for r in imdb_history]
    imdb_hist_values = [round(r.value / 10.0, 2) for r in imdb_history]

    # Release timeline grouped by country (preferring user's fallback chain first)
    releases_by_country: dict[str, dict[str, ReleaseDate]] = {}
    certification = ""
    for rel in movie.release_dates.all().order_by("date"):
        bucket = releases_by_country.setdefault(rel.country, {})
        if rel.release_type not in bucket:
            bucket[rel.release_type] = rel
        if rel.certification and (not certification or rel.country in country_chain):
            certification = rel.certification

    ordered_timeline: list[tuple[str, dict[str, ReleaseDate]]] = []
    seen_c: set[str] = set()
    for c in country_chain:
        if c in releases_by_country:
            ordered_timeline.append((c, releases_by_country[c]))
            seen_c.add(c)
    for c, data in sorted(releases_by_country.items()):
        if c not in seen_c:
            ordered_timeline.append((c, data))

    # Streaming availability for user's country (with UZ -> RU -> US fallback)
    streaming_country = country_chain[0]
    streaming_by_type: dict[str, list[str]] = {}
    all_streaming = list(movie.streaming_options.all())
    for cand_country in country_chain:
        matches = [s for s in all_streaming if s.country == cand_country]
        if matches:
            streaming_country = cand_country
            for s in matches:
                streaming_by_type.setdefault(s.get_availability_type_display(), []).append(
                    s.provider_name
                )
            break

    # User library forms & collections
    lib_entry = None
    lib_form = None
    disc_form = None
    user_collections = []
    if request.user.is_authenticated:
        lib_entry = LibraryEntry.objects.filter(user=request.user, movie=movie).first()
        lib_form = LibraryEntryForm(instance=lib_entry)
        disc_form = OwnedDiscForm()
        user_collections = list(Collection.objects.filter(user=request.user).order_by("name"))

    return render(
        request,
        "catalog/movie_detail.html",
        {
            "movie": movie,
            "directors": directors,
            "writers": writers,
            "cast_members": cast_members,
            "rating_sources": rating_sources,
            "imdb_hist_labels_json": json.dumps(imdb_hist_labels),
            "imdb_hist_values_json": json.dumps(imdb_hist_values),
            "ordered_timeline": ordered_timeline,
            "certification": certification,
            "disc_releases": movie.disc_releases.all(),
            "streaming_country": streaming_country,
            "streaming_by_type": streaming_by_type,
            "lib_entry": lib_entry,
            "lib_form": lib_form,
            "disc_form": disc_form,
            "user_collections": user_collections,
        },
    )


@require_POST
def queue_movie_refresh(request, tmdb_id: int):
    """Queue an enrich_movie SyncJob for the selected movie."""
    movie = get_object_or_404(Movie, tmdb_id=tmdb_id)
    job = enqueue_job(SyncJob.JobType.ENRICH_MOVIE, target_movie=movie)
    messages.success(
        request,
        _("Refresh job #%(id)s queued for this movie.") % {"id": job.id},
    )
    return redirect("catalog:movie_detail", tmdb_id=tmdb_id)


def person_detail_view(request, tmdb_id: int):
    """Person page: photo, bio (from TMDB with graceful fallback), local filmography, Import full filmography."""
    person = get_object_or_404(Person, tmdb_id=tmdb_id)
    bio_unavailable = False

    # Lazily fetch bio from TMDB if not yet stored (never breaks page on timeout)
    if not person.biography and request.GET.get("skip_fetch") != "1":
        adapter = TMDBAdapter()
        try:
            pdata = adapter.get_person(person.tmdb_id)
            person.biography = pdata["biography"]
            person.birthday = pdata["birthday"]
            person.place_of_birth = pdata["place_of_birth"]
            if pdata["photo_path"]:
                person.photo_path = pdata["photo_path"]
            if pdata["known_for"]:
                person.known_for = pdata["known_for"]
            person.save()
        except ProviderError:
            bio_unavailable = True
        finally:
            adapter.close()

    credits_qs = (
        Credit.objects.filter(person=person)
        .select_related("movie")
        .prefetch_related("movie__ratings")
        .order_by("-movie__year", "order")
    )
    return render(
        request,
        "catalog/person_detail.html",
        {
            "person": person,
            "credits": credits_qs,
            "bio_unavailable": bio_unavailable,
        },
    )


@require_POST
def import_person_filmography(request, tmdb_id: int):
    """Fetch person's TMDB filmography, create missing movies, and queue enrichment."""
    person = get_object_or_404(Person, tmdb_id=tmdb_id)
    adapter = TMDBAdapter()
    try:
        pdata = adapter.get_person(person.tmdb_id)
        added = 0
        for item in pdata["filmography"][:20]:
            movie, created = Movie.objects.get_or_create(
                tmdb_id=item["tmdb_id"],
                defaults={
                    "original_title": item["original_title"],
                    "english_title": item["english_title"],
                    "year": item["year"],
                    "poster_path": item["poster_path"],
                    "popularity": item["popularity"],
                    "original_language": item["original_language"],
                },
            )
            Credit.objects.get_or_create(
                movie=movie,
                person=person,
                role=Credit.Role.DIRECTOR
                if person.known_for.lower() == "directing"
                else Credit.Role.ACTOR,
                character_name="",
                defaults={"order": 99},
            )
            if created:
                enqueue_job(SyncJob.JobType.ENRICH_MOVIE, target_movie=movie)
                added += 1
        messages.success(
            request,
            _("Imported %(count)d movies for %(name)s and queued enrichment jobs.")
            % {"count": added, "name": person.name},
        )
    except ProviderError:
        messages.warning(
            request,
            _("TMDB is unavailable right now — filmography import could not complete."),
        )
    finally:
        adapter.close()
    return redirect("catalog:person_detail", tmdb_id=tmdb_id)


def compare_view(request):
    """Compare 2–4 movies side by side (ratings, runtime, release dates, disc formats)."""
    raw_ids = request.GET.getlist("m")
    if not raw_ids and request.GET.get("ids"):
        raw_ids = [x.strip() for x in request.GET["ids"].split(",") if x.strip()]

    selected_ids = [int(x) for x in raw_ids if str(x).isdigit()][:4]
    selected_movies: list[Movie] = []

    if selected_ids:
        movies_by_id = {
            m.tmdb_id: m
            for m in Movie.objects.filter(tmdb_id__in=selected_ids).prefetch_related(
                "ratings", "disc_releases", "release_dates", "genres", "streaming_options"
            )
        }
        ordered = [movies_by_id[mid] for mid in selected_ids if mid in movies_by_id]
        selected_movies = _attach_compact_ratings(ordered)

    all_movies = Movie.objects.order_by("-popularity", "english_title")[:200]
    return render(
        request,
        "catalog/compare.html",
        {
            "selected_movies": selected_movies,
            "selected_ids": selected_ids,
            "all_movies": all_movies,
            "slot_indices": range(4),
        },
    )
