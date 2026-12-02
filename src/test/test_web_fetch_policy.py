"""Security policy tests for guarded Web fetches."""

import unittest

from src.agent.web.fetch_policy import FetchPolicy, WebFetchBlockedError


class TestFetchPolicy(unittest.TestCase):
    @staticmethod
    def public_resolver(hostname: str) -> list[str]:
        if hostname == "public.example":
            return ["8.8.8.8"]
        if hostname == "private.example":
            return ["10.0.0.4"]
        raise OSError("unknown host")

    def setUp(self):
        self.policy = FetchPolicy(resolver=self.public_resolver)

    def test_policy_blocks_internal_targets(self):
        for url in (
            "http://127.0.0.1:8000/api/chat",
            "http://localhost:9000/sse",
            "http://service.local/private",
            "http://10.0.0.4/private",
            "http://169.254.169.254/latest/meta-data",
            "file:///etc/passwd",
        ):
            with self.subTest(url=url), self.assertRaises(WebFetchBlockedError):
                self.policy.validate_url(url)

    def test_policy_blocks_user_info_in_url(self):
        with self.assertRaises(WebFetchBlockedError):
            self.policy.validate_url("https://user:pass@public.example/private")

    def test_policy_allows_public_url_after_dns_validation(self):
        result = self.policy.validate_url("https://public.example/readme")

        self.assertEqual(result.hostname, "public.example")
        self.assertEqual(result.resolved_ips, ("8.8.8.8",))

    def test_policy_blocks_private_dns_answer(self):
        with self.assertRaises(WebFetchBlockedError):
            self.policy.validate_url("https://private.example/readme")
