"""Physical disc release adapter (Blu-ray.com RSS + TMDB physical baseline)."""

from __future__ import annotations

import email.utils
import re
import xml.etree.ElementTree as ET
from datetime import date
from typing import Any

import httpx
from django.conf import settings

from providers.base import BaseProvider, ProviderError


def _detect_format(text: str) -> str:
    upper = text.upper()
    if "4K" in upper or "UHD" in upper or "2160P" in upper:
        return "4K UHD"
    if "BLU-RAY" in upper or "BLURAY" in upper:
        return "Blu-ray"
    return "DVD"


def _detect_hdr(text: str, fmt: str) -> str:
    upper = text.upper()
    if "DOLBY VISION" in upper:
        return "Dolby Vision"
    if "HDR10+" in upper:
        return "HDR10+"
    if "HDR10" in upper or "HDR" in upper:
        return "HDR10"
    if fmt == "4K UHD":
        return "HDR10"
    return "none"


def _detect_edition(text: str) -> str:
    lower = text.lower()
    if "steelbook" in lower:
        return "Steelbook"
    if "criterion" in lower:
        return "Criterion"
    if "collector" in lower:
        return "Collector's Edition"
    if "director's cut" in lower or "directors cut" in lower:
        return "Director's Cut"
    return "Standard"


def _detect_audio(text: str, fmt: str) -> str:
    upper = text.upper()
    tracks: list[str] = []
    if "ATMOS" in upper:
        tracks.append("Dolby Atmos")
    if "DTS:X" in upper:
        tracks.append("DTS:X")
    if "DTS-HD" in upper:
        tracks.append("DTS-HD MA 5.1")
    if "TRUEHD" in upper:
        tracks.append("Dolby TrueHD 7.1")
    if tracks:
        return ", ".join(tracks)
    return "Dolby Atmos / TrueHD 7.1" if fmt == "4K UHD" else "DTS-HD MA 5.1"


def _parse_rss_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        return dt.date()
    except (TypeError, ValueError):
        return None


def _normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


class DiscReleaseAdapter(BaseProvider):
    """Fetches Blu-ray / 4K UHD releases from Blu-ray.com RSS and TMDB physical dates."""

    provider_name = "discs"
    daily_limit = None

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        rss_url: str | None = None,
        timeout: float | None = None,
    ) -> None:
        super().__init__(client, timeout=timeout)
        self.rss_url = rss_url or settings.BLURAY_RSS_URL
        self._rss_cache: list[dict[str, Any]] | None = None

    def fetch_rss_items(self, *, force: bool = False) -> list[dict[str, Any]]:
        if self._rss_cache is not None and not force:
            return self._rss_cache

        resp = self._get_response(
            self.rss_url,
            "/rss/newreleasesfeed.xml",
            headers={"User-Agent": "KinoMovieLibrary/1.0 (+educational-course-project)"},
        )
        try:
            root = ET.fromstring(resp.text)
        except ET.ParseError as exc:
            raise ProviderError(self.provider_name, f"Malformed RSS XML: {exc}") from exc

        items: list[dict[str, Any]] = []
        for node in root.findall(".//item"):
            title = (node.findtext("title") or "").strip()
            link = (node.findtext("link") or "").strip()
            desc = (node.findtext("description") or "").strip()
            pub_date = _parse_rss_date(node.findtext("pubDate"))
            if not title:
                continue
            combined = f"{title} {desc}"
            fmt = _detect_format(combined)
            items.append(
                {
                    "raw_title": title,
                    "norm_title": _normalize_title(title),
                    "format": fmt,
                    "hdr": _detect_hdr(combined, fmt),
                    "audio_formats": _detect_audio(combined, fmt),
                    "region": "Region Free" if fmt == "4K UHD" else "Region A/B",
                    "release_date": pub_date,
                    "edition_name": _detect_edition(combined),
                    "source_url": link,
                }
            )
        self._rss_cache = items
        return items

    def search(self, query: str) -> list[dict[str, Any]]:
        needle = _normalize_title(query)
        if not needle:
            return []
        return [item for item in self.fetch_rss_items() if needle in item["norm_title"]]

    def get_movie(self, identifier: Any, *, movie=None) -> dict[str, Any]:
        return {"discs": self.get_releases(identifier, movie=movie)}

    def get_ratings(self, identifier: Any, *, movie=None) -> list[dict[str, Any]]:
        return []

    def get_releases(self, identifier: str, *, movie=None) -> list[dict[str, Any]]:
        """Return matching Blu-ray.com RSS disc entries, falling back to TMDB physical dates."""
        results: list[dict[str, Any]] = []
        try:
            matches = self.search(identifier)
            for item in matches[:4]:
                results.append(
                    {
                        "format": item["format"],
                        "hdr": item["hdr"],
                        "audio_formats": item["audio_formats"],
                        "region": item["region"],
                        "release_date": item["release_date"],
                        "edition_name": item["edition_name"],
                        "source_url": item["source_url"],
                    }
                )
        except ProviderError:
            pass

        # Baseline fallback using TMDB physical release date already stored on the Movie
        if not results and movie is not None:
            phys_rel = (
                movie.release_dates.filter(release_type="physical").order_by("date").first()
            )
            if phys_rel is not None:
                is_modern = (movie.year or 0) >= 2016
                results.append(
                    {
                        "format": "4K UHD" if is_modern else "Blu-ray",
                        "hdr": "HDR10" if is_modern else "none",
                        "audio_formats": "Dolby Atmos" if is_modern else "DTS-HD MA 5.1",
                        "region": "Region Free" if is_modern else phys_rel.country,
                        "release_date": phys_rel.date,
                        "edition_name": "Standard",
                        "source_url": f"https://www.themoviedb.org/movie/{movie.tmdb_id}",
                    }
                )
        return results
