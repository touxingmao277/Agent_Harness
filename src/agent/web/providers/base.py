"""Provider protocols for the Web capability layer."""

from typing import Protocol

from ..contracts import FetchResponse, SearchRequest, SearchResponse


class SearchProvider(Protocol):
    """A provider that returns structured, citable search sources."""

    name: str

    async def search(self, request: SearchRequest) -> SearchResponse:
        """Run a search without relying on agent-generated source text."""


class FetchProvider(Protocol):
    """A provider that retrieves one URL under its configured safety policy."""

    name: str

    async def fetch(self, url: str, *, max_chars: int) -> FetchResponse:
        """Fetch bounded, external-untrusted text for a public URL."""
