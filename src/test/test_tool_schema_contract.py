"""Schema-level contracts for MCP, custom and framework tools."""
import unittest
import json
from pathlib import Path

from fastmcp import Client, FastMCP
from langchain.agents.middleware import TodoListMiddleware

from src.agent.tools.chart_generator import generate_chart
from src.agent.tools.document_generator import generate_document, generate_table_report
from src.agent.tools.download_sandbox_file import download_sandbox_file, list_sandbox_files
from src.agent.tools.hitl_tools import request_order_info
from src.agent.tools.local_skill import (
    activate_local_skill,
    load_local_skill,
    load_local_skill_resource,
    run_local_skill,
    stage_local_skill,
)
from src.agent.tools.skillhub import run_skillhub_skill
from src.agent.tools.web_fetch import install_skill, web_fetch
from src.agent.tools.web_search import web_search
from src.mcp_server.tools.inventory_tools import register_inventory_tools
from src.mcp_server.tools.order_tools import register_order_tools
from src.mcp_server.tools.parts_tools import register_parts_tools
from src.mcp_server.tools.suppliers_tools import register_supplier_tools


MCP_TOOL_NAMES = {
    "supplier_query", "supplier_page", "supplier_get", "supplier_create",
    "supplier_update_status", "part_query", "part_search", "part_by_supplier",
    "part_page", "part_create", "order_create", "order_update", "order_page",
    "order_get", "order_search_details", "order_statistics", "order_update_status",
    "inventory_warning", "inventory_page", "inventory_check", "inventory_inbound",
    "inventory_outbound", "inventory_get",
}

CUSTOM_TOOLS = [
    generate_chart, web_search, web_fetch, install_skill, run_skillhub_skill, stage_local_skill,
    activate_local_skill, request_order_info,
    load_local_skill, load_local_skill_resource,
    run_local_skill,
    download_sandbox_file, list_sandbox_files, generate_document, generate_table_report,
]


async def load_mcp_tool_schemas():
    server = FastMCP("parameter-contract")
    register_supplier_tools(server)
    register_parts_tools(server)
    register_order_tools(server)
    register_inventory_tools(server)
    async with Client(server) as client:
        return {tool.name: tool.inputSchema for tool in await client.list_tools()}


def schema_summary(schema):
    def field_type(definition):
        if "type" in definition:
            return definition["type"]
        return next(
            (
                option["type"]
                for option in definition.get("anyOf", [])
                if option.get("type") != "null"
            ),
            "unknown",
        )

    return {
        "properties": {
            name: field_type(definition)
            for name, definition in sorted(schema.get("properties", {}).items())
        },
        "required": sorted(schema.get("required", [])),
    }


class TestToolSchemaContract(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_tool_inventory_and_required_arguments_are_stable(self):
        schemas = await load_mcp_tool_schemas()
        actual = {name: schema_summary(schema) for name, schema in schemas.items()}
        snapshot = json.loads(
            (Path(__file__).parent / "fixtures" / "tool_schema_snapshot.json").read_text(
                encoding="utf-8"
            )
        )

        self.assertEqual(set(actual), MCP_TOOL_NAMES)
        self.assertEqual(actual, snapshot["mcp"])

    def test_custom_tool_inventory_and_required_arguments_are_stable(self):
        self.assertEqual(len(CUSTOM_TOOLS), 15)
        tool_map = {tool.name: tool for tool in CUSTOM_TOOLS}
        self.assertEqual(
            set(tool_map),
            {
                "generate_chart", "web_search", "web_fetch", "install_skill", "run_skillhub_skill",
                "stage_local_skill", "activate_local_skill",
                "load_local_skill", "load_local_skill_resource",
                "run_local_skill",
                "request_order_info", "download_sandbox_file", "list_sandbox_files",
                "generate_document", "generate_table_report",
            },
        )
        custom = {
            name: schema_summary(tool.args_schema.model_json_schema())
            for name, tool in sorted(tool_map.items())
        }
        snapshot = json.loads(
            (Path(__file__).parent / "fixtures" / "tool_schema_snapshot.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(custom, snapshot["custom"])

    def test_framework_write_todos_schema_requires_nonempty_item_contract(self):
        middleware = TodoListMiddleware()
        tool = middleware.tools[0]
        schema = tool.get_input_schema().model_json_schema()

        self.assertEqual(tool.name, "write_todos")
        self.assertEqual(schema["required"], ["todos"])
        self.assertEqual(schema["$defs"]["Todo"]["required"], ["content", "status"])
        self.assertEqual(
            schema["$defs"]["Todo"]["properties"]["status"]["enum"],
            ["pending", "in_progress", "completed"],
        )


if __name__ == "__main__":
    unittest.main()
