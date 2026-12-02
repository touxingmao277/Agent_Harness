"""Typed contracts shared by Web search, fetch, evidence, and adapters."""

from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator


SearchIntent = Literal["general", "latest", "official"]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_http_url(value: str) -> str:
    normalized = value.strip()
    parsed = urlsplit(normalized)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("url must be an absolute HTTP or HTTPS URL")
    return normalized


class SearchRequest(BaseModel):
    """A normalized request for a structured search provider."""

    query: str = Field(min_length=1, max_length=500)
    intent: SearchIntent = "general"
    max_results: int = Field(default=5, ge=1, le=10)
    preferred_domains: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("query")
    @classmethod
    def strip_non_empty_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("value must not be blank")
        return normalized

    @field_validator("preferred_domains")
    @classmethod
    def normalize_preferred_domains(cls, values: list[str]) -> list[str]:
        domains: list[str] = []
        for value in values:
            if not isinstance(value, str):
                raise ValueError("preferred domain must be text")
            domain = value.strip().rstrip(".").lower()
            if not domain:
                raise ValueError("preferred domain must not be blank")
            if domain not in domains:
                domains.append(domain)
        return domains


class SourceRecord(BaseModel):
    """A provider-supplied source that can be cited and independently fetched."""

    id: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=500)
    url: str
    source_kind: Literal["official", "documentation", "repository", "article", "unknown"]
    provider: str = Field(min_length=1, max_length=80)
    snippet: str = Field(default="", max_length=4_000)
    published_at: datetime | None = None
    last_crawled_at: datetime | None = None
    official_domain_match: bool = False
    fetch_status: Literal["success", "not_found", "blocked", "unavailable", "error"] | None = None
    fetched_at: datetime | None = None
    excerpt: str = Field(default="", max_length=1_000)

    @field_validator("id", "title", "provider")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("value must not be blank")
        return normalized

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return _validate_http_url(value)


class SearchResponse(BaseModel):
    """A structured search result; no_results is a successful response state."""

    provider: str = Field(min_length=1, max_length=80)
    status: Literal["success", "no_results", "unavailable", "error"]
    results: list[SourceRecord] = Field(default_factory=list)
    searched_at: datetime = Field(default_factory=_utc_now)
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None

    @field_validator("provider")
    @classmethod
    def strip_provider(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("provider must not be blank")
        return normalized


class FetchResponse(BaseModel):
    """A bounded response from a fetch provider.

    Content is always treated as external, untrusted data by downstream code.
    """

    url: str
    status: Literal["success", "not_found", "blocked", "unavailable", "error"]
    content: str = ""
    content_type: str | None = None
    fetched_at: datetime = Field(default_factory=_utc_now)
    content_trust: Literal["external_untrusted"] = "external_untrusted"
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return _validate_http_url(value)


class EvidenceBundle(BaseModel):
    """Search sources and bounded fetches used to support an agent response."""

    query: str = Field(min_length=1, max_length=500)
    provider: str = Field(min_length=1, max_length=80)
    intent: SearchIntent = "general"
    searched_at: datetime = Field(default_factory=_utc_now)
    sources: list[SourceRecord] = Field(default_factory=list)
    fetches: list[FetchResponse] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)

    @field_validator("query", "provider")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("value must not be blank")
        return normalized
