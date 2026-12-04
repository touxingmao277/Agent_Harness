"""End-to-end contracts for capability modes without external infrastructure."""

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from src.agent.config import WebCapabilitySettings
from src.agent.tools import web_fetch as web_fetch_module
from src.agent.tools import web_search as web_search_module
from src.agent.web.contracts import EvidenceBundle, FetchResponse, SearchResponse, SourceRecord


def settings(mode: str) -> WebCapabilitySettings:
    return WebCapabilitySettings(
        mode=mode,
        search_provider="fake_search",
        fetch_provider="fake_fetch",
        skill_registry_enabled=False,
        preview_requires_confirmation=True,
        fetch_max_bytes=1_024,
        fetch_max_redirects=3,
    )


class FakeWebService:
    async def search(self, _request):
        return SearchResponse(
            provider="fake_search",
            status="success",
            searched_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            results=[
                SourceRecord(
                    id="s1",
                    title="Official SkillHub",
                    url="https://example.test/skillhub",
                    source_kind="official",
                    provider="fake_search",
                )
            ],
        )

    async def build_evidence(self, request):
        response = await self.search(request)
        return EvidenceBundle(
            query=request.query,
            provider=response.provider,
            intent=request.intent,
            searched_at=response.searched_at,
            sources=response.results,
            fetches=[],
        )

    async def fetch(self, url: str, *, max_chars: int):
        return FetchResponse(url=url, status="blocked", error_code="blocked_target")


class TestWebCapabilityE2EContract(unittest.TestCase):
    def test_v2_search_returns_citable_source_without_invoking_erp(self):
        service = FakeWebService()
        with patch.object(web_search_module, "get_web_capability_settings", return_value=settings("v2")), patch.object(
            web_search_module, "get_web_service", return_value=service
        ), patch.object(web_search_module, "_legacy_web_search", side_effect=AssertionError("legacy called")):
            result = web_search_module.web_search.invoke({"query": "SkillHub 官方安装说明"})

        self.assertIn("[S1]", result)
        self.assertIn("https://example.test/skillhub", result)
        self.assertIn("official", result)

    def test_legacy_mode_exposes_summary_with_unverified_evidence_label(self):
        with patch.object(web_search_module, "get_web_capability_settings", return_value=settings("legacy")), patch.object(
            web_search_module, "_legacy_web_search", return_value="旧联网搜索摘要"
        ) as legacy:
            result = web_search_module.web_search.invoke({"query": "查询技术资料"})

        self.assertIn("未验证，仅供线索", result)
        self.assertIn("旧联网搜索摘要", result)
        legacy.assert_called_once_with("查询技术资料")

    def test_legacy_mode_preserves_provider_failure_message(self):
        with patch.object(web_search_module, "get_web_capability_settings", return_value=settings("legacy")), patch.object(
            web_search_module, "_legacy_web_search", return_value="搜索超时，请稍后重试"
        ):
            result = web_search_module.web_search.invoke({"query": "查询技术资料"})
        self.assertEqual(result, "搜索超时，请稍后重试")

    def test_v2_fetch_blocks_internal_target_without_legacy_request(self):
        service = FakeWebService()
        with patch.object(web_fetch_module, "get_web_capability_settings", return_value=settings("v2")), patch.object(
            web_fetch_module, "get_web_service", return_value=service
        ), patch.object(web_fetch_module, "_legacy_web_fetch", side_effect=AssertionError("legacy called")):
            result = web_fetch_module.web_fetch.invoke({"url": "http://127.0.0.1:8000/private"})

        self.assertIn("安全策略阻止", result)
