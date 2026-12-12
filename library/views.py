"""Views for Auth, Library (with Chart.js stats & CSV export), Public Collections, and Settings."""

from __future__ import annotations

import csv
import json
from collections import Counter

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F
from django.db.models.functions import TruncMonth
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from catalog.models import DiscRelease, Movie
from library.forms import (
    CollectionForm,
    LibraryEntryForm,
    OwnedDiscForm,
    RegisterForm,
    UserSettingsForm,
)
from library.models import Collection, CollectionItem, LibraryEntry, OwnedDisc, UserSettings
from providers.posters import cache_library_poster


def register_view(request):
    if request.user.is_authenticated:
        return redirect("catalog:home")
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            UserSettings.objects.get_or_create(user=user)
            login(request, user)
            messages.success(request, _("Welcome to Kino! Your personal library is ready."))
            return redirect("catalog:home")
    else:
        form = RegisterForm()
    return render(request, "accounts/register.html", {"form": form})


@login_required
def library_view(request):
    tab = request.GET.get("tab", "watchlist")
    sort = request.GET.get("sort", "-added_at")

    entries_qs = LibraryEntry.objects.filter(user=request.user).select_related("movie").prefetch_related(
        "movie__ratings", "movie__genres"
    )
    watchlist = entries_qs.filter(state=LibraryEntry.State.WATCHLIST)
    watched = entries_qs.filter(state=LibraryEntry.State.WATCHED)
    dropped = entries_qs.filter(state=LibraryEntry.State.DROPPED)

    if sort == "rating":
        watched = watched.order_by(F("my_rating").desc(nulls_last=True), "-watched_on")
    elif sort == "watched_on":
        watched = watched.order_by(F("watched_on").desc(nulls_last=True), "-added_at")
    elif sort == "favourites":
        watched = watched.filter(is_favourite=True).order_by(F("my_rating").desc(nulls_last=True))
    else:
        watched = watched.order_by("-added_at")

    owned_discs = (
        OwnedDisc.objects.filter(user=request.user).select_related("movie").order_by("-purchased_on", "-id")
    )
    disc_summary = {
        "total": owned_discs.count(),
        "uhd_4k": owned_discs.filter(format=DiscRelease.Format.UHD_4K).count(),
        "bluray": owned_discs.filter(format=DiscRelease.Format.BLURAY).count(),
        "dvd": owned_discs.filter(format=DiscRelease.Format.DVD).count(),
        "dolby_vision": owned_discs.filter(hdr=DiscRelease.HDR.DOLBY_VISION).count(),
        "hdr10": owned_discs.filter(
            hdr__in=[DiscRelease.HDR.HDR10, DiscRelease.HDR.HDR10_PLUS]
        ).count(),
    }

    collections = (
        Collection.objects.filter(user=request.user)
        .prefetch_related("items__movie")
        .order_by("name")
    )

    # Chart.js #1: Watched movies per month
    monthly_qs = (
        LibraryEntry.objects.filter(
            user=request.user, state=LibraryEntry.State.WATCHED, watched_on__isnull=False
        )
        .annotate(month=TruncMonth("watched_on"))
        .values("month")
        .annotate(count=Count("id"))
        .order_by("month")
    )
    monthly_labels = [row["month"].strftime("%Y-%m") for row in monthly_qs if row["month"]]
    monthly_counts = [row["count"] for row in monthly_qs if row["month"]]

    # Chart.js #2: Genres pie chart across user's library
    genre_counter: Counter[str] = Counter()
    for entry in entries_qs:
        for genre in entry.movie.genres.all():
            genre_counter[genre.name] += 1
    top_genres = genre_counter.most_common(8)
    genre_labels = [g[0] for g in top_genres]
    genre_counts = [g[1] for g in top_genres]

    return render(
        request,
        "library/library.html",
        {
            "tab": tab,
            "sort": sort,
            "watchlist": watchlist,
            "watched": watched,
            "dropped": dropped,
            "owned_discs": owned_discs,
            "disc_summary": disc_summary,
            "collections": collections,
            "collection_form": CollectionForm(),
            "monthly_labels_json": json.dumps(monthly_labels),
            "monthly_counts_json": json.dumps(monthly_counts),
            "genre_labels_json": json.dumps(genre_labels),
            "genre_counts_json": json.dumps(genre_counts),
        },
    )


@login_required
@require_POST
def save_library_entry(request, tmdb_id: int):
    movie = get_object_or_404(Movie, tmdb_id=tmdb_id)
    entry = LibraryEntry.objects.filter(user=request.user, movie=movie).first()

    if request.POST.get("action") == "delete" and entry:
        entry.delete()
        messages.info(request, _("Removed from your library."))
        return redirect("catalog:movie_detail", tmdb_id=tmdb_id)

    form = LibraryEntryForm(request.POST, instance=entry)
    if form.is_valid():
        saved = form.save(commit=False)
        saved.user = request.user
        saved.movie = movie
        if saved.state == LibraryEntry.State.WATCHED and not saved.watched_on:
            saved.watched_on = timezone.now().date()
        saved.save()
        # Requirement (Section 5): cache the user's library posters locally
        cache_library_poster(movie)
        messages.success(request, _("Library entry saved."))
    else:
        messages.error(request, _("Invalid library entry data."))
    return redirect("catalog:movie_detail", tmdb_id=tmdb_id)


@login_required
@require_POST
def add_owned_disc(request, tmdb_id: int):
    movie = get_object_or_404(Movie, tmdb_id=tmdb_id)
    form = OwnedDiscForm(request.POST)
    if form.is_valid():
        disc = form.save(commit=False)
        disc.user = request.user
        disc.movie = movie
        disc.save()
        cache_library_poster(movie)
        messages.success(request, _("Added disc to your owned collection."))
    else:
        messages.error(request, _("Please check the disc form fields."))
    return redirect("catalog:movie_detail", tmdb_id=tmdb_id)


@login_required
@require_POST
def delete_owned_disc(request, pk: int):
    disc = get_object_or_404(OwnedDisc, pk=pk, user=request.user)
    disc.delete()
    messages.info(request, _("Owned disc removed."))
    return redirect("/library/?tab=discs")


@login_required
@require_POST
def create_collection(request):
    form = CollectionForm(request.POST)
    if form.is_valid():
        col = form.save(commit=False)
        col.user = request.user
        col.save()
        messages.success(request, _("Collection created."))
    else:
        messages.error(request, _("Could not create collection (name may already exist)."))
    return redirect("/library/?tab=collections")


@login_required
def edit_collection(request, pk: int):
    col = get_object_or_404(Collection, pk=pk, user=request.user)
    if request.method == "POST":
        if request.POST.get("action") == "delete":
            col.delete()
            messages.info(request, _("Collection deleted."))
            return redirect("/library/?tab=collections")
        form = CollectionForm(request.POST, instance=col)
        if form.is_valid():
            form.save()
            messages.success(request, _("Collection updated."))
            return redirect("library:edit_collection", pk=col.pk)
    else:
        form = CollectionForm(instance=col)
    items = col.items.select_related("movie").order_by("order", "id")
    return render(
        request,
        "library/collection_edit.html",
        {"collection": col, "form": form, "items": items},
    )


@login_required
@require_POST
def add_to_collection(request, tmdb_id: int):
    movie = get_object_or_404(Movie, tmdb_id=tmdb_id)
    col_id = request.POST.get("collection_id")
    note = request.POST.get("note", "").strip()[:255]
    col = get_object_or_404(Collection, pk=col_id, user=request.user)
    next_order = col.items.count() + 1
    CollectionItem.objects.update_or_create(
        collection=col,
        movie=movie,
        defaults={"order": next_order, "note": note},
    )
    cache_library_poster(movie)
    messages.success(request, _("Added to collection."))
    return redirect("catalog:movie_detail", tmdb_id=tmdb_id)


@login_required
@require_POST
def reorder_collection_item(request, pk: int, item_id: int):
    col = get_object_or_404(Collection, pk=pk, user=request.user)
    item = get_object_or_404(CollectionItem, pk=item_id, collection=col)
    direction = request.POST.get("direction", "")

    if direction == "remove":
        item.delete()
    else:
        items = list(col.items.order_by("order", "id"))
        idx = next((i for i, x in enumerate(items) if x.pk == item.pk), -1)
        if direction == "up" and idx > 0:
            items[idx - 1], items[idx] = items[idx], items[idx - 1]
        elif direction == "down" and 0 <= idx < len(items) - 1:
            items[idx + 1], items[idx] = items[idx], items[idx + 1]
        for new_order, obj in enumerate(items, start=1):
            if obj.order != new_order:
                obj.order = new_order
                obj.save(update_fields=["order"])

    return redirect("library:edit_collection", pk=col.pk)


def public_collection_view(request, pk: int):
    """Bonus feature: shareable read-only collection page with Open Graph tags."""
    col = get_object_or_404(Collection.objects.select_related("user"), pk=pk)
    if not col.is_public and (not request.user.is_authenticated or request.user != col.user):
        return render(
            request,
            "library/collection_private.html",
            {"collection_name": col.name},
            status=403,
        )
    items = col.items.select_related("movie").prefetch_related("movie__ratings").order_by("order", "id")
    og_image = ""
    if items and items[0].movie.poster_path:
        og_image = f"{settings.TMDB_IMAGE_BASE}/w500{items[0].movie.poster_path}"
    return render(
        request,
        "library/collection_public.html",
        {"collection": col, "items": items, "og_image": og_image},
    )


@login_required
def export_csv_view(request, list_type: str):
    """Export Watchlist, Watched, Owned Discs, or a Collection as CSV."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="kino_{list_type}.csv"'
    writer = csv.writer(response)

    if list_type in ("watchlist", "watched", "dropped"):
        writer.writerow(
            ["TMDB ID", "Title", "Year", "State", "My Rating", "Watched On", "Favourite", "Notes"]
        )
        qs = LibraryEntry.objects.filter(user=request.user, state=list_type).select_related("movie")
        for e in qs:
            writer.writerow(
                [
                    e.movie.tmdb_id,
                    e.movie.english_title,
                    e.movie.year or "",
                    e.state,
                    e.my_rating or "",
                    e.watched_on.isoformat() if e.watched_on else "",
                    "yes" if e.is_favourite else "no",
                    e.notes,
                ]
            )
    elif list_type == "discs":
        writer.writerow(["TMDB ID", "Title", "Year", "Format", "HDR", "Edition", "Purchased On", "Price"])
        for d in OwnedDisc.objects.filter(user=request.user).select_related("movie"):
            writer.writerow(
                [
                    d.movie.tmdb_id,
                    d.movie.english_title,
                    d.movie.year or "",
                    d.format,
                    d.hdr,
                    d.edition,
                    d.purchased_on.isoformat() if d.purchased_on else "",
                    str(d.price) if d.price is not None else "",
                ]
            )
    elif list_type.startswith("collection_"):
        col_pk = int(list_type.split("_", 1)[1])
        col = get_object_or_404(Collection, pk=col_pk, user=request.user)
        writer.writerow(["Order", "TMDB ID", "Title", "Year", "Note"])
        for item in col.items.select_related("movie").order_by("order", "id"):
            writer.writerow(
                [item.order, item.movie.tmdb_id, item.movie.english_title, item.movie.year or "", item.note]
            )
    else:
        return HttpResponse("Unknown export type", status=400)

    return response


@login_required
def settings_view(request):
    user_settings, _ = UserSettings.objects.get_or_create(user=request.user)
    if request.method == "POST":
        form = UserSettingsForm(request.POST, instance=user_settings)
        if form.is_valid():
            saved = form.save()
            translation.activate(saved.interface_language)
            response = redirect("library:settings")
            response.set_cookie(settings.LANGUAGE_COOKIE_NAME, saved.interface_language)
            messages.success(request, _("Settings saved."))
            return response
    else:
        form = UserSettingsForm(instance=user_settings)
    return render(request, "library/settings.html", {"form": form, "user_settings": user_settings})
