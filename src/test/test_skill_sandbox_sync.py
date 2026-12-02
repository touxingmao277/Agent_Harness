"""Filesystem boundary tests for shared Agent sandbox Skill syncing."""

import tempfile
import unittest
from pathlib import Path

from src.agent.middlewares.skills_sync import SkillsSyncMiddleware
from src.agent.main_agent import iter_builtin_skill_roots


class _FakeSandbox:
    def __init__(self):
        self.writes: dict[str, str | bytes] = {}
        self.removals: list[str] = []

    def write_file(self, path, content):
        self.writes[path] = content

    def rm(self, path):
        self.removals.append(path)


class TestSkillSandboxSync(unittest.TestCase):
    def test_main_agent_only_selects_builtin_skill_roots_for_initial_sandbox_copy(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            skills_dir = Path(temp_dir)
            for name in ("main", "procurement", "active", "staging"):
                (skills_dir / name).mkdir()

            roots = [path.name for path in iter_builtin_skill_roots(skills_dir)]

        self.assertEqual(roots, ["main", "procurement"])

    def test_sync_excludes_staged_and_active_downloaded_skill_directories(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            skills_dir = Path(temp_dir)
            (skills_dir / "procurement").mkdir()
            (skills_dir / "procurement" / "SKILL.md").write_text("builtin", encoding="utf-8")
            (skills_dir / "active" / "downloaded" / "1.0.0").mkdir(parents=True)
            (skills_dir / "active" / "downloaded" / "1.0.0" / "SKILL.md").write_text(
                "untrusted active package", encoding="utf-8"
            )
            (skills_dir / "staging" / "downloaded" / "1.0.0").mkdir(parents=True)
            (skills_dir / "staging" / "downloaded" / "1.0.0" / "SKILL.md").write_text(
                "untrusted staged package", encoding="utf-8"
            )
            sandbox = _FakeSandbox()

            middleware = SkillsSyncMiddleware(skills_dir=skills_dir, sandbox_backend=sandbox)
            middleware.before_agent(state={}, runtime=None)

        self.assertEqual(sandbox.writes, {"/skills/procurement/SKILL.md": "builtin"})

    def test_sync_includes_only_explicitly_authorized_active_execution_package(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            skills_dir = Path(temp_dir)
            approved_dir = skills_dir / "active" / "approved" / "1.0.0"
            approved_dir.mkdir(parents=True)
            (approved_dir / "SKILL.md").write_text("approved manifest", encoding="utf-8")
            unapproved_dir = skills_dir / "active" / "unapproved" / "1.0.0"
            unapproved_dir.mkdir(parents=True)
            (unapproved_dir / "SKILL.md").write_text("unapproved package", encoding="utf-8")
            sandbox = _FakeSandbox()

            middleware = SkillsSyncMiddleware(
                skills_dir=skills_dir,
                sandbox_backend=sandbox,
                approved_execution_skill_paths={str(approved_dir)},
            )
            middleware.before_agent(state={}, runtime=None)

        self.assertEqual(
            sandbox.writes,
            {"/skills/active/approved/1.0.0/SKILL.md": "approved manifest"},
        )


if __name__ == "__main__":
    unittest.main()
