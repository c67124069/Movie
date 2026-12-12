"""Django 5.x settings for Kino — Movie Library & Release Tracker."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "django-insecure-fallback-only-for-ci-tests-do-not-use-in-prod",
)
DEBUG = os.environ.get("DJANGO_DEBUG", "True").lower() in ("1", "true", "yes")

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if h.strip()
]
CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",")
    if o.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Project apps
    "catalog",
    "providers",
    "library",
    "sync",
    "tgbot",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "library.context_processors.user_preferences",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# SQLite on shared Docker volume (WAL mode enabled via connection_created signal)
_sqlite_raw = os.environ.get("SQLITE_PATH", str(BASE_DIR / "data" / "db.sqlite3"))
SQLITE_DB_PATH = Path(_sqlite_raw)
if not SQLITE_DB_PATH.is_absolute():
    SQLITE_DB_PATH = (BASE_DIR / SQLITE_DB_PATH).resolve()
SQLITE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": SQLITE_DB_PATH,
        "OPTIONS": {
            "timeout": 30,
        },
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalization (English default; Uzbek and Russian configured with gettext)
LANGUAGE_CODE = "en"
LANGUAGES = [
    ("en", "English"),
    ("uz", "O'zbekcha"),
    ("ru", "Русский"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]

TIME_ZONE = os.environ.get("TIME_ZONE", "Asia/Tashkent")
USE_I18N = True
USE_TZ = True

# Static & Media (local poster cache for user's library)
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"

# External Provider Configuration (all keys exclusively from .env)
TMDB_API_KEY = os.environ.get("TMDB_API_KEY", "")
TMDB_READ_ACCESS_TOKEN = os.environ.get("TMDB_READ_ACCESS_TOKEN", "")
TMDB_BASE_URL = os.environ.get("TMDB_BASE_URL", "https://api.themoviedb.org/3")
TMDB_IMAGE_BASE = os.environ.get("TMDB_IMAGE_BASE", "https://image.tmdb.org/t/p")

OMDB_API_KEY = os.environ.get("OMDB_API_KEY", "")
OMDB_BASE_URL = os.environ.get("OMDB_BASE_URL", "https://www.omdbapi.com")
OMDB_DAILY_LIMIT = int(os.environ.get("OMDB_DAILY_LIMIT", "1000"))

KINOPOISK_API_KEY = os.environ.get("KINOPOISK_API_KEY", "")
KINOPOISK_BASE_URL = os.environ.get("KINOPOISK_BASE_URL", "https://api.poiskkino.dev")
KINOPOISK_DAILY_LIMIT = int(os.environ.get("KINOPOISK_DAILY_LIMIT", "200"))

BLURAY_RSS_URL = os.environ.get(
    "BLURAY_RSS_URL", "https://www.blu-ray.com/rss/newreleasesfeed.xml"
)

PROVIDER_CACHE_HOURS = int(os.environ.get("PROVIDER_CACHE_HOURS", "24"))
HTTP_TIMEOUT_SECONDS = float(os.environ.get("HTTP_TIMEOUT_SECONDS", "12"))
WORKER_POLL_SECONDS = int(os.environ.get("WORKER_POLL_SECONDS", "15"))
DAILY_SYNC_HOUR = int(os.environ.get("DAILY_SYNC_HOUR", "6"))
DEFAULT_COUNTRY = "UZ"
COUNTRY_FALLBACK_CHAIN = ("UZ", "RU", "US")

# Bonus Telegram Bot
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
SITE_BASE_URL = os.environ.get("SITE_BASE_URL", "http://localhost:8000")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": os.environ.get("LOG_LEVEL", "INFO"),
    },
}
