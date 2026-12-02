"""Evidence policy tests for latest and official Web queries."""

import unittest

from src.agent.config import WebCapabilitySettings
from src.agent.web.contracts import FetchResponse, SearchRequest, SearchResponse, SourceRecord
from src.agent.web.provider_registry import ProviderRegistry
from src.agent.web.providers.fake import FakeFetchProvider, FakeSearchProvider
from src.agent.web.service import WebService


def settings(**overrides) -> WebCapabilitySettings:
    values = {
        "mode": "v2",
        "search_provider": "fake_search",
        "fetch_provider": "fake_fetch",
        "skill_registry_enabled": False,
        "preview_requires_confirmation": True,
        "fetch_max_bytes": 1_024,
        "fetch_max_redirects": 3,
        "official_domains": ("deepseek.com",),
    }
    values.update(overrides)
    return WebCapabilitySettings(**values)


class TestLatestEvidencePolicy(unittest.IsolatedAsyncioTestCase):
    def make_service(
        self,
        sources: list[SourceRecord],
        fetches: dict[str, FetchResponse],
        **settings_overrides,
    ) -> WebService:
        registry = ProviderRegistry(
            search_providers={
                "fake_search": FakeSearchProvider(
                    {"DeepSeek latest model": SearchResponse(
                        provider="fake_search",
                        status="success",
                        results=sources,
                    )}
                )
            },
            fetch_providers={"fake_fetch": FakeFetchProvider(fetches)},
        )
        return WebService(settings=settings(**settings_overrides), registry=registry)

    async def test_latest_prioritizes_official_source_and_records_successful_fetch(self):
        unofficial = SourceRecord(
            id="article",
            title="Article",
            url="https://example.test/article",
            source_kind="article",
            provider="fake_search",
        )
        official = SourceRecord(
            id="official",
            title="DeepSeek Docs",
            url="https://api-docs.deepseek.com/models",
            source_kind="unknown",
            provider="fake_search",
        )
        service = self.make_service(
            [unofficial, official],
            {
                unofficial.url: FetchResponse(url=unofficial.url, status="success", content="unofficial"),
                official.url: FetchResponse(url=official.url, status="success", content="official evidence"),
            },
        )

        bundle = await service.build_evidence(
            SearchRequest(query="DeepSeek latest model", intent="latest")
        )

        self.assertEqual([source.id for source in bundle.sources], ["official", "article"])
        self.assertTrue(bundle.sources[0].official_domain_match)
        self.assertEqual(bundle.sources[0].fetch_status, "success")
        self.assertEqual(bundle.sources[0].excerpt, "official evidence")
        self.assertNotIn("official_source_missing", bundle.limitations)
        self.assertNotIn("official_fetch_failed", bundle.limitations)

    async def test_latest_failed_official_fetch_cannot_support_official_claim(self):
        official = SourceRecord(
            id="official",
            title="DeepSeek Docs",
            url="https://api-docs.deepseek.com/models",
            source_kind="unknown",
            provider="fake_search",
        )
        service = self.make_service(
            [official],
            {official.url: FetchResponse(url=official.url, status="blocked", error_code="blocked_target")},
        )

        bundle = await service.build_evidence(
            SearchRequest(query="DeepSeek latest model", intent="latest")
        )

        self.assertIn("official_fetch_failed", bundle.limitations)
        self.assertIn("fetch_failed", bundle.limitations)
        self.assertEqual(bundle.sources[0].fetch_status, "blocked")

    async def test_latest_without_domain_policy_reports_unconfigured_policy(self):
        source = SourceRecord(
            id="official",
            title="DeepSeek Docs",
            url="https://api-docs.deepseek.com/models",
            source_kind="unknown",
            provider="fake_search",
        )
        service = self.make_service(
            [source],
            {source.url: FetchResponse(url=source.url, status="success", content="evidence")},
            official_domains=(),
        )

        bundle = await service.build_evidence(
            SearchRequest(query="DeepSeek latest model", intent="latest")
        )

        self.assertIn("official_domain_policy_unconfigured", bundle.limitations)
        self.assertIn("official_source_missing", bundle.limitations)
