"""分类 LangGraph 流事件。

分类依据事件类型、命名空间和元数据，而不是猜测模型文本，
用于区分阶段、工具、子 Agent、评审和主 Agent 的可见输出。
"""
from __future__ import annotations

from enum import StrEnum

from langchain_core.messages import AIMessage, ToolMessage


class StreamMessageKind(StrEnum):
    PHASE = "phase"
    TODO = "todo"
    TOOL = "tool"
    MAIN_FINAL_CANDIDATE = "main_final_candidate"
    MAIN_PROGRESS = "main_progress"
    SUBAGENT = "subagent"
    REVIEW = "review"
    UNKNOWN = "unknown"


def classify_stream_chunk(namespace: tuple, chunk_type: str, chunk: object) -> StreamMessageKind:
    """保守分类一条流事件；无法识别时返回 UNKNOWN。"""
    if chunk_type == "values":
        if not isinstance(chunk, dict):
            return StreamMessageKind.UNKNOWN
        if "phase" in chunk:
            return StreamMessageKind.PHASE
        if "todos" in chunk:
            return StreamMessageKind.TODO
        return StreamMessageKind.UNKNOWN

    if chunk_type == "custom":
        if isinstance(chunk, dict) and str(chunk.get("type", "")).startswith("rubric_"):
            return StreamMessageKind.REVIEW
        return StreamMessageKind.UNKNOWN

    if chunk_type != "messages":
        return StreamMessageKind.UNKNOWN

    message, metadata = _unwrap_message(chunk)
    if isinstance(message, ToolMessage):
        return StreamMessageKind.TOOL
    if not isinstance(message, AIMessage):
        return StreamMessageKind.UNKNOWN

    namespace_text = "/".join(map(str, namespace)).lower()
    if "rubric" in namespace_text or _has_rubric_source(metadata):
        return StreamMessageKind.REVIEW
    if namespace:
        return StreamMessageKind.SUBAGENT
    if isinstance(metadata, dict) and metadata.get("final_answer") is True:
        return StreamMessageKind.MAIN_FINAL_CANDIDATE
    return StreamMessageKind.MAIN_PROGRESS


def is_final_state(state: dict | object) -> str | None:
    """只读取图状态中明确发布的最终回答。"""
    if not isinstance(state, dict):
        return None
    answer = state.get("final_answer")
    return answer.strip() if isinstance(answer, str) and answer.strip() else None


def _unwrap_message(chunk: object) -> tuple[object, object]:
    if isinstance(chunk, (tuple, list)) and chunk:
        return chunk[0], chunk[1] if len(chunk) > 1 else {}
    return chunk, {}


def _has_rubric_source(metadata: object) -> bool:
    if not isinstance(metadata, dict):
        return False
    source = metadata.get("lc_source") or metadata.get("source")
    return source == "rubric_grader"
