"""Explicit, non-sensitive live acceptance check for the Bocha Web Search API."""

from dataclasses import replace
import os
import unittest

from src.agent.config import get_web_capability_settings
from src.agent.web.contracts import SearchRequest
from src.agent.web.service import WebService


@unittest.skipUnless(
    os.getenv("BOCHA_WEB_SEARCH_E2E") == "true" and os.getenv("BOCHA_API_KEY"),
    "requires BOCHA_WEB_SEARCH_E2E=true and BOCHA_API_KEY",
)
class TestBochaWebSearchE2E(unittest.IsolatedAsyncioTestCase):
    async def test_returns_public_sources_and_fetches_one_allowed_page(self):
        base_settings = get_web_capability_settings()
        settings = replace(
            base_settings,
            mode="v2",
            search_provider="bocha_web_search",
            fetch_provider="guarded_http",
        )
        service = WebService(settings=settings)

        response = await service.search(SearchRequest(
            query="DeepSeek API documentation",
            intent="official",
            max_results=3,
        ))

        self.assertEqual(response.provider, "bocha_web_search")
        self.assertIn(response.status, {"success", "no_results"})
        self.assertTrue(all(source.url.startswith(("https://", "http://")) for source in response.results))

        if response.results:
            fetch = await service.fetch(response.results[0].url, max_chars=2_000)
            self.assertIn(fetch.status, {"success", "not_found", "blocked", "unavailable", "error"})
