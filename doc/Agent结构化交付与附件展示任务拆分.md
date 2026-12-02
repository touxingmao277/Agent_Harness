# Agent 结构化交付与附件展示实施任务拆分

> **执行说明：** 实施时逐任务完成、测试、代码审查后再进入下一任务。每项任务使用复选框跟踪；不得跳过其失败测试和验收命令。

**目标：** 将一次 Agent 对话交付为唯一最终报告、独立运行状态、折叠工具记录和可持久化的图表附件，消除正文混杂和沙箱图片不可访问问题。

**依据：** [Agent结构化交付与附件展示详细设计.md](E:/CODE/Harness/ERP-AGENT-local-test-erp/doc/Agent结构化交付与附件展示详细设计.md)

**技术栈：** Python 3.13、FastAPI、Pydantic 2、Motor/MongoDB、Docker Sandbox、unittest、Next.js 16、React 19、TypeScript、Tailwind CSS、lucide-react。

## 全局约束

- 所有工作都在 `E:\CODE\Harness\ERP-AGENT-local-test-erp` 完成；不得修改同级旧项目 `ERP-AGENT`。
- 本期仅用于本地单用户测试：同一时刻只允许一条活跃 Agent 流，禁止多个浏览器标签页或请求并发运行。当前全局 Agent 和全局 sandbox holder 可在该前提下复用，不实现多用户、登录鉴权、多沙箱池或并发隔离。
- 不修改本地测试 ERP 的业务数据、订单规则或 MCP 参数契约。
- 不能通过前端文本正则清洗子 Agent、审查器或执行独白；必须在后端按流来源和最终状态隔离。
- 用户可见的 assistant 正文每轮最多一条；中断轮不得保存半成品正文。
- 附件 API 不得接受或返回 `/workspace`、Docker 容器 ID、宿主机绝对路径或任意文件名。
- 新产物只能通过 `/api/artifacts/{uuid}` 提供；图片预览使用实际 MIME，下载使用 `?download=1`。
- 旧历史消息字段缺失时必须可读取；不迁移已丢失的旧沙箱图片。
- 后端测试使用 `unittest`；前端编译至少通过 `npm run build`。本期不增加新的前端测试框架。
- 不覆盖当前用户未提交的 `src/agent/config.py` 改动。

## 依赖与交付顺序

```text
任务 0 真实链路契约验证
  ├─> 任务 1 类型与存储约定
  ├─> 任务 2 ArtifactService 和沙箱发布
  └─> 任务 3 流消息分类器

任务 1 类型与存储约定
  ├─> 任务 2 ArtifactService 和沙箱发布
  │     └─> 任务 5 媒体 API、历史读取和会话清理
  └─> 任务 3 流消息分类器
        └─> 任务 4 Chat SSE、最终消息和提示词
              └─> 任务 6 前端类型与 SSE 状态
                    └─> 任务 7 附件与工具 UI
任务 5 + 任务 7 ─> 任务 8 端到端回归和人工验收
```

任务 0 是所有功能任务的前置门槛；任务 2 与任务 3 可并行；任务 5 依赖任务 2；任务 6 依赖任务 4；任务 7 依赖任务 6。若只由一个人实施，严格按编号顺序执行。

## 文件边界

| 文件 | 责任 | 任务 |
|---|---|---|
| `src/agent/schema.py` | 后端 Attachment、Review 与展示消息的强类型模型 | 1 |
| `src/api_view/services/artifact_service.py` | 附件元数据、文件发布、读取、删除 | 1, 2 |
| `src/api_view/services/stream_message_classifier.py` | 将 LangGraph chunk 分类为可见状态、工具或最终正文 | 3 |
| `src/api_view/agent_loader.py` | MongoDB 展示消息与 Artifact 元数据读写、删除事务顺序 | 1, 5 |
| `src/api_view/api/chat.py` | SSE 流、最终答案、附件事件、消息持久化 | 4 |
| `src/api_view/api/history.py` | 历史消息的附件展开 | 5 |
| `src/api_view/web_main.py` | Artifact 内联预览与下载路由 | 5 |
| `src/agent/tools/chart_generator.py` | 返回可发布图表的结构化沙箱产物描述 | 2 |
| `src/agent/memory/prompts.py` | 把过程展示从模型正文职责移至结构化事件 | 4 |
| `frontend/src/lib/types.ts` | Attachment、Review、`artifact`、`final_message` 类型 | 6 |
| `frontend/src/hooks/useChat.ts` | draft 状态、SSE 合并、最终消息覆盖 | 6 |
| `frontend/src/components/chat/AttachmentGallery.tsx` | 附件缩略图、放大预览、下载 | 7 |
| `frontend/src/components/chat/MessageBubble.tsx` | 最终正文、附件、工具区的固定呈现顺序 | 7 |
| `frontend/src/components/chat/ToolCallDisplay.tsx` | 工具记录摘要与默认折叠 | 7 |
| `src/test/test_artifact_service.py` | 文件发布与安全边界单测 | 2 |
| `src/test/test_chat_stream_contract.py` | SSE 分类、最终正文、中断和事件顺序测试 | 3, 4 |
| `src/test/test_artifact_api.py` | 媒体 API、历史读取和删除清理测试 | 5 |

## 任务 0：验证真实流与工具产物契约

**目的：** 在修改聊天端点前，以当前依赖版本确认真实 Agent 流中最终答案、图表工具产物和 SSE 分块的实际形态。此任务的输出是可执行的事实记录与失败测试，不交付面向用户的新功能。

**文件：**

- 新建：`src/test/test_stream_contract_spike.py`
- 修改：`src/test/test_chat_stream_contract.py`（仅在验证后固化录制 chunk）
- 必要时修改：本文档中后续任务的接口说明；若事实与设计冲突，先修订文档再编码。

- [x] **步骤 1：验证最终答案来源。** 当前 `RubricMiddleware` 仅向根状态插入标记为 `lc_source="rubric_grader"` 的 `HumanMessage`；完成交付仍是根状态最后一条无工具调用的 `AIMessage`。已在 `HarnessPhaseState` 增加 `final_answer`，由该明确规则写入，后续流仅读取该字段。

- [x] **步骤 2：验证图表工具结构化产物。** `langchain-core 1.7.0` probe 已确认 `@tool(response_format="content_and_artifact")` 产生分离的 `ToolMessage.content` 与 `ToolMessage.artifact`。图表工具后续只通过 artifact 传递 `sandbox_path`、标题和 MIME，禁止从文本正则解析。

- [x] **步骤 3：修复路径前先复现 SSE 分块问题。** Node 标准断言脚本已复现旧实现会丢失首个网络块中的 `event:`，并已修复为实例级事件和数据行缓冲；分片 `artifact` 事件测试通过。

- [x] **步骤 4：确认单用户串行策略。** `sandbox_holder` 已验证为单一全局活跃实例。后续在 `chat.py` 的流入口设置进程内活跃流守卫，第二个请求返回受控拒绝，生成器在正常结束、异常、终止和断开时释放；本期不引入 request-id 多沙箱映射。

- [x] **步骤 5：运行验证并记录结论。**

```powershell
python -m unittest src.test.test_stream_contract_spike -v
```

**验收：** 后续实现拥有经过验证的 `final_answer` 信号、`ToolMessage.artifact` 读取方式、SSE 分块行为和单用户串行边界；任何不成立的假设已先反映到设计与任务中。

## 任务 1：建立结构化消息与附件存储边界

**目的：** 在不改动流逻辑的前提下，先稳定后端数据模型与 MongoDB 访问接口，避免后续把裸字典散落在聊天、历史和文件服务中。

**文件：**

- 修改：`src/agent/schema.py`
- 修改：`src/api_view/agent_loader.py`
- 新建：`src/api_view/services/__init__.py`
- 新建：`src/api_view/services/artifact_service.py`
- 测试：`src/test/test_artifact_service.py`

**对外接口：**

```python
class Attachment(BaseModel):
    id: str
    kind: Literal["image"]
    title: str
    url: str
    download_url: str = Field(serialization_alias="downloadUrl")
    mime_type: str = Field(serialization_alias="mimeType")
    size: int

class ReviewInfo(BaseModel):
    status: Literal["passed", "warning", "failed"]
    summary: str

async def AgentLoader.save_artifact_metadata(self, metadata: dict) -> None: ...
async def AgentLoader.get_artifacts_by_ids(self, artifact_ids: list[str]) -> dict[str, dict]: ...
async def AgentLoader.delete_artifacts_for_thread(self, thread_id: str) -> list[dict]: ...
```

- [ ] **步骤 1：为数据模型写失败测试。** 在 `test_artifact_service.py` 创建 `TestArtifactModelContract`，验证非法 UUID、非 `image` 的 kind、空标题、非 `/api/artifacts/{id}` URL 和负数 size 都不能通过校验。

```python
def test_attachment_rejects_a_non_artifact_url(self):
    with self.assertRaises(ValidationError):
        Attachment(
            id=str(uuid4()), kind="image", title="库存图",
            url="/workspace/charts/stock.png",
            download_url="/api/artifacts/x?download=1",
            mime_type="image/png", size=1,
        )
```

- [ ] **步骤 2：运行失败测试。**

```powershell
python -m unittest src.test.test_artifact_service.TestArtifactModelContract -v
```

预期：因 `Attachment` 尚不存在而失败。

- [ ] **步骤 3：实现模型和 repository 方法。** `DisplayMessage` 增加 `id`、`tool_calls`、`attachments: list[str]`、`review`、`schema_version=2`；同时保留旧消息字段读取兼容。为 `artifacts` MongoDB collection 增加仅按 UUID、thread_id 查询的接口，不把二进制写入 MongoDB。

- [ ] **步骤 4：补充 repository 的 fake database 测试。** 使用 `AsyncMock` 断言 `save_artifact_metadata()` 写入 `_id`、`thread_id`、`storage_name`、`mime_type`、`created_at`，并断言批量读取使用 `$in`，不会逐附件产生 N 次查询。

- [ ] **步骤 5：运行任务测试。**

```powershell
python -m unittest src.test.test_artifact_service -v
```

预期：全部通过，且不需要 MongoDB、Docker、DashScope 或本地 ERP。

- [ ] **步骤 6：提交独立变更。**

```powershell
git add src/agent/schema.py src/api_view/agent_loader.py src/api_view/services src/test/test_artifact_service.py
git commit -m "feat: add structured message and artifact metadata contracts"
```

**验收：** 后续任务可只通过 `Attachment` 和 artifact ID 操作附件；任何公共响应都不包含沙箱或宿主机路径。

## 任务 2：实现图表 Artifact 发布服务

**目的：** 把当前图表所在的同一活跃沙箱中的二进制文件安全复制到宿主机持久化目录，并返回稳定附件引用。

**文件：**

- 修改：`src/api_view/services/artifact_service.py`
- 修改：`src/agent/tools/chart_generator.py`
- 必要时修改：`src/agent/backends/sandbox_holder.py`
- 测试：`src/test/test_artifact_service.py`

**对外接口：**

```python
class ArtifactService:
    async def publish_sandbox_file(
        self, *, sandbox, sandbox_path: str, thread_id: str,
        message_id: str, title: str, declared_kind: str = "image",
    ) -> Attachment: ...

    async def open_artifact(self, artifact_id: str) -> tuple[dict, Path]: ...
    async def remove_thread_artifacts(self, thread_id: str) -> None: ...

class ArtifactValidationError(ValueError):
    pass
```

- [ ] **步骤 1：为安全发布写失败测试。** 创建 `FakeSandbox.read_file_bytes()`，覆盖以下测试：合法 `/workspace/charts/chart.png` 生成文件和元数据；`/workspace/charts/../secret.png`、`/etc/passwd`、目录路径、`.svg`、超尺寸数据和伪造 PNG 头均拒绝；metadata 保存失败时不遗留文件。

```python
async def test_publish_rejects_path_outside_allowed_roots(self):
    with self.assertRaises(ArtifactValidationError):
        await self.service.publish_sandbox_file(
            sandbox=FakeSandbox({"/etc/passwd": b"root:x"}),
            sandbox_path="/etc/passwd",
            thread_id="thread-1", message_id="message-1", title="x",
        )
```

- [ ] **步骤 2：运行失败测试。**

```powershell
python -m unittest src.test.test_artifact_service.TestArtifactPublishing -v
```

预期：服务方法尚不存在或未满足路径验证。

- [ ] **步骤 3：实现发布。** 允许根目录仅为 `/workspace/charts` 和 `/workspace/output`；通过 `PurePosixPath` 规范化且拒绝 `..`；读取同一 `sandbox` 对象的 `read_file_bytes()`；验证 PNG/JPEG/WebP 魔数和大小上限；以 UUID 加安全扩展名写临时文件、计算 SHA-256、原子 `replace()`；元数据写入失败立即删除新文件。

- [ ] **步骤 4：调整图表工具返回契约。** `generate_chart` 使用 `@tool(response_format="content_and_artifact")`，成功时在 `ToolMessage.artifact` 中返回 `sandbox_path`、`title`、`kind="image"`、`mime_type="image/png"`；`content` 仅保留安全摘要。删除“使用 `download_sandbox_file` 才能下载图表”的指引。工具本身不能写 Web URL 或宿主机文件。

- [ ] **步骤 5：采用单用户沙箱边界。** 复用 `sandbox_holder` 的唯一活跃实例，禁止 ArtifactService 扫描 Docker 容器或依赖容器名。由聊天端点的活跃流标记拒绝或等待并发请求；不新增 request-id 范围的 sandbox holder 映射。

- [ ] **步骤 6：运行测试。**

```powershell
python -m unittest src.test.test_artifact_service -v
python -m unittest src.test.test_custom_tool_parameter_contract.TestCustomToolParameterContract.test_chart_rejects_invalid_payload_before_accessing_sandbox -v
```

- [ ] **步骤 7：提交独立变更。**

```powershell
git add src/api_view/services/artifact_service.py src/agent/tools/chart_generator.py src/agent/backends/sandbox_holder.py src/test/test_artifact_service.py
git commit -m "feat: publish chart artifacts from active sandbox"
```

**验收：** 成功图表有 UUID artifact、正确大小与 SHA-256；任何不安全路径都在读取沙箱前失败；发布失败不会中断普通文本报告。

## 任务 3：实现流消息分类器

**目的：** 从根源区分状态、工具、主图最终答案、子 Agent 文本和审查文本，彻底替代 `assistant_content += content` 的无差别拼接。

**文件：**

- 新建：`src/api_view/services/stream_message_classifier.py`
- 测试：`src/test/test_chat_stream_contract.py`

**对外接口：**

```python
class StreamMessageKind(StrEnum):
    PHASE = "phase"
    TODO = "todo"
    TOOL = "tool"
    MAIN_FINAL_CANDIDATE = "main_final_candidate"
    MAIN_PROGRESS = "main_progress"
    SUBAGENT = "subagent"
    REVIEW = "review"
    UNKNOWN = "unknown"

def classify_stream_chunk(namespace: tuple, chunk_type: str, chunk: object) -> StreamMessageKind: ...
def is_final_state(state: dict) -> str | None: ...
```

- [ ] **步骤 1：写录制 chunk 的失败测试。** 使用简单 fake message 代替真实 LLM。覆盖根图 result 节点 AI 文本、`procurement-analyst` namespace、`procurement-order` namespace、rubric namespace、ToolMessage、空内容与未知 namespace。

```python
def test_review_and_subagent_text_are_never_final_candidates(self):
    self.assertEqual(
        classify_stream_chunk(("procurement-analyst",), "messages", fake_ai("中间分析")),
        StreamMessageKind.SUBAGENT,
    )
    self.assertEqual(
        classify_stream_chunk(("rubric",), "messages", fake_ai("A grader reviewed")),
        StreamMessageKind.REVIEW,
    )
```

- [ ] **步骤 2：运行失败测试。**

```powershell
python -m unittest src.test.test_chat_stream_contract.TestStreamMessageClassifier -v
```

- [ ] **步骤 3：实现纯分类函数。** 分类结果仅依赖 namespace、chunk 类型、消息 type 和显式元数据；未知来源默认 `UNKNOWN` 且不可见。不得用模型文本词汇判断“这是最终答案”。

- [ ] **步骤 4：确定最终答案信号。** 调研现有 DeepAgent state，优先由主图新增或暴露 `final_answer` state 字段；如果版本无法提供该字段，建立单一明确的根图最终节点白名单。将此判定封装进 `is_final_state()`，不可散落在 `chat.py`。

- [ ] **步骤 5：补充回归测试。** 录制一轮含“主图执行独白、子 Agent 文本、审查反馈、返工文本、最终 state”的流，断言仅最终 state 字符串成为可见最终内容。

- [ ] **步骤 6：运行测试并提交。**

```powershell
python -m unittest src.test.test_chat_stream_contract.TestStreamMessageClassifier -v
git add src/api_view/services/stream_message_classifier.py src/test/test_chat_stream_contract.py
git commit -m "feat: classify chat stream messages by visibility"
```

**验收：** 分类器对未知 namespace 采取不可见的保守默认；测试中任何子 Agent 或 rubric 原文都不可能被标为 `MAIN_FINAL_CANDIDATE`。

## 任务 4：改造 SSE、最终消息持久化和提示词

**目的：** 让聊天端点基于分类器发布结构化事件，正常完成时只保存一个最终 assistant 消息；让模型不再主动把执行过程写入最终回答。

**文件：**

- 修改：`src/api_view/api/chat.py`
- 修改：`src/agent/memory/prompts.py`
- 修改：`src/agent/schema.py`
- 测试：`src/test/test_chat_stream_contract.py`

**SSE 新增契约：**

```json
{"event":"artifact","data":{"attachment":{"id":"uuid","kind":"image","title":"库存图","url":"/api/artifacts/uuid","downloadUrl":"/api/artifacts/uuid?download=1","mimeType":"image/png","size":100}}}
```

```json
{"event":"final_message","data":{"message_id":"uuid","content":"## 分析结论","attachments":[],"review":{"status":"passed","summary":"已完成内部质量检查"}}}
```

- [ ] **步骤 1：写端到端流失败测试。** 用 fake `agent.astream()` 返回 `values/messages/custom` 序列；断言 `artifact` 在 `final_message` 前、`final_message` 在 `done` 前，且 token 仅来自合法主图最终候选。

```python
events = await collect_sse(stream_chat_response("分析供应商", "thread-1"))
names = [event["event"] for event in events]
self.assertLess(names.index("artifact"), names.index("final_message"))
self.assertLess(names.index("final_message"), names.index("done"))
self.assertNotIn("A grader reviewed", final_event["data"]["content"])
```

- [ ] **步骤 2：运行失败测试。**

```powershell
python -m unittest src.test.test_chat_stream_contract.TestStructuredChatStream -v
```

- [ ] **步骤 3：替换正文累积逻辑。** `stream_chat_response` 使用 `response_session` 保存 `final_content`、`tool_calls`、`artifact_ids`、`review` 和 `interrupted`；不再对任意 AI token 执行 `assistant_content += content`。当 state 提供 `final_answer` 时，以其覆盖兼容 token 缓冲。

- [ ] **步骤 4：接入 ArtifactService。** 检测图表工具的结构化成功结果后，从本请求绑定沙箱发布；成功发 `artifact`，失败将受控摘要放入工具结果和审查/状态，不生成失效 URL。

- [ ] **步骤 5：持久化与中断。** 正常完成必须先生成 message UUID，保存携带 `tool_calls`、artifact IDs、review 的 DisplayMessage，再发送 `final_message` 和 `done`。中断仅保存用户消息和必要状态，不能保存混入过程文本的 assistant 消息。

- [ ] **步骤 6：修改提示词。** 删除“调用工具时简要说明”“复杂任务必须展示 Planning -> Executing -> Review -> Result 全过程”。新增明确规则：规划、工具、子 Agent 和审查由状态栏呈现；最终回答只给结论、依据、风险、建议和附件说明；不得写“我将要、正在、子 Agent、审查器、重试”。

- [ ] **步骤 7：回归执行。**

```powershell
python -m unittest src.test.test_chat_stream_contract -v
python -m unittest src.test.test_agent_tool_recovery -v
```

- [ ] **步骤 8：提交独立变更。**

```powershell
git add src/api_view/api/chat.py src/agent/memory/prompts.py src/agent/schema.py src/test/test_chat_stream_contract.py
git commit -m "feat: emit structured final chat messages"
```

**验收：** 正常流只存在一个 `final_message`；中断流没有空 final message；主图、子图、审查和返工文本不会被拼接进历史 assistant 正文。

## 任务 5：提供 Artifact 媒体、历史恢复和会话清理

**目的：** 让浏览器以正确媒体类型读取附件，让历史消息恢复附件，并在删除会话时安全删除其产物。

**文件：**

- 修改：`src/api_view/web_main.py`
- 修改：`src/api_view/api/history.py`
- 修改：`src/api_view/agent_loader.py`
- 修改：`src/api_view/services/artifact_service.py`
- 测试：`src/test/test_artifact_api.py`

- [ ] **步骤 1：为媒体路由写失败测试。** 用临时 artifact 根目录和 fake 元数据，覆盖 inline PNG、`?download=1`、非法 UUID、未知 ID、缺失文件以及额外 query 参数。

```python
response = self.client.get(f"/api/artifacts/{artifact_id}")
self.assertEqual(response.status_code, 200)
self.assertEqual(response.headers["content-type"], "image/png")
self.assertIn("inline", response.headers["content-disposition"])
```

- [ ] **步骤 2：运行失败测试。**

```powershell
python -m unittest src.test.test_artifact_api.TestArtifactMediaRoute -v
```

- [ ] **步骤 3：实现 Artifact 路由。** 新增 `GET /api/artifacts/{artifact_id}`；仅接受 UUID；默认 `FileResponse(..., media_type=mime, content_disposition_type="inline")`，`download=1` 使用安全下载名和 attachment。不得复用 `/api/download/{filename}` 作为新图表入口。

- [ ] **步骤 4：实现历史附件展开。** `get_display_messages()` 或 history serializer 对旧消息填充空 `tool_calls/attachments/review`；批量读取 message 中的 artifact ID，按原序映射为 Attachment；文件已缺失则跳过并附受控不可用计数，不抛 500。

- [ ] **步骤 5：实现会话删除清理。** `delete_conversation(thread_id)` 先取得该 thread 的 artifact 元数据，调用 `remove_thread_artifacts()` 按确定 UUID 文件名删除，再删除 collections。该操作必须幂等；不能扫描或递归删除 artifact 根目录。

- [ ] **步骤 6：补齐历史和删除测试。** 测试旧文档、两条含多附件消息的批量解析，以及删除一个 thread 不影响另一个 thread 的 artifact。

- [ ] **步骤 7：运行测试并提交。**

```powershell
python -m unittest src.test.test_artifact_api -v
git add src/api_view/web_main.py src/api_view/api/history.py src/api_view/agent_loader.py src/api_view/services/artifact_service.py src/test/test_artifact_api.py
git commit -m "feat: serve and restore chat artifacts"
```

**验收：** 图片 URL 可内联展示，下载请求具有 attachment 头；刷新历史会话后附件仍存在；删除会话不会留下元数据或文件。

## 任务 6：扩展前端 SSE 类型和对话状态机

**目的：** 前端以结构化 `artifact` 与 `final_message` 事件驱动当前轮草稿，避免 token 重复、附件丢失或把工具记录当正文。

**文件：**

- 修改：`frontend/src/lib/types.ts`
- 修改：`frontend/src/hooks/useChat.ts`
- 必要时修改：`frontend/src/lib/sse-parser.ts`

- [ ] **步骤 1：补充 TypeScript 类型。** 新增 `Attachment`、`ReviewInfo`、`SSEArtifactEvent`、`SSEFinalMessageEvent`，将它们加入 `SSEEvent` 联合类型；在 `ChatMessage` 加 `attachments?: Attachment[]` 和 `review?: ReviewInfo`。

```typescript
export interface SSEFinalMessageEvent {
  type: "final_message";
  message_id: string;
  content: string;
  attachments: Attachment[];
  review?: ReviewInfo;
}
```

- [ ] **步骤 2：实现 draft 附件状态。** 在 `useChat` 新增 `attachmentsRef` 和 `reviewRef`；`artifact` 事件按 `id` 去重追加，调用 `updateAssistantMessage()`；`final_message` 以事件中的 content、message ID、review 和 attachments 作为权威状态，并合并仅在 draft 出现的附件。

- [ ] **步骤 3：明确 done 行为。** `done` 不再构造最终内容；若非中断完成但从未收到 `final_message`，设置受控错误状态并保留工具记录。兼容 token 只作为临时预览，收到 `final_message` 必须覆盖。

- [ ] **步骤 4：检查解析器的字段映射。** 后端 JSON 是 `downloadUrl`/`mimeType`，前端类型也保持该 API 字段名；不要在未定义的 snake_case/camelCase 间隐式转换。

- [ ] **步骤 5：运行静态检查。**

```powershell
cd frontend
npm run build
```

预期：TypeScript 和 Next 生产构建通过。

- [ ] **步骤 6：提交独立变更。**

```powershell
git add frontend/src/lib/types.ts frontend/src/hooks/useChat.ts frontend/src/lib/sse-parser.ts
git commit -m "feat: handle structured chat artifacts in frontend state"
```

**验收：** 同一附件即使先后来自 `artifact` 和 `final_message` 也只显示一次；最终消息替换 token 草稿，用户不会看到重复报告。

## 任务 7：实现结构化消息 UI

**目的：** 以清晰顺序显示最终报告、图表附件和工具摘要，隐藏内部来源文本并让工具详情默认收起。

**文件：**

- 新建：`frontend/src/components/chat/AttachmentGallery.tsx`
- 修改：`frontend/src/components/chat/MessageBubble.tsx`
- 修改：`frontend/src/components/chat/ToolCallDisplay.tsx`
- 修改：`frontend/src/app/globals.css`

- [ ] **步骤 1：新增附件图库组件。** `AttachmentGallery` 接收 `attachments: Attachment[]`，渲染 `<img>` 缩略图、标题、大小、放大按钮和下载 icon 按钮。使用 `lucide-react` 的 `Expand`、`Download`、`X`，每个图标按钮有 `aria-label` 与 `title`。

```tsx
<a href={attachment.downloadUrl} aria-label={`下载${attachment.title}`} title="下载">
  <Download size={16} />
</a>
```

- [ ] **步骤 2：实现失败和预览状态。** 图片卡片维持固定 `aspect-ratio`；`onError` 显示“预览不可用”及下载入口；点击缩略图或放大按钮打开 Modal，Esc、关闭按钮与背景点击都可关闭。

- [ ] **步骤 3：重构 MessageBubble 顺序。** assistant 消息依次显示：可选 review 简短状态、Markdown 最终正文、`AttachmentGallery`、工具区。删除 `source` 为 analyst/order 的可见来源标识，因为此类文本不再构造为消息。

- [ ] **步骤 4：改造工具区。** `ToolCallDisplay` 接收整个数组或新增 summary wrapper，默认折叠为“已完成 N 次数据操作”；流式中的 running 项可自动展开，完成后默认收起。保留单项参数和截断结果，不把参数或结果写进 report。

- [ ] **步骤 5：补齐样式。** 只增加局部、响应式 CSS：图片网格、最大高度预览、Modal 覆盖层、窄屏单列。不得引入新的组件库、渐变背景或嵌套卡片。

- [ ] **步骤 6：构建验证。**

```powershell
cd frontend
npm run build
```

- [ ] **步骤 7：提交独立变更。**

```powershell
git add frontend/src/components/chat/AttachmentGallery.tsx frontend/src/components/chat/MessageBubble.tsx frontend/src/components/chat/ToolCallDisplay.tsx frontend/src/app/globals.css
git commit -m "feat: display chat attachments and collapsed tool details"
```

**验收：** 图表可预览、放大和下载；预览失败只影响当前卡片；工具调用默认不淹没报告；移动端不溢出。

## 任务 8：全链路回归、历史兼容和人工验收

**目的：** 在确定性自动化覆盖之外，用真实本地环境确认 Agent、沙箱、FastAPI、MongoDB、MCP、本地 ERP 和前端连接后仍能正确交付报告和图片。

**文件：**

- 修改：必要的测试 fixture 或运行说明；不得为了绕过失败删除断言。
- 参考：`doc/Agent结构化交付与附件展示详细设计.md` 第 12 节。

**中断后恢复执行记录（2026-10-29）：**

- 已重新运行全部后端 unittest：86 项通过；设置 `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8003/api` 后 `frontend/npm run build` 通过；`git diff --check` 无错误。
- 已启动原有 `mongodb` 和 `erp-sandbox` 容器（未删除或重建数据），确认本工作区后端可连接 MongoDB、MCP 与沙箱。
- 窄屏 377px 检查显示聊天主区和输入框有正常宽度，页面无横向溢出；移动侧栏已通过浏览器实际点击验证可打开和关闭。
- 真实聊天请求曾在旧进程的 LocalShell 回退模式下完成，但图表工具不可用，产生的是正文本地路径而不是附件；该记录不作为通过。
- 在沙箱恢复后，直接真实调用 `generate_chart` 并经 ArtifactService、HTTP 媒体路由和 history API 验证：PNG inline 与下载均为 200，历史能恢复附件，按 thread 清理返回 404 且不会影响另一 thread。浏览器进一步确认图片实际解码为 1782x1184，缩略图、放大预览开关、下载链接及工具折叠均可见。
- 修复 Next.js rewrite 仍固定指向 8000 的配置错位，使图片的相对 URL 与 `NEXT_PUBLIC_API_BASE_URL` 使用同一个后端；重新构建后，浏览器图片请求由 8003 返回 200。
- DashScope 账户恢复后，真实 Agent 已完成供应商库存价值分析会话 `ef492034-2b23-4e3d-ab63-02127c747761`：报告正文、3 个 PNG 图表附件和 rubric 审查结果均已持久化；`inventory_check` 总库存价值与报告计算一致（220,440.41 元，差值 0）。
- 真实会话曾出现一次 `generate_chart` 输出文件未找到，Agent 随后重试并成功发布图表；最终响应没有暴露 `/workspace` 或容器信息。宽泛提示词“对所有供应商进行综合分析”仍可能被模型压缩为无效的“数据”响应，该样本保留为模型提示词质量风险，不影响聚焦任务的链路验收。

- [x] **步骤 1：执行后端确定性回归。** 全量 `unittest discover`：85 项通过。

```powershell
python -m unittest src.test.test_artifact_service src.test.test_chat_stream_contract src.test.test_artifact_api -v
python -m unittest src.test.test_test_erp_api src.test.test_test_erp_contract src.test.test_test_erp_parameter_validation -v
python -m unittest src.test.test_custom_tool_parameter_contract src.test.test_mcp_parameter_contract src.test.test_tool_schema_contract -v
```

预期：全部通过。任一失败必须先定位根因并新增或修正对应测试，不能以跳过、放宽断言或重试替代修复。

- [x] **步骤 2：执行前端生产构建。** 使用目标 API 地址构建通过。

```powershell
cd frontend
npm run build
```

- [x] **步骤 3：启动本地依赖。** 复用 ERP `8081`、MCP `9000`，确认 MongoDB `27017` 和沙箱容器运行；在 `8003` 启动本工作区后端，在 `3001` 启动本工作区前端。

```powershell
$env:TEST_ERP_ALLOW_RESET = "true"
uvicorn src.test_erp.app:app --host 127.0.0.1 --port 8081
```

其余服务端口必须先检查占用并复用已运行实例或选用未占用端口，不能杀掉未知进程。

- [x] **步骤 4：执行真实图表任务。** 使用实际接口数据完成真实模型会话 `ef492034-2b23-4e3d-ab63-02127c747761`；最终审核通过，正文包含结构化报告和数据表，发布 3 个 `image/png` 附件（供应商库存价值、分类库存价值、供应商库存价值复核图）。

- [x] **步骤 5：验证历史和失败降级。** 在新浏览器会话刷新并从 history API 恢复真实报告及 3 个附件；图片缩略图、放大预览、下载链接和工具调用折叠均已验证。确定性测试覆盖 missing artifact、旧消息兼容和图表发布失败后的受控结果；真实会话中的首次图表输出缺失触发了后续重试并最终成功发布。

- [x] **步骤 6：验证删除清理。** 专用测试 thread 清理后 Artifact URL 返回 404；另一 thread 的附件仍返回 200。浏览器 UI 验收 thread 已在验证后清理，未保留测试会话。

- [x] **步骤 7：最终变更审查。** `git diff --check` 通过；新增对话响应字段和浏览器附件引用未暴露 `/workspace` 或 Docker 容器信息；`src/agent/config.py` 用户改动保留。

```powershell
git diff --check
git status --short
rg -n '(/workspace/|container_id|container_name)' src/api_view frontend/src
```

预期：无空白错误；新增 Web 响应路径不泄露沙箱路径或容器信息；用户已有 `src/agent/config.py` 改动仍未被覆盖。

- [ ] **步骤 8：提交验收记录。** 仅提交本功能实际修改的测试、运行说明和代码；不要顺手提交 `download/`、日志、沙箱生成物、密钥或用户无关改动。

**验收：** 自动化测试、前端构建、真实图表会话、历史恢复、失败降级和删除清理全部成功后，才能宣称该改造完成。

## 执行检查表

- [x] 任务 0：真实流与工具产物契约验证
- [x] 任务 1：结构化消息与附件存储边界（`python -m unittest src.test.test_artifact_service -v`）
- [x] 任务 2：ArtifactService 和图表发布（`python -m unittest src.test.test_artifact_service src.test.test_custom_tool_parameter_contract -v`）
- [x] 任务 3：流消息分类器（确定性分类及最终答案边界测试通过）
- [x] 任务 4：SSE 最终消息与提示词（结构化流测试通过）
- [x] 任务 5：媒体 API、历史恢复与清理（路由测试及本机端到端附件测试通过）
- [x] 任务 6：前端 SSE 状态机（Next.js 生产构建通过）
- [x] 任务 7：附件和工具 UI（Next.js 生产构建通过；窄屏无溢出）
- [x] 任务 8：全链路验收（步骤 1-7 已完成；步骤 8 仅保留提交验收记录）

> 当前未提交变更保留在 `codex/local-test-erp` 工作分支；没有修改 `main`。真实模型、图表附件、历史恢复和失败重试链路已验收；步骤 8 的提交记录未执行。

完成每项任务后应更新本检查表，并在下一项开始前记录对应测试命令及通过结果。
