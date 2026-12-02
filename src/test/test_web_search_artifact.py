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
        evidence = result.artifact["web_evidence"]
        self.assertEqual(evidence["intent"], "latest")
        self.assertEqual(evidence["sources"][0]["fetch_status"], "success")
        self.assertTrue(evidence["sources"][0]["official_domain_match"])
        self.assertEqual(service.requests[0].intent, "latest")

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

