"""Deterministic providers used by contract and service tests."""

from collections.abc import Mapping

from ..contracts import FetchResponse, SearchRequest, SearchResponse


class FakeSearchProvider:
    """Return only preconfigured search responses and never access the network."""

    name = "fake_search"

    def __init__(
        self,
        responses: Mapping[str, SearchResponse] | None = None,
        *,
        default_response: SearchResponse | None = None,
    ) -> None:
        self._responses = dict(responses or {})
        self._default_response = default_response

    async def search(self, request: SearchRequest) -> SearchResponse:
        response = self._responses.get(request.query, self._default_response)
        if response is None:
            return SearchResponse(provider=self.name, status="no_results")
        return response.model_copy(deep=True)


class FakeFetchProvider:
    """Return only preconfigured fetch responses and never access the network."""

    name = "fake_fetch"

    def __init__(
        self,
        responses: Mapping[str, FetchResponse] | None = None,
        *,
        default_response: FetchResponse | None = None,
    ) -> None:
        self._responses = dict(responses or {})
        self._default_response = default_response

    async def fetch(self, url: str, *, max_chars: int) -> FetchResponse:
        response = self._responses.get(url, self._default_response)
        if response is None:
            return FetchResponse(url=url, status="not_found")
        copy = response.model_copy(deep=True)
        if max_chars >= 0 and len(copy.content) > max_chars:
            copy.content = copy.content[:max_chars]
            copy.warnings.append("content_truncated")
        return copy
