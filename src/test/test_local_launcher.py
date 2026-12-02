"""Windows local-development launcher regression tests."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
POWER_SHELL = shutil.which("pwsh") or shutil.which("powershell")


@unittest.skipUnless(POWER_SHELL, "requires PowerShell")
class TestLocalLauncher(unittest.TestCase):
    def test_cleanup_missing_process_preserves_the_original_launcher_failure(self) -> None:
        completed = subprocess.run(
            [
                POWER_SHELL,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                (
                    "$ErrorActionPreference = 'Stop'; "
                    "Import-Module ./scripts/local-launcher.psm1 -Force; "
                    "try { "
                    "  try { throw 'original launcher failure' } "
                    "  catch { Stop-StartedProcessTree -Pid 2147483647; throw } "
                    "} catch { "
                    "  Write-Output ('CAUGHT:' + $_.Exception.Message) "
                    "}"
                ),
            ],
            cwd=PROJECT_ROOT,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("CAUGHT:original launcher failure", completed.stdout)

    def test_launcher_uses_non_masking_cleanup_helper(self) -> None:
        launcher = (PROJECT_ROOT / "scripts" / "start-local.ps1").read_text(encoding="utf-8")

        self.assertIn("Import-Module", launcher)
        self.assertIn("local-launcher.psm1", launcher)
        self.assertIn("Stop-StartedProcessTree -Pid $record.pid", launcher)

    def test_launcher_reports_an_exited_child_process_with_its_log_path(self) -> None:
        launcher = (PROJECT_ROOT / "scripts" / "start-local.ps1").read_text(encoding="utf-8")

        self.assertIn("process exited before becoming ready", launcher)
        self.assertIn("Check $Stderr", launcher)
        self.assertIn("Wait-ForService $service $record.pid $record.stderr", launcher)

    def test_mcp_process_forces_utf8_output_for_redirected_logs(self) -> None:
        launcher = (PROJECT_ROOT / "scripts" / "start-local.ps1").read_text(encoding="utf-8")

        self.assertIn('PYTHONUTF8 = "1"', launcher)

    def test_check_only_reports_all_services_without_writing_runtime_state(self) -> None:
        with tempfile.TemporaryDirectory(prefix="erp-launcher-test-") as data_root:
            state_file = Path(data_root) / "local-dev-state.json"
            completed = subprocess.run(
                [
                POWER_SHELL,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(PROJECT_ROOT / "scripts" / "start-local.ps1"),
                "-CheckOnly",
                "-ErpPort",
                "18081",
                "-McpPort",
                "19000",
                "-ApiPort",
                "18000",
                "-FrontendPort",
                "13000",
                "-DataRoot",
                data_root,
                ],
                cwd=PROJECT_ROOT,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                check=False,
            )
            self.assertFalse(state_file.exists())

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("CHECK ONLY", completed.stdout)
        self.assertIn("ERP", completed.stdout)
        self.assertIn("MCP", completed.stdout)
        self.assertIn("API", completed.stdout)
        self.assertIn("Frontend", completed.stdout)

    def test_stop_without_launcher_state_is_a_safe_noop(self) -> None:
        with tempfile.TemporaryDirectory(prefix="erp-launcher-test-") as data_root:
            state_file = Path(data_root) / "local-dev-state.json"
            completed = subprocess.run(
                [
                POWER_SHELL,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(PROJECT_ROOT / "scripts" / "stop-local.ps1"),
                "-DataRoot",
                data_root,
                ],
                cwd=PROJECT_ROOT,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                check=False,
            )
            self.assertFalse(state_file.exists())

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("No launcher state found", completed.stdout)

    def test_topology_management_is_explicit_and_never_enables_execution(self) -> None:
        launcher = (PROJECT_ROOT / "scripts" / "start-local.ps1").read_text(encoding="utf-8")
        manager = (PROJECT_ROOT / "scripts" / "manage-local-skill-topology.ps1").read_text(encoding="utf-8")

        self.assertIn("[switch]$WithLocalSkillTopology", launcher)
        self.assertIn("manage-local-skill-topology.ps1", launcher)
        self.assertNotIn("LOCAL_SKILL_EXECUTION_ENABLED = \"true\"", launcher)
        self.assertIn("[ValidateSet(\"Start\", \"Status\", \"Stop\", \"Reset\")]", manager)
        self.assertIn("[switch]$VerifyPublicEgress", manager)
        self.assertIn("src.agent.skills.topology", manager)

    def test_launcher_reports_localhost_frontend_entrypoint(self) -> None:
        launcher = (PROJECT_ROOT / "scripts" / "start-local.ps1").read_text(encoding="utf-8")

        self.assertIn('Ready: http://localhost:$FrontendPort', launcher)
        self.assertNotIn('Ready: http://127.0.0.1:$FrontendPort', launcher)

    def test_api_launcher_uses_readiness_and_single_worker(self) -> None:
        launcher = (PROJECT_ROOT / "scripts" / "start-local.ps1").read_text(encoding="utf-8")

        self.assertIn('HealthUrl = "http://127.0.0.1:$ApiPort/health/ready"', launcher)
        self.assertIn('"--workers", "1"', launcher)
        self.assertIn('ERP_BASE_URL = "http://127.0.0.1:$ErpPort"; MCP_SERVER_URL = "http://127.0.0.1:$McpPort"', launcher)


if __name__ == "__main__":
    unittest.main()
