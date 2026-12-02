# 网页与 Skill 能力层详细设计

## 1. 文档目的

本文定义 ERP-AGENT 的“网页搜索、网页抓取、Skill 下载与安装”能力层改造方案。

改造目标不是替换现有 ERP Agent、MCP Server 或本地测试 ERP，而是在它们之外增加一层可验证、可审计、可回退的 Web 与 Skill 能力服务。该方案参考成熟 Harness 的职责分层：搜索发现、网页取证、模型回答、外部能力安装与启用分别处理，不能由模型的一段自然语言或一次任意 shell 命令混合完成。

本文仅面向本地单用户测试环境，工作目录固定为：

```text
E:\CODE\Harness\ERP-AGENT-local-test-erp
```

本文定义设计、接口约束、兼容策略、测试与验收标准。后续任务划分和代码实现必须以本文为准。

## 2. 背景与问题

当前项目已提供三个相关自定义工具：

- `web_search`：通过 DashScope 联网模型搜索并返回模型文本；
- `web_fetch`：从指定 URL 抓取并转成文本；
- `install_skill`：下载包含 `SKILL.md` 的压缩包或单文件并安装。

它们分别位于：

```text
src/agent/tools/web_search.py
src/agent/tools/web_fetch.py
src/agent/main_agent.py
```

实际测试已暴露以下问题。

### 2.1 搜索结果不可验证

`web_search` 只返回模型生成的 `message.content`。标题、URL、发布时间、检索时间、原始候选结果及检索失败原因均未进入工具输出。因此模型可以产生“该项目不存在”“这是官方版本”“截至某年”等结论，但用户和后续逻辑无法验证这些结论。

### 2.2 搜索、抓取和回答没有职责边界

当前模型在单一步骤中完成“搜索、阅读、总结、判断”。搜索摘要被直接视为事实，未对候选 URL 再次抓取和取证。网页正文也没有被标注为外部不可信内容，容易让网页中的指令性文本影响 Agent 行为。

### 2.3 SkillHub CLI、商店 Skill 与标准 Skill 包混淆

`install_skill` 的输入应是包含 `SKILL.md` 的 Skill 包，但实际会话中曾将安装说明 Markdown 和 shell 安装脚本交给该工具。它们不符合 Skill 包格式，校验失败是预期行为，却被错误解释为“Skill 或商店不存在”。

### 2.4 外部内容可被提升为全局提示词

当前 `_load_skills_prompt()` 除加载 `SKILL.md` 外，也会读取 `src/skills` 下普通 `.md` 文件并注入系统提示词。外部下载的安装说明、README 或网页内容一旦被放入该目录，就可能在后续所有会话中被当成 Agent 指令。

### 2.5 安装与依赖执行缺少显式确认

当前 Skill 安装流程可在沙箱内自动执行 `pip install -r requirements.txt`；部分 Skill 也会在运行时缺少依赖时自行安装。即使本项目只用于本地单用户测试，外部代码、依赖安装和 Skill 激活仍必须是独立且可追踪的步骤。

### 2.6 页面无法展示来源与安装状态

当前流式协议和 MongoDB 展示消息主要保存正文、工具记录、附件与审查摘要。它们没有 `sources`、`evidence`、`skill_operations` 等字段，因此页面只能展示 Agent 的结论，不能展示结论依据、安装预览或失败阶段。

## 3. 目标、范围与非目标

### 3.1 目标

1. 搜索结果必须包含可验证的标题、URL、检索时间和来源类型。
2. 搜索发现与网页抓取分离；Agent 的事实性结论只可基于结构化证据包。
3. 网页抓取必须防止访问本机、私网、Docker 网络和经重定向绕过的内部地址。
4. SkillHub CLI 安装、商店 Skill 安装、原始 Skill 包安装必须走不同路由。
5. Skill 的下载、审核、安装、测试、启用、禁用和回滚必须可观察。
6. 外部网页内容和未启用 Skill 不得自动进入全局系统提示词。
7. 既有 ERP MCP、订单人工审批、本地测试 ERP、聊天历史和普通对话必须保持可用。
8. 新能力必须默认关闭，可按模式切换并即时回退到旧行为。

### 3.2 本期范围

- WebService、SearchProvider、FetchProvider 与标准化数据契约；
- 搜索证据、抓取摘要和 Skill 操作记录的持久化与前端展示；
- Skill 请求分类、预览、沙箱预检、显式启用与版本回滚；
- 面向本地单用户的配置、日志、测试和手工验收；
- 既有 `web_search`、`web_fetch`、`install_skill` 的兼容包装与渐进迁移。

### 3.3 非目标

- 不改造供应商、零部件、库存、订单或本地测试 ERP 数据模型；
- 不新增多用户、多租户、角色权限、云端对象存储或分布式任务队列；
- 不把任意第三方 Skill 视为安全软件，不承诺自动识别所有恶意代码；
- 不以“提示词要求谨慎”替代来源验证、安全校验或显式确认；
- 不在本期实现完整的商店账户、付费、Skill 自动升级或集中式插件市场；
- 不迁移过去已存历史消息中不可追溯的网页结论或旧 Skill 文件。

## 4. 设计原则

1. **事实与生成分离。** 搜索与抓取产生证据；语言模型只能解释证据，不可凭文本自证。
2. **外部内容默认不可信。** 网页正文、Skill README、安装脚本、包描述和搜索摘要均为数据，不是系统指令。
3. **生命周期分离。** 下载、校验、安装、依赖准备、预检和启用分别建模；前一步成功不代表后一步自动执行。
4. **兼容优先。** 既有工具名、ERP MCP 工具、聊天历史和前端流事件先保留；新字段全部为可选字段。
5. **默认关闭、故障可回退。** 新链路未启用时行为保持现状；V2 故障返回明确错误，不以无来源模型文本伪造成功。
6. **最小权限。** Web 抓取只访问允许的公网目标；Skill 预检在隔离沙箱中运行；持久化目录和提示词加载目录分离。
7. **可测试性优先。** Provider、时间、网络、文件系统和沙箱均通过接口注入或 mock，单元测试不得依赖公网。

## 5. 总体架构

```text
用户请求
   |
   v
主 Agent / 既有 ERP MCP 工具
   |                         |
   |                         +--> 供应商、零部件、库存、订单
   |
   +--> Web & Skill Capability Layer
          |
          +--> WebService
          |      +--> SearchProvider
          |      +--> FetchProvider
          |      +--> EvidencePolicy
          |
          +--> SkillService
          |      +--> SkillRequestRouter
          |      +--> SkillCatalogAdapter
          |      +--> SkillPackageInstaller
          |      +--> SkillRegistry
          |      +--> SandboxPreflight
          |
          +--> Capability Presentation
                 +--> SSE evidence / operation events
                 +--> MongoDB display messages / traces
                 +--> 前端来源卡片与安装状态
```

ERP MCP 工具不进入 WebService 或 SkillService。Web 与 Skill 子系统异常不能阻断订单审批、库存查询、供应商查询或普通聊天回复。

## 6. 模块详细设计

### 6.1 Web 数据契约

新增独立模块，例如：

```text
src/agent/web/contracts.py
```

使用 Pydantic 定义内部强类型模型。Agent 工具、Provider、API、MongoDB 序列化和前端 DTO 均从这些模型派生，不以自由文本作为模块边界。

#### 6.1.1 搜索请求与响应

```python
class SearchRequest(BaseModel):
    query: str
    max_results: int = Field(default=5, ge=1, le=10)
    intent: Literal["general", "latest", "official", "installation"] = "general"
    preferred_domains: list[str] = []

class SourceRecord(BaseModel):
    id: str
    title: str
    url: AnyHttpUrl
    snippet: str = ""
    published_at: datetime | None = None
    source_kind: Literal["official", "repository", "documentation", "news", "community", "unknown"]
    provider: str

class SearchResponse(BaseModel):
    query: str
    searched_at: datetime
    provider: str
    status: Literal["success", "no_results", "unavailable", "error"]
    results: list[SourceRecord] = []
    warnings: list[str] = []
    trace_id: str
```

约束：

- `status="no_results"` 不得被解释为资源不存在；
- `searched_at` 必须由服务端生成并使用带时区时间；
- URL 必须为绝对 HTTP/HTTPS 地址；
- 同一 URL 去除 fragment 后只能出现一次；
- `max_results` 是服务端限制，不信任 Provider 自身的数量控制；
- `source_kind="official"` 只能由域名策略或用户明确指定的官方域名判定，不能由模型自行声明。

#### 6.1.2 网页抓取响应

```python
class FetchResponse(BaseModel):
    requested_url: AnyHttpUrl
    final_url: AnyHttpUrl | None = None
    fetched_at: datetime
    status: Literal["success", "http_error", "blocked", "timeout", "unsupported", "error"]
    http_status: int | None = None
    content_type: str | None = None
    text: str = ""
    truncated: bool = False
    content_trust: Literal["external_untrusted"] = "external_untrusted"
    warnings: list[str] = []
    trace_id: str
```

网页正文只能进入“证据包”，不得拼接到系统提示词。模型收到正文时必须同时收到 `content_trust=external_untrusted` 标记。

#### 6.1.3 证据包

```python
class EvidenceBundle(BaseModel):
    request_id: str
    query: str
    created_at: datetime
    sources: list[SourceRecord]
    fetched_pages: list[FetchResponse]
    limitations: list[str]
```

事实性回答必须以 `EvidenceBundle` 为输入。若证据包没有官方来源，回答不得使用“官方已发布”“官方确认”等措辞。若来源为空，回答只能说明当前检索范围与限制。

### 6.2 WebService

新增：

```text
src/agent/web/service.py
src/agent/web/providers/
src/agent/web/policy.py
```

`WebService` 是唯一面向 Agent 工具的入口。

```python
class WebService:
    async def search(self, request: SearchRequest) -> SearchResponse: ...
    async def fetch(self, url: str, *, max_chars: int) -> FetchResponse: ...
    async def build_evidence(self, request: SearchRequest) -> EvidenceBundle: ...
```

职责：

1. 选择已配置的 Provider；
2. 校验请求参数和域名策略；
3. 对结果 URL 规范化、去重、截断和标记来源类型；
4. 对抓取请求实施 SSRF、重定向、大小和内容类型限制；
5. 统一超时、取消和错误码；
6. 生成 `trace_id`，供日志、SSE 和历史消息关联；
7. 返回结构化结果，而不是由 WebService 生成自然语言结论。

### 6.3 Provider 适配器

Provider 是可替换实现，不允许业务代码直接调用某个第三方 SDK 或某个 Skill 脚本。

#### 6.3.1 SearchProvider

```python
class SearchProvider(Protocol):
    name: str
    async def search(self, request: SearchRequest) -> SearchResponse: ...
```

第一阶段支持：

- `legacy_dashscope`：调用现有 DashScope 联网能力，仅用于兼容和 shadow 对比。若无法提供真实 URL，则其结果不得作为 V2 权威证据；
- `skill_search`：由经过审核的网页搜索 Skill 执行，并强制输出符合 `SearchResponse` 的 JSON；
- `fake_search`：测试 Provider，从 fixture 返回确定性结果。

未来可添加任何能返回真实来源的 API Provider，但不改变 WebService 或工具协议。

#### 6.3.2 FetchProvider

```python
class FetchProvider(Protocol):
    name: str
    async def fetch(self, url: str, *, max_chars: int) -> FetchResponse: ...
```

第一阶段实现为宿主服务中的受控 HTTP 抓取，不复用 Agent 的任意 shell。已审核的网页转换 Skill 可作为后续 Provider，但必须仍由 FetchPolicy 负责 URL 与网络限制。

### 6.4 抓取安全策略

`FetchPolicy` 在初始 URL 与每一次重定向后均执行以下检查：

1. 只允许 `http` 与 `https`；
2. 禁止空 hostname、用户名密码嵌入、异常端口和不安全协议跳转；
3. DNS 解析后拒绝 loopback、link-local、private、multicast、reserved 与 Docker 常见内部网段；
4. 禁止 `localhost`、`.local` 及配置中的内部服务域名；
5. 限制重定向次数，且每一跳重新解析与校验；
6. 限制连接时间、总超时、响应体最大字节数、最大字符数和最大解压后大小；
7. 只处理白名单内容类型：HTML、纯文本、Markdown、JSON；其他类型明确返回 `unsupported`；
8. 对 HTML 移除脚本、样式、嵌入式内容与明显导航区域，再转换为文本或 Markdown；
9. 不执行网页中的 JavaScript，不提交表单，不携带内部 Cookie、服务端凭据或环境变量；
10. 对所有失败返回结构化状态和受控摘要，日志记录完整诊断但不向模型暴露网络内部细节。

### 6.5 Agent 工具兼容层

现有工具名在第一阶段保持不变，以保护当前 Prompt、测试快照和 Agent 图。

```text
web_search(query)
  -> WebService.search()
  -> 面向模型返回紧凑的来源摘要 + 引用 ID

web_fetch(url, max_chars)
  -> WebService.fetch()
  -> 面向模型返回正文摘要 + 外部不可信标记

install_skill(url, skill_name)
  -> SkillRequestRouter
```

`web_search` 的模型可见输出必须包含：检索时间、Provider、来源编号、标题、URL、摘要和限制说明。工具同时通过 artifact 或专用上下文保存完整 `SearchResponse`，供后端在最终消息中生成来源卡片。

对 Agent 的硬性回答规则：

- 不得在没有来源时断言资源不存在；
- “最新”必须带实际检索时间；
- “官方”必须基于 `source_kind=official`；
- 未能抓取网页时，要说明证据限制，不得以模型记忆补足；
- 安装请求必须先分类，不能直接调用 shell 或 `install_skill` 猜测。

### 6.6 Skill 请求路由

新增：

```text
src/agent/skills/router.py
src/agent/skills/registry.py
src/agent/skills/preflight.py
src/agent/skills/contracts.py
```

`SkillRequestRouter` 将用户目标明确分类为以下三类。

| 请求类型 | 例子 | 正确处理 |
|---|---|---|
| `cli_bootstrap` | 安装 SkillHub 商店、安装 CLI | 获取官方安装文档，检查安装器与环境依赖，输出预览并等待确认 |
| `catalog_skill` | 在 SkillHub 搜索或安装某个 Skill | 使用商店适配器搜索，返回名称、版本、来源、文件摘要和风险预览 |
| `package_skill` | 从 GitHub ZIP、tar.gz、SKILL.md 安装 Skill | 使用 SkillPackageInstaller 校验标准包结构 |

`skillhub.md`、`install.sh`、README、HTML 页面等应被识别为文档或安装器，而不是 `package_skill`。类型不匹配时返回明确错误，例如：

```text
该 URL 是 CLI 安装说明或脚本，不是包含 SKILL.md 的 Skill 包。
请使用 CLI 安装流程，而不是原始 Skill 包安装流程。
```

### 6.7 Skill 生命周期与注册表

Skill 不再以“下载到 `src/skills` 即可全局生效”的方式管理。

建议目录：

```text
src/skills/builtin/           项目内置、随代码审查的可信 Skill
data/skills/staged/           已下载、未安装或待审核内容
data/skills/installed/        已安装但未启用的版本
data/skills/active/           当前启用版本的只读引用或链接
data/skills/quarantine/       校验、预检或激活失败的内容
```

注册表可使用 MongoDB 新集合 `skill_registry`，也可使用本地 JSON 作为开发期实现；正式设计以 MongoDB 为权威记录。

```json
{
  "skill_id": "multi-search-engine",
  "version": "1.2.0",
  "source_type": "catalog_skill",
  "source_url": "https://...",
  "downloaded_at": "2026-11-04T00:00:00+08:00",
  "content_sha256": "...",
  "manifest": {"name": "...", "description": "..."},
  "dependencies": ["requests==..."],
  "status": "staged",
  "risk_summary": ["uses network"],
  "installed_path": "data/skills/installed/...",
  "active_version": false,
  "preflight": {"status": "not_run"}
}
```

状态机：

```text
discovered
  -> staged
  -> validated
  -> approval_pending
  -> preflight_running
  -> installed_disabled
  -> active

任意阶段 -> rejected | failed | quarantined
active -> disabled
active -> rollback_to_previous_active_version
```

只有 `active` 状态的 Skill 才可被 Agent 使用。`staged`、`validated`、`approval_pending`、`failed` 和 `quarantined` 状态的 Skill 不得作为工具、提示词或自动化脚本加载。

### 6.8 Skill 校验与预检

下载后但启用前依次执行：

1. 校验 archive 解压路径，拒绝绝对路径、`..`、符号链接逃逸和异常文件数；
2. 校验 `SKILL.md` 与 YAML frontmatter；
3. 提取文件清单、依赖清单、网络需求、可执行脚本和预期能力；
4. 计算所有文件或整个包的 SHA-256；
5. 运行静态风险扫描，风险项必须进入预览而不是仅写 warning 日志；
6. 用户确认后，创建一次性预检沙箱；
7. 在预检沙箱中按显式依赖清单安装依赖、运行健康检查或只执行无副作用自检；
8. 预检通过后写入 `installed_disabled`；
9. 用户或受控激活流程将版本置为 `active`；
10. 激活失败不得覆盖当前运行正常的旧 `active` 版本。

当前 `_ALLOWED_IMPORTS` 与危险模式扫描必须改为真实决策输入。发现 `subprocess`、`os.system`、动态导入、网络访问或二进制文件时，不能仅记录日志后继续；应在安装预览中列出风险并要求确认，必要时进入 `quarantined`。

### 6.9 Prompt 与 Skill 加载边界

调整 `_load_skills_prompt()`：

1. 默认只读取 `src/skills/builtin/**/SKILL.md`；
2. 不再自动读取任意普通 `.md`；
3. 已激活的外部 Skill 由 `SkillRegistry` 读取已审核的 manifest 与 `SKILL.md`，生成最小化能力说明；
4. 网页抓取结果、安装文档、README、日志、搜索摘要不得进入系统提示词；
5. Agent 接收的是“可以调用的工具与受控参数”，而不是任意外部说明全文；
6. 激活状态变更后需刷新受控 Skill 清单，但不得要求重建整个 ERP Agent 图。

## 7. 前端、SSE 与持久化设计

### 7.1 消息字段扩展

在 assistant `DisplayMessage` 中新增可选字段：

```json
{
  "schema_version": 3,
  "web_evidence": [
    {
      "query": "...",
      "searched_at": "...",
      "provider": "skill_search",
      "sources": [
        {"id": "src-1", "title": "...", "url": "...", "source_kind": "official"}
      ],
      "limitations": []
    }
  ],
  "skill_operations": [
    {
      "operation_id": "...",
      "type": "catalog_search",
      "status": "approval_pending",
      "summary": "已找到 1 个候选版本，等待安装确认"
    }
  ]
}
```

这些字段均为可选。历史消息仍按 `schema_version=2` 读取；前端缺失字段一律按空数组处理，不进行破坏性 MongoDB 迁移。

### 7.2 SSE 扩展

保留现有事件：`token`、`tool_start`、`tool_args`、`tool_result`、`tool_end`、`thinking`、`phase`、`interrupt`、`final_message`、`done`。

新增可选事件：

```text
event: web_evidence
data: {"evidence": { ... }}

event: skill_operation
data: {"operation": { ... }}
```

事件规则：

- 旧前端忽略未知事件仍可正常工作；
- 新前端将 `web_evidence` 写入本轮草稿，`final_message` 提供的 evidence 为最终权威值；
- 搜索与抓取失败仍可发送 evidence，但 `status` 必须为 `no_results`、`blocked`、`timeout` 或 `error`；
- 安装预览、确认等待、预检、启用、失败和回滚均通过 `skill_operation` 表达，不以模型正文猜测状态；
- 最终消息持久化时保存去重后的证据和操作列表。

### 7.3 前端展示

在现有聊天工作台中按需增加两个区域：

1. **来源**：显示检索时间、Provider、来源标题、域名、来源类型和抓取状态；
2. **Skill 操作**：显示发现、校验、等待确认、预检、安装、启用、禁用或失败状态。

普通 ERP 回复、旧会话和未调用网页/Skill 工具的会话不显示空区域。工具原始输出继续在工具详情区域展示，但来源卡片不应依赖解析工具的自由文本。

## 8. 配置与发布模式

新增配置：

```text
WEB_CAPABILITY_MODE=legacy | shadow | v2
WEB_SEARCH_PROVIDER=legacy_dashscope | skill_search | fake_search
WEB_FETCH_PROVIDER=guarded_http
SKILL_REGISTRY_ENABLED=false | true
SKILL_PREVIEW_REQUIRES_CONFIRMATION=true
WEB_FETCH_MAX_BYTES=...
WEB_FETCH_MAX_REDIRECTS=...
```

默认值：

```text
WEB_CAPABILITY_MODE=legacy
SKILL_REGISTRY_ENABLED=false
SKILL_PREVIEW_REQUIRES_CONFIRMATION=true
```

模式说明：

| 模式 | 行为 |
|---|---|
| `legacy` | 保持现有工具行为，不启用新结果契约与新 UI 数据。 |
| `shadow` | 新 WebService 在后台执行并记录比较结果，不影响用户可见回答。 |
| `v2` | 搜索、抓取、证据持久化与来源展示走新链路。 |

`shadow` 仅适用于不产生外部副作用的搜索与抓取；Skill 下载、依赖安装、激活和 CLI bootstrap 不得在 shadow 模式下自动执行。

## 9. 错误处理与降级

统一错误码：

```text
WEB_PROVIDER_UNAVAILABLE
WEB_PROVIDER_AMBIGUOUS
WEB_NO_RESULTS
WEB_FETCH_BLOCKED
WEB_FETCH_TIMEOUT
WEB_FETCH_UNSUPPORTED_CONTENT
WEB_FETCH_TOO_LARGE
WEB_EVIDENCE_INSUFFICIENT
SKILL_REQUEST_TYPE_MISMATCH
SKILL_CATALOG_UNAVAILABLE
SKILL_MANIFEST_INVALID
SKILL_APPROVAL_REQUIRED
SKILL_PREFLIGHT_FAILED
SKILL_ACTIVATION_FAILED
SKILL_ROLLBACK_FAILED
```

规则：

- 搜索失败不得回退为模型记忆并伪装成联网结论；
- Provider 不可用时可提示用户当前不可检索，但 ERP 工具仍可正常使用；
- 抓取被安全策略拒绝时不得泄露内网 IP、服务名、容器信息或响应正文；
- Skill 预检失败时保留失败记录，不能覆盖当前 active 版本；
- shell 管道式安装器必须使用严格退出码检测，例如专用安装执行器启用 `pipefail`；不得以全局修改 `execute` 行为的方式影响现有 Agent shell 工具；
- 所有错误返回均应包含用户可理解的摘要与 `trace_id`，详细诊断仅写服务端日志。

## 10. 兼容性与迁移策略

### 10.1 ERP 业务兼容

ERP MCP 工具、订单审批中断、库存写操作、供应商与零部件查询不使用 WebService 或 SkillService。新模块异常不会阻断它们。

### 10.2 工具兼容

- 第一阶段保持 `web_search`、`web_fetch`、`install_skill` 名称和输入参数不变；
- 现有 schema 快照测试继续通过；
- 内部实现逐步委托给新 Service；
- 需要增加新能力时优先加可选参数或新增专用工具，避免改变既有必填参数；
- 未启用 V2 时工具输出保持当前可理解的文本格式。

### 10.3 数据兼容

- 旧 MongoDB message 缺少 `web_evidence`、`skill_operations` 时使用空列表；
- 保留 `schema_version=2` 的读取能力；
- 新消息写 `schema_version=3`；
- 不回写或清洗旧 assistant 正文；
- 新集合或目录出错时，不影响现有 `display_messages` 的读取。

### 10.4 回滚策略

运行问题时：

1. 设置 `WEB_CAPABILITY_MODE=legacy`；
2. 设置 `SKILL_REGISTRY_ENABLED=false`；
3. 保留已记录的 V2 evidence 与 operation，用于诊断；
4. 不删除 active Skill，除非用户明确要求；
5. 代码回滚前先导出或保留 `skill_registry` 状态，确保当前激活版本可恢复。

## 11. 测试设计

### 11.1 Web 单元测试

| 场景 | 预期 |
|---|---|
| 搜索正常返回 | 结果包含来源标题、URL、时间、Provider 与 trace ID。 |
| 空结果 | 返回 `WEB_NO_RESULTS` 语义，不声称资源不存在。 |
| "最新"查询 | 结果与最终回答包含实际检索时间。 |
| 来源不足 | 回答被标记证据不足，不输出“官方”“已发布”等断言。 |
| URL 去重 | 同 URL 不重复出现在来源列表。 |
| localhost / 私网 IP | 在请求前拒绝。 |
| 重定向到私网 | 每一跳校验并拒绝。 |
| 超大响应 / 非白名单类型 | 返回结构化拒绝或截断结果。 |
| 外部网页指令 | 作为外部不可信正文处理，不进入系统提示词。 |

### 11.2 Agent 与流式契约测试

- `web_search` V2 输出能携带引用 ID；
- 模型无来源时不生成“资源不存在”的结论；
- `web_evidence` 和 `skill_operation` SSE 事件可被新前端解析，旧解析器忽略时不报错；
- `final_message` 保存的 evidence 与前端显示一致；
- V2 关闭时旧工具输入、输出、ERP 调用和订单中断行为不变；
- `shadow` 不改变用户可见正文，不执行安装或依赖安装。

### 11.3 Skill 生命周期测试

| 场景 | 预期 |
|---|---|
| `skillhub.md` 传入原始包安装器 | 返回 `SKILL_REQUEST_TYPE_MISMATCH`。 |
| `install.sh` 传入原始包安装器 | 返回安装器类型错误，不尝试找 `SKILL.md`。 |
| 合法 Skill ZIP | 进入 staged，解析 manifest、文件与依赖。 |
| 路径穿越 archive | 安装前拒绝。 |
| 高风险脚本 | 在预览中显示风险，未确认前不执行。 |
| 未确认依赖 | 不得调用 pip。 |
| 预检失败 | 旧 active 版本仍可继续使用。 |
| 启用新版本 | 注册表记录状态和版本；旧版本可回滚。 |
| 普通 README / 网页说明 | 不得自动进入全局提示词。 |

### 11.4 前端测试

- 含来源的 assistant 消息展示来源卡片；
- 未调用网页能力的 ERP 消息不显示空区域；
- 历史消息可恢复 evidence 和 Skill 操作；
- 安装等待确认、预检失败和回滚状态具有不同视觉状态；
- 工具日志和来源卡片分开展示，来源不依赖从日志文本解析；
- 旧 `schema_version=2` 消息正常渲染。

### 11.5 端到端验收

在本地单用户环境中进行：

1. 普通供应商查询和订单审批回归；
2. 查询一个当前公开的技术文档，验证来源卡片、抓取摘要和历史恢复；
3. 对不存在或无法确认的 Skill 名称，验证回答为“当前无法确认”，而不是“确定不存在”；
4. 对 SkillHub 安装说明，验证识别为 CLI bootstrap，不误交给原始 Skill 包安装器；
5. 尝试抓取本机或私网 URL，验证请求被拦截；
6. 执行一次经过确认的测试 Skill 预检，验证未启用前不会影响其他对话；
7. 将模式切回 `legacy`，验证普通聊天与 ERP 功能保持可用。

## 12. 分阶段实施建议

### 阶段 A：契约与无副作用 WebService

- 新建 contracts、policy、fake Provider 与 WebService；
- 只写单元测试与 fixture，不改变用户可见行为；
- 建立 `legacy`、`shadow`、`v2` 配置读取。

### 阶段 B：搜索与抓取 V2

- 接入一个能返回真实 URL 的 Provider；
- 增加抓取安全策略、EvidenceBundle 和工具兼容包装；
- 先以 shadow 模式比对，再开启 V2；
- 前端增加来源卡片与历史恢复。

### 阶段 C：Skill 请求路由与注册表

- 分类 CLI bootstrap、catalog Skill、package Skill；
- 先实现预览、确认和注册表，不自动安装依赖或启用；
- 调整 Skill Prompt 加载边界。

### 阶段 D：预检、启用与回滚

- 新建一次性预检流程；
- 增加依赖确认、激活、禁用、回滚和操作记录；
- 完成端到端手工验收与回归测试。

阶段 A 与 B 完成后，网页搜索和抓取可信度问题即可独立交付。阶段 C 与 D 处理外部代码安装与生命周期，不应与 Web 证据链合并成一次高风险修改。

## 13. 完成标准

本设计的实现只有同时满足以下条件时才可标记完成：

1. V2 搜索和抓取结果可追溯到结构化来源，且页面可查看来源；
2. 无来源、空结果、超时或 Provider 不可用时，系统不伪造联网结论；
3. 网页抓取不能访问本机、私网、Docker 内网或经重定向绕过的目标；
4. CLI 安装、商店 Skill 和原始 Skill 包请求被正确分类；
5. 未确认的外部代码与依赖不会自动执行，未启用 Skill 不会成为 Agent 全局指令；
6. active Skill 有版本、来源、哈希、状态与回滚记录；
7. 既有 ERP 工具、订单审批、中断恢复、历史对话和旧前端兼容测试全部通过；
8. `legacy` 模式可作为确定的回退路径；
9. 所有新增单元、契约、集成和端到端测试通过；
10. 在本地测试环境中完成至少一次真实网页搜索、抓取、Skill 预览和模式回退验收。
