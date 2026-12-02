"""Contracts for executing only explicitly supported local Skill packages."""

import json
import unittest


class TestLocalSkillExecutionContracts(unittest.TestCase):
    @staticmethod
    def _skill_markdown(execution: dict | None = None) -> str:
        manifest = {
            "name": "multi-search",
            "version": "1.0.0",
            "description": "Return public web search results.",
        }
        if execution is not None:
            manifest["erp_agent"] = execution
        lines = ["---"]
        for key, value in manifest.items():
            if isinstance(value, dict):
                lines.append(f"{key}:")
                for nested_key, nested_value in value.items():
                    rendered = json.dumps(nested_value) if isinstance(nested_value, list) else str(nested_value)
                    lines.append(f"  {nested_key}: {rendered}")
            else:
                lines.append(f"{key}: {json.dumps(value)}")
        return "\n".join([*lines, "---", "# Multi search"]) + "\n"

    @staticmethod
    def _execution(**overrides: object) -> dict:
        execution: dict[str, object] = {
            "kind": "local_executable",
            "protocol": "json_v1",
            "runtime": "python_stdlib",
            "entrypoint": "scripts/multi_search.py",
            "input_schema": "local_web_search_request_v1",
            "output_schema": "local_web_search_results_v1",
            "timeout_seconds": 30,
            "max_output_bytes": 200_000,
            "network_policy": "public_web_v1",
            "dependencies": [],
        }
        execution.update(overrides)
        return execution

    def test_manifest_requires_supported_execution_block(self):
        from src.agent.skills.execution_contracts import parse_execution_manifest

        with self.assertRaisesRegex(ValueError, "execution_manifest_missing"):
            parse_execution_manifest(self._skill_markdown())

    def test_manifest_rejects_dependencies_and_entrypoint_escape(self):
        from src.agent.skills.execution_contracts import parse_execution_manifest

        with self.assertRaisesRegex(ValueError, "dependencies_unsupported"):
            parse_execution_manifest(
                self._skill_markdown(self._execution(dependencies=["requests"])),
            )
        with self.assertRaisesRegex(ValueError, "invalid_entrypoint"):
            parse_execution_manifest(
                self._skill_markdown(self._execution(entrypoint="../outside.py")),
            )

    def test_manifest_rejects_unknown_fields_and_unsafe_limits(self):
        from src.agent.skills.execution_contracts import parse_execution_manifest

        with self.assertRaisesRegex(ValueError, "execution_manifest_invalid"):
            parse_execution_manifest(
                self._skill_markdown(self._execution(command="python anything.py")),
            )
        with self.assertRaisesRegex(ValueError, "execution_manifest_invalid"):
            parse_execution_manifest(
                self._skill_markdown(self._execution(timeout_seconds=61)),
            )

    def test_input_accepts_only_bounded_query(self):
        from src.agent.skills.execution_contracts import (
            parse_execution_manifest,
            validate_local_skill_input,
        )

        manifest = parse_execution_manifest(self._skill_markdown(self._execution()))
        request = validate_local_skill_input(manifest, {"query": "  轴承  "})

        self.assertEqual(request.query, "轴承")
        with self.assertRaises(ValueError):
            validate_local_skill_input(manifest, {"query": "轴承", "command": "whoami"})
        with self.assertRaises(ValueError):
            validate_local_skill_input(manifest, {"query": " "})

    def test_output_requires_a_single_bounded_json_document(self):
        from src.agent.skills.execution_contracts import (
            parse_execution_manifest,
            validate_local_skill_output,
        )

        manifest = parse_execution_manifest(self._skill_markdown(self._execution()))
        output = validate_local_skill_output(
            manifest,
            b'{"results":[{"title":"Official","url":"https://example.com/search","snippet":"Result"}],"warnings":[]}',
        )

        self.assertEqual(output.results[0].url, "https://example.com/search")
        self.assertEqual(output.warnings, [])
        with self.assertRaises(ValueError):
            validate_local_skill_output(manifest, b'log line\n{"results":[],"warnings":[]}')
        with self.assertRaises(ValueError):
            validate_local_skill_output(
                manifest,
                b'{"results":[{"title":"Bad","url":"file:///etc/passwd","snippet":"x"}],"warnings":[]}',
            )

    def test_output_accepts_empty_results_without_claiming_evidence(self):
        from src.agent.skills.execution_contracts import (
            parse_execution_manifest,
            validate_local_skill_output,
        )

        manifest = parse_execution_manifest(self._skill_markdown(self._execution()))
        output = validate_local_skill_output(manifest, b'{"results":[],"warnings":[]}')

        self.assertEqual(output.results, [])

