# Agent 结构化交付与附件展示详细设计

## 1. 文档目的

本文定义 ERP Agent 聊天界面的结构化交付改造。改造要解决两类已经出现且相互关联的问题：

1. 用户可见的助手正文混入主 Agent 的执行独白、子 Agent 回复、Rubric 审查意见和返工文本，导致一轮对话出现多份相互矛盾的结论。
2. 图表在 Agent Docker 沙箱内生成后仅以 `/workspace/...` 路径存在，Web 前端无法访问，因此用户只能看到文字描述，无法看到图像本身。

目标是将一次对话的交付物明确拆分为运行状态、工具记录、唯一最终报告和附件。该文档仅描述实现目标、接口契约和验收标准，后续任务计划应以本文为准。

## 2. 现状与问题证据

### 2.1 消息混杂

`src/api_view/api/chat.py` 以 `subgraphs=True` 读取 LangGraph 流。该模式会返回主图、子图以及审查/返工路径中的消息。当前代码虽然从 `namespace` 推断了 `main`、`analyst`、`order` 等来源，但仍将每段 AI 文本无条件追加到同一变量：

```python
assistant_content += content
```

结果是一个持久化的 assistant 消息同时包含：

- 主 Agent 的执行叙述，例如“我先查询第 1 页”；
- 子 Agent 的中间结论；
- 审查器的质量反馈，例如“A grader reviewed ...”；
- 返工回合的过程说明和最终结论。

历史会话也只保存合并后的 `content`，没有保存来源、可见性或附件，因此前端无法在读取历史时恢复合理结构。

### 2.2 提示词与展示目标冲突

`src/agent/memory/prompts.py` 同时要求模型：

- 调用工具时说明正在做什么；
- 复杂任务展示 Planning、Executing、Review、Result 全过程；
- 正文不要输出规划文本。

这使模型把内部工作过程写入自然语言回复。即使后端过滤了子图文本，主 Agent 的正文仍可能包含面向系统的执行独白。

### 2.3 图表不可访问

`src/agent/tools/chart_generator.py` 在沙箱写入 `/workspace/charts/*.png`，返回值只是该路径。该路径仅在当前 Agent 沙箱容器中有效，浏览器不能读取。

当前下载工具 `src/agent/tools/download_sandbox_file.py` 会重新定位 Docker 容器，而不是复用生成图表的同一活跃沙箱。在已有任务中，这两个工具定位到不同容器，导致“文件不存在”。即使下载成功，`src/api_view/web_main.py` 的 `/api/download/{filename}` 固定返回 `application/octet-stream`，浏览器会下载文件而非作为图片内联显示。

### 2.4 前端已具备但缺失输入

`frontend/src/components/chat/MessageBubble.tsx` 已使用 `ReactMarkdown`，可以渲染 Markdown 图片。但当前 `ChatMessage` 没有 `attachments` 字段，流式和历史消息中也没有可访问的图片 URL。`StreamingText.tsx` 还会把流式内容按纯文本展示，因此不能依赖在 token 流中拼接 Markdown 图片来解决附件展示问题。

## 3. 目标、范围与非目标

### 3.1 目标

一次正常完成的对话在 UI 中按以下顺序呈现：

```text
规划 / 执行 / 审查状态
  -> 默认折叠的工具调用记录
  -> 唯一的最终分析报告
  -> 图表或文件附件区：预览、放大、下载
```

具体要求如下：

- 只将用户可见的主 Agent 最终报告作为 assistant 正文保存和展示。
- 子 Agent、Rubric 审查器和返工回合文本只用于内部状态、审计或质量控制，不写入 assistant 正文。
- 图表生成后自动从产生它的活跃沙箱复制至宿主机持久化目录，产生稳定、授权范围受控的 HTTP URL。
- 新对话通过 SSE 实时获得状态、工具记录、附件与最终消息；历史对话可完整恢复最终正文、工具记录和附件。
- 旧消息仍可读取，不能因没有新字段而报错。

### 3.2 本期范围

- **运行边界：仅本地单用户测试。** 同一时刻只允许一个活跃的 Agent 对话；测试时不得在多个浏览器标签页并发发送消息。当前全局 Agent 与全局 sandbox holder 在这个明确前提下复用同一个活跃沙箱。
- 聊天流的消息筛选与结构化 SSE 事件。
- 图像附件的生成、持久化、预览和下载。
- `display_messages` 的结构扩展和历史恢复。
- 工具调用默认折叠展示。
- 提示词中用户可见答案与内部过程的职责澄清。
- 对附件发布、媒体接口、历史读取和前端展示的自动化测试。

### 3.3 非目标

- 不支持多用户、登录鉴权、跨用户附件隔离、并发会话调度或多沙箱池。生产部署需要为这些能力重新设计请求上下文、身份认证和沙箱生命周期，不能将本期实现直接扩展使用。
- 不改变 ERP 业务接口、订单人工审批或本地测试 ERP 的数据模型。
- 不迁移既有历史会话中已经丢失的沙箱图片。旧会话仅维持文本可读。
- 不实现通用对象存储、跨机器共享、CDN、图片编辑或相册管理。
- 不将完整 Chain-of-Thought 作为可见日志或持久化数据。
- 不在本期重做聊天页面的整体视觉风格。

## 4. 设计原则

1. **按数据类型展示，不按文本猜测。** 前端不得通过正则清除“I'll start”或“审查”来修正文案；后端必须提供消息来源和可见性的结构化语义。
2. **最终正文单一来源。** 一轮对话只能有一个 `final_message`。最终报告可由主图的最终节点产生，但不得由子图或审查图直接产生。
3. **附件不依赖 Markdown 路径。** 图表通过 `attachments` 数据结构传递；正文中的 Markdown 图片仅作为兼容能力，不能作为产物发布机制。
4. **产物与会话绑定。** 附件访问必须由持久化的 artifact 元数据决定，不能接受任意宿主机或容器文件路径。
5. **流程可观察、内容可控。** 规划、执行、审查以有限状态和 Todo 展示；工具输入输出默认折叠；内部原始文本不面向用户展示。
6. **失败可降级。** 附件发布失败不能让整轮对话失败；最终报告要明确告知“图表生成或发布失败”，且不伪造附件链接。

## 5. 总体架构与数据流

```text
LangGraph 主图 / 子图 / 审查图
        |
        | messages, values, custom
        v
Chat Stream Classifier
  |             |              |
  |             |              +--> 内部审计信息，不进入正文
  |             +-----------------> phase / todo / tool SSE 事件
  v
Main Final Selector ---------------> final_message SSE 事件
        |
        v
ArtifactService <--- 图表工具返回的沙箱路径与当前沙箱句柄
        |
        +--> 宿主机 artifact 存储 + 元数据记录
        |
        +--> artifact SSE 事件
        v
DisplayMessageRepository
        |
        +--> MongoDB display_messages
        v
History API / Chat UI
        |
        +--> 最终正文、工具记录、附件卡片
```

流程按一次非中断对话说明：

1. 用户消息写入 `display_messages`。
2. 后端订阅 LangGraph 的 `values`、`messages`、`custom` 三类流。
3. `values` 中的 `phase` 和 Todo 更新转为可见状态事件。
4. 工具调用转为工具事件并写入本轮工具记录；工具原始结果限制长度后仅用于折叠区，不混入正文。
5. 当图表工具完成时，`ArtifactService` 使用当前请求绑定的沙箱实例复制文件，保存 Artifact，并立即发出 `artifact` 事件。
6. 只接收被 `Main Final Selector` 认定为主图最终输出的文本，生成最终报告。
7. 流结束时发出 `final_message`，一次性持久化最终消息、工具记录、附件及审查摘要。
8. 历史 API 原样返回结构化消息；前端不需要重新推断来源或解析沙箱路径。

## 6. 数据模型

### 6.1 Attachment

附件是展示层使用的不可变引用。它只包含前端需要的安全字段，不包含沙箱绝对路径、宿主机绝对路径或 Docker 容器 ID。

```json
{
  "id": "9e7688b3-8d11-4c3e-9f06-1ba01ae37f47",
  "kind": "image",
  "title": "供应商库存价值对比",
  "url": "/api/artifacts/9e7688b3-8d11-4c3e-9f06-1ba01ae37f47",
  "downloadUrl": "/api/artifacts/9e7688b3-8d11-4c3e-9f06-1ba01ae37f47?download=1",
  "mimeType": "image/png",
  "size": 69620
}
```

字段约束：

| 字段 | 类型 | 约束 |
|---|---|---|
| `id` | UUID 字符串 | Artifact 唯一标识，不使用文件名做资源标识。 |
| `kind` | 枚举 | 本期仅 `image`，模型为未来 `document`、`spreadsheet` 预留。 |
| `title` | 字符串 | 1 至 120 字符，来自工具提供的安全标题或文件名清洗结果。 |
| `url` | 相对 URL | 只允许 `/api/artifacts/{id}` 形式。 |
| `downloadUrl` | 相对 URL | 与 `url` 指向同一资源，携带 `download=1`。 |
| `mimeType` | 字符串 | 白名单中的实际媒体类型，例如 `image/png`。 |
| `size` | 非负整数 | 已持久化文件的字节大小。 |

### 6.2 Artifact 持久化实体

Artifact 是服务端记录，建议新增独立集合或表，而非直接把二进制写入 MongoDB 消息文档。二进制文件写入应用数据目录，元数据保存到 MongoDB。

```json
{
  "_id": "9e7688b3-8d11-4c3e-9f06-1ba01ae37f47",
  "thread_id": "f4989745-d19d-492e-b497-89dd0d0d3141",
  "message_id": "a7f070b7-fcaf-4807-8f97-49cddd148b11",
  "kind": "image",
  "title": "供应商库存价值对比",
  "storage_name": "9e7688b3-8d11-4c3e-9f06-1ba01ae37f47.png",
  "mime_type": "image/png",
  "size": 69620,
  "sha256": "...",
  "created_at": "2026-10-28T17:00:00+08:00",
  "source": {"tool": "generate_chart"}
}
```

`storage_name` 必须由服务端生成，不能复用模型返回的文件名。文件根目录从配置读取，例如 `ARTIFACT_STORAGE_DIR=./data/artifacts`；每个资源实际位置由 UUID 和服务端扩展名计算。

### 6.3 DisplayMessage

`display_messages` 中的 assistant 消息扩展为：

```json
{
  "id": "a7f070b7-fcaf-4807-8f97-49cddd148b11",
  "role": "assistant",
  "content": "## 供应商分析\n...",
  "timestamp": "2026-10-28T17:00:00+08:00",
  "tool_calls": [
    {
      "id": "call_01",
      "name": "list_suppliers",
      "args": "{\"page\": 1}",
      "result": "查询成功，返回 20 条记录",
      "status": "done"
    }
  ],
  "attachments": ["9e7688b3-8d11-4c3e-9f06-1ba01ae37f47"],
  "review": {
    "status": "passed",
    "summary": "已完成内部质量检查"
  },
  "schema_version": 2
}
```

`attachments` 保存 artifact ID 而不是完整 URL，历史 API 读取时由服务端批量解析并返回 `Attachment`。这允许后续变更 URL 前缀、鉴权策略或存储实现而不修改历史消息。

`review` 是可选字段。本期 UI 仅在存在时展示简短成功或告警状态，不展示审查器原始提示词、完整评分或返工文本。

用户消息保持最小结构，允许没有 `tool_calls`、`attachments`、`review` 与 `schema_version`。读取旧消息时，缺失字段必须默认为空值。

### 6.4 前端类型

`frontend/src/lib/types.ts` 应新增：

```typescript
export interface Attachment {
  id: string;
  kind: "image";
  title: string;
  url: string;
  downloadUrl: string;
  mimeType: string;
  size: number;
}

export interface ReviewInfo {
  status: "passed" | "warning" | "failed";
  summary: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  source?: string;
  toolCalls?: ToolCallInfo[];
  attachments?: Attachment[];
  review?: ReviewInfo;
  timestamp: number;
}
```

## 7. SSE 协议

### 7.1 事件定义

保留已有 `thinking`、`phase`、`todo_update`、`tool_start`、`tool_args`、`tool_result`、`tool_end`、`interrupt`、`done` 事件。在此基础上新增：

```text
event: artifact
data: {"attachment": { ...Attachment }}

event: final_message
data: {
  "message_id": "a7f070b7-fcaf-4807-8f97-49cddd148b11",
  "content": "## 供应商分析\\n...",
  "attachments": [{ ...Attachment }],
  "review": {"status": "passed", "summary": "已完成内部质量检查"}
}
```

事件顺序要求：

1. 对话开始后发送 `thinking` 与至少一个状态事件。
2. 每个附件一旦发布成功立即发送一个 `artifact`，使前端可以在报告生成前预置附件卡片。
3. `final_message` 只发送一次，且必须在 `done` 之前。
4. `done` 保留为流生命周期标识，不再承担正文交付职责。
5. 被中断的请求只发送 `interrupt` 与 `done(interrupted=true)`，不得发送空 `final_message`。

### 7.2 token 兼容策略

过渡期保留 `token` 事件，避免旧前端立即失效；但新后端只可对主图的候选最终答案发送 `token`，不得发送子图和审查图文本。新前端以 `final_message` 覆盖临时 token 缓冲并作为最终持久化视图。

版本演进策略：

- 第一个发布版本：后端同时发送受限 `token` 和 `final_message`；前端支持两者。
- 前端稳定发布并确认没有旧 Web 客户端后：停止向用户内容发送 `token`，保留状态与工具事件。
- `done` 事件持续保留，以兼容网络和加载状态处理。

### 7.3 流式前端状态机

前端 `useChat.ts` 维护一个仅用于当前轮的 draft：

```text
idle
  -> streaming (phase/tool/token/artifact 更新 draft)
  -> finalized (收到 final_message，替换 draft)
  -> completed (收到 done，提交 finalized message)

streaming -> interrupted (收到 interrupt)
streaming -> failed (网络或 SSE 协议错误)
```

收到 `artifact` 时按 `attachment.id` 去重。收到 `final_message` 时以事件中的附件数组为权威值，并合并先前已收到但最终列表尚未出现的同 ID 附件。`done` 未伴随 `final_message` 的非中断场景视为协议错误，页面显示可重试提示并保留工具记录供诊断。

## 8. 后端详细设计

### 8.1 流消息分类

在 `src/api_view/api/chat.py` 中提取独立的 `StreamMessageClassifier` 或同等纯函数，输入为 `namespace`、`chunk_type`、消息对象和当前图执行上下文，输出以下类别之一：

| 分类 | 处理 |
|---|---|
| `phase` / `todo` | 转为对应 SSE 状态事件。 |
| `tool` | 转为工具事件，写入 `tool_calls_buffer`。 |
| `main_final_candidate` | 仅写入最终答案缓冲。 |
| `main_progress_text` | 默认不转入正文；仅允许作为非敏感短状态文案，优先由 structured phase 替代。 |
| `subagent_text` | 不向客户端发送，不写入 `content`。 |
| `review_text` | 不向客户端发送；解析为有限的审查状态或仅记录服务端日志。 |
| `unknown` | 记录结构化警告和 namespace，不将原文暴露给用户。 |

最终候选识别不得只依赖 `source == "main"`。应同时检查：

- namespace 属于根图或明确标记为最终交付节点；
- 消息为 AI 文本而非 ToolMessage；
- 节点名称或元数据匹配主图的最终结果节点；
- 当前执行未进入中断状态。

为防止框架升级导致识别失效，未知 namespace 默认不可见，并记录足够的事件元数据供排查。不能采用“所有主图文本都可见”的宽松策略。

若当前 LangGraph 版本没有可靠的最终节点元数据，应在主 Agent state 中增加显式字段，例如 `final_answer`；后端仅消费该字段产生 `final_message`。这是优先方案，因为它比名称和 namespace 推断稳定。

### 8.2 最终报告缓冲与持久化

新建 `response_session` 级别的上下文，至少包含：

```python
final_content: str | None
tool_calls: list[dict]
artifact_ids: list[str]
review: dict | None
interrupted: bool
```

处理规则：

- `final_content` 不通过 `+=` 合并不同图的文本。对于 token 流，只累积经分类确认的单一主图最终候选。
- 若 state 中提供显式 `final_answer`，它覆盖 token 缓冲，以 state 值为准。
- 仅在正常完成且 `final_content.strip()` 非空时写入一条 assistant `DisplayMessage`。
- 正常完成却没有最终报告时，写入受控失败文本“本轮任务未生成可展示的最终报告”，附带请求 ID；不得把内部上下文作为替代正文。
- 中断恢复在用户确认后创建或完成当前轮消息，避免把确认前的半成品当最终报告保存。

### 8.3 ArtifactService

新增服务模块，例如 `src/api_view/services/artifact_service.py`。其职责是发布当前会话产生的文件，不承担图表生成业务。

建议接口：

```python
class ArtifactService:
    async def publish_sandbox_file(
        self,
        *,
        sandbox: SandboxHandle,
        sandbox_path: str,
        thread_id: str,
        message_id: str,
        title: str,
        declared_kind: str = "image",
    ) -> Attachment:
        ...

    async def get_attachment(self, artifact_id: str) -> Attachment:
        ...

    async def open_artifact(self, artifact_id: str) -> tuple[ArtifactMetadata, Path]:
        ...
```

发布算法：

1. 由请求上下文取得**执行 `generate_chart` 的同一 SandboxHandle**，而非重新扫描 Docker 容器。
2. 校验 `sandbox_path` 是绝对 POSIX 路径，并且位于允许根目录 `/workspace/charts/` 或 `/workspace/output/`。拒绝 `..`、空路径、目录路径和不在白名单内的扩展名。
3. 通过该 SandboxHandle 的文件读取能力复制二进制数据到宿主机临时文件。
4. 检查实际文件大小上限和媒体签名。图像本期允许 PNG、JPEG、WebP；图表默认只接受 PNG。不能只相信扩展名或模型声明的 MIME。
5. 计算 SHA-256，生成 UUID 存储名，使用原子 rename 写入 artifact 目录。
6. 先保存 Artifact 元数据，再返回 `Attachment`；元数据保存失败时删除刚写入的文件。
7. 在本轮 `artifact_ids` 中登记并发送 `artifact` SSE。

`chart_generator.py` 的工具输出应使用 LangChain 已支持的 `@tool(response_format="content_and_artifact")`：面向模型的 `content` 只保留安全摘要，机器可读的 `ToolMessage.artifact` 至少包含 `sandbox_path`、`title`、`kind`、`mime_type`。工具不应自行拼接浏览器 URL，也不应直接写宿主机目录。调用层只消费 `artifact` 字段并将其交给 `ArtifactService`，不得从工具摘要文本中解析路径。

### 8.4 沙箱生命周期绑定

本期为本地单用户串行测试，`stream_chat_response` 与图表工具均复用 `sandbox_holder.py` 中唯一的活跃 `SandboxHandle`。在单次会话完成、异常或中断之前，前端不得发送下一条 Agent 请求；后端也应拒绝或返回受控状态，而不是让两个流同时运行。

因此本期**不**引入 request-id 到 sandbox 的映射，也不改造沙箱池。该映射只是在未来支持并发或多用户时的前置重构项，不能伪装成当前已具备的能力。

`download_sandbox_file.py` 不再用于页面内联图表展示，也不得被图表工具推荐调用；新的图表只经 `ArtifactService` 发布。该工具如保留用于调试下载，仍需遵循路径白名单和大小限制。

### 8.5 Artifact 媒体 API

在 Web API 中新增：

```text
GET /api/artifacts/{artifact_id}
GET /api/artifacts/{artifact_id}?download=1
```

行为：

| 情况 | 响应 |
|---|---|
| 存在且普通访问 | `FileResponse`，`Content-Type` 为存储元数据的 MIME，`Content-Disposition: inline`。 |
| 存在且 `download=1` | 相同文件，`Content-Disposition: attachment; filename="..."`。 |
| 格式非法 UUID | 404，不泄露路径。 |
| 元数据不存在、文件缺失或已清理 | 404，统一错误包。 |
| 本地测试中 UUID 不存在或文件不属于已记录 Artifact | 404；本期无登录鉴权，UUID 不是生产级访问控制。 |
| 不支持的 query 参数 | 422 或统一参数错误，不将参数用于文件路径。 |

不得继续用 `/api/download/{filename}` 提供内联图片。旧下载路由若有外部依赖，可暂时保留但只服务旧用途，并明确标记为 deprecated。

### 8.6 提示词改造

更新 `src/agent/memory/prompts.py` 及相关子 Agent 配置，删除“在最终回答中展示 Planning -> Executing -> Review -> Result 全过程”的要求，改为：

```text
工具调用、任务规划、子 Agent 协作和质量审查由系统状态栏与工具记录呈现。
最终回答仅交付用户请求的结论、依据、风险、建议和必要的附件说明。
不要在最终回答中写“我将要”“正在”“子 Agent”“审查器”“重试”或工具调用过程。
```

该规则是输出质量约束，不应要求模型披露内部推理。需要让用户知道进展时，系统通过 `phase` 和 Todo 事件表达。

### 8.7 历史 API

`src/api_view/api/history.py` 返回消息时执行：

1. 对旧消息填充 `tool_calls=[]`、`attachments=[]`，`review=None`。
2. 收集当前页所有 assistant 消息的 artifact ID，批量查询 Artifact 元数据。
3. 将可用 Artifact 转为 `Attachment` 写入响应；缺失 Artifact 不使消息读取失败，并可以返回一个受控的 `attachmentUnavailableCount` 用于前端提示。
4. 绝不返回 `storage_name`、宿主机目录、容器路径、原始审查文本。

历史接口的响应版本可显式加入 `schema_version`，但不应要求前端根据版本选择不同端点。前端只按字段存在与否兼容。

## 9. 前端详细设计

### 9.1 消息布局

修改 `MessageBubble.tsx` 或拆出相邻组件，assistant 消息按固定顺序渲染：

```text
AssistantMessage
  - ReviewStatus（可选，短状态）
  - FinalReport（ReactMarkdown）
  - AttachmentGallery（可选）
  - ToolCallDetails（可选，默认收起）
```

不在 `FinalReport` 之外显示 `source` 为 `analyst` 或 `order` 的普通文本。运行中的 phase 与 Todo 保持在当前输入区或独立状态栏，不作为历史 assistant 正文的一部分。

### 9.2 附件卡片与图片预览

新增 `AttachmentGallery`、`ImageAttachmentCard` 和轻量预览 Modal：

- 卡片缩略图使用 `<img src={attachment.url}>`，`alt` 使用 `title`。
- 初始图片区域使用稳定的固定纵横比，加载失败显示简短失败状态与下载入口，防止版面跳动。
- 点击缩略图或放大图标打开 Modal，显示原始图片并提供关闭按钮。
- 下载使用 `downloadUrl`；按钮使用下载图标并具备 tooltip 和 `aria-label`。
- 附件标题显示在卡片下方；文件大小使用前端格式化函数显示。
- 图片加载错误只影响该卡片，不能导致整条消息渲染失败。

附件区不将图片 Markdown 字符串再次插入正文，避免重复渲染。正文中如存在旧会话保存的 Markdown 图片，仍由 `ReactMarkdown` 按既有行为处理。

### 9.3 工具调用区

`ToolCallDisplay.tsx` 改为默认折叠：

- 标题显示调用数量与总体状态，例如“已完成 12 次数据操作”。
- 展开后显示工具名称、状态、格式化参数和截断后的摘要结果。
- 失败工具显示明确错误状态，但完整原始错误只在开发诊断或安全截断后展示。
- 流式进行时，当前工具可自动展开；本轮完成后恢复折叠。

工具区不得使用工具内容填充 `ChatMessage.content`。

### 9.4 流式内容

`StreamingText.tsx` 仍可用于兼容的最终报告 token 预览，但其内容仅为受限的最终候选文本。收到 `final_message` 后，使用该事件的 `content` 替代 token 缓冲，避免 token 边界、重试或覆盖造成重复段落。

状态栏根据 `phase` 显示“规划中、执行中、审查中、已完成”，不显示模型原始分析过程。`artifact` 到达时立即追加到 draft 附件，最终消息到达时进行去重与权威覆盖。

## 10. 错误处理与安全

### 10.1 失败矩阵

| 场景 | 后端行为 | 前端行为 |
|---|---|---|
| 图表工具未生成文件 | 不创建 Artifact，记录工具失败，最终报告可说明图表不可用。 | 无附件卡片，工具区可见失败摘要。 |
| 沙箱在发布前失效 | 返回受控发布错误，不暴露容器信息；对话继续。 | 仅显示报告和受控状态。 |
| 文件 MIME 与内容不匹配 | 拒绝发布并记录安全事件。 | 不显示附件。 |
| Artifact 元数据存在但文件被删除 | 媒体 API 返回 404，历史读取跳过该附件。 | 卡片显示“附件已不可用”，不影响正文。 |
| `final_message` 缺失 | 记录协议错误，返回受控最终失败消息。 | 保留状态和工具记录，提示重试。 |
| 浏览器断开 SSE | 服务端检测取消并清理请求范围引用；已发布附件和最终已写入消息仍可经历史读取。 | 下次进入会话时从历史 API 恢复。 |

### 10.2 路径与内容安全

- 所有沙箱路径用 POSIX 路径解析并通过 `relative_to(allowed_root)` 校验，不用字符串前缀判断。
- artifact ID 必须为 UUID，不能作为路径片段直接拼接文件名。
- MIME 类型用允许名单和内容检测双重判断。
- 设置单个附件和单轮附件总大小上限，默认值由配置项提供；超过上限拒绝并记录。
- 文件下载名经过 ASCII/Unicode 控制字符清洗，HTTP Header 使用框架安全 API 设置。
- Artifact 元数据仍保存 `thread_id` 以支持历史恢复和定向清理；本期没有用户身份认证，不能将 UUID URL 宣称为生产级访问控制。

### 10.3 清理策略

会话删除时，应用先删除该会话关联的 Artifact 元数据和文件。清理必须幂等：文件已丢失时仍可删除元数据，元数据不存在时不扫描宽泛目录。

不在本期实现时间保留策略，但 Artifact 模型保留 `created_at`，后续可以加独立的、可审计的过期清理任务。不得在请求结束后立即清理，因为历史会话仍需展示附件。

## 11. 兼容与迁移

### 11.1 后端兼容

- 老的 `display_messages` 没有 `attachments`、`review`、`schema_version` 时按空值处理。
- 老的 assistant `content` 保持原样，不做危险或不可逆的文本清洗。
- 旧 `/api/download/{filename}` 如确有调用方，保持一段兼容期；新生成的图表一律使用 `/api/artifacts/{id}`。
- 新端点可与旧前端并存，因为 `token` 与 `done` 不被移除；旧前端只不会获得附件卡片。

### 11.2 前端兼容

- `attachments` 不存在时不渲染附件区。
- `review` 不存在时不渲染审查状态。
- 不假定每一条 assistant 消息都含工具记录。
- 只有当 `final_message` 存在才依赖其替换 streaming draft；否则沿用受限 token 兼容路径，并记录客户端遥测。

### 11.3 历史图片

现有历史记录中的 `/workspace/charts/*.png` 不能自动迁移，因为文件可能已经随对应沙箱销毁，且无法可靠确认文件归属。本期不显示伪链接。后续若需要恢复，必须单独设计人工或批处理迁移，要求仍在运行的沙箱、明确的会话归属和管理员审计。

## 12. 测试设计与验收标准

### 12.1 单元测试

| 组件 | 核心用例 |
|---|---|
| `StreamMessageClassifier` | 主图最终节点可见；子图、审查图、未知 namespace 不可见；工具消息不进入正文。 |
| 最终消息构造 | 多段子图文本不会拼入 `final_content`；显式 `final_answer` 覆盖 token；中断不产生最终消息。 |
| `ArtifactService` | 同一 fake sandbox 成功复制；路径越界被拒绝；PNG MIME 成功；伪扩展名/MIME 不匹配失败；元数据失败时回滚文件。 |
| Artifact API | inline 的 MIME 和响应头正确；`download=1` 为 attachment；不存在、非法 ID、无权访问正确处理。 |
| 历史序列化 | 旧消息补默认值；多个附件批量解析；缺失文件不使会话读取失败。 |

### 12.2 API 与流式集成测试

使用确定性的 fake agent 或录制的 LangGraph chunk，不依赖 DashScope：

1. 模拟主图、分析子图、审查图和返工图的混合流。
2. 断言 SSE 不包含子图原文、审查原文与返工独白。
3. 断言收到一个 `final_message`，其正文仅为预期最终报告。
4. 模拟图表工具产出，断言先有 `artifact`，后有 `final_message`，最后有 `done`。
5. 使用附件 URL 请求图片，断言 `Content-Type: image/png` 且响应体与发布文件一致。
6. 从历史 API 加载，断言消息正文、工具记录和附件完整恢复。
7. 模拟发布失败，断言对话仍完成且无失效 URL。
8. 模拟中断和恢复，断言确认前后不产生重复或空 assistant 消息。
9. 在同一测试会话中断言第二个并发请求被拒绝或进入受控等待，避免它与唯一活跃沙箱串用文件。

### 12.3 前端组件测试

- 含附件的消息渲染图片、标题、放大操作和下载 URL。
- 图片加载失败显示局部失败状态。
- 无附件和旧消息不显示空容器。
- 工具记录初始折叠，点击后显示摘要。
- `artifact` 与 `final_message` 中相同 ID 不重复显示。
- `final_message` 覆盖 token draft，页面不出现重复最终报告。

### 12.4 手工验收场景

在本地测试 ERP 已启动、MCP 服务和聊天 Web 已连接的环境中执行“对供应商进行采购分析并生成图表”：

1. 页面可见规划、执行、审查状态，但正文不出现“我先”“子 Agent”“审查器”“重试”等过程文本。
2. 最终只显示一份完整的分析报告。
3. 至少一张图表以缩略图显示，点击可放大，下载文件可用且内容正确。
4. 刷新页面或离开再进入该会话，报告、附件和工具摘要仍存在。
5. 断开图表沙箱或故意请求不存在的文件时，报告仍能完成，页面不会出现无限加载或裸露服务器路径。

### 12.5 完成判定

本改造仅在下列条件同时满足时可标记完成：

- 后端、前端单元和集成测试全部通过。
- 新增确定性 SSE 测试覆盖主图、子图、审查图和中断路径。
- 一次真实本地端到端会话通过手工验收场景。
- 历史旧会话可读取，不出现 API 500 或前端渲染异常。
- 源码与日志中不存在把 `/workspace/` 或 Docker 容器路径发送给浏览器的新增逻辑。

## 13. 分阶段实施范围

### 阶段 A：消息边界与协议

- 在 Agent state 或主图最终节点中确定稳定的 `final_answer` 产出。
- 实现流消息分类和 `final_message` SSE。
- 修改提示词，移除过程文本展示要求。
- 扩展 DisplayMessage 与历史序列化。
- 为该阶段完成确定性流测试。

### 阶段 B：Artifact 发布和媒体访问

- 在单用户串行边界内复用唯一活跃沙箱，并为并发请求给出受控拒绝或等待结果。
- 实现 ArtifactService、文件存储、元数据和媒体 API。
- 让图表工具输出可发布的结构化结果。
- 编写发布、路径安全和媒体接口测试。

### 阶段 C：前端结构化展示

- 扩展 TypeScript 类型和 SSE 解析。
- 实现附件卡片、预览 Modal 和下载。
- 改造工具记录为默认折叠。
- 完成组件测试与历史恢复验证。

### 阶段 D：端到端验证与收尾

- 执行本地测试 ERP、MCP 和 Web 的真实图表任务。
- 复测中断、重连、发布失败与旧历史。
- 清理调试路径、补充运行说明并记录已知限制。

阶段 A 是用户文本混乱问题的最小可交付修复；阶段 B 和 C 联合完成图片可见性目标；阶段 D 是合并前的验收门槛。

## 14. 待实现时应确认的事实

以下事项在编码前通过当前依赖版本与运行日志确认，不得凭假设实现：

1. 已确认不应通过 namespace 推断最终节点：`RubricMiddleware` 对返工插入带 `lc_source="rubric_grader"` 的 `HumanMessage`，而根图最后一条无工具调用 `AIMessage` 是最终交付。`HarnessPhaseState.final_answer` 已采用此规则显式保存。
2. 当前 `SandboxHandle` 可提供的二进制读取 API，以及该对象能否安全绑定到 request context。
3. MongoDB 的消息存储位置和会话删除入口，以便建立 Artifact 元数据索引与清理链路。
4. 单用户串行限制的后端实现位置，以及中断、异常和浏览器断连后何时释放活跃请求标记。
5. 前端当前使用的图标库和 Modal 组件，新增组件应遵循既有实现而不引入新的 UI 框架。

这些是实现前的技术核实点，不是功能范围的待定项。本文定义的对外行为、数据契约和验收标准不因此改变。


