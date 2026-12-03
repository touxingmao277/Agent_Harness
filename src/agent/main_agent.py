"""
主入口：create_main_agent() + precompute_agent_context()
DeepAgent 核心组装 — 严格遵循 Harness Engineering 架构
"""
import os
import io
import tarfile
import fnmatch
from typing import Optional
from pathlib import Path

from deepagents import create_deep_agent, RubricMiddleware
from deepagents.backends import CompositeBackend, StoreBackend, LocalShellBackend
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ToolCallLimitMiddleware,
)

from .backends.custom_opensandbox import DockerSandboxBackend

from .config import (
    get_grader_llm, get_llm, MONGODB_URI, MONGODB_DB_NAME,
    SKILLS_STORE_NAMESPACE, INTERRUPT_ON_TOOLS,
    MAX_MODEL_CALLS, MAX_TOOL_CALLS, allow_unsandboxed_fallback,
)
from .schema import ProcurementContext
from .skills.contracts import SkillRecord
from .log_utils import agent_logger
from .memory.prompts import MAIN_SYSTEM_PROMPT
from .skills.skill_loader import load_builtin_and_active_skill_prompt

# 项目路径
PROJECT_ROOT = Path(__file__).parent.parent.parent
SKILLS_DIR = PROJECT_ROOT / "src" / "skills"
MEMORY_DIR = Path(__file__).parent / "memory"


def _upload_project_to_sandbox(sandbox):
    """
    将项目文件上传到沙箱 /workspace/src/ 目录，搭建 1:1 开发环境。
    跳过 node_modules / .git / __pycache__ / .next 等无关目录。
    """
    skip_patterns = [
        ".git", "__pycache__", "node_modules", ".next", ".venv",
        ".eggs", "*.pyc", "*.pyo", ".DS_Store", ".docker",
        "*.png", "*.jpg", "*.jpeg", "*.gif",  # 生成物不传
    ]

    def _should_skip(rel_path: str) -> bool:
        for pattern in skip_patterns:
            if fnmatch.fnmatch(rel_path, pattern):
                return True
            parts = rel_path.replace("\\", "/").split("/")
            for part in parts:
                if fnmatch.fnmatch(part, pattern):
                    return True
        return False

    remote_dir = "/workspace/src"
    try:
        sandbox.execute(f"mkdir -p '{remote_dir}'")

        tar_stream = io.BytesIO()
        with tarfile.open(fileobj=tar_stream, mode="w:gz") as tar:
            for file_path in sorted(PROJECT_ROOT.rglob("*")):
                if not file_path.is_file():
                    continue
                rel = str(file_path.relative_to(PROJECT_ROOT)).replace("\\", "/")
                if _should_skip(rel):
                    continue
                tar.add(str(file_path), arcname=rel)

        tar_stream.seek(0)
        data = tar_stream.read()

        # 分块上传（tar 流一次性写入）
        sandbox._container.put_archive(remote_dir, data)

        # 获取文件数量和总大小
        count_result = sandbox.execute(
            f"find {remote_dir} -type f 2>/dev/null | wc -l"
        )
        size_result = sandbox.execute(
            f"du -sh {remote_dir} 2>/dev/null | cut -f1"
        )
        file_count = count_result.output.strip() if count_result.exit_code == 0 else "?"
        total_size = size_result.output.strip() if size_result.exit_code == 0 else "?"

        agent_logger.info(
            f"Project uploaded to sandbox: {remote_dir} "
            f"({file_count} files, {total_size})"
        )
        return True
    except Exception as e:
        agent_logger.warning(f"Project upload to sandbox failed (non-fatal): {e}")
        return False


def _load_skills_prompt(skills_dir: Path, active_skills: list[SkillRecord] | None = None) -> str:
    """Load only packaged built-ins and registry-approved active Skill records."""

    return load_builtin_and_active_skill_prompt(skills_dir, active_skills=active_skills or [])


def iter_builtin_skill_roots(skills_dir: Path) -> list[Path]:
    """Return only repository-owned Skill roots for the shared sandbox."""

    return [
        candidate
        for name in ("main", "procurement")
        if (candidate := skills_dir / name).is_dir()
    ]


def _create_unsandboxed_fallback(exc: Exception):
    """Apply the explicit local-shell fallback policy after Docker failure."""
    from .backends.sandbox_holder import set_sandbox, set_sandbox_state

    if not allow_unsandboxed_fallback():
        # Do not leave a previous Agent's backend usable after initialization fails.
        set_sandbox(None)
        set_sandbox_state("unavailable")
        raise RuntimeError("sandbox_unavailable") from None
    set_sandbox_state("local_shell_unisolated")
    return LocalShellBackend(virtual_mode=True)


def get_custom_tools():
    """Return the explicit, user-facing custom tool inventory."""

    from .tools.chart_generator import generate_chart
    from .tools.web_search import web_search
    from .tools.web_fetch import web_fetch, install_skill
    from .tools.skillhub import run_skillhub_skill
    from .tools.local_skill import (
        activate_local_skill,
        load_local_skill,
        load_local_skill_resource,
        run_local_skill,
        stage_local_skill,
    )
    from .tools.hitl_tools import request_order_info
    from .tools.download_sandbox_file import download_sandbox_file, list_sandbox_files
    from .tools.document_generator import generate_document, generate_table_report

    return [
        generate_chart,
        web_search,
        web_fetch,
        install_skill,
        run_skillhub_skill,
        stage_local_skill,
        activate_local_skill,
        load_local_skill,
        load_local_skill_resource,
        run_local_skill,
        request_order_info,
        download_sandbox_file,
        list_sandbox_files,
        generate_document,
        generate_table_report,
    ]


async def precompute_agent_context(
    user_id: str = "default_user",
    username: str = "用户",
    store=None,
) -> ProcurementContext:
    """
    预计算 Agent 上下文

    从 Store 加载用户历史偏好，构造完整的 ProcurementContext。
    如果 Store 不可用则使用默认值。
    """
    preferences = {}

    if store is not None:
        try:
            namespace = ("user-preferences", user_id)
            items = store.search(namespace)
            for item in items:
                if item.key == "preferences" and isinstance(item.value, dict):
                    preferences.update(item.value)
            if preferences:
                agent_logger.info(f"Loaded preferences for {user_id}: {list(preferences.keys())}")
        except Exception as e:
            agent_logger.warning(f"Failed to load preferences: {e}")

    return ProcurementContext(
        user_id=user_id,
        username=username,
        preferences=preferences,
    )


def create_main_agent(
    user_context: Optional[ProcurementContext] = None,
    checkpointer=None,
    store=None,
    active_skills: list[SkillRecord] | None = None,
):
    """
    创建主 Agent 实例

    组装顺序（严格遵循文档）：
    1. LLM（通义千问 qwen-plus）
    2. CompositeBackend 三层路由（default=sandbox, /memories/=Store, /persisted-skills/=Store）
    3. 工具加载（MCP + chart + web_search + hitl）
    4. 子Agent配置（YAML声明式）
    5. 中间件栈（7自定义 + 框架内置）
    6. 创建 Agent

    Args:
        user_context: 用户上下文（含偏好）
        checkpointer: LangGraph checkpointer（会话持久化）
        store: LangGraph store（跨会话存储）

    Returns:
        CompiledStateGraph - 可执行的 Agent 图
    """
    if user_context is None:
        user_context = ProcurementContext()

    agent_logger.info(f"Creating main agent for user: {user_context.user_id}")

    # ===== 1. LLM =====
    llm = get_llm()

    # ===== 2. Backend - CompositeBackend 三层路由 =====
    # 默认后端：Docker 沙箱（代码执行隔离），连接失败时回退到 LocalShell
    try:
        sandbox_backend = DockerSandboxBackend(container_name="erp-sandbox")
        agent_logger.info("Using Docker sandbox backend (erp-sandbox)")

        # ===== 沙箱初始化：创建目录 + 上传项目文件 =====
        # ⚡ 注意：依赖包（matplotlib/numpy/pandas）在 chart_generator 中按需安装
        # 不在初始化时阻塞安装，避免 Agent 启动超时
        try:
            sandbox_backend.execute(
                "mkdir -p /workspace/charts /workspace/output /workspace/data /skills /src/skills"
            )
            agent_logger.info("Sandbox directories created")

            # 上传整个项目文件到沙箱 /workspace/src/（1:1 开发环境）
            _upload_project_to_sandbox(sandbox_backend)

            # Only repository-owned Skills enter the shared execution sandbox.
            for builtin_root in iter_builtin_skill_roots(SKILLS_DIR):
                relative = builtin_root.relative_to(PROJECT_ROOT).as_posix()
                sandbox_backend.upload_directory(
                    str(builtin_root),
                    f"/skills/{builtin_root.name}",
                )
                sandbox_backend.upload_directory(
                    str(builtin_root),
                    f"/src/skills/{builtin_root.name}",
                )
            agent_logger.info("Built-in Skills synced to /skills/ and /src/skills/ in sandbox")
        except Exception as init_err:
            agent_logger.warning("sandbox_initialization_failed")
            raise RuntimeError("sandbox_initialization_failed") from None

        # ✅ 注册沙箱到全局持有器，让所有工具能访问沙箱
        from .backends.sandbox_holder import set_sandbox, set_sandbox_state
        set_sandbox(sandbox_backend)
        set_sandbox_state("docker_sandbox")
    except Exception as e:
        agent_logger.warning("docker_sandbox_unavailable")
        sandbox_backend = _create_unsandboxed_fallback(e)
        from .backends.sandbox_holder import set_sandbox
        set_sandbox(sandbox_backend)

    routes = {}
    if store is not None:
        routes["/memories/"] = StoreBackend(
            namespace=lambda _rt: (user_context.user_id,),
        )
        routes["/persisted-skills/"] = StoreBackend(
            namespace=lambda _rt: SKILLS_STORE_NAMESPACE,
        )
    backend = CompositeBackend(
        default=sandbox_backend,
        routes=routes,
    )

    # ===== 3. 加载工具 =====
    from .tools.mcp_client import load_mcp_tools_sync

    mcp_tools = load_mcp_tools_sync()
    custom_tools = get_custom_tools()
    all_tools = mcp_tools + custom_tools

    agent_logger.info(
        f"Tools loaded: {len(mcp_tools)} MCP + {len(custom_tools)} custom = {len(all_tools)} total"
    )

    # ===== 4. 加载子Agent配置 =====
    from .subagents.loader import load_subagent_configs, resolve_subagent_tools, get_delegation_context_prompt
    subagent_configs = load_subagent_configs()
    subagents = resolve_subagent_tools(subagent_configs, all_tools)
    # 生成委派上下文协议（注入主 Agent 提示词）
    delegation_prompt = get_delegation_context_prompt(subagent_configs)

    # ===== 5. 组装中间件栈 =====
    # 自定义中间件
    from .middlewares.sandbox_health import SandboxHealthMiddleware
    from .middlewares.context_injection import ContextInjectionMiddleware
    from .middlewares.skills_sync import SkillsSyncMiddleware
    from .middlewares.user_skills_restore import UserSkillsRestoreMiddleware
    from .middlewares.tools_summarization import ToolsSummarizationMiddleware
    from .middlewares.memory_update import MemoryUpdateMiddleware
    from .middlewares.sandbox_breaker import SandboxCircuitBreakerMiddleware
    from .middlewares.skill_discovery_guard import SkillDiscoveryGuardMiddleware
    from .middlewares.order_lookup_guard import OrderLookupGuardMiddleware
    from .middlewares.order_supplement_provenance import OrderSupplementProvenanceMiddleware
    # Harness 阶段状态机 + 评审器（真 Harness 架构核心）
    from .harness import HarnessPhaseMiddleware, load_harness_config

    # 读取 Harness DSL 配置中的评审迭代上限
    _harness_config = load_harness_config()
    _review_cfg = _harness_config.get("review", {}) if isinstance(_harness_config, dict) else {}
    _review_max_iterations = _review_cfg.get("max_iterations", 3)

    # 注意：create_deep_agent 内部已自动添加：
    # - SummarizationMiddleware（自动摘要 + compact_conversation 工具）
    # - FilesystemMiddleware, SkillsMiddleware, SubAgentMiddleware
    # - TodoListMiddleware, PatchToolCallsMiddleware, MemoryMiddleware
    # 我们只需添加自定义中间件 + 调用限制
    middlewares = [
        # --- 自定义中间件（执行顺序 1→7）---
        SandboxHealthMiddleware(),                                    # 1. 沙箱健康检查
        HarnessPhaseMiddleware(),                                     # 2. 阶段状态机 + rubric 注入
        ContextInjectionMiddleware(user_context=user_context),        # 3. 用户上下文注入
        SkillsSyncMiddleware(skills_dir=SKILLS_DIR, sandbox_backend=sandbox_backend),  # 4. 技能同步
        UserSkillsRestoreMiddleware(store=store, user_id=user_context.user_id),  # 5. 技能恢复
        SkillDiscoveryGuardMiddleware(),                              # 6. 仅允许受控路径调用本地 Skill
        OrderLookupGuardMiddleware(),                                 # 6.5 只读订单查询禁止写工具
        OrderSupplementProvenanceMiddleware(),                        # 6.6 补充字段只接受用户明确提供的值
        ToolsSummarizationMiddleware(),                               # 7. 摘要监控
        MemoryUpdateMiddleware(store=store, user_id=user_context.user_id),      # 8. 偏好提取
        SandboxCircuitBreakerMiddleware(failure_threshold=3, recovery_timeout=60),  # 9. 熔断器
        # --- Harness 评审器（RubricMiddleware）---
        # 收到 rubric 后，grader 子Agent 结构化产出 satisfied/needs_revision/failed，
        # needs_revision 时自动打回模型重做，形成真实 Review 回路（非 prompt 软约束）
        RubricMiddleware(model=get_grader_llm(), max_iterations=_review_max_iterations),
        # --- 框架内置中间件（调用限制）---
        ModelCallLimitMiddleware(run_limit=MAX_MODEL_CALLS),          # 模型调用上限
        ToolCallLimitMiddleware(run_limit=MAX_TOOL_CALLS),            # 工具调用上限
    ]

    # ===== 6. 构建系统提示词 =====
    system_prompt = MAIN_SYSTEM_PROMPT.format(
        user_id=user_context.user_id,
        username=user_context.username,
        preferences=str(user_context.preferences) if user_context.preferences else "无特殊偏好",
    )
    # 注入子Agent委派上下文协议
    if delegation_prompt:
        system_prompt += delegation_prompt

    # ===== 6.5 手动加载 Skill 内容注入提示词 =====
    # 框架内置 skills 加载器无法解析含中文/空格的路径，改为手动加载
    skills_prompt = _load_skills_prompt(SKILLS_DIR, active_skills)
    if skills_prompt:
        system_prompt += skills_prompt
        agent_logger.info(f"Skills loaded into prompt from {SKILLS_DIR}")

    # ===== 7. 创建 Agent =====
    # ❌ 不传 skills 参数（框架内置 SkillsMiddleware 无法处理含中文路径）
    # ✅ Skills 通过 _load_skills_prompt 注入 system_prompt + SkillsSyncMiddleware 同步到沙箱
    agent = create_deep_agent(
        model=llm,
        tools=all_tools,
        system_prompt=system_prompt,
        middleware=middlewares,
        subagents=subagents if subagents else None,
        skills=None,
        memory=[str(MEMORY_DIR / "AGENTS.md")],
        backend=backend,
        interrupt_on=INTERRUPT_ON_TOOLS,
        checkpointer=checkpointer,
        store=store,
        name="procurement-main-agent",
    )

    agent_logger.info(
        f"Main agent created: {len(all_tools)} tools, "
        f"{len(subagents)} subagents, {len(middlewares)} middlewares"
    )
    return agent
