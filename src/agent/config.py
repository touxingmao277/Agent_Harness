"""
全局配置模块
LLM、Store、Checkpointer、沙箱连接参数
"""
import os
import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit
from langchain_openai import ChatOpenAI
from .env_utils import get_env, get_env_bool, get_env_int
from .web.official_domains import normalize_official_domains

# ============ LLM 配置 ============
DEFAULT_AGENT_MODEL = "qwen3.8-flash"
DEFAULT_GRADER_MODEL = "qwen-plus"
LLM_MODEL = get_env("LLM_MODEL", DEFAULT_AGENT_MODEL)
GRADER_MODEL = get_env("GRADER_MODEL", DEFAULT_GRADER_MODEL)
LLM_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
LLM_API_KEY = get_env("DASHSCOPE_API_KEY", "")
LLM_TEMPERATURE = 0.1
LLM_MAX_TOKENS = 4096
LLM_REQUEST_TIMEOUT = get_env_int("LLM_REQUEST_TIMEOUT", 120)


def resolve_agent_model(model_name: str, fallback_model: str) -> str:
    """Use a general-purpose chat model for Agent and rubric calls.

    DashScope's qwen-mt-* models are translation-only endpoints and reject
    the streaming chat requests used by the agent graph.
    """
    if model_name.lower().startswith("qwen-mt-"):
        return fallback_model
    return model_name


def get_llm() -> ChatOpenAI:
    """获取 LLM 实例（通义千问 OpenAI 兼容接口）"""
    model = resolve_agent_model(LLM_MODEL, DEFAULT_AGENT_MODEL)
    kwargs = {
        "model": model,
        "base_url": LLM_BASE_URL,
        "api_key": LLM_API_KEY,
        "max_tokens": LLM_MAX_TOKENS,
        "timeout": LLM_REQUEST_TIMEOUT,
        "max_retries": 0,
    }
    # DashScope's kimi-k3 rejects the OpenAI-compatible temperature field.
    if not model.startswith("kimi-"):
        kwargs["temperature"] = LLM_TEMPERATURE
    return ChatOpenAI(
        **kwargs,
    )


def get_grader_llm() -> ChatOpenAI:
    """获取 rubric 评审模型，并使用模型兼容的 thinking 参数。"""
    model = resolve_agent_model(GRADER_MODEL, DEFAULT_GRADER_MODEL)
    kwargs = {
        "model": model,
        "base_url": LLM_BASE_URL,
        "api_key": LLM_API_KEY,
        "max_tokens": LLM_MAX_TOKENS,
        "timeout": LLM_REQUEST_TIMEOUT,
        "max_retries": 0,
        # DashScope GLM models reject false and require thinking to be enabled.
        "extra_body": {"enable_thinking": model.lower().startswith("glm-")},
    }
    if not model.startswith("kimi-"):
        kwargs["temperature"] = LLM_TEMPERATURE
    return ChatOpenAI(
        **kwargs,
    )


# ============ MongoDB 配置 ============
MONGODB_URI = get_env("MONGODB_URI", "mongodb://localhost:27017")
MONGODB_DB_NAME = get_env("MONGODB_DB_NAME", "erp_agent")

# ============ MCP Server 配置 ============
MCP_SERVER_URL = get_env("MCP_SERVER_URL", "http://localhost:9000")
MCP_SSE_URL = f"{MCP_SERVER_URL}/sse"

# ============ 沙箱配置 ============
SANDBOX_IMAGE = get_env("SANDBOX_IMAGE", "python:3.11-slim")#Docker 镜像名称，具体是 Python 3.11 的 slim（精简）版本
SANDBOX_WORK_DIR = "/workspace"
SANDBOX_SKILLS_DIR = "/skills"
SANDBOX_MEMORIES_DIR = "/memories"


def allow_unsandboxed_fallback() -> bool:
    """Return whether an explicit local-shell fallback is allowed."""
    return get_env_bool("ALLOW_UNSANDBOXED_FALLBACK", False)

# ============ Store 命名空间 ============
SKILLS_STORE_NAMESPACE = ("persisted-skills",)
PREFERENCES_STORE_NAMESPACE = ("user-preferences",)

# ============ Agent 配置 ============
MAX_MODEL_CALLS = get_env_int("MAX_MODEL_CALLS", 50)
MAX_TOOL_CALLS = get_env_int("MAX_TOOL_CALLS", 30)
SUMMARIZATION_THRESHOLD = 0.85  # 85% 上下文窗口时触发摘要

# ============ 中断配置 ============
INTERRUPT_ON_TOOLS = {
    "order_create": {"allowed_decisions": ["approve", "reject"]},
    "order_update": {"allowed_decisions": ["approve", "reject"]},
}


# ============ Web / Skill Capability 配置 ============
WebCapabilityMode = Literal["legacy", "shadow", "v2"]
_WEB_CAPABILITY_MODES = {"legacy", "shadow", "v2"}


@dataclass(frozen=True)
class LocalSkillRuntimeConfig:
    """Deployment-only Docker and egress prerequisites."""

    runtime: Literal["unavailable", "docker"] = "unavailable"
    image: str = ""
    egress_proxy_image: str = ""
    egress_network: str = ""
    egress_uplink_network: str = ""
    egress_proxy_url: str = ""
    proxy_health_url: str = ""
    egress_proxy_container: str = "skill-egress-proxy"
    topology_project: str = ""
    topology_id: str = ""

    @property
    def configured(self) -> bool:
        from .skills.local_executor import _is_digest_pinned_image

        network_pattern = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"
        return (
            self.runtime == "docker"
            and _is_digest_pinned_image(self.image)
            and _is_digest_pinned_image(self.egress_proxy_image)
            and re.fullmatch(network_pattern, self.egress_network) is not None
            and re.fullmatch(network_pattern, self.egress_uplink_network) is not None
            and self.egress_network != self.egress_uplink_network
            and _is_skill_proxy_url(self.egress_proxy_url)
            and _is_skill_proxy_url(self.proxy_health_url)
        )


_TOPOLOGY_SLUG_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?")
_DOCKER_RESOURCE_NAME_PATTERN = re.compile(r"erp-skill[a-z0-9_.-]{0,117}")


@dataclass(frozen=True)
class LocalSkillTopologyConfig:
    """Non-secret deployment settings for the managed Local Skill topology."""

    enabled: bool = False
    project: str = ""
    topology_id: str = ""
    proxy_container: str = ""
    runtime_image: str = ""
    proxy_image: str = ""
    private_network: str = ""
    uplink_network: str = ""
    proxy_url: str = ""
    proxy_health_url: str = ""
    transient_timeout_seconds: int = 30

    @property
    def configured(self) -> bool:
        from .skills.local_executor import _is_digest_pinned_image

        return (
            self.enabled
            and _is_topology_slug(self.project)
            and _is_topology_slug(self.topology_id)
            and _is_docker_topology_name(self.proxy_container)
            and _is_digest_pinned_image(self.runtime_image)
            and _is_digest_pinned_image(self.proxy_image)
            and _is_docker_topology_name(self.private_network)
            and _is_docker_topology_name(self.uplink_network)
            and self.private_network != self.uplink_network
            and _is_skill_proxy_url(self.proxy_url)
            and _is_skill_proxy_url(self.proxy_health_url)
        )


def _is_topology_slug(value: str) -> bool:
    return _TOPOLOGY_SLUG_PATTERN.fullmatch(value) is not None


def _is_docker_topology_name(value: str) -> bool:
    return _DOCKER_RESOURCE_NAME_PATTERN.fullmatch(value) is not None


def _is_skill_proxy_url(value: str) -> bool:
    try:
        if any(character.isspace() or ord(character) < 32 for character in value):
            return False
        url = urlsplit(value)
        return (
            url.scheme == "http"
            and url.hostname == "skill-egress-proxy"
            and url.username is None
            and url.password is None
            and (url.port is None or 1 <= url.port <= 65535)
            and not url.fragment
        )
    except (TypeError, ValueError):
        return False


@dataclass(frozen=True)
class WebCapabilitySettings:
    """Web 与 Skill 能力层的显式配置。

    新能力默认关闭，确保既有 ERP 工具和聊天链路维持 legacy 行为。
    """

    mode: WebCapabilityMode
    search_provider: str
    fetch_provider: str
    skill_registry_enabled: bool
    preview_requires_confirmation: bool
    fetch_max_bytes: int
    fetch_max_redirects: int
    local_skill_execution_enabled: bool = False
    local_skill_runtime_image: str = ""
    local_skill_egress_proxy_image: str = ""
    local_skill_timeout_seconds: int = 30
    local_skill_max_output_bytes: int = 200_000
    local_skill_runtime: Literal["unavailable", "docker"] = "unavailable"
    local_skill_egress_network: str = ""
    local_skill_egress_uplink_network: str = ""
    local_skill_egress_proxy_url: str = ""
    local_skill_proxy_health_url: str = ""
    local_skill_topology_enabled: bool = False
    local_skill_topology_project: str = ""
    local_skill_topology_id: str = ""
    local_skill_egress_proxy_container: str = ""
    local_skill_locked_deps_builder_enabled: bool = False
    local_skill_locked_deps_base_image: str = ""
    local_skill_locked_deps_wheelhouse: str = ""
    bocha_api_key: str = ""
    search_timeout_seconds: int = 15
    search_max_results: int = 5
    official_domains: tuple[str, ...] = ()

    @property
    def local_skill_runtime_config(self) -> LocalSkillRuntimeConfig:
        return LocalSkillRuntimeConfig(
            runtime=self.local_skill_runtime,
            image=self.local_skill_runtime_image,
            egress_proxy_image=self.local_skill_egress_proxy_image,
            egress_network=self.local_skill_egress_network,
            egress_uplink_network=self.local_skill_egress_uplink_network,
            egress_proxy_url=self.local_skill_egress_proxy_url,
            proxy_health_url=self.local_skill_proxy_health_url,
            egress_proxy_container=self.local_skill_egress_proxy_container or "skill-egress-proxy",
            topology_project=self.local_skill_topology_project,
            topology_id=self.local_skill_topology_id,
        )

    @property
    def local_skill_runtime_configured(self) -> bool:
        return self.local_skill_execution_enabled and self.local_skill_runtime_config.configured

    @property
    def local_skill_locked_deps_builder_configured(self) -> bool:
        from pathlib import Path
        from .skills.dependency_builder import LockedDependencyBuildConfig

        return LockedDependencyBuildConfig(
            enabled=self.local_skill_locked_deps_builder_enabled,
            base_image=self.local_skill_locked_deps_base_image,
            wheelhouse=Path(self.local_skill_locked_deps_wheelhouse).resolve()
            if self.local_skill_locked_deps_wheelhouse else None,
        ).configured

    @property
    def local_skill_topology_config(self) -> LocalSkillTopologyConfig:
        return LocalSkillTopologyConfig(
            enabled=self.local_skill_topology_enabled,
            project=self.local_skill_topology_project,
            topology_id=self.local_skill_topology_id,
            proxy_container=self.local_skill_egress_proxy_container,
            runtime_image=self.local_skill_runtime_image,
            proxy_image=self.local_skill_egress_proxy_image,
            private_network=self.local_skill_egress_network,
            uplink_network=self.local_skill_egress_uplink_network,
            proxy_url=self.local_skill_egress_proxy_url,
            proxy_health_url=self.local_skill_proxy_health_url,
            transient_timeout_seconds=self.local_skill_timeout_seconds,
        )

    @property
    def local_skill_topology_configured(self) -> bool:
        return self.local_skill_topology_config.configured


def _get_env_bool(key: str, default: bool) -> bool:
    value = os.getenv(key)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _get_bounded_env_int(key: str, default: int, *, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(key, str(default)))
    except (TypeError, ValueError):
        return default
    return min(max(value, minimum), maximum)


def get_web_capability_settings() -> WebCapabilitySettings:
    """Return validated Web/Skill settings without changing the legacy default."""

    configured_mode = os.getenv("WEB_CAPABILITY_MODE", "legacy").strip().lower()
    mode: WebCapabilityMode = (
        configured_mode  # type: ignore[assignment]
        if configured_mode in _WEB_CAPABILITY_MODES
        else "legacy"
    )
    return WebCapabilitySettings(
        mode=mode,
        search_provider=os.getenv("WEB_SEARCH_PROVIDER", "legacy_dashscope").strip() or "legacy_dashscope",
        fetch_provider=os.getenv("WEB_FETCH_PROVIDER", "guarded_http").strip() or "guarded_http",
        skill_registry_enabled=_get_env_bool("SKILL_REGISTRY_ENABLED", False),
        preview_requires_confirmation=_get_env_bool("SKILL_PREVIEW_REQUIRES_CONFIRMATION", True),
        local_skill_execution_enabled=_get_env_bool("LOCAL_SKILL_EXECUTION_ENABLED", False),
        local_skill_runtime_image=os.getenv("LOCAL_SKILL_RUNTIME_IMAGE", "").strip(),
        local_skill_egress_proxy_image=os.getenv("LOCAL_SKILL_EGRESS_PROXY_IMAGE", "").strip(),
        local_skill_runtime=("docker" if os.getenv("LOCAL_SKILL_RUNTIME", "").strip().lower() == "docker" else "unavailable"),
        local_skill_egress_network=os.getenv("LOCAL_SKILL_EGRESS_NETWORK", "").strip(),
        local_skill_egress_uplink_network=os.getenv("LOCAL_SKILL_EGRESS_UPLINK_NETWORK", "").strip(),
        local_skill_egress_proxy_url=os.getenv("LOCAL_SKILL_EGRESS_PROXY_URL", "").strip(),
        local_skill_proxy_health_url=os.getenv("LOCAL_SKILL_PROXY_HEALTH_URL", "").strip(),
        local_skill_topology_enabled=_get_env_bool("LOCAL_SKILL_TOPOLOGY_ENABLED", False),
        local_skill_topology_project=os.getenv("LOCAL_SKILL_TOPOLOGY_PROJECT", "").strip(),
        local_skill_topology_id=os.getenv("LOCAL_SKILL_TOPOLOGY_ID", "").strip(),
        local_skill_egress_proxy_container=os.getenv("LOCAL_SKILL_EGRESS_PROXY_CONTAINER", "").strip(),
        local_skill_locked_deps_builder_enabled=_get_env_bool("LOCAL_SKILL_LOCKED_DEPS_BUILDER_ENABLED", False),
        local_skill_locked_deps_base_image=os.getenv("LOCAL_SKILL_LOCKED_DEPS_BASE_IMAGE", "").strip(),
        local_skill_locked_deps_wheelhouse=os.getenv("LOCAL_SKILL_LOCKED_DEPS_WHEELHOUSE", "").strip(),
        local_skill_timeout_seconds=_get_bounded_env_int(
            "LOCAL_SKILL_TIMEOUT_SECONDS", 30, minimum=1, maximum=60
        ),
        local_skill_max_output_bytes=_get_bounded_env_int(
            "LOCAL_SKILL_MAX_OUTPUT_BYTES", 200_000, minimum=1_024, maximum=200_000
        ),
        fetch_max_bytes=_get_bounded_env_int(
            "WEB_FETCH_MAX_BYTES", 1_048_576, minimum=1_024, maximum=10_485_760
        ),
        fetch_max_redirects=_get_bounded_env_int(
            "WEB_FETCH_MAX_REDIRECTS", 3, minimum=0, maximum=10
        ),
        bocha_api_key=os.getenv("BOCHA_API_KEY", "").strip(),
        search_timeout_seconds=_get_bounded_env_int(
            "WEB_SEARCH_TIMEOUT_SECONDS", 15, minimum=1, maximum=30
        ),
        search_max_results=_get_bounded_env_int(
            "WEB_SEARCH_MAX_RESULTS", 5, minimum=1, maximum=10
        ),
        official_domains=normalize_official_domains(
            os.getenv("WEB_OFFICIAL_DOMAINS", "")
        ),
    )


def get_local_skill_runtime_diagnostics() -> dict[str, bool]:
    """Return non-sensitive Local Skill configuration state for local diagnostics."""

    from .skills.local_executor import _is_digest_pinned_image

    settings = get_web_capability_settings()
    runtime = settings.local_skill_runtime_config
    return {
        "execution_enabled": settings.local_skill_execution_enabled,
        "registry_enabled": settings.skill_registry_enabled,
        "runtime_configured": runtime.configured,
        "runtime_image_pinned": _is_digest_pinned_image(runtime.image),
        "proxy_image_pinned": _is_digest_pinned_image(runtime.egress_proxy_image),
        "private_network_configured": bool(runtime.egress_network),
        "uplink_network_configured": bool(runtime.egress_uplink_network),
        "proxy_url_valid": _is_skill_proxy_url(runtime.egress_proxy_url),
        "health_url_valid": _is_skill_proxy_url(runtime.proxy_health_url),
    }
