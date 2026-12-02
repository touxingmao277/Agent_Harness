"""Pure in-memory package validation tests for untrusted Skill archives."""

import io
import unittest
import zipfile

from src.agent.skills.package_validator import validate_package_bytes


def zip_bytes(entries: dict[str, bytes]) -> bytes:
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        for path, content in entries.items():
            archive.writestr(path, content)
    return payload.getvalue()


class TestSkillPackageValidator(unittest.TestCase):
    def test_path_traversal_archive_is_rejected_before_sandbox_write(self):
        result = validate_package_bytes(
            zip_bytes({"../outside.txt": b"bad", "SKILL.md": b"---\nname: demo\n---\n"}),
            source_url="https://example.test/bad.zip",
        )

        self.assertFalse(result.valid)
        self.assertEqual(result.error_code, "SKILL_MANIFEST_INVALID")

    def test_valid_archive_reads_manifest_and_dependencies_without_execution(self):
        result = validate_package_bytes(
            zip_bytes(
                {
                    "demo/SKILL.md": b"---\nname: demo\nversion: '1.0.0'\ndescription: Demo\n---\nRead data only.",
                    "demo/requirements.txt": b"httpx==0.28.0\n# comment\n",
                    "demo/tool.py": b"print('not executed')\n",
                }
            ),
            source_url="https://example.test/demo.zip",
        )

        self.assertTrue(result.valid)
        self.assertEqual(result.manifest["name"], "demo")
        self.assertEqual(result.dependencies, ["httpx==0.28.0"])
        self.assertIn("SKILL.md", result.files)

    def test_valid_archive_preserves_declared_license_as_metadata(self):
        result = validate_package_bytes(
            zip_bytes({
                "demo/SKILL.md": b"---\nname: demo\nlicense: MIT\n---\nRead data only.",
            }),
            source_url="https://example.test/demo.zip",
        )

        self.assertTrue(result.valid)
        self.assertEqual(result.license, "MIT")

    def test_single_skill_markdown_requires_valid_frontmatter(self):
        result = validate_package_bytes(
            b"No manifest header",
            source_url="https://example.test/SKILL.md",
        )

        self.assertFalse(result.valid)
        self.assertEqual(result.error_code, "SKILL_MANIFEST_INVALID")
