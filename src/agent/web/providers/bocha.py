"""博查网页搜索适配器。

该适配器负责请求博查接口，并将返回的网页条目转换为统一来源记录。
它只发现来源，不生成最终回答；网络错误、鉴权失败和空结果分别返回状态。
"""

import asyncio
from datetime import datetime
from typing import Any
from urllib.parse import urldefrag

import httpx

from ...log_utils import agent_logger
from ..contracts import SearchRequest, SearchResponse, SourceRecord


class BochaWebSearchProvider:
    """通过博查搜索公开网页，并保留可引用的 URL 和时间字段。"""

    name = "bocha_web_search"
    _ENDPOINT = "https://api.bochaai.com/v1/web-search"

    def __init__(
        self,
        *,
        api_key: str,
        timeout_seconds: int,
        max_results: int,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._timeout_seconds = timeout_seconds
        self._max_results = max_results
        self._client = client

    @staticmethod
    def _result_entries(payload: object) -> list[dict[str, Any]] | None:
        if not isinstance(payload, dict):
            return None
        data = payload.get("data")
        if not isinstance(data, dict):
            return None
        web_pages = data.get("webPages")
        if not isinstance(web_pages, dict):
            return None
        entries = web_pages.get("value")
        return entries if isinstance(entries, list) else None

    @staticmethod
    def _parse_crawl_time(value: object) -> datetime | None:
        if not isinstance(value, str) or not value.strip():
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None

    def _source_records(self, entries: list[dict[str, Any]]) -> list[SourceRecord]:
        """过滤无效条目，以去掉片段标识后的 URL 去重。"""
        sources: list[SourceRecord] = []
        seen_urls: set[str] = set()
        for index, entry in enumerate(entries, start=1):
            if not isinstance(entry, dict):
                continue
            raw_url = entry.get("url")
            title = entry.get("name")
            if not isinstance(raw_url, str) or not isinstance(title, str) or not title.strip():
                continue
            normalized_url = urldefrag(raw_url.strip())[0]
            if normalized_url in seen_urls:
                continue
            try:
                source = SourceRecord(
                    id=str(entry.get("id") or f"bocha-{index}"),
                    title=title,
                    url=normalized_url,
                    source_kind="unknown",
                    provider=self.name,
                    snippet=entry.get("snippet") if isinstance(entry.get("snippet"), str) else "",
                    published_at=self._parse_crawl_time(entry.get("datePublished")),
                    last_crawled_at=self._parse_crawl_time(entry.get("dateLastCrawled")),
                )
            except ValueError:
                continue
            seen_urls.add(normalized_url)
            sources.append(source)
        return sources

    async def _post(self, json_payload: dict[str, object]) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._api_key}"}
        if self._client is not None:
            return await self._client.post(self._ENDPOINT, headers=headers, json=json_payload)
        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            return await client.post(self._ENDPOINT, headers=headers, json=json_payload)

    async def search(self, request: SearchRequest) -> SearchResponse:
        """执行搜索；临时网络故障或服务端错误最多重试一次。"""
        if not self._api_key:
            return SearchResponse(
                provider=self.name,
                status="unavailable",
                error_code="missing_api_key",
                warnings=["Bocha API key is not configured."],
            )

        payload = {
            "query": request.query,
            "count": min(request.max_results, self._max_results),
            "summary": False,
        }
        # 认证错误和普通客户端错误不重试，避免重复发送无效请求。
        response: httpx.Response | None = None
        for attempt in range(2):
            try:
                response = await self._post(payload)
            except httpx.TimeoutException:
                if attempt == 0:
                    continue
                return SearchResponse(provider=self.name, status="unavailable", error_code="timeout")
            except httpx.HTTPError:
                if attempt == 0:
                    continue
                return SearchResponse(provider=self.name, status="unavailable", error_code="network_error")
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 0:
                    retry_after = response.headers.get("Retry-After")
                    if retry_after and retry_after.isdigit() and 1 <= int(retry_after) <= 5:
                        await asyncio.sleep(int(retry_after))
                    continue
                return SearchResponse(
                    provider=self.name,
                    status="unavailable",
                    error_code=f"http_{response.status_code}",
                )
            break

        if response is None:
            return SearchResponse(provider=self.name, status="unavailable", error_code="network_error")
        if response.status_code in {401, 403}:
            return SearchResponse(provider=self.name, status="unavailable", error_code="authentication_failed")
        if response.status_code < 200 or response.status_code >= 300:
            return SearchResponse(
                provider=self.name,
                status="unavailable",
                error_code=f"http_{response.status_code}",
            )
        try:
            body = response.json()
        except ValueError:
            return SearchResponse(provider=self.name, status="error", error_code="invalid_provider_response")
        if not isinstance(body, dict):
            return SearchResponse(provider=self.name, status="error", error_code="invalid_provider_response")
        code = body.get("code")
        if code != 200:
            error_code = "authentication_failed" if code in {401, 403} else "provider_error"
            return SearchResponse(provider=self.name, status="unavailable", error_code=error_code)

        # 同时检查 HTTP 状态和业务响应结构，防止错误响应被当成搜索结果。
        entries = self._result_entries(body)
        if entries is None:
            return SearchResponse(provider=self.name, status="error", error_code="invalid_provider_response")
        sources = self._source_records(entries)
        if not sources:
            return SearchResponse(provider=self.name, status="no_results")
        agent_logger.info("Bocha structured search completed")
        return SearchResponse(provider=self.name, status="success", results=sources)
