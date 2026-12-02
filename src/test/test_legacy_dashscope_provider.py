"""Legacy DashScope provider must not fabricate structured citations."""

import unittest

from src.agent.web.contracts import SearchRequest
from src.agent.web.providers.legacy_dashscope import LegacyDashScopeSearchProvider


class FakeResponse:
    status_code = 200

    @staticmethod
    def json():
        return {"choices": [{"message": {"content": "A model-written summary without URLs."}}]}


class FakeClient:
    async def post(self, *_args, **_kwargs):
        return FakeResponse()


class TestLegacyDashScopeSearchProvider(unittest.IsolatedAsyncioTestCase):
    async def test_unstructured_response_is_not_converted_to_source_records(self):
        provider = LegacyDashScopeSearchProvider(api_key="test-key", client=FakeClient())

        response = await provider.search(SearchRequest(query="skillhub"))

        self.assertEqual(response.results, [])
        self.assertEqual(response.status, "unavailable")
        self.assertIn("legacy_unstructured_response", response.warnings)

    async def test_missing_api_key_is_controlled_unavailable_response(self):
        provider = LegacyDashScopeSearchProvider(api_key="")

        response = await provider.search(SearchRequest(query="skillhub"))

        self.assertEqual(response.status, "unavailable")
        self.assertEqual(response.error_code, "missing_api_key")
