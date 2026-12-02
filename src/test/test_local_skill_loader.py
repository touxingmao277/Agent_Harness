"""Tests for controlled, on-demand loading of active local Skill content."""

import hashlib
import tempfile
import unittest
from pathlib import Path

from src.agent.skills.contracts import SkillRecord, SkillStatus
from src.agent.skills.local_skill_loader import load_active_skill_content
from src.agent.skills.local_skill_loader import load_active_skill_resource


def _directory_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            relative = path.relative_to(root).as_posix().encode("utf-8")
            content = path.read_bytes()
            digest.update(len(relative).to_bytes(4, "big"))
            digest.update(relative)
            digest.update(len(content).to_bytes(8, "big"))
            digest.update(content)
    return digest.hexdigest()


class TestLocalSkillLoader(unittest.TestCase):
    def _record(self, manifest: Path, *, content_hash: str, **overrides) -> SkillRecord:
        values = {
            "skill_id": "writing-guide",
            "version": "1.0.0",
            "source_url": "https://example.test/writing-guide.zip",
            "content_hash": content_hash,
            "status": SkillStatus.ACTIVE,
            "storage_path": str(manifest),
            "capability_profile": "instruction_only_v1",
            "load_ready": True,
        }
        values.update(overrides)
        return SkillRecord(**values)

    def test_loads_only_an_active_hash_matched_instruction_skill_in_fixed_boundary(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            active_root = Path(temp_dir) / "active"
            skill_dir = active_root / "writing-guide" / "1.0.0"
            skill_dir.mkdir(parents=True)
            manifest = skill_dir / "SKILL.md"
            manifest.write_text("---\nname: writing-guide\n---\n# Guide\nDo careful work.", encoding="utf-8")
            record = self._record(manifest, content_hash=_directory_hash(skill_dir))

            loaded = load_active_skill_content(record, active_root=active_root)

        self.assertIn('<skill_content skill_id="writing-guide" version="1.0.0">', loaded.content)
        self.assertIn("Do careful work.", loaded.content)
        self.assertIn("</skill_content>", loaded.content)

    def test_rejects_inactive_or_tampered_skill_before_returning_content(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            active_root = Path(temp_dir) / "active"
            skill_dir = active_root / "writing-guide" / "1.0.0"
            skill_dir.mkdir(parents=True)
            manifest = skill_dir / "SKILL.md"
            manifest.write_text("---\nname: writing-guide\n---\n# Guide", encoding="utf-8")
            record = self._record(manifest, content_hash="0" * 64)

            with self.assertRaisesRegex(ValueError, "skill_content_hash_mismatch"):
                load_active_skill_content(record, active_root=active_root)

    def test_loads_only_relative_resource_from_same_active_skill_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            active_root = Path(temp_dir) / "active"
            skill_dir = active_root / "writing-guide" / "1.0.0"
            skill_dir.mkdir(parents=True)
            (skill_dir / "references").mkdir()
            (skill_dir / "references" / "style.md").write_text("Use plain language.", encoding="utf-8")
            manifest = skill_dir / "SKILL.md"
            manifest.write_text("---\nname: writing-guide\n---\n# Guide", encoding="utf-8")
            record = self._record(manifest, content_hash=_directory_hash(skill_dir))

            loaded = load_active_skill_resource(record, active_root=active_root, relative_path="references/style.md")

            self.assertEqual(loaded, "Use plain language.")
            with self.assertRaisesRegex(ValueError, "skill_resource_path_invalid"):
                load_active_skill_resource(record, active_root=active_root, relative_path="../SKILL.md")


if __name__ == "__main__":
    unittest.main()
