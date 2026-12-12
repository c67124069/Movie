"""Common abstract base class for movie providers, retry/backoff, quota & rating normalisation."""

from __future__ import annotations

import logging
import re
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone as dt_timezone
from typing import Any

import httpx
from django.conf import settings
from django.utils import timezone

from sync.models import ProviderCall

logger = logging.getLogger(__name__)


class ProviderError(Exception):
    """Raised when an external provider fails after retries."""

    def __init__(self, provider: str, message: str, status_code: int | None = None) -> None:
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.status_code = status_code


class QuotaExceededError(ProviderError):
    """Raised when a provider's daily request quota has been reached."""


def parse_vote_count(raw: str | int | None) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw if raw >= 0 else None
    cleaned = raw.replace(",", "").replace(" ", "").strip()
    if not cleaned or cleaned.upper() == "N/A":
        return None
    try:
        val = int(cleaned)
        return val if val >= 0 else None
    except ValueError:
        return None


def normalize_rating(source: str, raw_value: str | float | int | None) -> tuple[float, str] | None:
    """Normalise any provider's rating to a 0–100 scale.

    Returns (normalized_0_to_100, formatted_raw_value) or None.
    """
    if raw_value is None:
        return None

    if isinstance(raw_value, (int, float)):
        num = float(raw_value)
        if num <= 0:
            return None
        if source in ("imdb", "kinopoisk", "tmdb"):
            return round(min(max(num * 10.0, 0.0), 100.0), 1), f"{num:.1f}/10"
        if source in ("rotten_tomatoes_critics", "rotten_tomatoes_audience"):
            norm = round(min(max(num, 0.0), 100.0), 1)
            return norm, f"{int(round(norm))}%"
        if source == "metacritic":
            norm = round(min(max(num, 0.0), 100.0), 1)
            return norm, f"{int(round(norm))}/100"
        return None

    text = raw_value.strip()
    if not text or text.upper() == "N/A":
        return None

    if m := re.fullmatch(r"(\d+(?:\.\d+)?)\s*/\s*10", text):
        val = float(m.group(1))
        return (round(min(max(val * 10.0, 0.0), 100.0), 1), f"{val:.1f}/10") if val > 0 else None

    if m := re.fullmatch(r"(\d+(?:\.\d+)?)\s*/\s*100", text):
        val = float(m.group(1))
        return (round(min(max(val, 0.0), 100.0), 1), f"{int(round(val))}/100") if val > 0 else None

    if m := re.fullmatch(r"(\d+(?:\.\d+)?)\s*%", text):
        val = float(m.group(1))
        return (round(min(max(val, 0.0), 100.0), 1), f"{int(round(val))}%") if val >= 0 else None

    try:
        return normalize_rating(source, float(text))
    except ValueError:
        return None


def provider_calls_today(provider_name: str) -> int:
    """Count logged ProviderCall records for a provider since 00:00 UTC today."""
    start_of_day = datetime.now(dt_timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return ProviderCall.objects.filter(
        provider=provider_name,
        called_at__gte=start_of_day,
    ).count()


class BaseProvider(ABC):
    """Abstract base adapter shared by TMDB, OMDb, Kinopoisk, and Disc providers."""

    provider_name: str = "base"
    daily_limit: int | None = None

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        timeout: float | None = None,
        max_retries: int = 2,
    ) -> None:
        self._owns_client = client is None
        self.timeout = timeout if timeout is not None else settings.HTTP_TIMEOUT_SECONDS
        self.client = client or httpx.Client(timeout=self.timeout, follow_redirects=True)
        self.max_retries = max_retries

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def check_quota(self) -> None:
        if self.daily_limit is not None:
            used = provider_calls_today(self.provider_name)
            if used >= self.daily_limit:
                raise QuotaExceededError(
                    self.provider_name,
                    f"Daily quota reached ({used}/{self.daily_limit})",
                )

    def _log_call(
        self,
        endpoint: str,
        *,
        movie=None,
        status_code: int | None = None,
        duration_ms: int = 0,
    ) -> None:
        try:
            ProviderCall.objects.create(
                provider=self.provider_name,
                endpoint=endpoint[:255],
                movie=movie,
                status_code=status_code,
                duration_ms=duration_ms,
                called_at=timezone.now(),
            )
        except Exception:
            logger.debug("Could not persist ProviderCall log for %s %s", self.provider_name, endpoint)

    def _get_response(
        self,
        url: str,
        endpoint_label: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        movie=None,
    ) -> httpx.Response:
        self.check_quota()
        last_exc: Exception | None = None
        last_status: int | None = None

        for attempt in range(self.max_retries + 1):
            started = time.perf_counter()
            try:
                resp = self.client.get(url, params=params, headers=headers, timeout=self.timeout)
                duration_ms = int((time.perf_counter() - started) * 1000)
                last_status = resp.status_code
                self._log_call(
                    endpoint_label,
                    movie=movie,
                    status_code=resp.status_code,
                    duration_ms=duration_ms,
                )

                if resp.status_code == 429 or resp.status_code >= 500:
                    if attempt < self.max_retries:
                        retry_after = resp.headers.get("Retry-After")
                        delay = (
                            float(retry_after)
                            if retry_after and retry_after.isdigit()
                            else 0.6 * (2**attempt)
                        )
                        time.sleep(min(delay, 4.0))
                        continue
                    raise ProviderError(
                        self.provider_name,
                        f"HTTP {resp.status_code}",
                        status_code=resp.status_code,
                    )

                if resp.status_code >= 400:
                    raise ProviderError(
                        self.provider_name,
                        f"HTTP {resp.status_code}: {resp.text[:160]}",
                        status_code=resp.status_code,
                    )
                return resp

            except (httpx.TimeoutException, httpx.TransportError) as exc:
                duration_ms = int((time.perf_counter() - started) * 1000)
                self._log_call(
                    endpoint_label,
                    movie=movie,
                    status_code=None,
                    duration_ms=duration_ms,
                )
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(0.4 * (2**attempt))
                    continue
                raise ProviderError(self.provider_name, f"Timeout/network error: {exc}") from exc

        raise ProviderError(self.provider_name, f"Request failed: {last_exc}", status_code=last_status)

    def _get_json(
        self,
        url: str,
        endpoint_label: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        movie=None,
    ) -> dict[str, Any]:
        resp = self._get_response(
            url, endpoint_label, params=params, headers=headers, movie=movie
        )
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ProviderError(
                self.provider_name, f"Invalid JSON: {exc}", status_code=resp.status_code
            ) from exc
        if not isinstance(payload, dict):
            raise ProviderError(
                self.provider_name, "Expected JSON object", status_code=resp.status_code
            )
        return payload

    @abstractmethod
    def search(self, query: str) -> list[dict[str, Any]]:
        """Search provider catalogue by title."""

    @abstractmethod
    def get_movie(self, identifier: Any, *, movie=None) -> dict[str, Any]:
        """Fetch detailed movie payload for an identifier."""

    @abstractmethod
    def get_ratings(self, identifier: Any, *, movie=None) -> list[dict[str, Any]]:
        """Fetch normalised rating records from this provider."""

    @abstractmethod
    def get_releases(self, identifier: Any, *, movie=None) -> list[dict[str, Any]]:
        """Fetch theatrical/digital/physical release data from this provider."""
