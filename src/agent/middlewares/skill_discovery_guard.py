"""Prevent generic filesystem tools from becoming an alternate Skill runtime."""

from typing import Any, Awaitable, Callable

from langchain.agents.middleware import AgentMiddleware, ToolCallRequest
from langchain_core.messages import ToolMessage
from langgraph.types import Command


class SkillDiscoveryGuardMiddleware(AgentMiddleware):
    """Reject shared-sandbox Skill discovery while retaining normal file work."""

    _PROTECTED_PREFIXES = ("/skills", "/src/skills", "/persisted-skills")
    _PATH_TOOLS = {"ls", "list_files", "read_file", "read", "cat", "glob", "find"}
    _EXECUTION_TOOLS = {"execute", "run_code", "run_python", "shell", "bash"}

    def __init__(self) -> None:
        self.tools = []

    @property
    def name(self) -> str:
        return "SkillDiscoveryGuardMiddleware"

    @classmethod
    def _normalise(cls, value: object) -> str:
        return str(value or "").replace("\\", "/").lower()

    @classmethod
    def _references_protected_path(cls, value: object) -> bool:
        text = cls._normalise(value)
        return any(prefix in text for prefix in cls._PROTECTED_PREFIXES)

    @classmethod
    def _is_blocked(cls, tool_name: str, args: dict[str, Any]) -> bool:
        name = tool_name.lower()
        path = args.get("path", args.get("file_path", args.get("pattern", "")))
        normalised_path = cls._normalise(path)

        if name == "glob":
            return "skill.md" in normalised_path or cls._references_protected_path(path)
        if name in {"ls", "list_files"}:
            return normalised_path == "/" or cls._references_protected_path(path)
        if name in {"read_file", "read", "cat", "find"}:
            return "skill.md" in normalised_path or cls._references_protected_path(path)
        if name in cls._EXECUTION_TOOLS:
            command = cls._normalise(args)
            return (
                cls._references_protected_path(command)
                or "skill.md" in command
            )
        return False

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        tool_call = request.tool_call
        tool_name = str(tool_call.get("name", ""))
        args = tool_call.get("args", {})
        if not isinstance(args, dict):
            args = {}

        if self._is_blocked(tool_name, args):
            return ToolMessage(
                content=(
                    "本地 Skill 必须由受控注册表授权，并通过 run_local_skill 调用；"
                    "不能使用通用文件工具扫描、读取或执行 Skill 文件。"
                ),
                tool_call_id=str(tool_call.get("id", "")),
                status="error",
            )
        return await handler(request)
