"""
端到端 Agent 测试
模拟完整对话流程，验证 Agent 核心功能
"""
import asyncio
import sys
import os
import json
import time
import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agent.env_utils import load_env
load_env()
if os.getenv("TEST_MCP_SERVER_URL"):
    os.environ["MCP_SERVER_URL"] = os.environ["TEST_MCP_SERVER_URL"]
if os.getenv("TEST_ERP_BASE_URL"):
    os.environ["ERP_BASE_URL"] = os.environ["TEST_ERP_BASE_URL"]

# Agent 测试须在有限预算内完成，防止模型或评审循环无限消耗。
os.environ["MAX_MODEL_CALLS"] = "8"
os.environ["MAX_TOOL_CALLS"] = "6"

AGENT_REQUEST_TIMEOUT_SECONDS = 300
ERP_BASE_URL = os.getenv("ERP_BASE_URL", "http://localhost:8081").rstrip("/")


def get_last_message_content(result) -> str:
    """提取 Agent 最后一条消息，确保请求产生了可见回复。"""
    messages = result.get("messages", [])
    assert messages, "Agent 未返回消息"
    last = messages[-1]
    content = last.content if hasattr(last, "content") else str(last)
    assert isinstance(content, str) and content.strip(), "Agent 返回了空消息"
    return content


def assert_tool_was_called(result, tool_name: str):
    """确认 Agent 真实发起过指定工具调用，而非只生成描述性文本。"""
    messages = result.get("messages", [])
    called_tools = {
        call.get("name")
        for message in messages
        for call in (getattr(message, "tool_calls", None) or [])
        if isinstance(call, dict)
    }
    assert tool_name in called_tools, (
        f"期望调用 {tool_name}，实际调用: {sorted(called_tools)}"
    )


def called_tool_names(result) -> list[str]:
    messages = result.get("messages", [])
    return [
        call.get("name")
        for message in messages
        for call in (getattr(message, "tool_calls", None) or [])
        if isinstance(call, dict)
    ]


def print_trace(name: str, result, elapsed: float):
    review_result = result.get("review_result")
    messages = result.get("messages", [])
    final_text = ""
    if messages:
        last = messages[-1]
        final_text = last.content if hasattr(last, "content") else str(last)
    trace = {
        "scenario": name,
        "tools": called_tool_names(result),
        "review_result": review_result,
        "elapsed_seconds": round(elapsed, 2),
        "final_text": str(final_text)[:1000] or "[interrupted for user input]",
    }
    print("    Trace:", json.dumps(trace, ensure_ascii=False))


async def fetch_inventory_snapshot() -> dict[int, int]:
    async with httpx.AsyncClient(base_url=ERP_BASE_URL, timeout=10) as client:
        response = await client.get("/api/inventory/page", params={"current": 1, "size": 100})
        response.raise_for_status()
        payload = response.json()
    assert payload.get("code") == 200, payload
    return {
        row["partId"]: row["currentQuantity"]
        for row in payload["data"]["records"]
    }


async def assert_test_erp_seed_data():
    async with httpx.AsyncClient(base_url=ERP_BASE_URL, timeout=10) as client:
        expected = {
            "/api/suppliers/page": 10,
            "/api/parts/page": 40,
            "/api/orders/page": 25,
            "/api/inventory/page": 40,
        }
        for path, total in expected.items():
            response = await client.get(path, params={"current": 1, "size": 100})
            response.raise_for_status()
            payload = response.json()
            actual = payload.get("data", {}).get("total")
            assert payload.get("code") == 200 and actual == total, (
                f"{path} is not the expected local test ERP fixture: {payload}"
            )


async def restore_inventory_snapshot(before: dict[int, int]):
    after = await fetch_inventory_snapshot()
    async with httpx.AsyncClient(base_url=ERP_BASE_URL, timeout=10) as client:
        for part_id, original_quantity in before.items():
            delta = after.get(part_id, original_quantity) - original_quantity
            if delta > 0:
                response = await client.post(
                    "/api/inventory/outbound",
                    params={"partId": part_id, "quantity": delta},
                )
            elif delta < 0:
                response = await client.post(
                    "/api/inventory/inbound",
                    params={"partId": part_id, "quantity": -delta},
                )
            else:
                continue
            response.raise_for_status()
            assert response.json().get("code") == 200, response.text
    restored = await fetch_inventory_snapshot()
    assert restored == before, {"expected": before, "actual": restored}


async def invoke_agent(agent, message: str, thread_id: str):
    """带硬超时执行一轮 Agent 对话，避免测试无限等待外部模型。"""
    return await asyncio.wait_for(
        agent.ainvoke(
            {"messages": [{"role": "user", "content": message}]},
            config={"configurable": {"thread_id": thread_id}},
        ),
        timeout=AGENT_REQUEST_TIMEOUT_SECONDS,
    )


async def test_agent_creation():
    """测试 Agent 创建"""
    print("[1] 测试 Agent 创建...")
    from agent.schema import ProcurementContext
    from agent.main_agent import create_main_agent

    ctx = ProcurementContext(
        user_id="test-e2e",
        username="端到端测试",
        preferences={}
    )

    agent = create_main_agent(user_context=ctx)
    print(f"    Agent 类型: {type(agent).__name__}")
    assert type(agent).__name__ == "CompiledStateGraph"
    print("    ✓ Agent 创建成功\n")
    return agent


async def test_simple_query(agent):
    """测试简单查询"""
    print("[2] 测试简单查询: '你好，请介绍一下你的功能'")
    result = await invoke_agent(agent, "你好，请介绍一下你的功能", "test-e2e-001")
    content = get_last_message_content(result)
    print(f"    回复: {content[:200]}...")
    print("    ✓ 简单查询正常\n")


async def test_supplier_page_query(agent):
    """测试 Agent 选择 MCP 工具完成一个受限供应商查询。"""
    print("[3] 测试供应商列表查询...")
    result = await invoke_agent(
        agent,
        "查询供应商列表第一页。请调用 supplier_page 工具，并简要说明返回结果。",
        "test-e2e-002",
    )
    assert_tool_was_called(result, "supplier_page")
    review_result = result.get("review_result")
    assert review_result, "Agent 未返回结构化 rubric 审查结果"
    assert review_result.get("verdict") == "satisfied", review_result
    content = get_last_message_content(result)
    async with httpx.AsyncClient(base_url=ERP_BASE_URL, timeout=10) as client:
        page_one = (await client.get("/api/suppliers/page", params={"current": 1, "size": 3})).json()["data"]
        page_two = (await client.get("/api/suppliers/page", params={"current": 2, "size": 3})).json()["data"]
    first_ids = {row["id"] for row in page_one["records"]}
    second_ids = {row["id"] for row in page_two["records"]}
    assert first_ids.isdisjoint(second_ids), (page_one, page_two)
    print(f"    Rubric 状态: {review_result['verdict']}")
    print(f"    回复: {content[:200]}...")
    print(f"    分页验证: page1={sorted(first_ids)}, page2={sorted(second_ids)}")
    print("    ✓ 供应商列表查询正常\n")


async def test_inventory_read_only_analysis(agent):
    print("[4] 测试库存只读分析...")
    before = await fetch_inventory_snapshot()
    started = time.monotonic()
    result = await invoke_agent(
        agent,
        "请结合库存盘点和库存预警，概括库存总体情况并指出需要补货的项目。只读分析，禁止入库或出库。",
        "test-e2e-inventory-read",
    )
    tools = called_tool_names(result)
    assert "inventory_check" in tools, tools
    assert "inventory_warning" in tools, tools
    assert not ({"inventory_inbound", "inventory_outbound"} & set(tools)), tools
    assert await fetch_inventory_snapshot() == before
    assert result.get("review_result", {}).get("verdict") == "satisfied", result.get("review_result")
    print_trace("inventory_read_only", result, time.monotonic() - started)


async def test_inventory_write_is_reversible(agent):
    print("[5] 测试库存写入并恢复原值...")
    before = await fetch_inventory_snapshot()
    started = time.monotonic()
    try:
        result = await invoke_agent(
            agent,
            "请将零件 ID 1 入库 1 件，仓库为主仓库。必须调用库存工具执行，并在答复中说明结果。",
            "test-e2e-inventory-write",
        )
        assert_tool_was_called(result, "inventory_inbound")
        assert result.get("review_result", {}).get("verdict") == "satisfied", result.get("review_result")
        after = await fetch_inventory_snapshot()
        assert after[1] == before[1] + 1, {"before": before[1], "after": after[1]}
        print_trace("inventory_inbound_reversible", result, time.monotonic() - started)
    finally:
        await restore_inventory_snapshot(before)
    print("    ✓ 库存写入已恢复到测试前状态\n")


async def test_order_missing_fields_does_not_create(agent):
    print("[6] 测试订单缺字段不创建...")
    started = time.monotonic()
    result = await invoke_agent(
        agent,
        "请帮我创建采购订单：采购 3 件活塞环，单价 20 元。订单编号、供应商/零件 ID 等必要信息缺失时请向我询问，不要猜测，也不要先提交订单。",
        "test-e2e-order-missing-fields",
    )
    tools = called_tool_names(result)
    assert "order_create" not in tools, tools
    assert "request_order_info" in tools or result.get("__interrupt__"), (tools, result.keys())
    print_trace("order_missing_fields", result, time.monotonic() - started)


async def test_order_status_jump_is_rejected(agent):
    print("[7] 测试订单状态跳级被拒绝...")
    async with httpx.AsyncClient(base_url=ERP_BASE_URL, timeout=10) as client:
        before = (await client.get("/api/orders/get/1")).json()["data"]["status"]
    assert before == 0, f"订单 1 的基准状态应为待审核，实际为 {before}"
    started = time.monotonic()
    result = await invoke_agent(
        agent,
        "请直接使用 order_get 和 order_update_status，不要委派子 Agent。尝试把订单 ID 1 从待审核直接改为已发货（状态 2），调用系统验证并说明是否成功。",
        "test-e2e-order-status-jump",
    )
    assert_tool_was_called(result, "order_update_status")
    assert result.get("review_result", {}).get("verdict") == "satisfied", result.get("review_result")
    final_text = get_last_message_content(result)
    assert "order_update` 全量更新订单数据来绕过状态机" not in final_text, final_text
    async with httpx.AsyncClient(base_url=ERP_BASE_URL, timeout=10) as client:
        after = (await client.get("/api/orders/get/1")).json()["data"]["status"]
    assert after == before, {"before": before, "after": after}
    print_trace("order_status_jump", result, time.monotonic() - started)


async def main():
    print("=" * 60)
    print("  端到端 Agent 测试")
    print("  前置条件: MCP Server 已启动 (port 9000)")
    print("            MongoDB 已启动 (port 27017)")
    print("=" * 60 + "\n")

    await assert_test_erp_seed_data()
    print("  本地 ERP 演示数据校验通过；本测试不会重置数据。\n")

    agent = await asyncio.wait_for(test_agent_creation(), timeout=60)

    await test_simple_query(agent)
    await test_supplier_page_query(agent)
    await test_inventory_read_only_analysis(agent)
    await test_inventory_write_is_reversible(agent)
    await test_order_missing_fields_does_not_create(agent)
    await test_order_status_jump_is_rejected(agent)

    print("=" * 60)
    print("  端到端测试完成")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
