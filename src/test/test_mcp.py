"""
MCP Server 连接测试
验证 MCP Server 是否正常运行，所有工具是否可调用
"""
import asyncio
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent.env_utils import load_env
load_env()


def get_tool(tools, name: str):
    """按精确名称查找 MCP 工具，防止错误调用同一类别的第一个工具。"""
    tool = next((item for item in tools if item.name == name), None)
    assert tool is not None, f"未找到 MCP 工具: {name}"
    return tool


def extract_text(result) -> str:
    """从 LangChain MCP 工具的内容块中提取文本响应。"""
    assert isinstance(result, list) and result, f"MCP 工具返回空结果: {result!r}"
    text = "".join(
        item.get("text", "") for item in result
        if isinstance(item, dict) and item.get("type") == "text"
    )
    assert text, f"MCP 工具返回中没有文本内容: {result!r}"
    return text


def assert_erp_success(result, tool_name: str):
    """验证 ERP 工具返回了成功的 JSON 响应。"""
    payload = json.loads(extract_text(result))
    assert payload.get("code") == 200, f"{tool_name} 失败: {payload}"
    return payload


async def test_mcp_connection():
    """测试 MCP Server 连接和工具调用"""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    mcp_url = os.getenv("MCP_SERVER_URL", "http://localhost:9000")
    print(f"[1] 连接 MCP Server: {mcp_url}/sse")

    client = MultiServerMCPClient({
        "erp": {
            "url": f"{mcp_url}/sse",
            "transport": "sse",
        }
    })

    tools = await asyncio.wait_for(client.get_tools(), timeout=15)
    tool_names = {tool.name for tool in tools}
    expected_tools = {"supplier_query", "inventory_warning", "part_page"}
    assert expected_tools.issubset(tool_names), (
        f"MCP 工具缺失: {expected_tools - tool_names}"
    )
    print(f"[2] 获取到 {len(tools)} 个工具")

    print("\n[3] 测试 supplier_query...")
    supplier = await asyncio.wait_for(
        get_tool(tools, "supplier_query").ainvoke({"name": ""}), timeout=15
    )
    supplier_payload = assert_erp_success(supplier, "supplier_query")
    assert isinstance(supplier_payload.get("data"), list), supplier_payload
    print(f"    返回 {len(supplier_payload['data'])} 条供应商记录")

    print("\n[3.1] 测试 supplier_page 分页...")
    supplier_page = await asyncio.wait_for(
        get_tool(tools, "supplier_page").ainvoke({"current": 2, "size": 3}), timeout=15
    )
    page_payload = assert_erp_success(supplier_page, "supplier_page")
    page_data = page_payload["data"]
    assert page_data["total"] == 10, page_data
    assert page_data["current"] == 2 and len(page_data["records"]) == 3, page_data
    print(f"    第2页返回 {len(page_data['records'])} 条，共 {page_data['total']} 条")

    print("\n[4] 测试 inventory_warning...")
    inventory = await asyncio.wait_for(
        get_tool(tools, "inventory_warning").ainvoke({}), timeout=15
    )
    inventory_payload = assert_erp_success(inventory, "inventory_warning")
    assert isinstance(inventory_payload.get("data"), list), inventory_payload
    print(f"    返回 {len(inventory_payload['data'])} 条库存预警")

    print("\n[4.1] 测试库存出入库后数据一致...")
    inventory_tool = get_tool(tools, "inventory_get")
    inbound_tool = get_tool(tools, "inventory_inbound")
    outbound_tool = get_tool(tools, "inventory_outbound")
    before_result = await asyncio.wait_for(inventory_tool.ainvoke({"id": 1}), timeout=15)
    before = assert_erp_success(before_result, "inventory_get")["data"]["currentQuantity"]
    inbound = await asyncio.wait_for(
        inbound_tool.ainvoke({"part_id": 1, "quantity": 1}), timeout=15
    )
    assert_erp_success(inbound, "inventory_inbound")
    outbound = await asyncio.wait_for(
        outbound_tool.ainvoke({"part_id": 1, "quantity": 1}), timeout=15
    )
    assert_erp_success(outbound, "inventory_outbound")
    after_result = await asyncio.wait_for(inventory_tool.ainvoke({"id": 1}), timeout=15)
    after = assert_erp_success(after_result, "inventory_get")["data"]["currentQuantity"]
    assert after == before, f"库存出入库后应恢复原值: before={before}, after={after}"
    print(f"    库存入库/出库后恢复为 {after}")

    print("\n[5] 测试 part_page...")
    parts = await asyncio.wait_for(
        get_tool(tools, "part_page").ainvoke({"current": 1, "size": 5}), timeout=15
    )
    parts_payload = assert_erp_success(parts, "part_page")
    assert parts_payload.get("data") is not None, parts_payload
    print("    分页零部件查询成功")

    print("\n✓ MCP 测试完成")


if __name__ == "__main__":
    asyncio.run(test_mcp_connection())
