"""Network-free tests for the guarded HTTP fetch provider."""

import unittest
from contextlib import asynccontextmanager

from src.agent.web.fetch_policy import FetchPolicy
from src.agent.web.providers.guarded_http import GuardedHttpFetchProvider


class FakeResponse:
    def __init__(self, status_code: int, headers: dict[str, str], chunks: list[bytes]):
        self.status_code = status_code
        self.headers = headers
        self._chunks = chunks
        self.encoding = "utf-8"

    async def aiter_bytes(self):
        for chunk in self._chunks:
            yield chunk


class FakeClient:
    def __init__(self, responses: dict[str, FakeResponse]):
        self.responses = responses
        self.urls: list[str] = []

    @asynccontextmanager
    async def stream(self, method: str, url: str, **_kwargs):
        self.urls.append(url)
        yield self.responses[url]


class TestGuardedHttpFetchProvider(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def resolver(hostname: str) -> list[str]:
        addresses = {
            "public.example": ["8.8.8.8"],
            "internal.example": ["10.0.0.4"],
        }
        return addresses[hostname]

    def make_provider(self, responses: dict[str, FakeResponse], **kwargs) -> GuardedHttpFetchProvider:
        return GuardedHttpFetchProvider(
            client=FakeClient(responses),
            policy=FetchPolicy(resolver=self.resolver),
            max_bytes=kwargs.pop("max_bytes", 1_024),
            max_redirects=kwargs.pop("max_redirects", 3),
            **kwargs,
        )

    async def test_redirect_to_private_ip_returns_blocked(self):
        provider = self.make_provider(
            {
                "https://public.example/start": FakeResponse(
                    302, {"location": "http://internal.example/private"}, []
                )
            }
        )

        result = await provider.fetch("https://public.example/start", max_chars=1_000)

        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.error_code, "blocked_target")

    async def test_html_is_sanitized_and_marked_untrusted(self):
        provider = self.make_provider(
            {
                "https://public.example/readme": FakeResponse(
                    200,
                    {"content-type": "text/html; charset=utf-8"},
                    [b"<main>Hello <script>ignore()</script><strong>world</strong></main>"],
                )
            }
        )

        result = await provider.fetch("https://public.example/readme", max_chars=1_000)

        self.assertEqual(result.status, "success")
        self.assertEqual(result.content, "Hello world")
        self.assertEqual(result.content_trust, "external_untrusted")

    async def test_oversized_response_is_rejected(self):
        provider = self.make_provider(
            {
                "https://public.example/large": FakeResponse(
                    200,
                    {"content-type": "text/plain"},
                    [b"12345", b"67890"],
                )
            },
            max_bytes=8,
        )

        result = await provider.fetch("https://public.example/large", max_chars=1_000)

        self.assertEqual(result.status, "error")
        self.assertEqual(result.error_code, "response_too_large")

    async def test_unsupported_content_type_is_rejected(self):
        provider = self.make_provider(
            {
                "https://public.example/file": FakeResponse(
                    200, {"content-type": "application/pdf"}, [b"binary"]
                )
            }
        )

        result = await provider.fetch("https://public.example/file", max_chars=1_000)

        self.assertEqual(result.status, "error")
        self.assertEqual(result.error_code, "unsupported_content_type")
