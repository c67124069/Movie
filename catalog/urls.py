"""URL routes for Home, Browse/Search, Movie page, Person page, and Compare."""

from __future__ import annotations

from django.urls import path

from catalog import views

app_name = "catalog"

urlpatterns = [
    path("", views.home_view, name="home"),
    path("browse/", views.browse_view, name="browse"),
    path("browse/import/", views.import_from_tmdb_search, name="import_tmdb"),
    path("movie/<int:tmdb_id>/", views.movie_detail_view, name="movie_detail"),
    path("movie/<int:tmdb_id>/refresh/", views.queue_movie_refresh, name="movie_refresh"),
    path("person/<int:tmdb_id>/", views.person_detail_view, name="person_detail"),
    path(
        "person/<int:tmdb_id>/import/",
        views.import_person_filmography,
        name="person_import",
    ),
    path("compare/", views.compare_view, name="compare"),
]
