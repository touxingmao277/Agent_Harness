"""Tests for evidence-aware Web service orchestration."""

import unittest

from src.agent.config import WebCapabilitySettings
from src.agent.web.contracts import FetchResponse, SearchRequest, SearchResponse, SourceRecord
from src.agent.web.provider_registry import ProviderRegistry
from src.agent.web.providers.fake import FakeFetchProvider, FakeSearchProvider
from src.agent.web.service import WebService


def v2_settings(**overrides) -> WebCapabilitySettings:
    values = {
        "mode": "v2",
        "search_provider": "fake_search",
        "fetch_provider": "fake_fetch",
        "skill_registry_enabled": False,
        "preview_requires_confirmation": True,
        "fetch_max_bytes": 1_024,
        "fetch_max_redirects": 3,
    }
    values.update(overrides)
    return WebCapabilitySettings(**values)


class TestWebService(unittest.IsolatedAsyncioTestCase):
    def make_registry(
        self,
        search_response: SearchResponse,
        fetch_responses: dict[str, FetchResponse] | None = None,
    ) -> ProviderRegistry:
        return ProviderRegistry(
            search_providers={
                "fake_search": FakeSearchProvider({"skillhub": search_response, "missing": search_response})
            },
            fetch_providers={"fake_fetch": FakeFetchProvider(fetch_responses)},
        )

    async def test_v2_search_preserves_structured_source(self):
        source = SourceRecord(
            id="s1",
            title="SkillHub",
            url="https://example.test/skillhub",
            source_kind="official",
            provider="fake_search",
        )
        service = WebService(
            settings=v2_settings(),
            registry=self.make_registry(
                SearchResponse(provider="fake_search", status="success", results=[source])
            ),
        )

        result = await service.search(SearchRequest(query="skillhub", intent="official"))

        self.assertEqual(result.status, "success")
        self.assertEqual(result.results[0].url, "https://example.test/skillhub")

    async def test_empty_search_records_cannot_confirm_existence(self):
        service = WebService(
            settings=v2_settings(),
            registry=self.make_registry(SearchResponse(provider="fake_search", status="no_results")),
        )

        bundle = await service.build_evidence(SearchRequest(query="missing"))

        self.assertIn("cannot_confirm_existence", bundle.limitations)
        self.assertEqual(bundle.sources, [])

    async def test_official_request_without_official_source_is_limited(self):
        source = SourceRecord(
            id="s1",
            title="Unofficial post",
            url="https://example.test/post",
            source_kind="article",
            provider="fake_search",
        )
        service = WebService(
            settings=v2_settings(),
            registry=self.make_registry(
                SearchResponse(provider="fake_search", status="success", results=[source])
            ),
        )

        bundle = await service.build_evidence(SearchRequest(query="skillhub", intent="official"))

        self.assertIn("official_source_missing", bundle.limitations)

    async def test_evidence_fetches_at_most_three_sources_and_continues_after_failure(self):
        sources = [
            SourceRecord(
                id=f"s{index}",
                title=f"Source {index}",
                url=f"https://example.test/{index}",
                source_kind="article",
                provider="fake_search",
            )
            for index in range(1, 5)
        ]
        fetches = {
            "https://example.test/1": FetchResponse(
                url="https://example.test/1", status="error", error_code="timeout"
            ),
            "https://example.test/2": FetchResponse(
                url="https://example.test/2", status="success", content="two"
            ),
            "https://example.test/3": FetchResponse(
                url="https://example.test/3", status="success", content="three"
            ),
        }
        service = WebService(
            settings=v2_settings(),
            registry=self.make_registry(
                SearchResponse(provider="fake_search", status="success", results=sources),
                fetches,
            ),
        )

        bundle = await service.build_evidence(SearchRequest(query="skillhub"))

        self.assertEqual([source.id for source in bundle.sources], ["s1", "s2", "s3"])
        self.assertEqual(len(bundle.fetches), 3)
        self.assertIn("fetch_failed", bundle.limitations)
