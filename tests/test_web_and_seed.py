"""Tests for Browse/Search filters, Library + CSV export, Compare, Sync status, and offline seed_demo."""

from __future__ import annotations

from datetime import date

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.urls import reverse

from catalog.models import DiscRelease, Genre, Movie, Rating, StreamingAvailability
from library.models import Collection, CollectionItem, LibraryEntry, OwnedDisc


@pytest.mark.django_db
def test_browse_search_filters_and_sorting(client) -> None:
    scifi = Genre.objects.create(tmdb_id=878, name="Science Fiction")
    drama = Genre.objects.create(tmdb_id=18, name="Drama")

    m1 = Movie.objects.create(
        tmdb_id=101,
        original_title="Interstellar",
        english_title="Interstellar",
        russian_title="Интерстеллар",
        year=2014,
        original_language="en",
        popularity=150.0,
    )
    m1.genres.add(scifi)
    Rating.objects.create(movie=m1, source="imdb", value=87.0, raw_value="8.7/10")
    DiscRelease.objects.create(movie=m1, format="4K UHD", hdr="Dolby Vision", edition_name="Standard")
    StreamingAvailability.objects.create(
        movie=m1, country="UZ", provider_name="Apple TV", availability_type="rent"
    )

    m2 = Movie.objects.create(
        tmdb_id=102,
        original_title="Old Drama",
        english_title="Old Drama",
        russian_title="Старая драма",
        year=1998,
        original_language="fr",
        popularity=20.0,
    )
    m2.genres.add(drama)
    Rating.objects.create(movie=m2, source="imdb", value=62.0, raw_value="6.2/10")

    # Search by Russian title
    r_ru = client.get(reverse("catalog:browse"), {"q": "Интерстеллар"})
    assert r_ru.status_code == 200
    assert "Interstellar" in r_ru.content.decode()
    assert "Old Drama" not in r_ru.content.decode()

    # Filter by genre + min_imdb + has_4k + streaming in UZ
    r_filt = client.get(
        reverse("catalog:browse"),
        {
            "genre": scifi.id,
            "year_from": 2010,
            "year_to": 2020,
            "lang": "en",
            "min_imdb": "8.0",
            "has_4k": "1",
            "streaming": "1",
            "country": "UZ",
            "sort": "imdb",
        },
    )
    assert r_filt.status_code == 200
    html = r_filt.content.decode()
    assert "Interstellar" in html
    assert "Old Drama" not in html


@pytest.mark.django_db
def test_library_compare_sync_and_public_collection(client) -> None:
    user = User.objects.create_user(username="alice", password="StrongPassword123!")
    m1 = Movie.objects.create(tmdb_id=201, original_title="Dune", english_title="Dune", year=2021)
    m2 = Movie.objects.create(tmdb_id=202, original_title="Arrival", english_title="Arrival", year=2016)
    Rating.objects.create(movie=m1, source="imdb", value=80.0, raw_value="8.0/10")
    Rating.objects.create(movie=m2, source="imdb", value=79.0, raw_value="7.9/10")

    # Library requires login
    assert client.get(reverse("library:library")).status_code == 302

    client.force_login(user)
    LibraryEntry.objects.create(
        user=user, movie=m1, state="watched", my_rating=9, watched_on=date(2025, 3, 15)
    )
    OwnedDisc.objects.create(user=user, movie=m1, format="4K UHD", hdr="Dolby Vision")
    col = Collection.objects.create(user=user, name="Sci-Fi Classics", is_public=True)
    CollectionItem.objects.create(collection=col, movie=m1, order=1)

    # Library, CSV export, Compare, Sync status, Settings, Home all render 200 OK
    assert client.get(reverse("catalog:home")).status_code == 200
    assert client.get(reverse("library:library")).status_code == 200
    assert client.get(reverse("library:library"), {"tab": "stats"}).status_code == 200
    assert client.get(reverse("library:settings")).status_code == 200
    assert client.get(reverse("sync:status")).status_code == 200
    assert client.get(reverse("catalog:compare"), {"m": [201, 202]}).status_code == 200

    csv_resp = client.get(reverse("library:export_csv", args=["watched"]))
    assert csv_resp.status_code == 200
    assert "Dune" in csv_resp.content.decode()

    # Public collection accessible anonymously with Open Graph tags
    client.logout()
    pub_resp = client.get(reverse("library:public_collection", args=[col.pk]))
    assert pub_resp.status_code == 200
    assert 'property="og:title"' in pub_resp.content.decode()


@pytest.mark.django_db
def test_seed_demo_loads_150_plus_movies_offline_idempotently() -> None:
    call_command("seed_demo")
    count1 = Movie.objects.count()
    assert count1 >= 150
    assert Rating.objects.count() >= 150
    assert DiscRelease.objects.count() >= 20

    # Running seed_demo twice does not create duplicate movies
    call_command("seed_demo")
    assert Movie.objects.count() == count1
