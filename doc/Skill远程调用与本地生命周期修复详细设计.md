# Skill 远程调用与本地生命周期修复详细设计

## 1. 文档目的

本文定义 ERP-AGENT 本地测试环境中外部 Skill 的下载、验证、启用、远程调用、失败提示和网页搜索回退机制。

本次设计解决的实际问题是：会话中 `@zcwl/multi-search-engine` 已能被 `skillhub list` 列出，但用户要求调用时，实际 `skillhub run` 因未登录失败；Agent 随后静默改用旧 `web_search`，最终输出了过时且不可验证的内容。页面却没有向用户说明 Skill 未被真正调用。

本设计将以下两类能力严格区分：

1. **本地 Skill 包**：包含可验证的 `SKILL.md` 和可选脚本、资源、依赖声明的文件包，由本项目托管和启用。
2. **SkillHub 服务型 Skill**：由 SkillHub 云端运行、通过 `skillhub run` 或服务 API 调用的远程能力，可能要求账号或访问令牌。

## 2. 背景与问题证据

最新会话的关键行为如下：

```text
skillhub list --dir /skills
=> @zcwl/multi-search-engine 3.0.0

skillhub run --skill @zcwl/multi-search-engine "ChatGPT 最新模型 2024 GPT-4 Turbo GPT-5"
=> Error: 未登录。请先执行: skillhub login --key skh_xxx
```

现有实现存在五个断点：

1. `skillhub list` 的成功被误解释为“Agent 已可调用该 Skill”。它仅说明 CLI 或沙箱目录中存在该条目。
2. 模型直接通过通用 `execute` 拼接 SkillHub 命令，首次调用还使用了 CLI 不支持的参数。
3. 远程 Skill 调用失败后，Agent 自行调用旧 `web_search`，没有向用户说明已发生回退。
4. 本地 `install_skill` 只完成包校验与文件写入，没有创建注册记录、预检记录、激活记录或结构化操作事件。
5. 当前本地配置默认使用 `WEB_CAPABILITY_MODE=legacy`，并且 `SKILL_REGISTRY_ENABLED=false`。旧搜索链路返回模型生成式摘要，不适合作为“最新信息”的证据。

## 3. 设计目标

### 3.1 必须达成

- 用户能从页面区分“已下载”“等待确认”“已启用”“需要登录”“调用失败”。
- 用户明确指定某个 Skill 时，Skill 失败不得自动改用网页搜索。
- 本地 Skill 只有在预检通过、用户确认、状态为 `ACTIVE` 后才能进入 Agent 提示词。
- 远程 SkillHub Skill 必须通过受控适配器调用，模型不得直接拼接任意 CLI 命令。
- SkillHub 凭据只保存在服务端环境变量或已登录 CLI 的安全凭据中，禁止进入模型上下文、MongoDB 或前端 SSE 数据。
- 对“最新”“联网调查”等请求，若没有可验证的来源，系统不得使用模型摘要伪装为搜索结果。
- 不破坏现有 ERP 查询、订单、库存和普通聊天能力。

### 3.2 非目标

- 不实现多用户权限体系、组织级 Skill 市场或计费。
- 不自动安装第三方 Python、Node.js 或系统依赖。
- 不将 SkillHub 的账号密码、`skh_` Token 或 Cookie 写入数据库。
- 不把任意沙箱 `/skills` 目录或 Markdown 文件自动视为可信系统指令。
- 不在本补丁中实现完整 SkillHub 商店浏览器。

## 4. 总体架构

```text
用户请求
  │
  ├─ 明确指定 Skill
  │    │
  │    ├─ 本地 Skill 标识 / 标准包 URL
  │    │    └─ Local Skill Lifecycle
  │    │         stage → validate → preflight → confirm → active → load
  │    │
  │    └─ @namespace/skill 标识
  │         └─ SkillHub Service Adapter
  │              authenticate → invoke → structured result / structured failure
  │
  └─ 普通联网请求
       └─ Web Capability Service
            v2 provider → structured evidence

所有操作状态
  └─ SkillOperation / WebEvidence
       ├─ SSE 事件
       ├─ MongoDB display_messages
       └─ 前端状态面板
```

设计原则：**本地安装、远程调用和网页搜索是三个不同的业务动作，不允许以其中任一成功替代另一个成功。**

## 5. 领域模型与状态机

### 5.1 Skill 类型

新增或扩展 `SkillKind`：

```python
class SkillKind(str, Enum):
    LOCAL_PACKAGE = "local_package"
    SKILLHUB_SERVICE = "skillhub_service"
```

分类规则：

| 输入 | 类型 | 处理方式 |
|---|---|---|
| ZIP/TAR 包、单独 `SKILL.md`、GitHub 仓库 ZIP | `local_package` | 走本地生命周期 |
| `@handle/slug` | `skillhub_service` | 走 SkillHub 受控调用 |
| SkillHub 安装脚本或 CLI 安装文档 | `cli_bootstrap` | 不当作 Skill 包安装；返回安装说明 |
| SkillHub 商店目录页 | `catalog` | 要求用户选择具体 Skill 条目 |

### 5.2 本地 Skill 状态

```text
DISCOVERED
  → DOWNLOADED
  → INSTALLED_DISABLED
  → VALIDATED
  → PENDING_CONFIRMATION
  → ACTIVE

任一阶段失败 → FAILED
ACTIVE 可回退 → INSTALLED_DISABLED
```

允许进入 Agent 提示词的唯一状态为 `ACTIVE`。

### 5.3 远程 SkillHub 运行状态

远程服务型 Skill 不进入本地 `ACTIVE` 状态机。每次调用独立生成运行结果：

```text
REQUESTED
  → AUTHENTICATING
  → RUNNING
  → SUCCEEDED

AUTHENTICATING → AUTHENTICATION_REQUIRED
RUNNING → FAILED | TIMEOUT | UNSUPPORTED_SKILL
```

`AUTHENTICATION_REQUIRED` 表示当前环境没有可用 Token 或 CLI 登录态；这不是安装失败，也不是网页搜索失败。

## 6. 本地 Skill 生命周期设计

### 6.1 文件路径

所有第三方本地 Skill 使用受控目录，避免与内置 Skill、沙箱临时目录混淆：

```text
src/skills/
  builtin/                       # 代码仓内置、只读可信 Skill
  staging/<skill-id>/<version>/  # 已下载、未激活的第三方 Skill
  active/<skill-id>/<version>/   # 已确认启用的第三方 Skill
```

沙箱目录仅用于执行和临时验证：

```text
/skills/staging/<skill-id>/<version>/
/skills/active/<skill-id>/<version>/
```

禁止从以下位置加载提示词：

```text
/skills/ 任意未登记子目录
src/skills/ 任意普通 Markdown
Store 中任意未激活内容
```

### 6.2 安装接口行为

`install_skill` 改造成“本地包暂存”动作，而非“安装成功即可使用”。

流程：

1. 校验 URL 协议、重定向目标和包大小。
2. 在内存中校验归档路径、软链接、压缩炸弹风险和 `SKILL.md` frontmatter。
3. 写入 `staging/<skill-id>/<version>`。
4. 创建或更新 MongoDB `skill_registry` 记录，状态为 `INSTALLED_DISABLED`。
5. 生成 `SkillOperation(status="installed_disabled")`。
6. 向用户展示依赖声明、权限/网络风险以及“是否预检并启用”的确认动作。

禁止在此步骤安装依赖、执行任意脚本或自动修改 `active/` 目录。

### 6.3 预检与启用

新增受控操作：

```python
async def preflight_local_skill(skill_id: str, version: str) -> SkillOperation
async def activate_local_skill(skill_id: str, version: str, confirmation_id: str) -> SkillOperation
async def rollback_local_skill(skill_id: str) -> SkillOperation
```

预检负责：

- 读取 `SKILL.md` frontmatter；
- 检查脚本文件、依赖声明和文件数量；
- 识别网络访问、系统命令、可执行脚本等风险；
- 仅在隔离沙箱中进行非破坏性验证；
- 将结果写入 `skill_registry.preflight_summary` 与 `risks`。

启用负责：

- 验证用户确认令牌与预检结果；
- 原子移动或复制到 `active/`；
- 将注册记录更新为 `ACTIVE`；
- 刷新 Agent，使新的系统提示词只加载此版本；
- 将旧活跃版本降级为 `INSTALLED_DISABLED`。

### 6.4 注册表数据

`skill_registry` 记录至少包含：

```json
{
  "skill_id": "example-skill",
  "version": "1.2.0",
  "kind": "local_package",
  "status": "active",
  "source_url": "https://example.com/example-skill.zip",
  "storage_path": ".../src/skills/active/example-skill/1.2.0/SKILL.md",
  "sha256": "...",
  "dependencies": ["requests>=2.0"],
  "risks": ["network_access"],
  "preflight_summary": "...",
  "created_at": "ISO-8601",
  "updated_at": "ISO-8601"
}
```

Token、Cookie、账户名、CLI 登录配置不得写入此集合。

## 7. SkillHub 服务型 Skill 设计

### 7.1 新增受控适配器

新增 `SkillHubServiceAdapter`，封装 SkillHub CLI 或服务 API。Agent 仅可调用工具层暴露的方法，不能直接调用通用 `execute` 拼接 `skillhub` 命令。

建议接口：

```python
class SkillHubServiceAdapter:
    async def inspect(self, skill_ref: str) -> SkillHubSkillInfo: ...
    async def run(self, skill_ref: str, input_text: str) -> SkillHubRunResult: ...
```

参数约束：

- `skill_ref` 必须匹配 `@handle/slug`；
- 输入文本有长度上限；
- 不接受任意 CLI flag；
- 固定超时、固定输出上限；
- 不向模型返回 Token 或命令环境；
- 命令调用必须使用参数数组，不使用 shell 拼接字符串。

### 7.2 凭据策略

新增环境变量：

```env
SKILLHUB_API_KEY=
SKILLHUB_HOST=https://api.skillhub.cn
SKILLHUB_RUN_TIMEOUT_SECONDS=60
```

优先级：

1. 进程环境中的 `SKILLHUB_API_KEY`；
2. 沙箱中已有且由运行环境管理的 CLI 登录态；
3. 无可用凭据，返回 `authentication_required`。

`SKILLHUB_API_KEY` 不进入 `.env.example` 的真实值，不写入日志，不返回 SSE，也不写入 MongoDB。

### 7.3 未登录处理

当远程调用返回“未登录”或 401/403 时，适配器返回：

```json
{
  "kind": "skill_operation",
  "operation": "run",
  "provider": "skillhub",
  "skill_ref": "@zcwl/multi-search-engine",
  "status": "authentication_required",
  "user_message": "该 SkillHub 服务型 Skill 需要配置访问凭据后才能运行。"
}
```

页面展示“需要配置 SkillHub 凭据”，并提供不含敏感值的配置说明。不得展示 `skh_` Token 的任何部分。

## 8. 调度与回退规则

### 8.1 明确指定 Skill 的请求

当用户显式指定 Skill，例如“使用 multi-search-engine 搜索”时：

```text
识别 Skill 引用
→ 调用对应适配器
→ 成功：输出 Skill 结果与来源元数据
→ authentication_required / failed：停止，展示结构化失败状态
→ 不得自动调用 web_search
```

只有用户明确选择“改用网页搜索”后，才可以调用网页搜索工具。

### 8.2 普通联网查询

对未指定 Skill 的联网请求：

```text
WEB_CAPABILITY_MODE=v2
→ 结构化搜索提供方
→ SourceRecord + WebEvidence
→ 回答中引用来源
```

若 v2 没有可用的结构化提供方，返回“当前没有可验证网页来源”，不得伪造结论。

`legacy` 模式仅用于兼容历史行为，不得被标记为可信网页证据。涉及“最新”“今日”“官方发布”等时效性请求，legacy 返回需要明确标注为不可验证摘要，或要求切换 v2。

## 9. 配置与兼容策略

默认配置保持安全兼容：

```env
WEB_CAPABILITY_MODE=legacy
SKILL_REGISTRY_ENABLED=false
```

本地测试环境启用新能力时，显式设置：

```env
WEB_CAPABILITY_MODE=v2
SKILL_REGISTRY_ENABLED=true
```

启动时输出安全的能力摘要日志：

```text
Web capability: mode=v2, search_provider=..., skill_registry_enabled=true
SkillHub service: configured=true|false
```

日志禁止包含 URI 密码、API Key、Token 或 Cookie。

若 `SKILL_REGISTRY_ENABLED=false`：

- 本地 Skill 暂存可完成校验；
- 启用操作必须返回“Skill 注册能力未启用，无法使其供 Agent 调用”；
- UI 不得显示“已启用”。

## 10. SSE、MongoDB 与前端展示

### 10.1 结构化事件

扩展 `SkillOperation`：

```json
{
  "operation_id": "uuid",
  "kind": "local_package|skillhub_service",
  "operation": "install|preflight|activate|run|rollback",
  "status": "installed_disabled|pending_confirmation|active|authentication_required|failed|succeeded",
  "skill_id": "...",
  "skill_ref": "@zcwl/multi-search-engine",
  "provider": "skillhub",
  "message": "用户可读状态说明",
  "next_action": "configure_credentials|confirm_activation|retry|none"
}
```

通过 `skill_operation` SSE 事件实时发送，并保存到 assistant 消息的 `skill_operations` 字段。

### 10.2 前端规则

`SkillOperationPanel` 按状态显示，而不是仅展示工具文本：

| 状态 | 展示 | 可操作性 |
|---|---|---|
| `installed_disabled` | 已下载，尚未启用 | 预检 |
| `pending_confirmation` | 预检完成，等待确认 | 启用/取消 |
| `active` | 已启用 | 显示版本和来源 |
| `authentication_required` | 远程 Skill 需要登录 | 显示服务端配置提示 |
| `failed` | 调用失败 | 显示非敏感错误与重试建议 |
| `succeeded` | 已完成 | 显示来源与结果摘要 |

如果用户明确指定 Skill 而该 Skill 失败，聊天消息必须包含该失败状态，不得只显示随后发生的网页搜索答案。

## 11. 安全设计

1. URL 下载继续执行 SSRF、重定向、内容类型、字节数、归档路径和软链接校验。
2. 远程 SkillHub 调用不接受模型提供的 shell 片段、文件路径、环境变量名或额外 flag。
3. Secret 只可由进程环境读取，所有日志、SSE、MongoDB 和 Agent prompt 均必须脱敏。
4. 不自动安装第三方依赖；依赖必须出现在预检报告中并由用户确认。
5. 本地 Skill 只能从 `active/` 受控路径读取 `SKILL.md`。
6. 远程 Skill 返回内容属于外部不可信内容，不能覆盖系统规则或触发未授权工具调用。

## 12. 文件变更范围

### 新增

- `src/agent/skills/lifecycle_service.py`：本地 Skill 生命周期编排。
- `src/agent/skills/skillhub_service.py`：SkillHub 远程服务适配器。
- `src/agent/skills/skill_router.py`：请求分类与路由策略。
- `src/test/test_skill_lifecycle_service.py`。
- `src/test/test_skillhub_service.py`。
- `src/test/test_skill_explicit_fallback_policy.py`。
- `frontend/src/components/chat/SkillOperationPanel.test.tsx` 的扩展测试或独立测试文件。

### 修改

- `src/agent/tools/web_fetch.py`：将本地包安装委托给生命周期服务；移除“文本成功即完成”的语义。
- `src/agent/skills/contracts.py`：扩展 Skill 类型、状态和操作契约。
- `src/agent/skills/registry.py`：补充持久化、版本切换和查询接口。
- `src/agent/skills/preflight.py`：补充本地包预检结果。
- `src/agent/skills/skill_loader.py`：仅加载注册表 `ACTIVE` 的受控路径。
- `src/agent/main_agent.py`：注册受控的远程 SkillHub 调用工具和明确 Skill 路由提示。
- `src/api_view/agent_loader.py`：注册启用能力、刷新 Agent、读取活跃 Skill。
- `src/api_view/api/chat.py`：持久化并发射扩展后的 `SkillOperation`。
- `src/agent/schema.py`：扩展 SSE/消息契约。
- `src/agent/config.py` 与 `.env.example`：新增非敏感配置项。
- `frontend/src/hooks/useChat.ts`、`frontend/src/lib/types.ts`、`frontend/src/components/chat/SkillOperationPanel.tsx`：展示真实状态。

## 13. 测试设计

### 13.1 单元测试

- `@zcwl/multi-search-engine` 被分类为 `skillhub_service`。
- 非法 Skill 引用、超长输入和附加 CLI 参数被拒绝。
- 缺少 `SKILLHUB_API_KEY` 时返回 `authentication_required`。
- 远程调用正确传递固定参数，不使用 shell 字符串拼接。
- 本地包安装后状态为 `INSTALLED_DISABLED`，不为 `ACTIVE`。
- 预检失败后不能激活。
- 激活后只加载 `active/` 路径中的 `SKILL.md`。
- 非激活记录、普通 Markdown、沙箱 `/skills` 内容均不能进入 prompt。

### 13.2 流式与持久化测试

- `authentication_required` 作为 `skill_operation` SSE 事件在最终消息前发出。
- 该事件持久化到 `display_messages.skill_operations`。
- 用户明确指定 Skill 时，运行失败后测试断言 `web_search` 未被调用。
- 用户显式确认“改用网页搜索”后，才允许调用 v2 搜索。

### 13.3 前端测试

- “已下载”不显示为“已启用”。
- “需要登录”显示明确原因，不显示 Token。
- 失败卡片可显示重试与改用网页搜索建议。
- 普通 ERP 消息没有 `skill_operations` 时不显示空面板。

### 13.4 手工验收

#### 场景 A：本地 Skill 包

```text
提供标准 ZIP
→ 安装后显示“已下载，尚未启用”
→ 预检
→ 确认启用
→ 新会话中 Agent 可识别并调用
```

#### 场景 B：SkillHub 远程 Skill，未登录

```text
指定 @zcwl/multi-search-engine
→ 显示“需要配置 SkillHub 凭据”
→ 不调用 legacy web_search
→ 不产生虚假搜索回答
```

#### 场景 C：SkillHub 远程 Skill，已配置凭据

```text
配置服务端 Token
→ 指定 @zcwl/multi-search-engine
→ 返回服务型 Skill 的结构化结果
→ 页面显示来源、执行状态和时间
```

#### 场景 D：网页搜索回退

```text
SkillHub 失败
→ 用户明确选择“改用网页搜索”
→ v2 搜索返回来源
→ 最终答案展示网页证据
```

## 14. 发布与回滚

1. 代码发布后保持 `WEB_CAPABILITY_MODE=legacy`、`SKILL_REGISTRY_ENABLED=false`，不影响现有 ERP 任务。
2. 本地测试环境通过 `.env` 显式开启 v2 和注册表。
3. 先使用假 SkillHub 适配器完成自动化测试，再使用真实凭据进行单用户手工验收。
4. 若远程适配器异常，禁用该适配器即可；本地 ERP 功能和 legacy 聊天链路不受影响。
5. 激活的本地 Skill 可以通过注册表回退到上一个 `INSTALLED_DISABLED` 版本。

## 15. 完成判定

满足以下条件才视为补丁完成：

- 本地标准包可完成下载、预检、确认、激活和 Agent 加载。
- `@zcwl/multi-search-engine` 未登录时，用户明确看到认证要求，系统不输出伪造结果。
- 配置有效凭据后，远程 Skill 能通过受控适配器执行。
- 用户显式指定 Skill 失败时，系统绝不静默回退到旧网页搜索。
- v2 网页搜索不把模型生成摘要当作外部证据。
- 后端单元/集成测试、前端组件测试和生产构建全部通过。
