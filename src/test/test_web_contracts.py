"""Contract tests for the structured Web capability layer."""

import unittest

from pydantic import ValidationError

from src.agent.web.contracts import (
    EvidenceBundle,
    FetchResponse,
    SearchRequest,
    SearchResponse,
    SourceRecord,
)


class TestWebContracts(unittest.TestCase):
    def test_source_record_rejects_file_url(self):
        with self.assertRaises(ValidationError):
            SourceRecord(
                id="s1",
                title="bad",
                url="file:///etc/passwd",
                source_kind="unknown",
                provider="fake_search",
            )

    def test_search_request_rejects_blank_query(self):
        with self.assertRaises(ValidationError):
            SearchRequest(query="   ")

    def test_search_request_rejects_unknown_intent_and_normalizes_domains(self):
        with self.assertRaises(ValidationError):
            SearchRequest(query="DeepSeek", intent="unverified")

        request = SearchRequest(
            query="DeepSeek",
            intent="latest",
            preferred_domains=[" deepseek.com ", "api-docs.deepseek.com", "deepseek.com"],
        )

        self.assertEqual(request.intent, "latest")
        self.assertEqual(request.preferred_domains, ["deepseek.com", "api-docs.deepseek.com"])

    def test_empty_search_response_is_a_valid_non_error(self):
        response = SearchResponse(
            provider="fake_search",
            status="no_results",
            results=[],
        )

        self.assertEqual(response.results, [])
        self.assertEqual(response.status, "no_results")

    def test_evidence_bundle_preserves_limitations_without_sources(self):
        bundle = EvidenceBundle(
            query="missing package",
            provider="fake_search",
            sources=[],
            fetches=[],
            limitations=["cannot_confirm_existence"],
        )

        self.assertEqual(bundle.limitations, ["cannot_confirm_existence"])
        self.assertEqual(bundle.sources, [])

    def test_fetch_response_marks_content_as_external_untrusted(self):
        response = FetchResponse(
            url="https://example.test/readme",
            status="success",
            content="External content",
        )

        self.assertEqual(response.content_trust, "external_untrusted")

    def test_source_record_keeps_crawl_time_separate_from_publication_time(self):
        crawl_time = "2026-11-11T00:00:00+00:00"
        source = SourceRecord(
            id="s1",
            title="DeepSeek API Docs",
            url="https://api-docs.deepseek.com/",
            source_kind="unknown",
            provider="bocha_web_search",
            last_crawled_at=crawl_time,
        )

        self.assertIsNone(source.published_at)
        self.assertEqual(source.last_crawled_at.isoformat(), crawl_time)
