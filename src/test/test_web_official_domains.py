"""Tests for official-domain configuration and hostname matching."""

import unittest

from src.agent.web.official_domains import is_official_domain, normalize_official_domains


class TestOfficialDomains(unittest.TestCase):
    def test_normalizes_and_deduplicates_valid_hostnames(self):
        domains = normalize_official_domains(
            " DeepSeek.COM,api-docs.deepseek.com.,deepseek.com,invalid host "
        )

        self.assertEqual(domains, ("deepseek.com", "api-docs.deepseek.com"))

    def test_matching_uses_dot_boundary_not_plain_suffix(self):
        domains = normalize_official_domains("deepseek.com")

        self.assertTrue(is_official_domain("deepseek.com", domains))
        self.assertTrue(is_official_domain("api-docs.deepseek.com", domains))
        self.assertFalse(is_official_domain("fake-deepseek.com", domains))
        self.assertFalse(is_official_domain("deepseek.com.attacker.test", domains))

