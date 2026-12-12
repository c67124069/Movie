"""Unit tests for rating normalisation (0-100 scale) across every source."""

from __future__ import annotations

import pytest

from providers.base import normalize_rating, parse_vote_count


@pytest.mark.parametrize(
    ("source", "raw", "expected_val", "expected_raw"),
    [
        ("imdb", "8.4/10", 84.0, "8.4/10"),
        ("imdb", "8.7", 87.0, "8.7/10"),
        ("rotten_tomatoes_critics", "93%", 93.0, "93%"),
        ("rotten_tomatoes_audience", "88%", 88.0, "88%"),
        ("metacritic", "74/100", 74.0, "74/100"),
        ("metacritic", "81", 81.0, "81/100"),
        ("kinopoisk", 8.63, 86.3, "8.6/10"),
        ("tmdb", 7.85, 78.5, "7.8/10"),
    ],
)
def test_normalize_rating_all_sources(
    source: str, raw: str | float, expected_val: float, expected_raw: str
) -> None:
    res = normalize_rating(source, raw)
    assert res is not None
    assert res[0] == expected_val
    assert res[1] == expected_raw


@pytest.mark.parametrize("raw", [None, "", "N/A", "0", 0, -5, "unknown"])
def test_normalize_rating_invalid(raw) -> None:
    assert normalize_rating("imdb", raw) is None


def test_parse_vote_count() -> None:
    assert parse_vote_count("2,134,567") == 2134567
    assert parse_vote_count("N/A") is None
    assert parse_vote_count(1200) == 1200
