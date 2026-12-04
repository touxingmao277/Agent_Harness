"""Compatibility provider for the existing unstructured DashScope search call."""

from typing import Any

import httpx

from ...env_utils import get_env
from ..contracts import SearchRequest, SearchResponse


class LegacyDashScopeSearchProvider:
    """Call the legacy search endpoint without treating model prose as evidence.

    DashScope's current endpoint returns a model-generated summary rather than
    a verified result list with canonical source URLs.  This adapter therefore
    deliberately emits no ``SourceRecord`` values.
    """

    name = "legacy_dashscope"
    _ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        client: Any | None = None,
        timeout_seconds: int = 30,
    ) -> None:
        self._api_key = api_key if api_key is not None else get_env("DASHSCOPE_API_KEY", "")
        self._client = client
        self._timeout_seconds = timeout_seconds

    @staticmethod
    def _payload(request: SearchRequest) -> dict[str, Any]:
        return {
            "model": "qwen-plus",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是一个搜索助手。请根据用户的查询提供摘要；"
                        "不确定时必须明确说明。回复使用中文。"
                    ),
                },
                {"role": "user", "content": f"请搜索并总结以下信息：{request.query}"},
            ],
            "enable_search": True,
            "temperature": 0.3,
            "max_tokens": 2000,
        }

    async def search(self, request: SearchRequest) -> SearchResponse:
        if not self._api_key:
            return SearchResponse(
                provider=self.name,
                status="unavailable",
                error_code="missing_api_key",
                warnings=["DashScope API key is not configured."],
            )

        request_kwargs = {
            "headers": {
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            "json": self._payload(request),
            "timeout": self._timeout_seconds,
        }
        try:
            if self._client is not None:
                response = await self._client.post(self._ENDPOINT, **request_kwargs)
            else:
                async with httpx.AsyncClient() as client:
                    response = await client.post(self._ENDPOINT, **request_kwargs)
        except httpx.TimeoutException:
            return SearchResponse(provider=self.name, status="unavailable", error_code="timeout")
        except httpx.HTTPError:
            return SearchResponse(provider=self.name, status="unavailable", error_code="network_error")

        if response.status_code != 200:
            return SearchResponse(
                provider=self.name,
                status="unavailable",
                error_code=f"http_{response.status_code}",
            )

        # A successful legacy call can provide a user-facing prose summary in
        # legacy mode, but cannot prove a source or a URL in the V2 evidence
        # model.  Do not parse model prose into citations.
        return SearchResponse(
            provider=self.name,
            status="unavailable",
            error_code="legacy_unstructured_response",
            warnings=["legacy_unstructured_response"],
        )
