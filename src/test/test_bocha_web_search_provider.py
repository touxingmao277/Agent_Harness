"""Contract tests for the Bocha structured Web Search provider."""

import json
import unittest

import httpx

from src.agent.web.contracts import SearchRequest
from src.agent.web.providers.bocha import BochaWebSearchProvider


def bocha_success_body() -> dict:
    return {
        "code": 200,
        "data": {
            "webPages": {
                "value": [
                    {
                        "id": "result-1",
                        "name": "DeepSeek API Docs",
                        "url": "https://api-docs.deepseek.com/pricing#models",
                        "snippet": "Official documentation",
                        "datePublished": "2026-10-01T00:00:00Z",
                        "dateLastCrawled": "2026-11-11T00:00:00Z",
                    },
                    {
                        "id": "result-duplicate",
                        "name": "Duplicate",
                        "url": "https://api-docs.deepseek.com/pricing",
                        "snippet": "Duplicate result",
                    },
                    {
                        "id": "result-invalid",
                        "name": "Unsafe URL",
                        "url": "ftp://example.test/file",
                        "snippet": "Ignored",
                    },
                ]
            }
        },
    }


class RecordingTransport(httpx.AsyncBaseTransport):
    def __init__(self, response: httpx.Response):
        self.response = response
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.response


class TestBochaWebSearchProvider(unittest.IsolatedAsyncioTestCase):
    async def test_maps_valid_results_and_keeps_crawl_time_separate(self):
        transport = RecordingTransport(httpx.Response(200, json=bocha_success_body()))
        async with httpx.AsyncClient(transport=transport) as client:
            provider = BochaWebSearchProvider(
                api_key="test-key",
                timeout_seconds=5,
                max_results=2,
                client=client,
            )
            response = await provider.search(
                SearchRequest(query="DeepSeek", intent="latest", max_results=9)
            )

        self.assertEqual(response.status, "success")
        self.assertEqual(response.provider, "bocha_web_search")
        self.assertEqual(len(response.results), 1)
        source = response.results[0]
        self.assertEqual(source.id, "result-1")
        self.assertEqual(source.title, "DeepSeek API Docs")
        self.assertEqual(source.url, "https://api-docs.deepseek.com/pricing")
        self.assertEqual(source.snippet, "Official documentation")
        self.assertEqual(source.published_at.isoformat(), "2026-10-01T00:00:00+00:00")
        self.assertEqual(source.last_crawled_at.isoformat(), "2026-11-11T00:00:00+00:00")
        self.assertEqual(len(transport.requests), 1)
        self.assertEqual(transport.requests[0].url, httpx.URL("https://api.bochaai.com/v1/web-search"))
        self.assertEqual(json.loads(transport.requests[0].content), {
            "query": "DeepSeek",
            "count": 2,
            "summary": False,
        })
        self.assertEqual(transport.requests[0].headers["Authorization"], "Bearer test-key")

    async def test_missing_key_returns_unavailable_without_network_request(self):
        transport = RecordingTransport(httpx.Response(200, json=bocha_success_body()))
        async with httpx.AsyncClient(transport=transport) as client:
            response = await BochaWebSearchProvider(
                api_key="",
                timeout_seconds=5,
                max_results=5,
                client=client,
            ).search(SearchRequest(query="DeepSeek"))

        self.assertEqual(response.status, "unavailable")
        self.assertEqual(response.error_code, "missing_api_key")
        self.assertEqual(transport.requests, [])

    async def test_business_authentication_failure_is_controlled(self):
        transport = RecordingTransport(httpx.Response(200, json={"code": 401, "msg": "invalid"}))
        async with httpx.AsyncClient(transport=transport) as client:
            response = await BochaWebSearchProvider(
                api_key="test-key",
                timeout_seconds=5,
                max_results=5,
                client=client,
            ).search(SearchRequest(query="DeepSeek"))

        self.assertEqual(response.status, "unavailable")
        self.assertEqual(response.error_code, "authentication_failed")

    async def test_invalid_result_shape_is_controlled(self):
        transport = RecordingTransport(httpx.Response(200, json={"code": 200, "data": {}}))
        async with httpx.AsyncClient(transport=transport) as client:
            response = await BochaWebSearchProvider(
                api_key="test-key",
                timeout_seconds=5,
                max_results=5,
                client=client,
            ).search(SearchRequest(query="DeepSeek"))

        self.assertEqual(response.status, "error")
        self.assertEqual(response.error_code, "invalid_provider_response")
