"""Local poster image caching for movies added to a user's personal library."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx
from django.conf import settings

from catalog.models import Movie

logger = logging.getLogger(__name__)


def cache_library_poster(movie: Movie) -> str:
    """Download and cache a movie's TMDB poster locally under MEDIA_ROOT/posters/."""
    if not movie.poster_path:
        return ""

    rel_path = f"posters/{movie.tmdb_id}.jpg"
    target = Path(settings.MEDIA_ROOT) / rel_path
    if target.exists() and target.stat().st_size > 0:
        if movie.local_poster_path != rel_path:
            movie.local_poster_path = rel_path
            movie.save(update_fields=["local_poster_path"])
        return rel_path

    url = f"{settings.TMDB_IMAGE_BASE}/w500{movie.poster_path}"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with httpx.Client(timeout=6.0, follow_redirects=True) as client:
            resp = client.get(url)
            if resp.status_code == 200 and resp.content:
                target.write_bytes(resp.content)
                movie.local_poster_path = rel_path
                movie.save(update_fields=["local_poster_path"])
                return rel_path
    except Exception as exc:
        logger.debug("Poster local cache skipped for movie %s: %s", movie.tmdb_id, exc)
    return ""
