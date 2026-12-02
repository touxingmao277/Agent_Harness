"""Provider registry tests that do not depend on network access."""

import asyncio
import unittest

from src.agent.web.contracts import FetchResponse, SearchRequest, SearchResponse, SourceRecord
from src.agent.web.provider_registry import ProviderRegistry, ProviderUnavailableError
from src.agent.web.providers.fake import FakeFetchProvider, FakeSearchProvider


class TestWebProviderRegistry(unittest.TestCase):
    def test_unknown_search_provider_raises_controlled_error(self):
        registry = ProviderRegistry(search_providers={})

        with self.assertRaises(ProviderUnavailableError) as raised:
            registry.get_search_provider("missing")

        self.assertIn("missing", str(raised.exception))

    def test_unknown_fetch_provider_raises_controlled_error(self):
        registry = ProviderRegistry(fetch_providers={})

        with self.assertRaises(ProviderUnavailableError):
            registry.get_fetch_provider("missing")

    def test_fake_search_provider_returns_constructor_response(self):
        source = SourceRecord(
            id="s1",
            title="Example Skill",
            url="https://example.test/skill",
            source_kind="official",
            provider="fake_search",
        )
        provider = FakeSearchProvider(
            responses={
                "example": SearchResponse(
                    provider="fake_search",
                    status="success",
                    results=[source],
                )
            }
        )

        result = asyncio.run(provider.search(SearchRequest(query="example")))

        self.assertEqual(result.results, [source])

    def test_fake_fetch_provider_returns_constructor_response(self):
        provider = FakeFetchProvider(
            responses={
                "https://example.test/skill": FetchResponse(
                    url="https://example.test/skill",
                    status="success",
                    content="readme",
                )
            }
        )

        result = asyncio.run(provider.fetch("https://example.test/skill", max_chars=10))

        self.assertEqual(result.content, "readme")
