"""Request classification tests for the controlled Skill workflow."""

import unittest

from src.agent.skills.contracts import SkillRequestType
from src.agent.skills.router import SkillRequestRouter


class TestSkillRequestRouter(unittest.TestCase):
    def setUp(self):
        self.router = SkillRequestRouter()

    def test_skillhub_markdown_is_cli_bootstrap_not_package(self):
        result = self.router.classify(url="https://skillhub.cn/install/skillhub.md")

        self.assertIs(result, SkillRequestType.CLI_BOOTSTRAP)

    def test_shell_installer_is_cli_bootstrap_not_package(self):
        result = self.router.classify(url="https://example.test/install.sh")

        self.assertIs(result, SkillRequestType.CLI_BOOTSTRAP)

    def test_skillhub_catalog_page_is_catalog_skill(self):
        result = self.router.classify(url="https://skillhub.cn/skills/web-search")

        self.assertIs(result, SkillRequestType.CATALOG_SKILL)

    def test_archive_and_skill_manifest_are_package_skills(self):
        self.assertIs(
            self.router.classify(url="https://example.test/web-search.zip"),
            SkillRequestType.PACKAGE_SKILL,
        )
        self.assertIs(
            self.router.classify(url="https://example.test/SKILL.md"),
            SkillRequestType.PACKAGE_SKILL,
        )
