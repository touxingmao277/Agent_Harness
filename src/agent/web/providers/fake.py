"""用于契约测试和服务测试的确定性提供方。

所有响应都来自调用方传入的映射，不访问网络，
这样测试可以稳定覆盖错误、空结果和正文截断场景。
"""

from collections.abc import Mapping

from ..contracts import FetchResponse, SearchRequest, SearchResponse


class FakeSearchProvider:
    """仅返回预先配置的搜索响应，从不访问网络。"""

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
    """仅返回预先配置的抓取响应，从不访问网络。"""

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
