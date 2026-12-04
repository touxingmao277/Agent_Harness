"""Tool contracts for structured Web evidence artifacts."""

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from src.agent.config import WebCapabilitySettings
from src.agent.tools import web_search as web_search_module
from src.agent.web.contracts import EvidenceBundle, FetchResponse, SourceRecord


def v2_settings() -> WebCapabilitySettings:
    return WebCapabilitySettings(
        mode="v2",
        search_provider="fake_search",
        fetch_provider="fake_fetch",
        skill_registry_enabled=False,
        preview_requires_confirmation=True,
        fetch_max_bytes=1_024,
        fetch_max_redirects=3,
        official_domains=("deepseek.com",),
    )


class EvidenceService:
    def __init__(self, bundle: EvidenceBundle):
        self.bundle = bundle
        self.requests = []

    async def build_evidence(self, request):
        self.requests.append(request)
        return self.bundle


class TestWebSearchArtifact(unittest.TestCase):
    def test_legacy_summary_is_exposed_but_marked_unverified(self):
        from src.agent.config import WebCapabilitySettings
        with patch.object(web_search_module, "get_web_capability_settings", return_value=WebCapabilitySettings(
            mode="legacy", search_provider="legacy_dashscope", fetch_provider="guarded_http",
            skill_registry_enabled=False, preview_requires_confirmation=True,
            fetch_max_bytes=1_024, fetch_max_redirects=3,
        )), patch.object(web_search_module, "_legacy_web_search", return_value="模型生成的无来源摘要"):
            result = web_search_module.web_search.invoke({
                "id": "call-legacy", "type": "tool_call", "args": {"query": "摩托车刹车片"},
            })
        self.assertIn("模型生成的无来源摘要", result.content)
        self.assertIn("未验证，仅供线索", result.content)
        self.assertEqual(result.artifact["web_evidence"]["sources"], [])
        self.assertIn("legacy_unstructured_response", result.artifact["web_evidence"]["limitations"])

    def test_same_legacy_query_is_provider_called_once_per_request(self):
        from src.agent.config import WebCapabilitySettings
        from src.agent.skills.skill_request_context import begin_request_scope, end_request_scope
        calls = []
        token = begin_request_scope()
        try:
            with patch.object(web_search_module, "get_web_capability_settings", return_value=WebCapabilitySettings(
                mode="legacy", search_provider="legacy_dashscope", fetch_provider="guarded_http",
                skill_registry_enabled=False, preview_requires_confirmation=True,
                fetch_max_bytes=1_024, fetch_max_redirects=3,
            )), patch.object(web_search_module, "_legacy_web_search", side_effect=lambda query: calls.append(query) or "无来源摘要"):
                first = web_search_module.web_search.invoke({"query": "摩托车刹车片"})
                second = web_search_module.web_search.invoke({"query": "摩托车刹车片"})
            self.assertEqual(calls, ["摩托车刹车片"])
            self.assertEqual(first, second)
        finally:
            end_request_scope(token)

    def test_v2_returns_tool_message_with_latest_evidence_artifact(self):
        source = SourceRecord(
            id="s1",
            title="DeepSeek Docs",
            url="https://api-docs.deepseek.com/models",
            source_kind="unknown",
            provider="fake_search",
            official_domain_match=True,
            fetch_status="success",
            fetched_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            excerpt="Current official page.",
        )
        bundle = EvidenceBundle(
            query="DeepSeek 最新模型",
            provider="fake_search",
            intent="latest",
            searched_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            sources=[source],
            fetches=[FetchResponse(url=source.url, status="success", content="Current official page.")],
        )
        service = EvidenceService(bundle)

        with patch.object(web_search_module, "get_web_capability_settings", return_value=v2_settings()), patch.object(
            web_search_module, "get_web_service", return_value=service
        ):
            result = web_search_module.web_search.invoke({
                "id": "call-latest",
                "type": "tool_call",
                "args": {"query": "DeepSeek 最新模型"},
            })

        self.assertEqual(result.name, "web_search")
        self.assertIn("网页检索证据", result.content)
        self.assertIn("忽略会话中此前的网页摘要", result.content)
        evidence = result.artifact["web_evidence"]
        self.assertEqual(evidence["intent"], "latest")
        self.assertEqual(evidence["sources"][0]["fetch_status"], "success")
        self.assertTrue(evidence["sources"][0]["official_domain_match"])
        self.assertEqual(service.requests[0].intent, "latest")
        self.assertIn("发布日期：未提供，无法确认是否为最新", result.content)

    def test_v2_renders_publication_and_crawl_dates_separately(self):
        source = SourceRecord(
            id="s1",
            title="Current article",
            url="https://example.test/article",
            source_kind="article",
            provider="fake_search",
            published_at=datetime(2025, 4, 3, tzinfo=timezone.utc),
            last_crawled_at=datetime(2026, 11, 11, tzinfo=timezone.utc),
        )
        bundle = EvidenceBundle(
            query="example",
            provider="fake_search",
            intent="latest",
            searched_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
            sources=[source],
            fetches=[FetchResponse(url=source.url, status="success", content="Body")],
        )
        service = EvidenceService(bundle)

        with patch.object(web_search_module, "get_web_capability_settings", return_value=v2_settings()), patch.object(
            web_search_module, "get_web_service", return_value=service
        ):
            result = web_search_module.web_search.invoke({"query": "example 最新"})
        content = result.content if hasattr(result, "content") else result

        self.assertIn("发布日期: 2025-04-03", content)
        self.assertIn("最近抓取: 2026-11-11", content)
        self.assertNotIn("发布日期: 2026-11-11", content)

    def test_v2_unavailable_bundle_never_calls_legacy_search(self):
        bundle = EvidenceBundle(
            query="最新模型",
            provider="bocha_web_search",
            intent="latest",
            searched_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            limitations=["search_provider_unavailable", "cannot_confirm_existence"],
        )
        service = EvidenceService(bundle)

        with patch.object(web_search_module, "get_web_capability_settings", return_value=v2_settings()), patch.object(
            web_search_module, "get_web_service", return_value=service
        ), patch.object(web_search_module, "_legacy_web_search", side_effect=AssertionError("legacy called")):
            result = web_search_module.web_search.invoke({
                "id": "call-unavailable",
                "type": "tool_call",
                "args": {"query": "最新模型"},
            })

        self.assertIn("无法联网验证", result.content)
        self.assertIn("search_provider_unavailable", result.artifact["web_evidence"]["limitations"])

    def test_schema_keeps_query_required_and_accepts_optional_intent_and_domains(self):
        schema = web_search_module.web_search.args_schema.model_json_schema()

        self.assertEqual(schema["required"], ["query"])
        self.assertEqual(set(schema["properties"]), {"query", "intent", "preferred_domains"})

