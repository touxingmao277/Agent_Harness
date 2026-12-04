"""
核心 SSE 流式对话 + 中断检测 + 中断恢复 + 展示消息持久化

关键设计：
- 双模式流: stream_mode=["messages", "values"], subgraphs=True
- 输出格式: (namespace, mode, data) 三元组
- 中断检测在 messages 处理之前（values 流优先）
- display_messages 实时累积（用户消息 + 助手回复 + 工具调用）
- SSE 事件协议: token / tool_start / tool_args / tool_result / tool_end / interrupt / done
"""
import inspect
import json
import re
import traceback
import uuid
from typing import AsyncGenerator
from datetime import datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from langgraph.types import Command

from ..agent_loader import agent_loader
from ...agent.schema import ChatRequest, ResumeRequest, SkillOperation, WebEvidence
from ...agent.log_utils import web_logger
from ...agent.backends.sandbox_holder import get_sandbox
from ...agent.skills.skill_request_context import begin_request_scope, end_request_scope
from ..services.artifact_service import ArtifactService, default_artifact_storage_dir
from ..services.stream_message_classifier import StreamMessageKind, classify_stream_chunk, is_final_state

router = APIRouter(prefix="/api/chat", tags=["chat"])

_active_streams: set[str] = set()


def create_artifact_service() -> ArtifactService:
    return ArtifactService(storage_dir=default_artifact_storage_dir(), metadata_repository=agent_loader)


def sse_event(event: str, data: dict) -> str:
    """格式化 SSE 事件（严格遵循 event:/data: 协议）"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def sanitize_final_answer(value: object) -> str:
    """Remove review/debug narration accidentally copied into the user answer."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    process_markers = (
        "评审员",
        "评审器",
        "评审反馈",
        "重新执行查询",
        "严格遵守规范",
        "严格遵守所有准则",
        "完美的只读查询",
        "必须遵守的规则",
        "以下是完全符合",
    )
    if any(marker in text for marker in process_markers):
        anchors = (
            "从order_page查询结果中，我只能报告：",
            "从 order_page 查询结果中，我只能报告：",
            "最终符合所有标准的响应：",
            "最终响应：",
        )
        positions = [text.find(anchor) for anchor in anchors if text.find(anchor) >= 0]
        if positions:
            text = text[min(positions):]
            for anchor in anchors:
                if text.startswith(anchor):
                    text = text[len(anchor):].lstrip()
                    break
        else:
            text = "\n\n".join(
                part for part in text.split("\n\n")
                if not any(marker in part for marker in process_markers)
            ).strip()
    if "最终响应：" in text:
        text = text.split("最终响应：", 1)[0].rstrip()
    if text.startswith("最终响应："):
        text = text[len("最终响应："):].lstrip()
    return text


def sanitize_unverified_web_answer(value: str, evidence: list[dict]) -> str:
    """Withhold factual prose when legacy search produced no citable sources."""
    if not isinstance(value, str) or not evidence:
        return value
    unavailable = any(
        item.get("provider") == "legacy_dashscope"
        and not item.get("sources")
        for item in evidence
        if isinstance(item, dict)
    )
    if unavailable:
        warning = "以下内容来自未验证的 legacy 模型摘要，仅供线索，不能视为已核实事实。\n\n"
        if value.startswith(warning):
            return value
        return warning + value
    return value


def _approval_event(value: dict) -> dict:
    """Translate one HITL action into a reviewable order summary."""
    actions = value.get("action_requests")
    if isinstance(actions, list):
        if len(actions) != 1 or not isinstance(actions[0], dict):
            raise ValueError("unsupported approval action count")
        action = actions[0]
        name = action.get("name", "")
        args = action.get("args") or {}
        if not isinstance(args, dict):
            raise ValueError("invalid approval arguments")
        order_data = args.get("order_data", args)
        if isinstance(order_data, str):
            try:
                order_data = json.loads(order_data)
            except (json.JSONDecodeError, TypeError):
                order_data = {"order_data": order_data}
        if not isinstance(order_data, dict):
            order_data = {"order_data": order_data}
        if "id" in args:
            order_data = {"id": args["id"], **order_data}
        return {"interrupt_type": "hitl_approval", "tool_name": name,
                "tool_args": args, "order_data": order_data}
    return {"interrupt_type": "hitl_approval", "tool_name": value.get("tool_name", ""),
            "tool_args": value.get("tool_args", value), "order_data": value.get("tool_args", value)}


def interrupt_payload_from_state(state: object) -> dict | None:
    """Convert a persisted LangGraph interrupt into the frontend payload."""
    interrupts = getattr(state, "interrupts", None)
    if not interrupts:
        return None
    item = interrupts[0]
    value = item.value if hasattr(item, "value") else item
    if not isinstance(value, dict):
        return None
    if value.get("type") == "order_info_request":
        return {
            "interrupt_type": "order_info_supplement",
            "missing_fields": value.get("missing_fields", []),
            "message": value.get("message", ""),
            "validation_error": value.get("validation_error", ""),
            "extracted_data": value.get("current_data", {}),
        }
    if "action_requests" in value:
        return _approval_event(value)
    return {
        "interrupt_type": "hitl_approval",
        "tool_name": value.get("tool_name", ""),
        "tool_args": value.get("tool_args", value),
        "order_data": value.get("tool_args", value),
    }


def classify_stream_error(exc: Exception) -> str:
    """Map internal failures to a small, UI-safe diagnostic vocabulary."""

    class_name = type(exc).__name__.lower()
    module_name = type(exc).__module__.lower()
    message = str(exc).lower()
    combined = " ".join((class_name, module_name, message))

    if any(token in combined for token in ("mongodb", "pymongo", "store", "database", "motor")):
        return "agent_store_error"
    if any(token in combined for token in ("tool", "sandbox", "mcp", "filesystem")):
        return "agent_tool_error"
    if any(token in combined for token in ("model", "llm", "dashscope", "openai", "anthropic")):
        return "agent_model_error"
    return "agent_internal_error"


def safe_exception_traceback(exc: Exception) -> str:
    """Keep traceback context while masking common credential-bearing values."""

    trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    trace = re.sub(
        r"(?i)(mongodb(?:\+srv)?://[^:\s/@]+:)[^@\s]+(@)",
        r"\1[REDACTED]\2",
        trace,
    )
    trace = re.sub(r"mongodb(?:\+srv)?://[^\s'\"]+", "mongodb://[REDACTED]", trace)
    trace = re.sub(
        r"(?i)(api[_-]?key|access[_-]?token|secret|password)(\s*[=:]\s*)[^\s,;]+",
        r"\1\2[REDACTED]",
        trace,
    )
    return re.sub(r"/workspace(?:/[^\s\"'<>]*)?", "[sandbox file]", trace)


async def persist_failed_turn(
    *,
    thread_id: str,
    display_messages: list[dict],
    message_id: str,
    error_id: str,
    error_code: str,
    skill_operations: list[dict],
) -> None:
    """Persist a failed turn without converting partial model output into an answer."""

    display_messages[:] = [
        item for item in display_messages
        if not (item.get("role") == "assistant" and item.get("id") == message_id)
    ]
    display_messages.append({
        "id": message_id,
        "role": "assistant",
        "content": "服务内部错误，请稍后重试。",
        "status": "failed",
        "error_id": error_id,
        "error_code": error_code,
        "skill_operations": list(skill_operations),
        "schema_version": 3,
        "timestamp": datetime.now().isoformat(),
    })
    await agent_loader.save_display_messages(thread_id, display_messages)


def safe_tool_text(value: object, *, limit: int) -> str:
    """Keep tool diagnostics useful without leaking sandbox file locations."""
    text = value if isinstance(value, str) else str(value)
    text = re.sub(r"/workspace(?:/[^\s\"'<>]*)?", "[sandbox file]", text)
    return text[:limit]


def is_rejected_resume(resume_data: object) -> bool:
    """Return whether a resume request rejects every pending approval action."""

    if not isinstance(resume_data, dict):
        return False
    decisions = resume_data.get("decisions")
    return (
        isinstance(decisions, list)
        and bool(decisions)
        and all(isinstance(decision, dict) and decision.get("type") == "reject" for decision in decisions)
    )


async def clear_thread_state(loader: object, thread_id: str) -> None:
    """Clear the persisted graph checkpoint after a terminal approval rejection."""

    clear_state = getattr(loader, "clear_thread_state", None)
    if not callable(clear_state):
        raise RuntimeError("Approval state cleanup is unavailable")
    result = clear_state(thread_id)
    if inspect.isawaitable(result):
        await result


def normalize_structured_artifact(value: object, model_type):
    """Validate tool-provided metadata instead of extracting facts from text."""

    if not isinstance(value, dict):
        return None
    try:
        return model_type.model_validate(value).model_dump(mode="json")
    except Exception:
        return None


def append_unique_structured(buffer: list[dict], value: dict) -> bool:
    """Append one structured event once while preserving tool-event order."""

    signature = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if any(json.dumps(item, ensure_ascii=False, sort_keys=True) == signature for item in buffer):
        return False
    buffer.append(value)
    return True


def upsert_skill_operation(buffer: list[dict], value: dict) -> bool:
    """Keep the latest state for one operation while streaming each transition."""

    operation_id = value.get("operation_id")
    if not isinstance(operation_id, str) or not operation_id:
        return append_unique_structured(buffer, value)
    for index, current in enumerate(buffer):
        if current.get("operation_id") != operation_id:
            continue
        if current == value:
            return False
        buffer[index] = value
        return True
    buffer.append(value)
    return True


# Harness 阶段 → 前端展示文案
PHASE_LABELS = {
    "planning": "📝 规划中",
    "executing": "⚙️ 执行中",
    "reviewing": "🔍 审查中",
    "result": "📊 已完成",
    "thinking": "💭 思考中",
}


async def stream_chat_response(
    message: str,
    thread_id: str,
    user_id: str = "default_user",
    resume_data: dict = None,
) -> AsyncGenerator[str, None]:
    """
    核心流式响应生成器

    双流模式（subgraphs=True 时输出为 3-tuple）：
    - (namespace, "values", data): 检测中断（interrupts 字段）
    - (namespace, "messages", data): 逐 token 输出 + 工具调用事件

    消息累积：
    - 实时将 assistant 回复追加到 display_messages
    - 流结束后持久化到 MongoDB
    """
    if thread_id in _active_streams:
        yield sse_event("error", {"message": "当前本地测试仅支持一条进行中的对话，请等待当前任务完成。"})
        yield sse_event("done", {"thread_id": thread_id, "interrupted": False})
        return
    _active_streams.add(thread_id)
    skill_request_scope = begin_request_scope()
    try:
        config = agent_loader.create_config(thread_id)

        # 加载已有消息（恢复场景）或初始化
        if resume_data:
            display_messages = await agent_loader.get_display_messages(thread_id)
            current_input = Command(resume=resume_data)
        else:
            display_messages = await agent_loader.get_display_messages(thread_id)
            display_messages.append({
                "id": str(uuid.uuid4()),
                "role": "user",
                "content": message,
                "timestamp": datetime.now().isoformat(),
            })
            current_input = {"messages": [{"role": "user", "content": message}]}
    except Exception:
        end_request_scope(skill_request_scope)
        _active_streams.discard(thread_id)
        raise

    # 当前助手消息累积缓冲
    final_content = ""
    message_id = str(uuid.uuid4())
    attachments = []
    published_chart_paths: set[str] = set()
    artifact_ids = []
    review = None
    artifact_service = create_artifact_service()
    tool_calls_buffer = []
    web_evidence_buffer: list[dict] = []
    skill_operations_buffer: list[dict] = []
    thinking_emitted = False
    phase = "thinking"  # 当前阶段: thinking → planning → executing → reviewing → result
    last_phase = "thinking"  # 上次已发射的阶段（去重）
    last_todos_sig = None  # 上次已发射的 todo 列表签名（去重）
    harness_trace: list = []  # Harness 阶段流转 trace（P3 可观测）

    try:
        # 发射“深度思考”事件（前端展示思考动画）
        yield sse_event("thinking", {"status": "start"})

        if is_rejected_resume(resume_data):
            rejection_content = (
                "任务已终止，未执行申请的操作。"
                if resume_data.get("cancel_task") is True
                else "审批已拒绝，未执行申请的操作。"
            )
            await clear_thread_state(agent_loader, thread_id)
            display_messages.append({
                "id": message_id,
                "role": "assistant",
                "content": rejection_content,
                "tool_calls": [],
                "attachments": [],
                "review": None,
                "web_evidence": [],
                "skill_operations": [],
                "schema_version": 3,
                "timestamp": datetime.now().isoformat(),
            })
            await agent_loader.save_display_messages(thread_id, display_messages)
            await agent_loader.save_harness_trace(thread_id, harness_trace)
            yield sse_event("thinking", {"status": "end"})
            yield sse_event("final_message", {
                "message_id": message_id,
                "content": rejection_content,
                "attachments": [],
                "review": None,
                "web_evidence": [],
                "skill_operations": [],
            })
            yield sse_event("done", {"thread_id": thread_id, "interrupted": False})
            return

        async for namespace, chunk_type, chunk in agent_loader.agent.astream(
            input=current_input,
            config=config,
            stream_mode=["messages", "values", "custom"],
            subgraphs=True,
        ):
            # ===== 中断检测 + 结构化 Harness 状态读取（必须在 messages 处理之前）=====
            if chunk_type == "values":
                if isinstance(chunk, dict):
                    # --- 结构化阶段流转（来自 HarnessPhaseMiddleware 写入的 state.phase）---
                    new_phase = chunk.get("phase")
                    explicit_final = is_final_state(chunk)
                    if explicit_final:
                        final_content = explicit_final
                    review_result = chunk.get("review_result")
                    if isinstance(review_result, dict):
                        verdict = review_result.get("verdict")
                        review = {
                            "status": "passed" if verdict == "satisfied" else "warning",
                            "summary": "已完成内部质量检查" if verdict == "satisfied" else "内部质量检查发现需关注项",
                        }
                    if new_phase and new_phase != last_phase:
                        last_phase = new_phase
                        phase = new_phase
                        label = PHASE_LABELS.get(new_phase, new_phase)
                        harness_trace.append({
                            "type": "phase",
                            "phase": new_phase,
                            "label": label,
                            "timestamp": datetime.now().isoformat(),
                        })
                        yield sse_event("phase", {
                            "phase": new_phase,
                            "label": label,
                        })

                    # --- 结构化 todo 列表（来自 TodoListMiddleware 的 write_todos 状态）---
                    todos = chunk.get("todos")
                    if todos is not None:
                        todos_sig = json.dumps(todos, ensure_ascii=False, sort_keys=True)
                        if todos_sig != last_todos_sig:
                            last_todos_sig = todos_sig
                            plan_items = [
                                {
                                    "id": f"todo-{i}",
                                    "content": t.get("content", ""),
                                    "status": t.get("status", "pending"),
                                }
                                for i, t in enumerate(todos)
                            ]
                            if plan_items:
                                yield sse_event("todo_update", {
                                    "phase": "planning",
                                    "todos": plan_items,
                                })

                    # --- 中断检测 ---
                    interrupts = chunk.get("__interrupt__") or chunk.get("interrupts")
                    if interrupts:
                        for interrupt_item in interrupts:
                            interrupt_value = (
                                interrupt_item.value
                                if hasattr(interrupt_item, "value")
                                else interrupt_item
                            )
                            if isinstance(interrupt_value, dict):
                                # 判断中断类型
                                if interrupt_value.get("type") == "order_info_request":
                                    yield sse_event("interrupt", {
                                        "interrupt_type": "order_info_supplement",
                                        "missing_fields": interrupt_value.get("missing_fields", []),
                                        "message": interrupt_value.get("message", ""),
                                        "validation_error": interrupt_value.get("validation_error", ""),
                                        "extracted_data": interrupt_value.get("current_data", {}),
                                    })
                                elif "action_requests" in interrupt_value:
                                    yield sse_event("interrupt", _approval_event(interrupt_value))
                                else:
                                    # 通用中断（interrupt_on 触发的审批）
                                    yield sse_event("interrupt", {
                                        "interrupt_type": "hitl_approval",
                                        "tool_name": interrupt_value.get("tool_name", ""),
                                        "tool_args": interrupt_value.get("tool_args", interrupt_value),
                                        "order_data": interrupt_value.get("tool_args", interrupt_value),
                                    })

                        # Interrupted turns deliberately keep no partial assistant body.
                        await agent_loader.save_display_messages(thread_id, display_messages)
                        await agent_loader.save_harness_trace(thread_id, harness_trace)
                        if message:
                            title = message[:20] + "..." if len(message) > 20 else message
                            await agent_loader.save_conversation(thread_id, user_id, title)
                        if not thinking_emitted:
                            yield sse_event("thinking", {"status": "end"})
                            thinking_emitted = True
                        yield sse_event("done", {"thread_id": thread_id, "interrupted": True})
                        return
                continue

            # ===== Custom 流处理（评审器等中间件的结构化事件）=====
            if chunk_type == "custom":
                if isinstance(chunk, dict):
                    ev_type = chunk.get("type", "")
                    if ev_type == "rubric_evaluation_start":
                        # 评审器开始 grading → 进入审查阶段
                        if phase != "reviewing":
                            phase = "reviewing"
                            last_phase = "reviewing"
                            yield sse_event("phase", {"phase": "reviewing", "label": "🔍 审查中"})
                    elif ev_type == "rubric_evaluation_end":
                        # 评审器产出结构化判定 → 发射 review_result 事件
                        review_data = {
                            "verdict": chunk.get("result", ""),
                            "explanation": chunk.get("explanation", ""),
                            "criteria": chunk.get("criteria", []),
                            "iteration": chunk.get("iteration", 0),
                        }
                        harness_trace.append({
                            "type": "review",
                            **review_data,
                            "timestamp": datetime.now().isoformat(),
                        })
                        yield sse_event("review_result", review_data)
                continue

            # ===== Messages 流处理 =====
            if chunk_type == "messages":
                namespace_text = "/".join(map(str, namespace)).lower()
                if "rubric" in namespace_text or "grader" in namespace_text:
                    continue
                # chunk 格式: (message_chunk, metadata_dict)
                if isinstance(chunk, (list, tuple)) and len(chunk) >= 1:
                    token = chunk[0]
                    token_metadata = chunk[1] if len(chunk) > 1 else {}
                else:
                    token = chunk
                    token_metadata = {}

                if token is None:
                    continue

                token_type = getattr(token, "type", "")
                content = getattr(token, "content", "")
                tool_call_chunks = getattr(token, "tool_call_chunks", None)

                # AIMessage with tool_call_chunks → tool_start / tool_args
                if tool_call_chunks:
                    # 首次收到工具调用时结束 thinking 状态
                    if not thinking_emitted:
                        yield sse_event("thinking", {"status": "end"})
                        thinking_emitted = True
                    for tc in tool_call_chunks:
                        if isinstance(tc, dict):
                            if tc.get("name"):
                                tool_calls_buffer.append({
                                    "id": tc.get("id", str(uuid.uuid4())),
                                    "name": tc["name"],
                                    "args": "",
                                    "status": "running",
                                })
                                yield sse_event("tool_start", {
                                    "name": tc["name"],
                                    "id": tc.get("id", ""),
                                })
                            if tc.get("args"):
                                safe_args = safe_tool_text(tc["args"], limit=2000)
                                # 追加到最近的 tool_call
                                if tool_calls_buffer:
                                    tool_calls_buffer[-1]["args"] += safe_args
                                yield sse_event("tool_args", {"args": safe_args})
                    continue

                # ToolMessage → tool_result / tool_end
                if token_type == "tool":
                    raw_tool_name = getattr(token, "name", None)
                    tool_name = raw_tool_name if isinstance(raw_tool_name, str) and raw_tool_name else "unknown"
                    tool_content = safe_tool_text(content, limit=2000)
                    artifact = getattr(token, "artifact", None)
                    if isinstance(artifact, dict):
                        skill_operation = normalize_structured_artifact(
                            artifact.get("skill_operation"), SkillOperation
                        )
                        if skill_operation and upsert_skill_operation(skill_operations_buffer, skill_operation):
                            yield sse_event("skill_operation", {"operation": skill_operation})

                        web_evidence = normalize_structured_artifact(
                            artifact.get("web_evidence"), WebEvidence
                        )
                        if web_evidence and append_unique_structured(web_evidence_buffer, web_evidence):
                            yield sse_event("web_evidence", {"evidence": web_evidence})
                    if isinstance(artifact, dict) and artifact.get("kind") in {"image", "document"}:
                        try:
                            artifact_path = artifact.get("sandbox_path") or artifact.get("local_path")
                            if artifact_path and artifact_path not in published_chart_paths:
                                if artifact.get("sandbox_path"):
                                    attachment = await artifact_service.publish_sandbox_file(
                                        sandbox=get_sandbox(),
                                        sandbox_path=artifact["sandbox_path"],
                                        thread_id=thread_id,
                                        message_id=message_id,
                                        title=artifact["title"],
                                        declared_kind=artifact["kind"],
                                    )
                                else:
                                    attachment = await artifact_service.publish_local_file(
                                        local_path=artifact["local_path"],
                                        thread_id=thread_id,
                                        message_id=message_id,
                                        title=artifact["title"],
                                        declared_kind=artifact["kind"],
                                    )
                                published_chart_paths.add(artifact_path)
                                attachments.append(attachment.to_api_dict())
                                artifact_ids.append(attachment.id)
                                yield sse_event("artifact", {"attachment": attachment.to_api_dict()})
                        except Exception:
                            tool_content = "文件已生成，但附件发布失败。"
                            web_logger.warning("artifact_publication_failed")
                    # 更新 buffer 中对应工具的状态
                    for tc in tool_calls_buffer:
                        if tc["name"] == tool_name and tc["status"] == "running":
                            tc["result"] = safe_tool_text(tool_content, limit=1000)
                            tc["status"] = "done"
                            break

                    # 检测 TODO 工具调用，发射任务列表更新事件
                    if "todo" in tool_name.lower() or "task" in tool_name.lower():
                        try:
                            # 尝试从工具参数中提取 todo 列表
                            todo_args = None
                            for tc in tool_calls_buffer:
                                if tc["name"] == tool_name and tc.get("args"):
                                    todo_args = tc["args"]
                                    break
                            if todo_args:
                                yield sse_event("todo_update", {
                                    "tool": tool_name,
                                    "args": safe_tool_text(todo_args, limit=2000),
                                    "result": safe_tool_text(tool_content, limit=500),
                                })
                        except Exception:
                            pass

                    yield sse_event("tool_result", {
                        "name": tool_name,
                        "content": safe_tool_text(tool_content, limit=2000),
                    })
                    yield sse_event("tool_end", {
                        "id": getattr(token, "tool_call_id", ""),
                    })
                    continue

                # AIMessage 纯文本 → token 事件
                message_kind = classify_stream_chunk(namespace, chunk_type, chunk)
                if (
                    content
                    and isinstance(content, str)
                    and content.strip()
                    and message_kind == StreamMessageKind.MAIN_FINAL_CANDIDATE
                    and not (isinstance(token_metadata, dict) and token_metadata.get("final_answer") is True)
                ):
                    # 首次收到 token 时结束 thinking
                    if not thinking_emitted:
                        yield sse_event("thinking", {"status": "end"})
                        thinking_emitted = True

                    source = "main"
                    if namespace:
                        ns_str = str(namespace)
                        if "analyst" in ns_str:
                            source = "analyst"
                        elif "order" in ns_str:
                            source = "order"
                    yield sse_event("token", {"content": content, "source": source})

        # ===== 流正常结束 =====
        has_terminal_answer = bool(final_content)
        final_content = sanitize_final_answer(final_content)
        final_content = sanitize_unverified_web_answer(final_content, web_evidence_buffer)
        if has_terminal_answer and not final_content:
            final_content = "本轮处理已完成。"
        if final_content:
            display_messages.append({
                "id": message_id,
                "role": "assistant",
                "content": final_content,
                "tool_calls": tool_calls_buffer,
                "attachments": artifact_ids,
                "review": review,
                "web_evidence": web_evidence_buffer,
                "skill_operations": skill_operations_buffer,
                "schema_version": 3,
                "timestamp": datetime.now().isoformat(),
            })

        await agent_loader.save_display_messages(thread_id, display_messages)
        await agent_loader.save_harness_trace(thread_id, harness_trace)

        # 自动生成会话标题（首条消息前20字）
        if message:
            title = message[:20] + "..." if len(message) > 20 else message
            await agent_loader.save_conversation(thread_id, user_id, title)

        if final_content:
            if not thinking_emitted:
                yield sse_event("thinking", {"status": "end"})
                thinking_emitted = True
            yield sse_event("final_message", {
                "message_id": message_id,
                "content": final_content,
                "attachments": attachments,
                "review": review,
                "web_evidence": web_evidence_buffer,
                "skill_operations": skill_operations_buffer,
            })
        elif not thinking_emitted:
            yield sse_event("thinking", {"status": "end"})
            thinking_emitted = True
        yield sse_event("done", {"thread_id": thread_id, "interrupted": False})

    except Exception as e:
        error_id = uuid.uuid4().hex
        error_code = classify_stream_error(e)
        try:
            from ...agent.audit_contracts import OperationContext, build_audit_event
            from ..services.audit_service import get_active_writer
            writer = get_active_writer()
            if writer is not None:
                context = OperationContext.create(thread_id, None)
                writer.submit(build_audit_event(context, "chat_error", "failed", fields={"error_id": error_id, "error_code": error_code}))
        except Exception:
            pass
        web_logger.error(
            "Stream error id=%s code=%s",
            error_id,
            error_code,
        )
        try:
            await persist_failed_turn(
                thread_id=thread_id,
                display_messages=display_messages,
                message_id=message_id,
                error_id=error_id,
                error_code=error_code,
                skill_operations=skill_operations_buffer,
            )
        except Exception:
            # The original Agent failure is the primary diagnostic. A persistence
            # failure must neither replace it nor create a recursive SSE failure.
            web_logger.error(
                "Failed to persist failed turn id=%s",
                error_id,
            )
        if not thinking_emitted:
            yield sse_event("thinking", {"status": "end"})
            thinking_emitted = True
        yield sse_event("error", {
            "message": "服务内部错误，请稍后重试。",
            "error_id": error_id,
            "error_code": error_code,
        })
        yield sse_event("done", {"thread_id": thread_id, "interrupted": False})
    finally:
        end_request_scope(skill_request_scope)
        _active_streams.discard(thread_id)


@router.post("/stream")
async def chat_stream(request: ChatRequest):
    """SSE 流式对话端点"""
    await agent_loader.initialize()

    thread_id = request.thread_id or agent_loader.generate_thread_id()

    return StreamingResponse(
        stream_chat_response(
            message=request.message,
            thread_id=thread_id,
            user_id=request.user_id,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Thread-Id": thread_id,
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{thread_id}/resume")
async def chat_resume(thread_id: str, request: ResumeRequest):
    """中断恢复端点"""
    await agent_loader.initialize()

    return StreamingResponse(
        stream_chat_response(
            message="",
            thread_id=thread_id,
            resume_data=request.resume,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Thread-Id": thread_id,
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{thread_id}/state")
async def chat_state(thread_id: str):
    """获取 Agent 状态（是否处于中断中）"""
    await agent_loader.initialize()
    config = agent_loader.create_config(thread_id)
    try:
        state = await agent_loader.agent.aget_state(config)
        is_interrupted = bool(state.next) if state else False
        return {
            "thread_id": thread_id,
            "interrupted": is_interrupted,
            "interrupt_data": interrupt_payload_from_state(state) if is_interrupted else None,
        }
    except Exception as exc:
        web_logger.exception("chat_state_load_failed", extra={"thread_id": thread_id})
        raise HTTPException(status_code=503, detail="会话状态暂时无法读取，请稍后重试") from exc


@router.get("/{thread_id}/history")
async def chat_history(thread_id: str):
    """获取对话消息历史"""
    messages = await agent_loader.get_display_messages(thread_id)
    return {"thread_id": thread_id, "messages": messages}
