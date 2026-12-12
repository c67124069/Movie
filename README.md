# 🎬 Kino — Movie Library & Release Tracker

A personal movie catalogue, multi-source rating aggregator, physical 4K/Blu-ray & streaming tracker, and library manager built with **Python 3.12**, **Django 5**, **httpx + Pydantic**, **SQLite (WAL mode)**, **Chart.js**, and **Docker Compose**.

---

## 1. Quick Start (Docker Compose — Offline Seed Included)

```bash
git clone <your-repo-url>
cd kino
cp .env.example .env
# Edit .env with your DJANGO_SECRET_KEY and API keys (never commit .env!)

docker compose up --build
```

On first boot from a fresh clone, the container automatically runs migrations, collects static files, and executes `python manage.py seed_demo --if-empty` to load **150+ real movies offline without any network call**.

- Web application: `http://localhost:8000`
- Django Admin: `http://localhost:8000/admin/`
- Optional bonus Telegram bot service: `docker compose --profile bot up --build`

### Local Development (Without Docker)
```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

In a second terminal, run the sync worker loop:
```bash
python manage.py run_worker
```

Run an immediate live sync:
```bash
python manage.py sync_now
```

Run the test suite (100% offline, mocked JSON responses):
```bash
pytest -v
```

---

## 2. How to Obtain Each API Key

1. **TMDB** (`TMDB_READ_ACCESS_TOKEN` / `TMDB_API_KEY`):
   - Sign up at https://www.themoviedb.org/signup and verify your email.
   - Open **Settings → API → Create → Developer**, fill in educational project details, and copy the **API Read Access Token** and **API Key**.
2. **OMDb** (`OMDB_API_KEY` — 1,000 requests/day free tier):
   - Visit https://www.omdbapi.com/apikey.aspx, choose **FREE! (1,000 daily limit)**, submit your email, and **click the activation link** in the email.
3. **Kinopoisk / PoiskKino** (`KINOPOISK_API_KEY` — 200 requests/day demo tier):
   - Open `@poiskkinodev_bot` in Telegram, send `/start`, and generate a free API token.
4. **Disc Releases (Blu-ray.com RSS + TMDB physical baseline)**:
   - Public RSS feed (`https://www.blu-ray.com/rss/newreleasesfeed.xml`) — no API key required.
5. **Telegram Bot (Bonus, optional)** (`TELEGRAM_BOT_TOKEN`):
   - Create a bot via `@BotFather` with `/newbot`.

---

## 3. System Architecture

```mermaid
flowchart LR
    U["User (Browser)"] --> W["web (Django 5 + Gunicorn)"]
    W <--> DB[("SQLite WAL\n(Shared Docker Volume)")]
    WK["worker (run_worker loop)"] <--> DB
    WK --> API["External APIs:\nTMDB, OMDb,\nKinopoisk, Blu-ray RSS"]
    BOT["bot (Bonus aiogram 3)"] <--> DB
```

Two core Docker services (`web` and `worker`) share one SQLite database via a named Docker volume (`kino_db`) and a media volume (`kino_media`) for locally cached user-library posters. SQLite runs with `PRAGMA journal_mode=WAL` and `busy_timeout=30000` (configured via Django's `connection_created` signal in `catalog/apps.py`) so concurrent web requests and background worker writes never fail with `database is locked`.

### Django Apps
- `catalog` — Movies, Genres, Languages, Countries, People, Credits, Append-only Ratings, Release Dates, Disc Releases, Streaming Availability + Home, Browse/Search, Movie Page, Person Page, Compare.
- `providers` — Common `BaseProvider` ABC (`base.py`), Pydantic validation (`schemas.py`), 4 adapter modules (`tmdb.py`, `omdb.py`, `kinopoisk.py`, `discs.py`), and library poster local caching (`posters.py`).
- `library` — Auth (Login/Register/Logout), `UserSettings`, `LibraryEntry`, `OwnedDisc`, `Collection`, `CollectionItem`, Chart.js library stats, CSV exports, and shareable public collection pages with Open Graph tags.
- `sync` — `SyncJob`, `ProviderCall`, idempotent enrichment engine (`services.py`), Sync Status & quota page, and management commands (`run_worker`, `sync_now`, `seed_demo`).
- `tgbot` *(Bonus)* — Telegram bot sharing the same SQLite database via Django ORM.

---

## 4. Data Model (ER Diagram)

```mermaid
erDiagram
    Movie ||--o{ Credit : has
    Person ||--o{ Credit : appears_in
    Movie ||--o{ Rating : records_history
    Movie ||--o{ ReleaseDate : released_on
    Movie ||--o{ DiscRelease : published_on
    Movie ||--o{ StreamingAvailability : streams_on
    Movie }o--o{ Genre : tagged
    Movie }o--o{ Language : spoken_in
    User ||--|| UserSettings : configures
    User ||--o{ LibraryEntry : tracks
    Movie ||--o{ LibraryEntry : tracked_in
    User ||--o{ OwnedDisc : owns
    Movie ||--o{ OwnedDisc : owned_as
    User ||--o{ Collection : creates
    Collection ||--o{ CollectionItem : contains
    Movie ||--o{ CollectionItem : listed_in
    Movie ||--o{ SyncJob : target_of
    Movie ||--o{ ProviderCall : fetched_for
```

Key design choice: **`Rating` rows are append-only** (never overwritten), storing both the normalised `0–100` `value` and original `raw_value` (`"8.4/10"`, `"93%"`) with `fetched_at` so IMDb rating history can be plotted over time.

---

## 5. Provider Adapter Design & Quota Strategy

- Every provider inherits from `BaseProvider` (`providers/base.py`) implementing `search`, `get_movie`, `get_ratings`, and `get_releases`.
- All HTTP requests use `httpx` with explicit timeouts, automatic backoff retries on HTTP `429` / `5xx`, and Pydantic schema validation before writing to SQLite.
- Every call logs a `ProviderCall` row. Before calling OMDb (`1000/day`) or Kinopoisk (`200/day`), `BaseProvider.check_quota()` counts today's UTC calls and raises `QuotaExceededError` if full, deferring remaining enrichments cleanly to the next day.
- Enrichment runs each provider inside its own isolated `try/except`: a timeout or outage on one provider never breaks the movie page (missing ratings display as `"not available"`).

---

## 6. Scheduling & Idempotency (Why a Custom Worker Loop Instead of Celery?)

Instead of adding Celery + Redis/RabbitMQ for a single-user/small-team SQLite deployment, `python manage.py run_worker` runs a lightweight custom Python scheduler loop inside the `worker` container:
- **Zero extra infrastructure** (no message broker needed alongside SQLite).
- **Daily at 06:00 `Asia/Tashkent`**: enqueues `now_playing` (and `popular`) + `upcoming` for user countries + `US`, creating new `Movie` rows and queueing `enrich_movie`.
- **Weekly (Monday 07:00 `Asia/Tashkent`)**: enqueues `refresh_ratings` (movies released in last 90 days + all library movies) and `refresh_discs` (theatrical releases in last 12 months without a 4K disc yet).
- **Job locking & crash recovery**: `claim_next_job()` atomically transitions one `queued` job to `running` inside `transaction.atomic()`. On startup and idle ticks, `recover_stale_jobs()` resets any job stuck in `running` for >15 minutes back to `queued`.
- **Idempotency**: Every external ID (`tmdb_id`, `imdb_id`, `kinopoisk_id`) and child table (`Credit`, `ReleaseDate`, `DiscRelease`, `StreamingAvailability`) has database-level `UniqueConstraint`s paired with `update_or_create()`. `Rating` deduplicates identical values within the `PROVIDER_CACHE_HOURS` window, so re-running `enrich_movie` produces identical row counts.

---

## 7. Bonus Features Included (Cum Laude)

1. **YouTube Trailer Embed** on the Movie page (from TMDB official videos).
2. **Working Uzbek (`uz`) and Russian (`ru`) Translations** configured with Django `gettext` (`locale/uz`, `locale/ru`).
3. **Public Shareable Collection Pages** (`/collections/<id>/`) with Open Graph (`og:title`, `og:description`, `og:image`) tags for rich Telegram previews.
4. **Personalised Recommendation Shelf** on Home (*"Because you rated `<Movie>` X/10"*).
5. **Telegram Bot** (`python manage.py run_telegram_bot`) supporting `/search`, `/new`, and 4K/UZ streaming alert subscriptions.
6. **GitHub Actions CI** (`.github/workflows/ci.yml`) running `manage.py check` and `pytest -v` on every push.

---

## 8. Deployment

- **Live URL:** *(add your deployed public URL here after deploying to VPS / Railway / Fly.io with a persistent SQLite volume)*
- Recommended deployment: Docker Compose on a VPS (Ubuntu + Caddy/Nginx TLS) or Fly.io / Railway with persistent volume mounted at `/app/data` and `/app/media`, `DJANGO_DEBUG=False`, and `ALLOWED_HOSTS` set to your domain.

---

## 9. Attribution & Known Limitations

- **TMDB Attribution:** *This product uses the TMDB API but is not endorsed or certified by TMDB.*
- **JustWatch Attribution:** *Streaming availability data is provided by JustWatch via TMDB's watch-providers endpoint.*
- **Known Limitations:**
  - Free-tier quotas apply: OMDb allows 1,000 requests/day and Kinopoisk demo tier allows 200 requests/day (mitigated by 24h caching and automatic quota deferral).
  - Disc release enrichment relies on Blu-ray.com RSS matches plus TMDB physical release dates as baseline; older niche regional editions may require manual entry via Owned Discs or Django Admin.
