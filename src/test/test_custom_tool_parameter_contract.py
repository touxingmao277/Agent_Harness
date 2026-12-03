"""Parameter validation tests for custom tools without external side effects."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import ToolMessage

from src.agent.tools import chart_generator, document_generator, download_sandbox_file
from src.agent.tools import web_fetch as web_fetch_module
from src.agent.tools import web_search as web_search_module
from src.agent.tools.hitl_tools import request_order_info


class TestCustomToolParameterContract(unittest.TestCase):
    def test_chart_success_returns_a_structured_sandbox_artifact(self):
        class FakeSandbox:
            def execute(self, *_args, **_kwargs):
                return SimpleNamespace(exit_code=0, output="OK:/workspace/charts/chart.png")

            def write_file(self, *_args, **_kwargs):
                return "OK"

            def file_exists(self, _path):
                return True

            def read_file_bytes(self, _path):
                return b"\x89PNG\r\n\x1a\nchart"

        with patch.object(chart_generator, "get_sandbox", return_value=FakeSandbox()):
            result = chart_generator.generate_chart.invoke({
                "id": "call-chart",
                "type": "tool_call",
                "args": {
                    "chart_type": "bar",
                    "data": '[{"label":"A","value":1}]',
                    "title": "库存图",
                },
            })

        self.assertIsInstance(result, ToolMessage)
        self.assertNotIn("/workspace", str(result.content))
        self.assertEqual(result.artifact["kind"], "image")
        self.assertEqual(result.artifact["mime_type"], "image/png")
        self.assertTrue(result.artifact["sandbox_path"].startswith("/workspace/charts/"))

    def test_chart_rejects_invalid_payload_before_accessing_sandbox(self):
        with patch.object(chart_generator, "get_sandbox", side_effect=AssertionError("sandbox called")):
            invalid_type = chart_generator.generate_chart.invoke({
                "chart_type": "unknown", "data": "[]",
            })
            invalid_json = chart_generator.generate_chart.invoke({
                "chart_type": "bar", "data": "not-json",
            })
            empty_rows = chart_generator.generate_chart.invoke({
                "chart_type": "bar", "data": "[]",
            })
            missing_fields = chart_generator.generate_chart.invoke({
                "chart_type": "bar", "data": '[{"other": 1}]',
            })

        self.assertIn("不支持", invalid_type)
        self.assertIn("格式错误", invalid_json)
        self.assertIn("非空", empty_rows)
        self.assertIn("field", missing_fields.lower())

    def test_web_search_rejects_blank_query_without_network_call(self):
        with patch.object(web_search_module, "get_env", return_value="test-key"), patch.object(
            web_search_module.httpx, "post", side_effect=AssertionError("network called")
        ):
            result = web_search_module.web_search.invoke({"query": "   "})

        self.assertIn("query", result.lower())

    def test_web_fetch_rejects_non_http_url_and_invalid_limit_without_network_call(self):
        with patch.object(web_fetch_module.httpx, "get", side_effect=AssertionError("network called")):
            invalid_scheme = web_fetch_module.web_fetch.invoke({"url": "file:///etc/passwd"})
            invalid_limit = web_fetch_module.web_fetch.invoke({
                "url": "https://example.test", "max_chars": 0,
            })

        self.assertIn("absolute HTTP or HTTPS", invalid_scheme)
        self.assertIn("max_chars", invalid_limit)

    def test_install_skill_rejects_non_http_url_before_sandbox_access(self):
        with patch("src.agent.backends.sandbox_holder.get_sandbox", side_effect=AssertionError("sandbox called")):
            result = web_fetch_module.install_skill.invoke({"url": "file:///tmp/skill.zip"})

        self.assertIn("absolute HTTP or HTTPS", result)

    def test_install_skill_routes_cli_bootstrap_before_network_or_sandbox_access(self):
        with patch.object(web_fetch_module.httpx, "get", side_effect=AssertionError("network called")), patch(
            "src.agent.backends.sandbox_holder.get_sandbox", side_effect=AssertionError("sandbox called")
        ):
            result = web_fetch_module.install_skill.invoke(
                {"url": "https://skillhub.cn/install/skillhub.md"}
            )

        self.assertIn("CLI", result)

    def test_install_skill_delegates_standard_packages_to_disabled_staging_flow(self):
        with patch.object(
            web_fetch_module,
            "_stage_local_skill_compat",
            return_value="Skill 包已下载并暂存，尚未启用；请在预检后明确确认启用。",
        ) as stage:
            result = web_fetch_module.install_skill.invoke(
                {"url": "https://example.test/controlled-skill.zip", "skill_name": "controlled-skill"}
            )

        stage.assert_called_once_with(
            "https://example.test/controlled-skill.zip", "controlled-skill"
        )
        self.assertIn("尚未启用", result)
        self.assertNotIn("安装成功", result)

    def test_request_order_info_rejects_malformed_payload_without_interrupt(self):
        with patch("src.agent.tools.hitl_tools.interrupt", side_effect=AssertionError("interrupted")):
            bad_data = request_order_info.invoke({
                "extracted_data": "[]", "missing_fields": "[\"partId\"]",
            })
            bad_fields = request_order_info.invoke({
                "extracted_data": "{}", "missing_fields": "{\"field\":true}",
            })

        self.assertIn("extracted_data", bad_data)
        self.assertIn("missing_fields", bad_fields)

    def test_request_order_info_accepts_one_extra_json_encoding(self):
        result = request_order_info.invoke({
            "extracted_data": json.dumps(json.dumps({
                "orderNumber": "PO-MANUAL-001",
                "orderDetail": [{"partId": 1, "quantity": 2, "unitPrice": 12.5}],
            })),
            "missing_fields": "[]",
        })

        self.assertEqual(json.loads(result)["orderNumber"], "PO-MANUAL-001")

    def test_document_rejects_empty_required_fields_and_unsafe_filename(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(document_generator, "LOCAL_DOWNLOAD_DIR", Path(temp_dir)):
                empty = document_generator.generate_document.invoke({"title": " ", "content": "body"})
                unsafe = document_generator.generate_document.invoke({
                    "title": "Report", "content": "body", "filename": "../outside",
                })

                self.assertNotIn("http://localhost:8000", empty)
                self.assertIn("filename", unsafe)
                self.assertEqual(list(Path(temp_dir).rglob("*")), [])

    def test_table_report_rejects_malformed_rows_and_column_count_mismatch(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(document_generator, "LOCAL_DOWNLOAD_DIR", Path(temp_dir)):
                malformed = document_generator.generate_table_report.invoke({
                    "title": "Report", "headers": "{bad", "rows": "[]",
                })
                mismatch = document_generator.generate_table_report.invoke({
                    "title": "Report", "headers": '["A", "B"]', "rows": '[[1]]',
                })
                unsupported = document_generator.generate_table_report.invoke({
                    "title": "Report", "headers": '["A"]', "rows": '[[1]]', "format": "pdf",
                })

                self.assertNotIn("http://localhost:8000", malformed)
                self.assertNotIn("http://localhost:8000", mismatch)
                self.assertNotIn("http://localhost:8000", unsupported)
                self.assertEqual(list(Path(temp_dir).rglob("*")), [])

    def test_download_rejects_path_traversal_before_creating_files_or_connecting_docker(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(download_sandbox_file, "DOWNLOAD_DIR", Path(temp_dir)), patch.object(
                download_sandbox_file, "_get_docker_container", side_effect=AssertionError("docker called")
            ):
                result = download_sandbox_file.download_sandbox_file.invoke({
                    "remote_path": "/workspace/../../secret.txt", "filename": "..\\..\\outside.txt",
                })

            self.assertIn("Error:", result)
            self.assertEqual(list(Path(temp_dir).rglob("*")), [])

    def test_list_files_rejects_shell_metacharacters_before_connecting_docker(self):
        with patch.object(
            download_sandbox_file, "_get_docker_container", side_effect=AssertionError("docker called")
        ):
            result = download_sandbox_file.list_sandbox_files.invoke({
                "path": "/workspace'; whoami; '"
            })

        self.assertIn("Error:", result)


if __name__ == "__main__":
    unittest.main()
