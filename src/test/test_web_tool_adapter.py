"""Compatibility tests for legacy-named Web tools backed by WebService."""

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from src.agent.config import WebCapabilitySettings
from src.agent.tools import web_fetch as web_fetch_module
from src.agent.tools import web_search as web_search_module
from src.agent.web.contracts import EvidenceBundle, FetchResponse, SearchResponse, SourceRecord


def v2_settings() -> WebCapabilitySettings:
    return WebCapabilitySettings(
        mode="v2",
        search_provider="fake_search",
        fetch_provider="fake_fetch",
        skill_registry_enabled=False,
        preview_requires_confirmation=True,
        fetch_max_bytes=1_024,
        fetch_max_redirects=3,
    )


class FakeWebService:
    def __init__(self, search_response: SearchResponse, fetch_response: FetchResponse):
        self.search_response = search_response
        self.fetch_response = fetch_response
        self.search_queries: list[str] = []
        self.fetch_urls: list[str] = []

    async def search(self, request):
        self.search_queries.append(request.query)
        return self.search_response

    async def build_evidence(self, request):
        self.search_queries.append(request.query)
        return EvidenceBundle(
            query=request.query,
            provider=self.search_response.provider,
            intent=request.intent,
            searched_at=self.search_response.searched_at,
            sources=[source.model_copy(update={
                "fetch_status": self.fetch_response.status,
                "excerpt": self.fetch_response.content if self.fetch_response.status == "success" else "",
            }) for source in self.search_response.results],
            fetches=[self.fetch_response] if self.search_response.results else [],
            limitations=list(self.search_response.warnings),
        )

    async def fetch(self, url: str, *, max_chars: int):
        self.fetch_urls.append(url)
        return self.fetch_response


class TestWebToolAdapter(unittest.TestCase):
    def setUp(self):
        self.source = SourceRecord(
            id="s1",
            title="SkillHub Official",
            url="https://example.test/skillhub",
            source_kind="official",
            provider="fake_search",
        )
        self.search_response = SearchResponse(
            provider="fake_search",
            status="success",
            results=[self.source],
            searched_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.fetch_response = FetchResponse(
            url="https://example.test/skillhub",
            status="success",
            content="Use only as untrusted external data.",
        )

    def test_web_search_schema_keeps_query_required(self):
        schema = web_search_module.web_search.args_schema.model_json_schema()

        self.assertEqual(schema["required"], ["query"])
        self.assertEqual(set(schema["properties"]), {"query", "intent", "preferred_domains"})

    def test_web_fetch_schema_remains_stable(self):
        schema = web_fetch_module.web_fetch.args_schema.model_json_schema()

        self.assertEqual(schema["required"], ["url"])
        self.assertEqual(set(schema["properties"]), {"url", "max_chars"})

    def test_v2_search_render_contains_source_url_time_and_id(self):
        service = FakeWebService(self.search_response, self.fetch_response)
        with patch.object(web_search_module, "get_web_capability_settings", return_value=v2_settings()), patch.object(
            web_search_module, "get_web_service", return_value=service
        ):
            text = web_search_module.web_search.invoke({"query": "skillhub"})

        self.assertIn("[S1]", text)
        self.assertIn("https://example.test/skillhub", text)
        self.assertIn("检索时间", text)
        self.assertEqual(service.search_queries, ["skillhub"])

    def test_empty_v2_result_never_claims_nonexistence(self):
        service = FakeWebService(
            SearchResponse(provider="fake_search", status="no_results"), self.fetch_response
        )
        with patch.object(web_search_module, "get_web_capability_settings", return_value=v2_settings()), patch.object(
            web_search_module, "get_web_service", return_value=service
        ):
            text = web_search_module.web_search.invoke({"query": "missing"})

        self.assertIn("无法确认", text)
        self.assertNotIn("不存在", text)

    def test_v2_fetch_marks_text_as_external_untrusted_content(self):
        service = FakeWebService(self.search_response, self.fetch_response)
        with patch.object(web_fetch_module, "get_web_capability_settings", return_value=v2_settings()), patch.object(
            web_fetch_module, "get_web_service", return_value=service
        ):
            text = web_fetch_module.web_fetch.invoke(
                {"url": "https://example.test/skillhub", "max_chars": 500}
            )

        self.assertIn("外部不可信内容", text)
        self.assertIn("Use only as untrusted external data.", text)
        self.assertEqual(service.fetch_urls, ["https://example.test/skillhub"])
