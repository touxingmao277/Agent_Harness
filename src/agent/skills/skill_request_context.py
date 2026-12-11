"""显式远程 Skill 调用使用的请求级路由状态。"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass


@dataclass
class _SkillRequestState:
    skillhub_failure: bool = False
    chart_cache: dict[str, tuple[str, dict | None]] | None = None
    web_search_cache: dict[str, tuple[str, dict]] | None = None


_request_state: ContextVar[_SkillRequestState | None] = ContextVar(
    "skill_request_state",
    default=None,
)


def begin_request_scope() -> Token:
    """开始一轮聊天请求，并初始化显式 Skill 的回退状态。"""

    return _request_state.set(_SkillRequestState())


def end_request_scope(token: Token) -> None:
    """恢复调用方原有的请求级 Skill 路由状态。"""

    _request_state.reset(token)


def mark_skillhub_failure() -> None:
    """明确指定的 SkillHub 执行失败后，阻止自动转用网页搜索。"""

    state = _request_state.get()
    if state is not None:
        state.skillhub_failure = True


def is_web_fallback_blocked() -> bool:
    """检查当前请求是否必须停止，不能回退到网页搜索。"""

    state = _request_state.get()
    return state.skillhub_failure if state is not None else False


def get_chart_cache() -> dict[str, tuple[str, dict | None]] | None:
    """返回请求级图表缓存，用于避免重复渲染。"""
    state = _request_state.get()
    if state is None:
        return None
    if state.chart_cache is None:
        state.chart_cache = {}
    return state.chart_cache


def get_web_search_cache() -> dict[str, tuple[str, dict]] | None:
    """返回请求级搜索缓存，用于避免重复调用提供方。"""
    state = _request_state.get()
    if state is None:
        return None
    if state.web_search_cache is None:
        state.web_search_cache = {}
    return state.web_search_cache
# 请求级路由辅助函数结束。
