"""
全部工具单元测试
逐个验证每个自定义工具的基本功能
"""
import asyncio
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent.env_utils import load_env
load_env()


async def test_chart_generator():
    """测试图表生成工具"""
    print("[1] 测试 chart_generator...")
    from agent.backends.custom_opensandbox import DockerSandboxBackend
    from agent.backends.sandbox_holder import set_sandbox
    from agent.tools.chart_generator import generate_chart

    sandbox = DockerSandboxBackend(container_name="erp-sandbox")
    set_sandbox(sandbox)
    result = await generate_chart.ainvoke({
        "chart_type": "bar",
        "data": '[{"name": "供应商A", "value": 100}, {"name": "供应商B", "value": 150}, {"name": "供应商C", "value": 80}]',
        "title": "测试柱状图",
        "x_field": "name",
        "y_field": "value",
    })
    assert isinstance(result, str) and "图表已生成" in result, result
    assert "/workspace" not in result, result
    print(f"    结果: {str(result)[:150]}")
    print("    ✓ chart_generator 正常\n")


async def test_web_search():
    """测试Web搜索工具"""
    print("[2] 测试 web_search...")
    from agent.tools.web_search import web_search

    result = await web_search.ainvoke({
        "query": "摩托车零部件采购管理"
    })
    assert isinstance(result, str) and result.strip(), result
    assert not result.startswith("错误:"), result
    print(f"    结果: {str(result)[:200]}")
    print("    ✓ web_search 正常\n")


async def test_mcp_tools():
    """测试MCP工具加载"""
    print("[3] 测试 MCP 工具加载...")
    from agent.tools.mcp_client import load_mcp_tools_sync

    tools = load_mcp_tools_sync()
    tool_names = {tool.name for tool in tools}
    assert len(tools) == 23, f"期望加载 23 个 MCP 工具，实际为 {len(tools)}"
    assert {"supplier_query", "inventory_warning", "part_page"}.issubset(tool_names)
    print(f"    加载了 {len(tools)} 个MCP工具")
    print("    ✓ MCP工具加载正常\n")


async def test_subagent_loader():
    """测试子Agent配置加载"""
    print("[4] 测试子Agent配置加载...")
    from agent.subagents.loader import load_subagent_configs

    configs = load_subagent_configs()
    assert {config["name"] for config in configs} == {
        "procurement-analyst", "procurement-order"
    }
    print(f"    加载了 {len(configs)} 个子Agent配置:")
    for c in configs:
        print(f"      - {c['name']}: {c['description'][:40]}...")
    print("    ✓ 子Agent配置加载正常\n")


async def test_schema():
    """测试数据模型"""
    print("[5] 测试数据模型...")
    from agent.schema import ProcurementContext, ChatRequest

    ctx = ProcurementContext(
        user_id="test-001",
        username="测试用户",
        preferences={}
    )
    print(f"    ProcurementContext: {ctx.user_id}, {ctx.username}")

    req = ChatRequest(
        message="查询供应商",
        thread_id="thread-001",
        user_id="test-001",
        username="测试用户"
    )
    print(f"    ChatRequest: {req.message}")
    assert ctx.user_id == "test-001"
    assert req.thread_id == "thread-001"
    print("    ✓ 数据模型正常\n")


def test_harness_rubric_only_for_task_requests():
    """问候不触发额外 grader，业务任务仍保留对应 rubric。"""
    from langchain_core.messages import HumanMessage
    from agent.harness import HarnessPhaseMiddleware

    middleware = HarnessPhaseMiddleware()
    greeting = middleware.before_agent({"messages": [HumanMessage(content="你好我叫XXX")]}, None)
    assert "rubric" not in greeting, greeting

    supplier = middleware.before_agent(
        {"messages": [HumanMessage(content="查询所有供应商") ]}, None
    )
    assert supplier["review_task_type"] == "supplier_lookup", supplier
    assert "rubric" in supplier and "供应商工具" in supplier["rubric"], supplier

    inventory = middleware.before_agent(
        {"messages": [HumanMessage(content="查看库存预警")]}, None
    )
    assert inventory["review_task_type"] == "inventory", inventory
    assert "库存工具" in inventory["rubric"], inventory
    print("    Harness rubric 注入规则正常")


def test_llm_requests_have_bounded_timeout():
    """模型请求必须有硬超时并且不自动重试延长等待。"""
    from agent.config import get_grader_llm, get_llm

    llm = get_llm()
    assert llm.request_timeout == 120, llm.request_timeout
    assert llm.max_retries == 0, llm.max_retries
    grader_llm = get_grader_llm()
    assert grader_llm.model_name == "qwen-plus", grader_llm.model_name
    assert grader_llm.extra_body == {"enable_thinking": False}, grader_llm.extra_body
    print("    LLM 请求超时配置正常")


async def main():
    print("=" * 50)
    print("  工具单元测试")
    print("=" * 50 + "\n")

    await test_schema()
    test_harness_rubric_only_for_task_requests()
    test_llm_requests_have_bounded_timeout()
    await test_subagent_loader()

    await asyncio.wait_for(test_chart_generator(), timeout=120)
    await asyncio.wait_for(test_web_search(), timeout=30)

    await test_mcp_tools()

    print("=" * 50)
    print("  测试完成")
    print("=" * 50)


if __name__ == "__main__":
    asyncio.run(main())
