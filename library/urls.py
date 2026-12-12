"""URL routes for auth, library, collections, CSV export, and user settings."""

from __future__ import annotations

from django.contrib.auth import views as auth_views
from django.urls import path

from library import views

app_name = "library"

urlpatterns = [
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(template_name="accounts/login.html"),
        name="login",
    ),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/register/", views.register_view, name="register"),
    path("library/", views.library_view, name="library"),
    path("library/entry/<int:tmdb_id>/", views.save_library_entry, name="save_entry"),
    path("library/disc/<int:tmdb_id>/add/", views.add_owned_disc, name="add_disc"),
    path("library/disc/<int:pk>/delete/", views.delete_owned_disc, name="delete_disc"),
    path("library/collection/create/", views.create_collection, name="create_collection"),
    path("library/collection/<int:pk>/edit/", views.edit_collection, name="edit_collection"),
    path("library/collection/add/<int:tmdb_id>/", views.add_to_collection, name="add_to_collection"),
    path(
        "library/collection/<int:pk>/reorder/<int:item_id>/",
        views.reorder_collection_item,
        name="reorder_collection_item",
    ),
    path("collections/<int:pk>/", views.public_collection_view, name="public_collection"),
    path("library/export/<str:list_type>/", views.export_csv_view, name="export_csv"),
    path("settings/", views.settings_view, name="settings"),
]
