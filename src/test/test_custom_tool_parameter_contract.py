"""Parameter validation tests for custom tools without external side effects."""
import json
import io
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import ToolMessage

from src.agent.tools import chart_generator, document_generator, download_sandbox_file
from src.agent.tools import web_fetch as web_fetch_module
from src.agent.tools import web_search as web_search_module
from src.agent.tools.hitl_tools import check_order_number, parse_supplement_text, request_order_info, validate_order_data


class TestCustomToolParameterContract(unittest.TestCase):
    def test_chart_validates_every_row_and_numeric_values(self):
        with patch.object(chart_generator, "get_sandbox", side_effect=AssertionError("sandbox called")):
            for data in ('[{"label":"A","value":1},{"label":"B"}]', '[{"label":"A","value":"bad"}]'):
                chart_type = "scatter" if '"x"' in data else "pie"
                result = chart_generator.generate_chart.invoke({"chart_type": chart_type, "data": data})
                self.assertIn("Error", result)

    def test_identical_chart_is_reused_within_request(self):
        from src.agent.skills.skill_request_context import begin_request_scope, end_request_scope
        class FakeSandbox:
            def __init__(self): self.render_count = 0
            def execute(self, command, **kwargs):
                if command.startswith("python "): self.render_count += 1
                return SimpleNamespace(exit_code=0, output="OK:/workspace/charts/chart.png")
            def write_file(self, *_args): pass
            def file_exists(self, _path): return True
            def read_file_bytes(self, _path): return b"png"
        sandbox = FakeSandbox()
        token = begin_request_scope()
        try:
            with patch.object(chart_generator, "get_sandbox", return_value=sandbox):
                args = {"chart_type": "bar", "data": '[{"label":"A","value":1}]', "title": "图表"}
                first = chart_generator.generate_chart.invoke({"id": "one", "type": "tool_call", "args": args})
                second = chart_generator.generate_chart.invoke({"id": "two", "type": "tool_call", "args": args})
            self.assertEqual(sandbox.render_count, 1)
            self.assertEqual(first.artifact["sandbox_path"], second.artifact["sandbox_path"])
        finally:
            end_request_scope(token)

    def test_scatter_accepts_categorical_credit_rating_axis(self):
        class FakeSandbox:
            def execute(self, command, **kwargs):
                if command.startswith("python "):
                    script = self.script
                    self.assert_categorical_mapping = "dict.fromkeys(str(value) for value in raw_x)" in script
                return SimpleNamespace(exit_code=0, output="OK:/workspace/charts/chart.png")
            def write_file(self, path, content):
                if path.endswith(".py"): self.script = content
            def file_exists(self, _path): return True
            def read_file_bytes(self, _path): return b"png"
        sandbox = FakeSandbox()
        with patch.object(chart_generator, "get_sandbox", return_value=sandbox):
            result = chart_generator.generate_chart.invoke({
                "chart_type": "scatter",
                "data": '[{"x":"A","y":100},{"x":"B","y":80}]',
                "title": "信用评级与完成率",
                "x_field": "x",
                "y_field": "y",
            })
        self.assertTrue(sandbox.assert_categorical_mapping)
        self.assertNotIn("失败", str(result))
    def test_order_number_check_uses_exact_match_across_pages(self):
        first = unittest.mock.Mock()
        first.json.return_value = {"code": 200, "data": {"records": [{"orderNumber": "PO-1-EXTRA"}], "pages": 2}}
        second = unittest.mock.Mock()
        second.json.return_value = {"code": 200, "data": {"records": [{"orderNumber": "PO-1"}], "pages": 2}}
        with patch("src.agent.tools.hitl_tools.httpx.get", side_effect=[first, second]):
            self.assertTrue(check_order_number("PO-1"))

    def test_order_number_lookup_failure_keeps_form_open(self):
        import httpx
        with patch("src.agent.tools.hitl_tools.check_order_number", side_effect=httpx.ConnectError("offline")), patch(
            "src.agent.tools.hitl_tools.interrupt", side_effect=[
                {"supplement": "订单号 PO-TRY，数量 2，单价 12"},
                RuntimeError("inspect second prompt"),
            ],
        ) as prompt:
            with self.assertRaisesRegex(RuntimeError, "inspect second prompt"):
                request_order_info.invoke({"extracted_data": '{"partId":1}', "missing_fields": "[]"})
        self.assertIn("无法验证订单号", prompt.call_args_list[1].args[0]["validation_error"])
    def test_duplicate_order_number_is_reported_and_other_fields_are_retained(self):
        responses = [
            {"supplement": "订单号 PO-EXISTING，数量 2，单价 12.5"},
            {"supplement": "订单号 PO-UNIQUE"},
        ]
        with patch("src.agent.tools.hitl_tools.check_order_number", side_effect=[True, False]), patch(
            "src.agent.tools.hitl_tools.interrupt", side_effect=responses
        ) as prompt:
            result = request_order_info.invoke({
                "extracted_data": '{"partId":1}', "missing_fields": '["orderNumber","quantity","unitPrice"]',
            })

        second = prompt.call_args_list[1].args[0]
        self.assertIn("订单号已存在", second["validation_error"])
        self.assertEqual(second["missing_fields"], ["orderNumber"])
        self.assertEqual(json.loads(result)["orderDetail"][0]["quantity"], 2)
        self.assertEqual(json.loads(result)["orderNumber"], "PO-UNIQUE")
    def test_order_supplement_merges_flat_fields_into_existing_detail(self):
        data = parse_supplement_text(
            '{"orderNumber":"PO-P006-001","partId":1}',
            {"orderDetail": [{"quantity": 2, "unitPrice": 25.5}]},
        )

        self.assertEqual(data["orderNumber"], "PO-P006-001")
        self.assertEqual(data["orderDetail"][0]["partId"], 1)
        self.assertEqual(validate_order_data(data), [])

    def test_order_supplement_extracts_order_number_from_natural_language(self):
        data = parse_supplement_text(
            "订单号 PO-P006-003，零件ID 1，数量 2，单价 25.50",
            {"orderDetail": [{}]},
        )

        self.assertEqual(data["orderNumber"], "PO-P006-003")
        self.assertEqual(data["orderDetail"][0], {"partId": 1, "quantity": 2, "unitPrice": 25.5})
        self.assertEqual(validate_order_data(data), [])

    def test_order_validation_rejects_non_positive_quantity_and_price(self):
        missing = validate_order_data({
            "orderNumber": "PO-P006-002",
            "orderDetail": [{"partId": 1, "quantity": 0, "unitPrice": -1}],
        })

        self.assertIn("orderDetail[0].quantity", missing)
        self.assertIn("orderDetail[0].unitPrice", missing)

    def test_request_order_info_recomputes_missing_fields_and_accepts_valid_supplement(self):
        with patch(
            "src.agent.tools.hitl_tools.interrupt",
            return_value={"supplement": '{"orderNumber":"PO-P006-004","partId":1}'},
        ) as interrupt_mock:
            result = request_order_info.invoke({
                "extracted_data": json.dumps({"orderDetail": [{"quantity": 2, "unitPrice": 25.5}]}),
                "missing_fields": "[]",
            })

        completed = json.loads(result)
        self.assertEqual(completed["orderNumber"], "PO-P006-004")
        self.assertEqual(completed["orderDetail"][0], {
            "quantity": 2, "unitPrice": 25.5, "partId": 1,
        })
        interrupt_mock.assert_called_once()

    def test_request_order_info_keeps_invalid_values_in_supplement_loop(self):
        invalid_supplement = {"supplement": '{"orderNumber":"PO-P006-005","partId":1,"quantity":0,"unitPrice":-3}'}
        with patch(
            "src.agent.tools.hitl_tools.interrupt",
            side_effect=[invalid_supplement] * 5,
        ) as interrupt_mock:
            result = request_order_info.invoke({
                "extracted_data": json.dumps({"orderDetail": [{}]}),
                "missing_fields": "[]",
            })

        incomplete = json.loads(result)
        self.assertIn("error", incomplete)
        interrupt_mock.assert_called()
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

    def test_document_generation_returns_a_downloadable_artifact(self):
        class FakeSandbox:
            def execute(self, *_args, **_kwargs):
                return SimpleNamespace(exit_code=0, output="OK")
            def write_file(self, path, content):
                self.path = path
                self.content = content
                return "OK"

        with patch.object(document_generator, "get_sandbox", return_value=FakeSandbox()):
            result = document_generator.generate_document.invoke({
                "id": "call-document", "type": "tool_call", "args": {
                    "title": "供应商清单", "content": "| ID | 名称 |", "format": "markdown", "filename": "suppliers",
                },
            })

        self.assertIsInstance(result, ToolMessage)
        self.assertEqual(result.artifact["kind"], "document")
        self.assertEqual(result.artifact["mime_type"], "text/markdown")
        self.assertEqual(result.artifact["sandbox_path"], "/workspace/output/suppliers.md")

    def test_excel_table_report_generates_a_valid_workbook_artifact(self):
        class FakeSandbox:
            def execute(self, *_args, **_kwargs):
                return SimpleNamespace(exit_code=0, output="OK")
            def write_file(self, path, content):
                self.path, self.content = path, content
                return "OK"

        sandbox = FakeSandbox()
        with patch.object(document_generator, "get_sandbox", return_value=sandbox):
            result = document_generator.generate_table_report.invoke({
                "id": "call-excel", "type": "tool_call", "args": {
                    "title": "供应商清单", "headers": '["ID", "名称"]',
                    "rows": '[[1, "Supplier A"]]', "format": "excel",
                },
            })

        self.assertIsInstance(result, ToolMessage)
        self.assertEqual(result.artifact["mime_type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        with zipfile.ZipFile(io.BytesIO(sandbox.content)) as workbook:
            self.assertIn("xl/workbook.xml", workbook.namelist())
            self.assertIn("xl/worksheets/sheet1.xml", workbook.namelist())
            ET.fromstring(workbook.read("xl/workbook.xml"))
            ET.fromstring(workbook.read("xl/worksheets/sheet1.xml"))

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
