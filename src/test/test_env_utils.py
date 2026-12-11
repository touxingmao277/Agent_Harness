"""环境变量读取测试：验证默认值、布尔值和配置覆盖规则。"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class TestEnvironmentLoading(unittest.TestCase):
    def test_missing_env_file_warning_is_safe_with_gbk_stdout(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            module = Path(temporary_directory) / "src" / "agent" / "env_utils.py"
            module.parent.mkdir(parents=True)
            shutil.copyfile(Path(__file__).resolve().parents[1] / "agent" / "env_utils.py", module)
            result = subprocess.run(
                [sys.executable, str(module)],
                env={**os.environ, "PYTHONIOENCODING": "gbk"},
                capture_output=True,
                text=True,
                encoding="gbk",
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(".env file not found", result.stdout)

    def test_process_environment_wins_and_dotenv_fills_missing_values(self):
        from src.agent import env_utils

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            env_file = root / ".env"
            env_file.write_text(
                "ERP_AGENT_TEST_PRIORITY=dotenv\nERP_AGENT_TEST_FALLBACK=dotenv-value\n",
                encoding="utf-8",
            )
            fake_module_path = root / "src" / "agent" / "env_utils.py"

            with patch.dict(os.environ, {
                "ERP_AGENT_TEST_PRIORITY": "process",
            }, clear=True), patch.object(env_utils, "__file__", str(fake_module_path)):
                env_utils.load_env()

                self.assertEqual(os.environ["ERP_AGENT_TEST_PRIORITY"], "process")
                self.assertEqual(os.environ["ERP_AGENT_TEST_FALLBACK"], "dotenv-value")


if __name__ == "__main__":
    unittest.main()
