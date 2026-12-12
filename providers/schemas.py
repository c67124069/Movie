"""Strict Pydantic schemas validating external API JSON payloads before persistence."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class TMDBGenreSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int
    name: str


class TMDBSpokenLangSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    iso_639_1: str = ""
    english_name: str = ""
    name: str = ""


class TMDBCastSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int
    name: str
    character: str = ""
    order: int = 999
    profile_path: str | None = None
    known_for_department: str = "Acting"


class TMDBCrewSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int
    name: str
    job: str = ""
    profile_path: str | None = None
    known_for_department: str = ""


class TMDBVideoSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    key: str = ""
    site: str = ""
    type: str = ""
    official: bool = False


class TMDBMovieSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    imdb_id: str | None = None
    original_title: str = ""
    title: str = ""
    overview: str = ""
    tagline: str = ""
    release_date: str = ""
    runtime: int | None = None
    original_language: str = ""
    status: str = "Released"
    poster_path: str | None = None
    backdrop_path: str | None = None
    popularity: float = 0.0
    vote_average: float | None = None
    vote_count: int | None = None
    genres: list[TMDBGenreSchema] = Field(default_factory=list)
    spoken_languages: list[TMDBSpokenLangSchema] = Field(default_factory=list)
    credits: dict[str, list[dict]] = Field(default_factory=dict)
    release_dates: dict[str, list[dict]] = Field(default_factory=dict)
    watch_providers: dict[str, dict] = Field(default_factory=dict, alias="watch/providers")
    videos: dict[str, list[dict]] = Field(default_factory=dict)
    translations: dict[str, list[dict]] = Field(default_factory=dict)


class TMDBPersonSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    name: str
    biography: str = ""
    birthday: str | None = None
    place_of_birth: str | None = None
    profile_path: str | None = None
    known_for_department: str = ""
    movie_credits: dict[str, list[dict]] = Field(default_factory=dict)


class OMDbRatingSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source: str = Field(alias="Source")
    value: str = Field(alias="Value")


class OMDbMovieSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    response: str = Field(default="False", alias="Response")
    error: str | None = Field(default=None, alias="Error")
    imdb_rating: str | None = Field(default=None, alias="imdbRating")
    imdb_votes: str | None = Field(default=None, alias="imdbVotes")
    metascore: str | None = Field(default=None, alias="Metascore")
    ratings: list[OMDbRatingSchema] = Field(default_factory=list, alias="Ratings")


class KinopoiskRatingSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    kp: float | None = None
    imdb: float | None = None


class KinopoiskVotesSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    kp: int | None = None


class KinopoiskDocSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    name: str | None = None
    alternativeName: str | None = None
    description: str | None = None
    shortDescription: str | None = None
    rating: KinopoiskRatingSchema | None = None
    votes: KinopoiskVotesSchema | None = None


class KinopoiskSearchSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    docs: list[KinopoiskDocSchema] = Field(default_factory=list)
