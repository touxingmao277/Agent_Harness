"""Request-local routing state for explicit remote Skill invocations."""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass


@dataclass
class _SkillRequestState:
    skillhub_failure: bool = False


_request_state: ContextVar[_SkillRequestState | None] = ContextVar(
    "skill_request_state",
    default=None,
)


def begin_request_scope() -> Token:
    """Start one chat request with explicit-Skill fallback enabled."""

    return _request_state.set(_SkillRequestState())


def end_request_scope(token: Token) -> None:
    """Restore the caller's request-local Skill routing state."""

    _request_state.reset(token)


def mark_skillhub_failure() -> None:
    """Block automatic web search after an explicit SkillHub failure."""

    state = _request_state.get()
    if state is not None:
        state.skillhub_failure = True


def is_web_fallback_blocked() -> bool:
    """Return whether this request must stop instead of falling back to web search."""

    state = _request_state.get()
    return state.skillhub_failure if state is not None else False
