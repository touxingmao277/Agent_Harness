"""聊天 SSE 契约测试：验证流事件、中断恢复和最终消息持久化。"""

import unittest
import json
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from langchain_core.messages import AIMessage, ToolMessage

from src.api_view.services.stream_message_classifier import (
    StreamMessageKind,
    classify_stream_chunk,
    is_final_state,
)
from src.agent.schema import Attachment
from src.api_view.api.chat import safe_exception_traceback, sanitize_final_answer, stream_chat_response


class TestStreamMessageClassifier(unittest.TestCase):
    def test_sanitize_final_answer_removes_review_process_preamble(self):
        content = (
            "我完全理解了评审员的反馈。让我重新执行查询并给出符合标准的响应：\n\n"
            "从order_page查询结果中，我只能报告：\n\n"
            "- PO-MANUAL-002：未找到\n- PO-MANUAL-003：找到，状态待审核"
        )

        self.assertEqual(
            sanitize_final_answer(content),
            "- PO-MANUAL-002：未找到\n- PO-MANUAL-003：找到，状态待审核",
        )

    def test_sanitize_final_answer_discards_review_compliance_script_without_result(self):
        content = (
            "我完全理解了评审员的所有反馈。让我严格遵守所有准则，执行一次完美的只读查询：\n\n"
            "**必须遵守的规则：**\n- 只调用 order_page\n- 禁止调用写操作工具\n\n"
            "让我给出最终符合所有标准的响应："
        )

        self.assertEqual(sanitize_final_answer(content), "")
    def test_error_traceback_masks_connection_credentials_and_sandbox_paths(self):
        try:
            raise RuntimeError(
                "mongodb://admin:password@db.example:27017/app "
                "api_key=top-secret /workspace/private/report.md"
            )
        except RuntimeError as error:
            trace = safe_exception_traceback(error)

        self.assertNotIn("admin:password", trace)
        self.assertNotIn("top-secret", trace)
        self.assertNotIn("/workspace/private/report.md", trace)
        self.assertIn("[REDACTED]", trace)
        self.assertIn("[sandbox file]", trace)

    def test_review_and_subagent_text_are_never_final_candidates(self):
        self.assertEqual(
            classify_stream_chunk(("procurement-analyst",), "messages", (AIMessage(content="中间分析"), {})),
            StreamMessageKind.SUBAGENT,
        )
        self.assertEqual(
            classify_stream_chunk(("rubric",), "messages", (AIMessage(content="A grader reviewed"), {})),
            StreamMessageKind.REVIEW,
        )

    def test_root_messages_only_produce_progress_or_tool_events(self):
        self.assertEqual(
            classify_stream_chunk((), "messages", (AIMessage(content="正在查询"), {})),
            StreamMessageKind.MAIN_PROGRESS,
        )
        self.assertEqual(
            classify_stream_chunk((), "messages", (ToolMessage(content="54 records", tool_call_id="call-1"), {})),
            StreamMessageKind.TOOL,
        )

    def test_values_and_unknown_chunks_are_classified_conservatively(self):
        self.assertEqual(
            classify_stream_chunk((), "values", {"phase": "executing"}),
            StreamMessageKind.PHASE,
        )
        self.assertEqual(
            classify_stream_chunk((), "values", {"todos": []}),
            StreamMessageKind.TODO,
        )
        self.assertEqual(
            classify_stream_chunk(("unknown",), "messages", (object(), {})),
            StreamMessageKind.UNKNOWN,
        )

    def test_final_answer_only_comes_from_explicit_terminal_state(self):
        self.assertEqual(is_final_state({"final_answer": "## 分析结论"}), "## 分析结论")
        self.assertIsNone(is_final_state({"messages": [AIMessage(content="not explicit")]}))
        self.assertIsNone(is_final_state({"final_answer": "   "}))


def _decode_sse(payload: str) -> dict:
    lines = payload.strip().splitlines()
    return {
        "event": lines[0].split(":", 1)[1].strip(),
        "data": json.loads(lines[1].split(":", 1)[1].strip()),
    }


class _FakeAgent:
    async def astream(self, **_kwargs):
        artifact = {
            "sandbox_path": "/workspace/charts/supplier-value.png",
            "title": "供应商库存价值对比",
            "kind": "image",
            "mime_type": "image/png",
        }
        yield (), "values", {"phase": "planning"}
        yield ("procurement-analyst",), "messages", (AIMessage(content="子 Agent 中间分析"), {})
        yield ("rubric",), "messages", (AIMessage(content="A grader reviewed this"), {})
        yield (), "messages", (ToolMessage(
            content="图表写入 /workspace/charts/supplier-value.png",
            tool_call_id="call-chart",
            name="generate_chart",
            artifact=artifact,
        ), {})
        yield (), "values", {
            "phase": "result",
            "final_answer": "## 分析结论\n优先选择供应商 A。",
            "review_result": {"verdict": "satisfied"},
        }


class _DirectReplyAgent:
    async def astream(self, **_kwargs):
        yield (), "values", {
            "phase": "result",
            "final_answer": "你好，user_a。请告诉我需要处理的采购事项。",
        }


class _DuplicateArtifactAgent:
    async def astream(self, **_kwargs):
        artifact = {
            "sandbox_path": "/workspace/charts/reused.png",
            "title": "重复图表",
            "kind": "image",
            "mime_type": "image/png",
        }
        for index in range(2):
            yield (), "messages", (ToolMessage(
                content="图表已生成",
                tool_call_id=f"call-chart-{index}",
                name="generate_chart",
                artifact=artifact,
            ), {})
        yield (), "values", {"phase": "result", "final_answer": "完成"}


class _DocumentArtifactAgent:
    async def astream(self, **_kwargs):
        yield (), "messages", (ToolMessage(
            content="文件已生成",
            tool_call_id="call-document",
            name="generate_document",
            artifact={
                "kind": "document",
                "sandbox_path": "/workspace/output/supplier-list.md",
                "title": "供应商清单",
                "filename": "supplier-list.md",
                "mime_type": "text/markdown",
            },
        ), {})
        yield (), "values", {"phase": "result", "final_answer": "报告已生成。"}


class _LegacyUnverifiedAnswerAgent:
    async def astream(self, **_kwargs):
        yield (), "messages", (ToolMessage(
            content="网页检索证据未获得可验证来源。",
            tool_call_id="call-legacy",
            name="web_search",
            artifact={"web_evidence": {
                "query": "摩托车刹车片", "searched_at": "2026-01-01T00:00:00+00:00",
                "provider": "legacy_dashscope", "status": "unavailable", "sources": [],
                "limitations": ["legacy_unstructured_response"],
            }},
        ), {})
        yield (), "values", {"phase": "result", "final_answer": "摩擦系数为0.45，寿命约2万公里。"}


class _SkillOperationAgent:
    async def astream(self, **_kwargs):
        running = {
            "operation_id": "local-skill-1",
            "type": "local_executable_skill",
            "status": "running",
            "summary": "正在受控执行本地 Skill。",
            "skill_ref": "multi-search@1.0.0",
            "provider": "local_skill",
            "next_action": "none",
        }
        finished = {
            **running,
            "status": "succeeded",
            "summary": "本地 Skill 已完成执行。",
        }
        yield (), "messages", (ToolMessage(
            content="开始执行",
            tool_call_id="call-local-skill-running",
            name="run_local_skill",
            artifact={"skill_operation": running},
        ), {})
        yield (), "messages", (ToolMessage(
            content="执行完成",
            tool_call_id="call-local-skill-finished",
            name="run_local_skill",
            artifact={
                "skill_operation": finished,
                "web_evidence": {
                    "query": "example.com official documentation",
                    "searched_at": "2026-11-13T00:00:00+00:00",
                    "provider": "local_skill:multi-search",
                    "intent": "general",
                    "status": "success",
                    "sources": [{
                        "id": "source-1",
                        "title": "Example Domain",
                        "url": "https://example.com/",
                        "snippet": "public source",
                    }],
                    "limitations": [],
                },
            },
        ), {})
        yield (), "values", {"phase": "result", "final_answer": "已完成。"}


class _FakeLoader:
    def __init__(self):
        self.agent = _FakeAgent()
        self.saved_messages = []
        self.traces = []
        self.saved_conversations = []

    def create_config(self, thread_id):
        return {"configurable": {"thread_id": thread_id}}

    async def get_display_messages(self, _thread_id):
        return []

    async def save_display_messages(self, _thread_id, messages):
        self.saved_messages = messages

    async def save_harness_trace(self, _thread_id, trace):
        self.traces = trace

    async def save_conversation(self, *args, **_kwargs):
        self.saved_conversations.append(args)


class _FakeArtifactService:
    def __init__(self):
        self.publish_count = 0

    async def publish_sandbox_file(self, **kwargs):
        self.publish_count += 1
        artifact_id = str(uuid4())
        is_document = kwargs.get("declared_kind") == "document"
        return Attachment(
            id=artifact_id,
            kind="document" if is_document else "image",
            title=kwargs["title"],
            file_name="supplier-list.md" if is_document else "chart.png",
            url=f"/api/artifacts/{artifact_id}",
            download_url=f"/api/artifacts/{artifact_id}?download=1",
            mime_type="text/markdown" if is_document else "image/png",
            size=12,
        )


class TestStructuredChatStream(unittest.IsolatedAsyncioTestCase):
    async def test_legacy_unverified_answer_is_preserved_with_warning(self):
        loader = _FakeLoader()
        loader.agent = _LegacyUnverifiedAnswerAgent()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [_decode_sse(event) async for event in stream_chat_response("搜索资料", "legacy-unverified")]
        final = next(event["data"]["content"] for event in events if event["event"] == "final_message")
        self.assertIn("摩擦系数为0.45", final)
        self.assertIn("未验证的 legacy 模型摘要", final)

    async def test_document_tool_output_is_published_as_a_download_attachment(self):
        loader = _FakeLoader()
        loader.agent = _DocumentArtifactAgent()
        service = _FakeArtifactService()
        with (
            patch("src.api_view.api.chat.agent_loader", loader),
            patch("src.api_view.api.chat.create_artifact_service", return_value=service),
        ):
            events = [_decode_sse(event) async for event in stream_chat_response("生成供应商清单", "document-attachment")]
        artifact = next(event["data"]["attachment"] for event in events if event["event"] == "artifact")
        self.assertEqual(artifact["kind"], "document")
        self.assertEqual(artifact["fileName"], "supplier-list.md")
        final = next(event["data"] for event in events if event["event"] == "final_message")
        self.assertEqual(final["attachments"][0]["mimeType"], "text/markdown")

    async def test_duplicate_chart_artifacts_are_published_once(self):
        loader = _FakeLoader()
        loader.agent = _DuplicateArtifactAgent()
        artifact_service = _FakeArtifactService()
        with (
            patch("src.api_view.api.chat.agent_loader", loader),
            patch("src.api_view.api.chat.get_sandbox", return_value=object()),
            patch("src.api_view.api.chat.create_artifact_service", return_value=artifact_service),
        ):
            events = [_decode_sse(event) async for event in stream_chat_response("生成图表", "duplicate-chart")]
        self.assertEqual(artifact_service.publish_count, 1)
        self.assertEqual(len([event for event in events if event["event"] == "artifact"]), 1)

    async def test_final_answer_hides_review_narration_and_emits_only_sanitized_result(self):
        noisy_answer = (
            "我完全理解了评审员的反馈。这是一个纯粹的只读查询任务，我必须严格遵守以下规则：\n\n"
            "- 只能使用查询工具\n- 禁止调用写操作工具\n\n"
            "让我重新执行查询并给出符合所有标准的响应：\n\n"
            "从order_page查询结果中，我只能报告：\n\n"
            "- PO-MANUAL-002：未找到\n- PO-MANUAL-003：找到，状态待审核\n\n"
            "最终响应："
        )

        class NoisyFinalAgent:
            async def astream(self, **_kwargs):
                yield (), "messages", (AIMessage(content=noisy_answer), {"final_answer": True})
                yield (), "values", {"phase": "result", "final_answer": noisy_answer}

        loader = _FakeLoader()
        loader.agent = NoisyFinalAgent()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [
                _decode_sse(event)
                async for event in stream_chat_response(
                    "检查采购订单是否存在 PO-MANUAL-002 与 PO-MANUAL-003",
                    "noisy-final-answer-thread",
                )
            ]

        final = next(event["data"] for event in events if event["event"] == "final_message")
        self.assertEqual(
            final["content"],
            "- PO-MANUAL-002：未找到\n- PO-MANUAL-003：找到，状态待审核",
        )
        self.assertFalse(any(event["event"] == "token" for event in events))

    async def test_final_answer_with_only_review_narration_gets_neutral_completion(self):
        class ReviewOnlyAgent:
            async def astream(self, **_kwargs):
                yield (), "values", {
                    "phase": "result",
                    "final_answer": "我完全理解了评审员的所有反馈。必须遵守的规则：只读查询。",
                }

        loader = _FakeLoader()
        loader.agent = ReviewOnlyAgent()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [
                _decode_sse(event)
                async for event in stream_chat_response("查询订单", "review-only-final-thread")
            ]

        final = next(event["data"] for event in events if event["event"] == "final_message")
        self.assertEqual(final["content"], "本轮处理已完成。")

    async def test_order_approval_event_contains_parsed_order_data(self):
        class ApprovalAgent:
            async def astream(self, **_kwargs):
                yield (), "values", {"__interrupt__": [SimpleNamespace(value={
                    "action_requests": [{"name": "order_create", "args": {
                        "order_data": json.dumps({
                            "orderNumber": "PO-MANUAL-001",
                            "orderDetail": [{"partId": 1, "quantity": 2, "unitPrice": 12.5}],
                        }),
                    }}],
                    "review_configs": [{"action_name": "order_create"}],
                })]}

        loader = _FakeLoader()
        loader.agent = ApprovalAgent()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [
                _decode_sse(event)
                async for event in stream_chat_response("创建采购订单", "approval-payload-thread")
            ]

        approval = next(event["data"] for event in events if event["event"] == "interrupt")
        self.assertEqual(approval["order_data"]["orderNumber"], "PO-MANUAL-001")
        self.assertEqual(approval["order_data"]["orderDetail"][0], {
            "partId": 1, "quantity": 2, "unitPrice": 12.5,
        })

    async def test_model_failure_after_skill_event_preserves_operation_in_history(self):
        class FailingAfterSkill:
            async def astream(self, **_kwargs):
                operation = {
                    'operation_id': 'skill-operation-failed',
                    'type': 'local_executable_skill',
                    'status': 'failed',
                    'summary': 'Skill 未启用。',
                    'error_id': 'skill-error-id',
                    'next_action': 'activate_skill',
                }
                yield (), 'messages', (ToolMessage(content='失败', tool_call_id='call-1',
                    name='load_local_skill', artifact={'skill_operation': operation}), {})
                raise RuntimeError('model unavailable')

        loader = _FakeLoader()
        loader.agent = FailingAfterSkill()
        with patch('src.api_view.api.chat.agent_loader', loader):
            events = [_decode_sse(event) async for event in stream_chat_response('加载 Skill', 'failure-after-skill')]

        streamed = next(event['data']['operation'] for event in events if event['event'] == 'skill_operation')
        self.assertEqual(loader.saved_messages[-1]['skill_operations'], [streamed])
        self.assertEqual(loader.saved_messages[-1]['error_code'], 'agent_model_error')
        self.assertNotEqual(loader.saved_messages[-1]['error_id'], streamed['error_id'])

    async def test_skill_operation_updates_persist_only_the_latest_status(self):
        loader = _FakeLoader()
        loader.agent = _SkillOperationAgent()

        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [
                _decode_sse(event)
                async for event in stream_chat_response("运行本地 Skill", "local-operation-1")
            ]

        operation_events = [event["data"]["operation"] for event in events if event["event"] == "skill_operation"]
        final = next(event["data"] for event in events if event["event"] == "final_message")
        names = [event["event"] for event in events]
        self.assertEqual([operation["status"] for operation in operation_events], ["running", "succeeded"])
        self.assertLess(names.index("skill_operation"), names.index("web_evidence"))
        self.assertLess(names.index("web_evidence"), names.index("final_message"))
        self.assertEqual(final["skill_operations"], [operation_events[-1]])
        self.assertEqual(loader.saved_messages[-1]["skill_operations"], [operation_events[-1]])
        self.assertEqual(final["web_evidence"][0]["intent"], "general")
        self.assertEqual(loader.saved_messages[-1]["web_evidence"], final["web_evidence"])

    async def test_direct_reply_has_no_review_or_tool_events(self):
        loader = _FakeLoader()
        loader.agent = _DirectReplyAgent()

        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [
                _decode_sse(event)
                async for event in stream_chat_response("你好我叫user_a", "direct-1")
            ]

        names = [event["event"] for event in events]
        self.assertEqual(names.count("final_message"), 1)
        thinking_statuses = [
            event["data"]["status"]
            for event in events
            if event["event"] == "thinking"
        ]
        self.assertEqual(thinking_statuses, ["start", "end"])
        thinking_end_index = next(
            index
            for index, event in enumerate(events)
            if event["event"] == "thinking" and event["data"]["status"] == "end"
        )
        self.assertLess(thinking_end_index, names.index("final_message"))
        self.assertLess(thinking_end_index, names.index("done"))
        self.assertNotIn("review_result", names)
        self.assertNotIn("tool_start", names)
        self.assertNotIn("tool_result", names)
        self.assertEqual(loader.saved_messages[-1]["tool_calls"], [])
        self.assertIsNone(loader.saved_messages[-1]["review"])

    async def test_stalled_thread_does_not_block_a_new_thread(self):
        release_first_stream = asyncio.Event()

        class ThreadAwareAgent:
            async def astream(self, *, config, **_kwargs):
                thread_id = config["configurable"]["thread_id"]
                if thread_id == "thread-1":
                    await release_first_stream.wait()
                    return
                yield (), "values", {"final_answer": "新会话可以正常开始。"}

        loader = _FakeLoader()
        loader.agent = ThreadAwareAgent()
        import src.api_view.api.chat as chat_module

        first_stream = None
        first_wait = None
        second_events = []
        try:
            with patch("src.api_view.api.chat.agent_loader", loader):
                first_stream = stream_chat_response("长任务", "thread-1")
                await anext(first_stream)
                first_wait = asyncio.create_task(anext(first_stream))
                await asyncio.sleep(0)
                second_events = [
                    _decode_sse(event)
                    async for event in stream_chat_response("新会话", "thread-2")
                ]
                release_first_stream.set()
                self.assertEqual(_decode_sse(await first_wait)["event"], "thinking")
                self.assertEqual(_decode_sse(await anext(first_stream))["event"], "done")
                with self.assertRaises(StopAsyncIteration):
                    await anext(first_stream)
                await first_stream.aclose()
        finally:
            release_first_stream.set()
            if first_wait is not None and not first_wait.done():
                try:
                    await first_wait
                except StopAsyncIteration:
                    pass
            if first_stream is not None:
                await first_stream.aclose()
            chat_module._active_streams.clear()

        self.assertNotIn("error", [event["event"] for event in second_events])
        self.assertEqual(
            next(event for event in second_events if event["event"] == "final_message")["data"]["content"],
            "新会话可以正常开始。",
        )

    async def test_second_stream_for_the_same_thread_is_rejected(self):
        release_first_stream = asyncio.Event()

        class StalledAgent:
            async def astream(self, **_kwargs):
                await release_first_stream.wait()
                return
                yield

        loader = _FakeLoader()
        loader.agent = StalledAgent()
        import src.api_view.api.chat as chat_module

        first_stream = None
        first_wait = None
        try:
            with patch("src.api_view.api.chat.agent_loader", loader):
                first_stream = stream_chat_response("长任务", "thread-1")
                await anext(first_stream)
                first_wait = asyncio.create_task(anext(first_stream))
                await asyncio.sleep(0)

                second_events = [
                    _decode_sse(event)
                    async for event in stream_chat_response("重复请求", "thread-1")
                ]

                self.assertEqual([event["event"] for event in second_events], ["error", "done"])
                self.assertIn("进行中的对话", second_events[0]["data"]["message"])

                release_first_stream.set()
                self.assertEqual(_decode_sse(await first_wait)["event"], "thinking")
                self.assertEqual(_decode_sse(await anext(first_stream))["event"], "done")
                with self.assertRaises(StopAsyncIteration):
                    await anext(first_stream)
                await first_stream.aclose()
        finally:
            release_first_stream.set()
            if first_wait is not None and not first_wait.done():
                try:
                    await first_wait
                except StopAsyncIteration:
                    pass
            if first_stream is not None:
                await first_stream.aclose()
            chat_module._active_streams.clear()

    async def test_stream_publishes_attachment_then_one_final_message(self):
        loader = _FakeLoader()

        with (
            patch("src.api_view.api.chat.agent_loader", loader),
            patch("src.api_view.api.chat.get_sandbox", return_value=object()),
            patch("src.api_view.api.chat.create_artifact_service", return_value=_FakeArtifactService()),
        ):
            events = [
                _decode_sse(event)
                async for event in stream_chat_response("分析供应商", "thread-1")
            ]

        names = [event["event"] for event in events]
        final_event = next(event for event in events if event["event"] == "final_message")
        self.assertLess(names.index("artifact"), names.index("final_message"))
        self.assertLess(names.index("final_message"), names.index("done"))
        self.assertNotIn("子 Agent", final_event["data"]["content"])
        self.assertNotIn("grader", final_event["data"]["content"].lower())
        self.assertNotIn("/workspace", loader.saved_messages[-1]["content"])
        self.assertEqual(loader.saved_messages[-1]["attachments"], [final_event["data"]["attachments"][0]["id"]])
        self.assertEqual(names.count("final_message"), 1)

    async def test_tool_result_does_not_expose_sandbox_paths(self):
        loader = _FakeLoader()
        with (
            patch("src.api_view.api.chat.agent_loader", loader),
            patch("src.api_view.api.chat.get_sandbox", return_value=object()),
            patch("src.api_view.api.chat.create_artifact_service", return_value=_FakeArtifactService()),
        ):
            events = [_decode_sse(event) async for event in stream_chat_response("分析供应商", "thread-1")]

        tool_result = next(event for event in events if event["event"] == "tool_result")
        self.assertNotIn("/workspace", tool_result["data"]["content"])

    async def test_rubric_tool_messages_are_not_exposed_as_user_tool_events(self):
        class RubricToolAgent:
            async def astream(self, **_kwargs):
                yield ("rubric",), "messages", (AIMessage(
                    content="",
                    tool_calls=[{"name": "GraderResponse", "args": {}, "id": "grader-call"}],
                ), {})
                yield ("rubric",), "messages", (ToolMessage(
                    content="internal grader response",
                    tool_call_id="grader-call",
                    name="GraderResponse",
                ), {})
                yield (), "values", {"phase": "result", "final_answer": "订单审批已提交。"}

        loader = _FakeLoader()
        loader.agent = RubricToolAgent()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [_decode_sse(event) async for event in stream_chat_response("创建订单", "rubric-tool-thread")]

        self.assertNotIn(
            "GraderResponse",
            [event["data"].get("name") for event in events if event["event"] == "tool_result"],
        )
        self.assertIn("final_message", [event["event"] for event in events])

    async def test_unnamed_tool_message_does_not_fail_the_stream(self):
        class UnnamedToolAgent:
            async def astream(self, **_kwargs):
                yield (), "messages", (ToolMessage(
                    content="Skill list loaded.",
                    tool_call_id="unnamed-tool-call",
                ), {})
                yield (), "values", {
                    "phase": "result",
                    "final_answer": "已列出本地 Skill。",
                }

        loader = _FakeLoader()
        loader.agent = UnnamedToolAgent()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [
                _decode_sse(event)
                async for event in stream_chat_response("列出本地 Skill", "unnamed-tool-thread")
            ]

        names = [event["event"] for event in events]
        tool_result = next(event for event in events if event["event"] == "tool_result")
        self.assertEqual(tool_result["data"]["name"], "unknown")
        self.assertNotIn("error", names)
        self.assertIn("final_message", names)
        self.assertEqual(names[-1], "done")

    async def test_interrupt_never_persists_a_partial_assistant_message(self):
        class InterruptedAgent:
            async def astream(self, **_kwargs):
                yield (), "messages", (AIMessage(content="不应保存的过程文本"), {})
                yield (), "values", {"interrupts": [{"tool_name": "order_create"}]}

        loader = _FakeLoader()
        loader.agent = InterruptedAgent()
        with patch("src.api_view.api.chat.agent_loader", loader), patch(
            "src.api_view.api.chat.classify_stream_chunk",
            return_value=StreamMessageKind.MAIN_FINAL_CANDIDATE,
        ):
            events = [_decode_sse(event) async for event in stream_chat_response("创建订单", "thread-1")]

        self.assertTrue(next(event for event in events if event["event"] == "done")["data"]["interrupted"])
        self.assertEqual([message["role"] for message in loader.saved_messages], ["user"])
        names = [event["event"] for event in events]
        thinking_end_index = next(
            index
            for index, event in enumerate(events)
            if event["event"] == "thinking" and event["data"]["status"] == "end"
        )
        self.assertLess(thinking_end_index, names.index("done"))

    async def test_real_langgraph_interrupt_exposes_order_and_resumes(self):
        from typing_extensions import TypedDict
        from langgraph.graph import StateGraph, START
        from langgraph.checkpoint.memory import InMemorySaver
        from langgraph.types import interrupt

        class State(TypedDict, total=False):
            final_answer: str

        writes = []
        def approval_node(_state):
            decision = interrupt({"action_requests": [{"name": "order_create", "args": {
                "order_data": json.dumps({"orderNumber": "PO-MANUAL-001", "orderDetail": [
                    {"partId": 1, "quantity": 2, "unitPrice": 12.5}
                ]})
            }}], "review_configs": [{"action_name": "order_create", "allowed_decisions": ["approve", "reject"]}]})
            if decision["decisions"][0]["type"] == "approve":
                writes.append("created")
            return {"final_answer": "完成"}

        graph = StateGraph(State)
        graph.add_node("approval", approval_node)
        graph.add_edge(START, "approval")
        loader = _FakeLoader()
        loader.initialize = AsyncMock()
        loader.agent = graph.compile(checkpointer=InMemorySaver())
        loader.clear_thread_state = AsyncMock(side_effect=lambda thread_id: loader.agent.checkpointer.delete_thread(thread_id))
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [_decode_sse(item) async for item in stream_chat_response("创建订单", "interrupt-probe", user_id="user-001")]
            approval = next(item for item in events if item["event"] == "interrupt")
            self.assertEqual(approval["data"]["tool_name"], "order_create")
            self.assertEqual(approval["data"]["order_data"]["orderNumber"], "PO-MANUAL-001")
            self.assertEqual(approval["data"]["order_data"]["orderDetail"][0]["quantity"], 2)
            self.assertTrue(next(item for item in events if item["event"] == "done")["data"]["interrupted"])
            from src.api_view.api.chat import chat_state
            restored = await chat_state("interrupt-probe")
            self.assertTrue(restored["interrupted"])
            self.assertEqual(restored["interrupt_data"]["order_data"]["orderNumber"], "PO-MANUAL-001")
            self.assertIn(("interrupt-probe", "user-001", "创建订单"), loader.saved_conversations)
            self.assertEqual(writes, [])
            resumed = [_decode_sse(item) async for item in stream_chat_response("", "interrupt-probe", resume_data={"decisions": [{"type": "approve"}]})]
            self.assertEqual(writes, ["created"])
            self.assertFalse(next(item for item in resumed if item["event"] == "done")["data"]["interrupted"])
            rejected_events = [_decode_sse(item) async for item in stream_chat_response("创建订单", "reject-probe")]
            self.assertTrue(next(item for item in rejected_events if item["event"] == "done")["data"]["interrupted"])
            rejected = [_decode_sse(item) async for item in stream_chat_response("", "reject-probe", resume_data={"decisions": [{"type": "reject"}]})]
            self.assertFalse(next(item for item in rejected if item["event"] == "done")["data"]["interrupted"])
            self.assertEqual(writes, ["created"])

    async def test_rejected_resume_ends_without_rerunning_agent(self):
        from langgraph.types import Interrupt

        class RejectResumeAgent:
            def __init__(self):
                self.calls = 0

            async def astream(self, **kwargs):
                self.calls += 1
                if self.calls > 1:
                    raise AssertionError("rejected approval must not resume the agent")
                yield (), "values", {"__interrupt__": (Interrupt(value={
                    "action_requests": [{"name": "order_create", "args": {}}],
                }),)}

        loader = _FakeLoader()
        agent = RejectResumeAgent()
        loader.agent = agent
        loader.clear_thread_state = AsyncMock()
        with patch("src.api_view.api.chat.agent_loader", loader):
            [_decode_sse(item) async for item in stream_chat_response("创建订单", "reject-terminal")]
            rejected = [_decode_sse(item) async for item in stream_chat_response(
                "", "reject-terminal", resume_data={"decisions": [{"type": "reject"}]}
            )]

        self.assertEqual(agent.calls, 1)
        loader.clear_thread_state.assert_awaited_once_with("reject-terminal")
        self.assertNotIn("interrupt", [item["event"] for item in rejected])
        final = next(item for item in rejected if item["event"] == "final_message")
        self.assertIn("审批已拒绝", final["data"]["content"])
        self.assertIn("未执行", final["data"]["content"])
        self.assertFalse(next(item for item in rejected if item["event"] == "done")["data"]["interrupted"])

    async def test_rejected_resume_reports_checkpoint_cleanup_failure(self):
        class InterruptedAgent:
            async def astream(self, **_kwargs):
                raise AssertionError("rejected approval must not resume the agent")
                yield

        loader = _FakeLoader()
        loader.agent = InterruptedAgent()
        loader.clear_thread_state = AsyncMock(side_effect=RuntimeError("checkpoint unavailable"))
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [_decode_sse(item) async for item in stream_chat_response(
                "", "reject-cleanup-failure", resume_data={"decisions": [{"type": "reject"}]}
            )]

        self.assertTrue(any(item["event"] == "error" for item in events))
        self.assertFalse(any(item["event"] == "final_message" for item in events))

    async def test_cancelling_supplement_terminates_without_resuming_agent(self):
        class InterruptedAgent:
            async def astream(self, **_kwargs):
                raise AssertionError("cancelled task must not resume the agent")
                yield

        loader = _FakeLoader()
        loader.agent = InterruptedAgent()
        loader.clear_thread_state = AsyncMock()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [_decode_sse(item) async for item in stream_chat_response(
                "", "cancel-supplement", resume_data={"decisions": [{"type": "reject"}], "cancel_task": True}
            )]
        loader.clear_thread_state.assert_awaited_once_with("cancel-supplement")
        self.assertIn("任务已终止", next(item for item in events if item["event"] == "final_message")["data"]["content"])

    async def test_real_interrupt_key_supports_order_info_supplement(self):
        from langgraph.types import Interrupt

        class InterruptedAgent:
            async def astream(self, **_kwargs):
                yield (), "values", {"__interrupt__": (Interrupt(value={
                    "type": "order_info_request", "missing_fields": ["quantity"],
                    "current_data": {"partId": 1}, "message": "请补充数量",
                }),)}

        loader = _FakeLoader()
        loader.agent = InterruptedAgent()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [_decode_sse(item) async for item in stream_chat_response("下单", "supplement-probe")]
        event = next(item for item in events if item["event"] == "interrupt")
        self.assertEqual(event["data"]["interrupt_type"], "order_info_supplement")
        self.assertEqual(event["data"]["missing_fields"], ["quantity"])
        self.assertTrue(next(item for item in events if item["event"] == "done")["data"]["interrupted"])

    async def test_supplement_resume_reprompts_invalid_then_accepts_valid_values(self):
        from typing_extensions import TypedDict
        from langgraph.graph import StateGraph, START
        from langgraph.checkpoint.memory import InMemorySaver
        from src.agent.tools.hitl_tools import request_order_info

        class State(TypedDict, total=False):
            final_answer: str

        def supplement_node(_state):
            result = request_order_info.invoke({
                "extracted_data": '{"partId":1}',
                "missing_fields": '["orderNumber","quantity","unitPrice"]',
            })
            return {"final_answer": result}

        graph = StateGraph(State)
        graph.add_node("supplement", supplement_node)
        graph.add_edge(START, "supplement")
        loader = _FakeLoader()
        loader.agent = graph.compile(checkpointer=InMemorySaver())
        with patch("src.api_view.api.chat.agent_loader", loader):
            initial = [_decode_sse(item) async for item in stream_chat_response("帮我下单购买零件 1", "supplement-real")]
            first = next(item["data"] for item in initial if item["event"] == "interrupt")
            self.assertEqual(first["extracted_data"]["orderDetail"][0]["partId"], 1)
            self.assertIn("orderDetail[0].quantity", first["missing_fields"])

            invalid = [_decode_sse(item) async for item in stream_chat_response(
                "", "supplement-real", resume_data={"supplement": "订单号 PO-TEST-006，数量 0，单价 -1"}
            )]
            again = next(item["data"] for item in invalid if item["event"] == "interrupt")
            self.assertIn("数量", again["validation_error"])
            self.assertIn("单价", again["validation_error"])
            self.assertIn("orderDetail[0].quantity", again["missing_fields"])
            self.assertIn("orderDetail[0].unitPrice", again["missing_fields"])
            self.assertEqual(again["extracted_data"]["orderNumber"], "PO-TEST-006")

            valid = [_decode_sse(item) async for item in stream_chat_response(
                "", "supplement-real", resume_data={"supplement": "数量 2，单价 12.50"}
            )]
            result = json.loads(next(item["data"]["content"] for item in valid if item["event"] == "final_message"))
            self.assertEqual(result["orderNumber"], "PO-TEST-006")
            self.assertEqual(result["orderDetail"][0], {"partId": 1, "quantity": 2, "unitPrice": 12.5})
            self.assertFalse(next(item["data"]["interrupted"] for item in valid if item["event"] == "done"))

    async def test_multiple_approval_actions_are_not_silently_approved(self):
        from langgraph.types import Interrupt

        class InterruptedAgent:
            async def astream(self, **_kwargs):
                yield (), "values", {"__interrupt__": (Interrupt(value={"action_requests": [
                    {"name": "order_create", "args": {}}, {"name": "order_update", "args": {}}
                ]}),)}

        loader = _FakeLoader()
        loader.agent = InterruptedAgent()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [_decode_sse(item) async for item in stream_chat_response("下单", "multiple-probe")]
        self.assertNotIn("interrupt", [item["event"] for item in events])
        self.assertIn("error", [item["event"] for item in events])

    async def test_stream_error_ends_thinking_before_error_and_done(self):
        class FailingAgent:
            async def astream(self, **_kwargs):
                if False:
                    yield None
                raise RuntimeError("model unavailable")

        loader = _FakeLoader()
        loader.agent = FailingAgent()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [_decode_sse(event) async for event in stream_chat_response("查询供应商", "thread-1")]

        names = [event["event"] for event in events]
        thinking_end_index = next(
            index
            for index, event in enumerate(events)
            if event["event"] == "thinking" and event["data"]["status"] == "end"
        )
        self.assertLess(thinking_end_index, names.index("error"))
        self.assertLess(names.index("error"), names.index("done"))

    async def test_stream_error_is_safe_identifiable_and_persists_a_failed_turn(self):
        class StoreFailure(Exception):
            pass

        class FailingAgent:
            async def astream(self, **_kwargs):
                if False:
                    yield None
                raise StoreFailure("mongodb://secret-host:27017 /workspace/private")

        loader = _FakeLoader()
        loader.agent = FailingAgent()
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [_decode_sse(event) async for event in stream_chat_response("查询供应商", "thread-1")]

        error_events = [event["data"] for event in events if event["event"] == "error"]
        self.assertEqual(len(error_events), 1)
        error = error_events[0]
        self.assertEqual(error["message"], "服务内部错误，请稍后重试。")
        self.assertRegex(error["error_id"], r"^[0-9a-f]{32}$")
        self.assertEqual(error["error_code"], "agent_store_error")
        self.assertNotIn("secret-host", json.dumps(error, ensure_ascii=False))
        self.assertNotIn("/workspace", json.dumps(error, ensure_ascii=False))
        self.assertEqual([message["role"] for message in loader.saved_messages], ["user", "assistant"])
        failed_message = loader.saved_messages[-1]
        self.assertEqual(failed_message["status"], "failed")
        self.assertEqual(failed_message["error_id"], error["error_id"])
        self.assertEqual(failed_message["error_code"], "agent_store_error")
        self.assertEqual(failed_message["content"], "服务内部错误，请稍后重试。")

        from unittest.mock import Mock
        audit_writer = Mock()
        with patch("src.api_view.api.chat.agent_loader", loader), patch("src.api_view.services.audit_service.get_active_writer", return_value=audit_writer):
            events = [_decode_sse(event) async for event in stream_chat_response("查询供应商", "thread-1")]
        audit_event = audit_writer.submit.call_args.args[0]
        response_error = next(event["data"] for event in events if event["event"] == "error")
        self.assertEqual(audit_event.event_type, "chat_error")
        self.assertEqual(audit_event.error_id, response_error["error_id"])
        self.assertEqual(audit_event.thread_id, "thread-1")
        self.assertIsNone(response_error.get("operation_id"))

    async def test_failure_persistence_does_not_mask_the_original_agent_error(self):
        class FailingAgent:
            async def astream(self, **_kwargs):
                if False:
                    yield None
                raise RuntimeError("model unavailable")

        loader = _FakeLoader()
        loader.agent = FailingAgent()
        loader.save_display_messages = AsyncMock(side_effect=RuntimeError("display database unavailable"))
        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [_decode_sse(event) async for event in stream_chat_response("查询供应商", "thread-1")]

        error_events = [event["data"] for event in events if event["event"] == "error"]
        self.assertEqual(len(error_events), 1)
        self.assertEqual(error_events[0]["error_code"], "agent_model_error")
        self.assertEqual([event["event"] for event in events].count("done"), 1)

    async def test_initialization_failure_releases_the_single_stream_guard(self):
        loader = _FakeLoader()
        loader.get_display_messages = AsyncMock(side_effect=RuntimeError("database unavailable"))
        import src.api_view.api.chat as chat_module

        try:
            with patch("src.api_view.api.chat.agent_loader", loader):
                with self.assertRaisesRegex(RuntimeError, "database unavailable"):
                    _ = [event async for event in stream_chat_response("分析", "thread-1")]
            self.assertFalse(chat_module._active_streams)
        finally:
            chat_module._active_streams.clear()

