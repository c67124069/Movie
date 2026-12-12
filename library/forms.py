"""Django forms for authentication, library management, discs, collections, and settings."""

from __future__ import annotations

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from library.models import Collection, LibraryEntry, OwnedDisc, UserSettings


class RegisterForm(UserCreationForm):
    email = forms.EmailField(required=False)

    class Meta:
        model = User
        fields = ("username", "email")


class LibraryEntryForm(forms.ModelForm):
    watched_on = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"})
    )

    class Meta:
        model = LibraryEntry
        fields = ("state", "my_rating", "watched_on", "is_favourite", "notes")
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 2, "placeholder": "Personal notes..."}),
            "my_rating": forms.NumberInput(attrs={"min": 1, "max": 10, "placeholder": "1-10"}),
        }


class OwnedDiscForm(forms.ModelForm):
    purchased_on = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"})
    )

    class Meta:
        model = OwnedDisc
        fields = ("format", "hdr", "edition", "purchased_on", "price")
        widgets = {
            "edition": forms.TextInput(attrs={"placeholder": "Steelbook / Criterion / Standard"}),
            "price": forms.NumberInput(attrs={"step": "0.01", "min": "0", "placeholder": "USD"}),
        }


class CollectionForm(forms.ModelForm):
    class Meta:
        model = Collection
        fields = ("name", "description", "is_public")
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": 'e.g. "Nolan", "Watch with kids"'}),
            "description": forms.Textarea(attrs={"rows": 2}),
        }


class UserSettingsForm(forms.ModelForm):
    class Meta:
        model = UserSettings
        fields = (
            "preferred_country",
            "interface_language",
            "enable_tmdb",
            "enable_omdb",
            "enable_kinopoisk",
            "enable_discs",
        )
