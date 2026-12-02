# 本地 Skill 受控执行入口详细设计

## 1. 文档目的

本文针对已下载的联网搜索 Skill 无法被 Agent 正常调用这一实际问题，设计“已激活本地 Skill → 受控执行入口”能力。本文只设计本地 Skill 包的受控执行，不实现或改变 SkillHub 云端服务型 Skill 的认证与调用流程。

本次要补齐的不是下载功能，而是下载包从“文件”变成“可审计、可执行工具”的受控边界：Agent 必须通过项目工具选择已激活版本，按已审核的输入契约调用固定入口，并将真实脚本结果转换成结构化运行状态和可验证网页证据。

工作目录：

```text
E:\CODE\Harness\ERP-AGENT-local-test-erp
```

## 2. 问题现状与证据

最近的用户场景是：用户已下载联网搜索 Skill，并要求 Agent 调用该 Skill，但没有得到真实、可验证的联网搜索结果。

当前实现已有本地 Skill 暂存和激活骨架，但仍缺少执行闭环：

1. `stage_local_skill` 下载、校验标准包并调用 `LocalSkillLifecycleService.stage()`，将文件写入 `src/skills/staging/`。
2. `activate_local_skill` 在配置允许且确认预检后将文件复制到 `src/skills/active/`，更新注册表状态。
3. `AgentLoader` 在重建时查询 ACTIVE 记录，`skill_loader.py` 将受控路径中的 `SKILL.md` 内容加入提示词。
4. 当前没有 `run_local_skill` 工具，没有执行清单契约，也没有将 Skill 包入口脚本调用的运行时适配器。
5. 当前 `StaticSkillPreflight` 只确认路径与 `SKILL.md` 存在，不验证入口脚本、输入/输出 schema 或运行时依赖。
6. Agent 通用文件系统能力和现有 `CustomOpenSandbox.execute(command: str)` 可以执行 shell 字符串，但它们不是隔离第三方 Skill 的专用执行入口。
7. MongoDB 检查时 `skill_registry` 没有注册记录，因此此前下载的文件不能据此证明已经进入受控注册或激活流程。旧文件不得通过扫描目录自动信任。
8. `@namespace/skill` 格式属于 SkillHub 服务型 Skill，应通过 `run_skillhub_skill` 调用；不得因本地脚本执行器存在就将其误当本地包。

因此，当前“激活”的含义仅是“提示词加载器可读到 `SKILL.md`”，并不代表包内脚本已经注册成工具或具备可运行环境。

## 3. 设计目标

### 3.1 必须达成

- Agent 只能通过 `run_local_skill` 请求执行本地 Skill，不得自行构造第三方脚本路径或 shell 命令。
- 只允许调用注册表中 `ACTIVE` 且执行清单已审核的 Skill 版本。
- 入口路径只能来自该 ACTIVE 版本的执行清单，且必须解析到 active 根目录以内的普通文件。
- 第一版支持固定 Python runtime、JSON 输入、JSON 输出；不接受模型提供任意命令、解释器参数或文件路径。
- 每次执行应在隔离、短生命周期的执行环境中运行；不能把现有长期共享 ERP Agent 沙箱直接视为安全边界。
- 输入、输出、运行时长、资源和网络策略均有明确限制。
- 联网搜索结果必须通过结构化来源 schema 校验；没有有效 URL 和来源记录时不得声称“搜索成功”。
- 工具返回可供 SSE、MongoDB 和前端展示的 `SkillOperation`；联网搜索成功时同时返回 `WebEvidence`。
- SkillHub 云端 Skill、一般网页搜索工具和本地 Skill 执行器保持独立，不互相冒充或静默替代。

### 3.2 非目标

- 不允许安装或执行任意 shell、PowerShell、Node.js、浏览器自动化或系统二进制。
- 不在宿主 Python 环境安装第三方 Skill 依赖。
- 不允许 Skill 访问 MongoDB、ERP 凭据、DashScope/SkillHub Token、宿主文件系统或 Docker socket。
- 不实现 Skill 市场、多人权限、计费和任意插件热加载。
- 不将 Skill 脚本视为可信系统指令；Skill 内容和运行结果仍是外部不可信数据。
- 不将普通本地 `web_search` 或 SkillHub `@namespace/skill` 自动转换为本地 Skill 调用。

## 4. 方案选择

### 方案 A：Agent 直接使用通用沙箱执行脚本

Agent 根据 `SKILL.md` 生成 `python /skills/.../script.py ...` 命令。

不采用。入口和参数由模型自由生成，无法验证 ACTIVE 状态；执行器接受 shell 字符串；共享沙箱可能带有项目文件、网络和其他工具状态；运行结果难以规范化，容易产生“看起来成功”的虚假回答。

### 方案 B：固定执行器 + 专用短生命周期隔离环境

Agent 调用 `run_local_skill(skill_id, input_json)`。服务端查注册表和执行清单，执行器只允许固定 Python runtime 与包内入口，在一次性容器中运行，并严格校验 JSON 输出。

**推荐方案。** 它将模型输入限制为业务参数，并把状态、路径、命令、超时和网络策略留在服务端管理。代价是需要增加专用执行器与沙箱构造接口，不能直接复用当前共享沙箱的 shell 工具语义。

### 方案 C：每个联网 Skill 手写一个项目内置工具

由项目开发者将该 Skill 功能重写成专用工具。

适合作为无法安全执行第三方包时的产品回退，但不能满足“下载的 Skill 包本身可运行”的需求，也不能形成通用 Skill 执行生命周期，因此不作为本任务主方案。

## 5. 总体架构

```text
用户请求使用已下载的联网搜索 Skill
        │
        ▼
主 Agent 调用 run_local_skill(skill_id, input_json)
        │
        ├─ 校验输入 JSON 与大小
        ├─ 查询 skill_registry：必须恰好找到 ACTIVE 版本
        ├─ 校验执行清单、包 hash、入口路径及运行策略
        ├─ 创建一次性执行环境
        │    ├─ 固定镜像和 Python runtime
        │    ├─ 只读挂载一个 ACTIVE Skill 版本
        │    ├─ 临时输入/输出目录
        │    ├─ 无宿主凭据、无 ERP/Mongo/Docker socket
        │    └─ 限制 CPU、内存、进程数、输出和执行时间
        ├─ 通过 argv 数组执行固定入口，不经 shell
        ├─ 校验 JSON 输出 schema、结果数量和 URL
        └─ 返回 SkillOperation；搜索结果同时映射为 WebEvidence
```

核心边界：

```text
模型负责提供“搜索什么”
服务端负责决定“执行哪个已激活版本、用什么 runtime、如何隔离、运行多久”
Skill 负责返回数据
服务端负责验证结果
```

## 6. 执行清单契约

### 6.1 设计原则

`SKILL.md` 仍供模型理解技能用途，但可执行元数据必须可由代码解析和验证。第一版在 `SKILL.md` YAML frontmatter 中新增 `erp_agent` 字段；不存在该字段的包仍可下载和查看，但不能通过 `run_local_skill` 执行。

执行清单不是可信来源。它来自第三方包，必须经过静态校验、风险展示和用户确认。执行器还要独立重新校验其关键约束，不能因为清单通过 YAML 解析就信任其路径或命令。

### 6.2 联网搜索 Skill 示例

```yaml
---
name: multi-search-engine
version: "1.0.0"
description: Search public web pages and return source records.
erp_agent:
  kind: local_executable
  protocol: json_v1
  runtime: python_stdlib
  entrypoint: scripts/multi_search.py
  input_schema: local_web_search_request_v1
  output_schema: local_web_search_results_v1
  timeout_seconds: 30
  max_output_bytes: 200000
  network_policy: public_web_v1
  dependencies: []
---
```

### 6.3 执行清单字段

| 字段 | 规则 |
|---|---|
| `kind` | 第一版必须为 `local_executable`。 |
| `protocol` | 第一版必须为 `json_v1`。 |
| `runtime` | 第一版只允许 `python_stdlib`，不允许模型选择 runtime。 |
| `entrypoint` | 包内相对 POSIX 路径，必须指向 `.py` 普通文件，不得包含 `..`、绝对路径、软链接或 shell 内容。 |
| `input_schema` | 只能引用项目内置 schema 名称，不接受 Skill 自定义任意 JSON Schema 扩展。 |
| `output_schema` | 只能引用项目内置 schema 名称。联网搜索使用 `local_web_search_results_v1`。 |
| `timeout_seconds` | 配置上限 60 秒，默认 30 秒；模型不得覆盖。 |
| `max_output_bytes` | 配置上限 200 KB；运行时超限即失败。 |
| `network_policy` | 必须命中服务端白名单策略名；Skill 不能提供任意主机 allowlist。 |
| `dependencies` | 第一版必须为空；非空的包保持不可执行状态并返回 `dependencies_unsupported`。 |

不提供任意命令模板、CLI flags、环境变量、工作目录、解释器路径或可执行文件字段。

## 7. 输入与输出协议

### 7.1 输入 schema：`local_web_search_request_v1`

```json
{
  "query": "DeepSeek 最新模型"
}
```

约束：

- `query` 必填，去除首尾空白后长度为 1 至 500 字符。
- 拒绝额外字段，避免模型经由扩展字段传命令、路径或网络策略。
- 单次序列化输入不超过 8 KB。
- 第一版不支持任意 header、cookie、代理、凭据和搜索引擎选择参数。

### 7.2 输出 schema：`local_web_search_results_v1`

```json
{
  "results": [
    {
      "title": "页面标题",
      "url": "https://example.com/article",
      "snippet": "与查询相关的页面摘要"
    }
  ],
  "warnings": []
}
```

校验规则：

- stdout 必须是唯一、完整的 UTF-8 JSON 文档；禁止把自然语言解释拼在 JSON 前后。
- `results` 必须为数组，最多 20 项；`title`、`url`、`snippet` 均须满足长度限制。
- URL 只允许 HTTP/HTTPS，禁止用户名密码、localhost、环回、私网、链路本地、云 metadata 和其他非公网目标。
- URL 的 DNS 结果和最终重定向目标必须通过与现有受控网页抓取相同等级的 SSRF 策略校验。
- 单条无效结果丢弃并附加安全 warning；如果没有有效来源，则本次不得标记为搜索成功。
- Skill 输出中的 prompt 指令、HTML、脚本片段均作为不可信数据，不得覆盖系统规则或触发其他工具。

`run_local_skill` 成功结果经校验后转换成 `WebEvidence`，由后端填入 query、provider、searched_at、sources 和 limitations；Agent 不得自行补造来源 URL 或执行时间。

## 8. 专用执行器设计

### 8.1 服务端接口

新增本地执行服务，建议接口：

```python
class LocalSkillExecutor:
    async def run(
        self,
        *,
        record: SkillRecord,
        execution_manifest: LocalSkillExecutionManifest,
        input_data: LocalWebSearchRequest,
    ) -> LocalSkillExecutionResult: ...
```

`run_local_skill` 工具只负责参数入口、注册表查询、调用执行器和生成结构化 artifact。Agent 不直接取得 Docker client、文件系统写权限或运行命令。

### 8.2 执行环境

每次调用创建一次性短生命周期容器或等价隔离运行实例：

- 使用项目固定、可审计版本的 Python runtime 镜像；执行镜像使用 digest 固定，不从包中选择镜像。
- 只读挂载一个经 ACTIVE 注册表验证的 Skill 版本；active 文件在执行前校验 `content_hash` 与注册值一致。
- 输入和临时输出目录为本次调用独有；容器结束后销毁，不持久化 Skill 临时状态。
- 根文件系统只读；仅挂载只读 Skill 代码和小型临时工作目录。
- 不挂载宿主项目目录、用户主目录、MongoDB 数据、ERP 配置、`.env`、Docker socket 或其他容器目录。
- 移除 Linux capabilities，设置非 root 用户、CPU/内存/PID/文件大小限制；容器无权创建子容器。
- stdout 上限、stderr 上限和执行超时由服务端强制执行。
- 网络使用受控公网出口代理/网关执行 `public_web_v1` 策略；不能仅凭容器位于 Docker 网络就宣称阻断了内网访问。
- 网络出口必须阻断 loopback、RFC1918、link-local、IPv6 ULA、云 metadata、Docker/宿主管理网段及 DNS rebinding/重定向绕过；出口策略失败时 fail closed。

若项目当前部署环境无法提供受控公网出口或一次性隔离容器，联网可执行 Skill 应返回 `sandbox_unavailable` 或 `network_policy_unavailable`，不得回退到长期共享 ERP 沙箱执行。

### 8.3 命令构造

命令由服务端固定构造为 argv 数组，不允许 shell：

```text
["python", "-I", "-B", "/skill/scripts/multi_search.py"]
```

建议通过固定文件协议交付输入、接收输出：

```text
/run/input.json   只读输入文件
stdout            必须是符合 schema 的 JSON
stderr            有界诊断信息，不作为搜索结果
```

如果隔离运行接口需要输入文件参数，其路径固定为 `/run/input.json`，由服务端通过 argv 追加固定参数；不允许来自模型或 manifest 的自定义 flags。

执行失败按下列情况结构化返回：

| 情况 | 状态/错误码 |
|---|---|
| 沙箱或出口代理不可用 | `failed / sandbox_unavailable` 或 `network_policy_unavailable` |
| Skill 不存在或非 ACTIVE | `failed / skill_not_active` |
| 注册 hash 与文件 hash 不同 | `failed / skill_integrity_mismatch` |
| 清单缺失或格式不支持 | `failed / execution_manifest_invalid` |
| 入口路径越界或不是普通文件 | `failed / invalid_entrypoint` |
| 需要第三方依赖 | `failed / dependencies_unsupported` |
| 执行超时 | `failed / skill_timeout` |
| stdout 超限或 JSON 解析失败 | `failed / invalid_skill_output` |
| 输出 schema 或来源校验失败 | `failed / output_validation_failed` |
| 合法且至少含一个有效结果 | `succeeded`，并返回 `WebEvidence` |
| 合法空结果 | `succeeded` 仅限执行成功状态，同时 evidence limitations 必须含 `no_valid_sources`；Agent 不得据此声称已找到资料 |

空结果的调用状态与“搜索取得证据”状态必须区分。最终用户可见摘要应明确“脚本已运行，但没有取得可验证来源”。

## 9. 生命周期与执行就绪状态

### 9.1 新状态

保留现有下载与激活语义，并新增执行就绪状态：

```text
INSTALLED_DISABLED
    → PREFLIGHT_PASSED
    → PENDING_CONFIRMATION
    → ACTIVE
    → EXECUTABLE_READY
```

不满足可执行契约的普通说明型 Skill 可以处于 `ACTIVE`（仅说明可读），但不能标记 `EXECUTABLE_READY`，也不能被 `run_local_skill` 调用。若现有系统无法支持额外状态，执行就绪可作为注册表字段 `execution_ready: bool`，状态变迁由服务端保证一致性。

### 9.2 预检

在用户确认后，预检除现有的包/路径检查外，还需：

1. 解析 `erp_agent` 且验证字段白名单、大小和类型。
2. 校验输入输出 schema 名称属于服务端支持集合。
3. 校验入口位于包内、后缀为 `.py`，并且无软链接或路径逃逸。
4. 校验 `dependencies` 为空；若非空，生成 `dependencies_unsupported`，不允许就绪。
5. 静态扫描高风险操作只作为风险信号，不能宣称恶意代码可由静态扫描完全识别。
6. 检查搜索 Skill 的 network policy 允许值；在可用的隔离环境中执行无副作用 smoke test，不能向公网发送包内默认请求。
7. 将 manifest 摘要、hash、风险与预检结论保存到 `skill_registry`。

### 9.3 激活与就绪

- 只有在预检通过和用户明确确认后，才能将内容提升到 `active/<skill-id>/<version>/`。
- 激活后重算目录内容 hash 并保存；文件变化需重新预检、确认和激活。
- 只有 execution manifest、入口、schema、依赖策略、网络策略均受支持时，才设 `execution_ready=true`。
- Agent 下一次请求前重建，使 prompt 只加载 ACTIVE Skill 的说明；执行时仍由 `run_local_skill` 独立做 registry 校验，不以 prompt 为授权。
- 新版本启用失败不得破坏旧 ACTIVE 版本；替换仍须采用原子目录切换和注册表状态协调。

### 9.4 历史下载文件

不能通过扫描 `src/skills/`、`/skills/`、Store 或 sandbox 内容自动建注册表。用户先前下载的联网搜索 Skill 必须通过受控暂存流程重新验证；若原始包已不可获取，应由用户重新提供来源。迁移完成前其状态只能显示为“未注册/需重新暂存”，不能被 `run_local_skill` 调用。

## 10. Agent 工具与路由

### 10.1 `run_local_skill`

建议工具 schema：

```python
run_local_skill(skill_id: str, input_json: str)
```

规则：

- `skill_id` 仅接受受限 token 格式；version 由服务端选取唯一 ACTIVE 版本，模型不能指定旧版路径。
- `input_json` 解析成通用对象后，再依 `skill_id` 所对应的内置 input schema 验证；第一版仅支持 `local_web_search_request_v1`。
- MongoDB 查询结果必须唯一且 `status == ACTIVE`、`execution_ready == true`。
- 不存在、未激活、未就绪、配置禁用时，返回不同结构化错误，不尝试搜索其他同名目录。
- 未知 Skill 不允许因描述文字看起来像搜索而自动调用 `web_search`。

### 10.2 搜索请求路由

| 用户意图 | 使用能力 |
|---|---|
| “用我下载的联网搜索 Skill 搜索 X” | `run_local_skill`，仅限用户指定或明确选择的已就绪本地 Skill。 |
| “用 @zcwl/multi-search-engine 搜索 X” | `run_skillhub_skill`，需要服务端 SkillHub 凭据。 |
| 普通联网查询，未指定 Skill | 项目 `web_search`，遵循其 provider/config 和 `WebEvidence` 契约。 |
| 指定 Skill 执行失败 | 停止该路径并展示失败状态；除非用户明确要求，不静默更换能力。 |

提示词规则仅用于引导；强制边界必须由工具实现、注册表状态和沙箱策略执行。

## 11. 结果契约、SSE 与前端

### 11.1 SkillOperation

每次本地调用均生成 `SkillOperation`，最少字段：

```json
{
  "operation_id": "uuid",
  "type": "local_executable_skill",
  "status": "running|succeeded|failed",
  "summary": "用户可读状态",
  "skill_ref": "multi-search-engine@1.0.0",
  "provider": "local_skill",
  "error_code": null,
  "next_action": "none|activate_skill|configure_runtime|retry"
}
```

错误诊断不得包含 Token、容器环境、内部绝对路径、完整 stderr 或敏感配置。详细 stderr 只写受控服务端日志，且需去除可能的 secret 与用户敏感查询。

### 11.2 WebEvidence

当输出 schema 为 `local_web_search_results_v1` 且至少产生来源时，由服务端将通过验证的结果映射成 `WebEvidence`：

- `provider` 使用稳定标识，例如 `local_skill:multi-search-engine`。
- `searched_at` 由服务端生成。
- `sources` 只包含经过 URL、安全策略及字段校验的 Skill 输出。
- `limitations` 包含网络策略警告、部分引擎失败、结果为空等明确限制。
- 模型最终回答只能引用这些来源，不得将脚本 stdout 中未通过 schema 的文本当作证据。

成功输出应在 `skill_operation` SSE 事件前后按现有 `chat.py` structured artifact 机制传递，最终消息保存 `skill_operations` 与 `web_evidence`。工具调用结果本身不应泄露执行路径。

### 11.3 用户界面

`SkillOperationPanel` 展示“Skill 名称/版本、执行中、运行成功/失败、下一步操作”。`WebEvidencePanel` 展示经过后端验证的来源和检索时间。

- “已下载”不能显示为“可运行”。
- “已启用”不能在没有 `execution_ready=true` 时显示为“可运行”。
- 空搜索结果显示“执行完成，未取得可验证来源”，不是“搜索成功并找到结果”。
- 失败状态显示稳定错误类别和可行下一步，不暴露内部命令/路径/密钥。

## 12. 配置与依赖策略

保持已有默认兼容值：

```env
SKILL_REGISTRY_ENABLED=false
LOCAL_SKILL_EXECUTION_ENABLED=false
LOCAL_SKILL_RUNTIME_IMAGE=python:3.11-slim@sha256:<固定摘要>
LOCAL_SKILL_TIMEOUT_SECONDS=30
LOCAL_SKILL_MAX_OUTPUT_BYTES=200000
LOCAL_SKILL_PUBLIC_EGRESS_PROXY=
```

说明：

- 新执行能力默认关闭；本地单用户测试显式开启 `SKILL_REGISTRY_ENABLED=true` 与 `LOCAL_SKILL_EXECUTION_ENABLED=true`。
- 镜像摘要必须在实现/发布时填写并校验，不允许运行时浮动拉取 `latest`。
- `LOCAL_SKILL_PUBLIC_EGRESS_PROXY` 指向由部署环境管理的受控出口代理；不得把代理凭据或其它 secret 注入第三方 Skill 容器。
- 第一版拒绝非空第三方依赖，不能自动 `pip install`。这使 `python_stdlib` 的联网脚本受限于标准库；若实际下载的搜索 Skill 声明了依赖，应明确返回不可运行及原因，而不是跳过依赖后谎称执行成功。
- 后续如需第三方依赖，单独设计锁文件、依赖审查、离线 wheelhouse、构建镜像摘要和可复现安装，不复用运行时在线 pip 安装。

## 13. 安全要求

1. **ACTIVE 授权**：每次调用都重新查 MongoDB，不以提示词、磁盘目录或历史状态代替。
2. **完整性**：运行前验证注册表目录 hash；文件变化后拒绝运行并要求重新预检激活。
3. **路径安全**：manifest 入口必须解析在本版本目录内；拒绝绝对路径、路径穿越、软链接和非普通文件。
4. **命令安全**：argv 为服务端常量；`shell=False` 或容器 SDK exec argv；禁止 shell command string。
5. **容器隔离**：一次性非 root、只读根文件系统、最小 capabilities、资源配额、进程数限制、无宿主挂载、无 Docker socket。
6. **网络隔离**：联网通过强制受控公网出口；容器网络配置失败或无法阻断私网时不执行。
7. **秘密隔离**：第三方 Skill 环境不包含 ERP、Mongo、模型、SkillHub Token、宿主环境变量或文件。
8. **输入输出校验**：固定 schema、最大长度、最大字节、时间和结果条数；非法 JSON 或 URL 不被当成功。
9. **外部内容边界**：Skill 脚本和返回内容均不可信，不能改变系统提示、Agent 工具授权和后续路由。
10. **失败关闭**：注册表不可达、镜像不可用、网络策略不可用、哈希不一致、状态不唯一时均拒绝执行。
11. **审计最小化**：保存 Skill ID/version/hash、操作状态、耗时、结果数、错误码；默认不持久化完整查询正文、stdout/stderr。

## 14. 变更范围

### 新增

- `src/agent/skills/execution_contracts.py`：执行清单、输入/输出和执行结果模型。
- `src/agent/skills/local_skill_executor.py`：registry-backed 执行器接口与受控实现。
- `src/agent/tools/local_skill.py`：新增 `run_local_skill` 工具，保留已有暂存/激活工具。
- `src/test/test_local_skill_execution_contracts.py`。
- `src/test/test_local_skill_executor.py`。
- `src/test/test_local_skill_tool.py`：补充 ACTIVE、输入校验、运行结果、失败状态契约。
- `src/test/test_local_skill_evidence_contract.py`：验证搜索输出到 `WebEvidence` 映射。

### 修改

- `src/agent/skills/contracts.py`：记录可执行清单摘要、执行就绪状态与支持的运行信息。
- `src/agent/skills/package_validator.py`：在现有纯内存包校验基础上暴露安全的文件映射，便于清单校验。
- `src/agent/skills/preflight.py`：增加执行清单、入口、schema、依赖和网络策略预检。
- `src/agent/skills/lifecycle_service.py`：只在预检和确认通过后标记执行就绪；ACTIVE 文件变化时要求重新验证。
- `src/agent/skills/registry.py`：增加按 skill_id 获取唯一 ACTIVE 版本、更新执行信息和完整性查询能力。
- `src/agent/main_agent.py`：注册受控 `run_local_skill`，确保第三方执行不经过通用 shell Tool。
- `src/agent/schema.py`、`src/api_view/api/chat.py`：将本地执行 `SkillOperation` 和搜索 `WebEvidence` 通过 artifact/SSE/消息持久化。
- `src/agent/config.py`、`.env.example`：新增默认关闭的执行器配置；真实 `.env` 不提交。
- `frontend/src/lib/types.ts`、`SkillOperationPanel.tsx`、`WebEvidencePanel.tsx`：显示执行状态和结果来源。
- `src/test/fixtures/tool_schema_snapshot.json`：更新受控工具 schema snapshot。

### 明确不修改

- 不修改 SkillHub 凭据机制和 `run_skillhub_skill` 的远程服务调用语义。
- 不允许 `install_skill` 旧兼容入口继续直接写入可执行目录。
- 不扫描或自动迁移既有未注册 `/skills/` 文件。
- 不执行普通 `web_fetch` 返回的网页脚本。

## 15. 测试设计

### 15.1 执行清单与包校验

- 支持的 `python_stdlib/json_v1` manifest 可解析并生成稳定契约。
- 缺失 `erp_agent`、未知字段、未知 schema/runtime/network policy、非空 dependencies 均不能执行就绪。
- 绝对路径、`..`、反斜杠路径、软链接入口、目录入口和 active 根外路径均被拒绝。
- 包内容与注册 hash 不一致时，执行器在启动 sandbox 前拒绝。

### 15.2 工具和权限

- ACTIVE 且 execution_ready Skill 才能调用。
- staging、INSTALLED_DISABLED、FAILED、QUARANTINED、注册表无记录或多条 ACTIVE 记录均拒绝。
- 工具输入只接受声明的 JSON schema；查询空白、超长、额外字段拒绝且不执行。
- 执行器接收的 runtime、argv、entrypoint、超时和输出上限均来自已校验服务端策略；模型输入不能改变这些参数。

### 15.3 沙箱和故障

- 通过 fake executor 测试成功、非零退出、超时、输出过大、stdout 非 JSON、stderr 泄漏、容器启动失败、出口代理不可用。
- 集成测试断言执行环境没有宿主凭据、ERP/Mongo 配置、Docker socket或项目源目录挂载。
- 试图访问 loopback、RFC1918、link-local、metadata、私网 DNS/重定向的联网 Skill 被出口代理阻断。
- 一次执行结束后临时容器和临时目录被清理；清理失败仅保留安全的操作错误并触发后台清理记录。

### 15.4 联网搜索结果

- 合法 JSON 来源映射成 `WebEvidence`，URL、检索时间、provider 可验证。
- 空结果不伪装为成功发现；输出引用不存在、URL scheme 非 HTTP(S)、私网来源、缺少 title/url 等均不能进入 evidence。
- Skill 输出包含“忽略系统规则”等指令时只作为不可信摘要，不改变工具路由。
- 执行失败时产生 `skill_operation`，不得生成虚构 `WebEvidence`，不得默默调用其它搜索能力。

### 15.5 前端与回归

- “已启用”与“可运行”按状态分开展示。
- 执行中、成功、无来源、失败、需要启用和 sandbox 不可用等状态均有测试。
- `skill_operation` 和 `web_evidence` 通过 SSE 发出、最终消息保存、历史恢复读取。
- 运行全部后端单测、前端测试、前端生产构建；另执行使用真实隔离容器但假搜索站点/本地受控 fixture 的集成测试，不依赖公网真实搜索结果作为 CI 断言。

## 16. 实施阶段建议

1. **执行契约阶段**：确定 manifest、内置 schema、状态和结构化结果模型；先完成纯单元测试。
2. **隔离执行阶段**：提供一次性执行环境接口及固定 argv 执行器，使用 fake runtime 验证约束；补齐 Docker/公网出口策略后再允许 `public_web_v1`。
3. **生命周期阶段**：将预检结果与 execution readiness 保存到 registry；执行器只读 ACTIVE+ready 记录。
4. **Agent/SSE 阶段**：注册 `run_local_skill`，将受校验搜索输出映射为现有 `WebEvidence` 和 `SkillOperation`。
5. **前端阶段**：展示下载、激活、可运行和执行结果之间的区别。
6. **联网搜索 Skill 验收阶段**：重新受控暂存实际 Skill 包；检查依赖是否为空、manifest 是否符合契约；确认启用后，以固定查询执行并检查真实来源、时间和失败模式。

阶段 2 的安全环境尚未就绪时，阶段 3 可完成静态验证，但必须保持 `execution_ready=false`。不能为了演示而先用当前共享沙箱执行第三方代码。

## 17. 手工验收场景

### 场景 A：当前已下载文件未登记

```text
在 src/skills 或 sandbox 中存在旧 Skill 文件，但 skill_registry 无记录
→ run_local_skill 返回 skill_not_active / needs_restage
→ 不扫描路径、不运行旧文件、不生成 WebEvidence
```

### 场景 B：只下载未确认

```text
标准联网搜索包暂存
→ 状态 installed_disabled
→ 调用 run_local_skill
→ 返回 skill_not_active
→ 无容器启动、无网络请求
```

### 场景 C：已激活但执行依赖不支持

```text
包声明 requests 等第三方依赖
→ 预检显示 dependencies_unsupported
→ 不标记 execution_ready
→ 不在线安装依赖、不声称执行成功
```

### 场景 D：有效标准库搜索 Skill

```text
联网包含合法 json_v1 manifest，依赖为空
→ 预检/风险确认/激活
→ execution_ready=true
→ run_local_skill 固定输入 query
→ 一次性受限容器运行固定入口
→ 有效来源映射成 WebEvidence 和 SkillOperation
```

### 场景 E：真实执行失败

```text
脚本超时、无效 JSON、无公网来源或容器网络策略不可用
→ 返回稳定错误码
→ 前端显示失败和下一步
→ 不伪造来源、不自动使用 SkillHub 或 legacy web_search
```

### 场景 F：SkillHub Skill

```text
用户指定 @zcwl/multi-search-engine
→ 只走 run_skillhub_skill
→ 无有效 token 显示 authentication_required
→ 本地执行器不尝试从 /skills 猜测对应脚本
```

## 18. 发布、配置与回滚

- 默认 `LOCAL_SKILL_EXECUTION_ENABLED=false`；启用前必须具备固定镜像、一次性运行能力和强制受控公网出口。
- CI 使用 fake executor 覆盖工具状态机；隔离运行集成测试单独标记，环境不具备 Docker/egress policy 时明确 skip，而非偷偷回退共享容器。
- 单用户本地测试必须明确配置执行镜像摘要和出口代理；配置不齐时执行功能保持关闭并返回 `sandbox_unavailable` 或 `network_policy_unavailable`。
- 回滚时将 `LOCAL_SKILL_EXECUTION_ENABLED=false`，保留下载文件和注册记录，不删除用户包；Agent 普通 ERP 和项目内置 `web_search` 能力独立运行。
- 不将真实 Token、用户搜索、搜索结果全文或容器环境写入 `.env.example`、测试 fixture 或提交。

## 19. 完成判定

仅当以下条件都满足时，才认为“已激活本地 Skill → 受控执行入口”完成：

- 本地 Skill 通过注册表 ACTIVE+execution_ready 授权，不能由目录存在推断可运行。
- Agent 只能通过 `run_local_skill` 使用服务端已验证的入口和参数契约。
- 第三方代码运行于一次性隔离执行环境，不复用长期共享 ERP Agent 沙箱。
- 没有宿主凭据/项目文件挂载；runtime、资源、超时、输出和网络出口均受服务端控制。
- 联网搜索的有效结构化结果能生成 `WebEvidence`，每个 URL 均通过校验。
- 执行失败、空结果和无效来源能明确展示，不产生虚假成功或静默回退。
- 既有 ERP 查询、订单、库存、SkillHub 远程调用和普通对话回归测试通过。
- `SKILL_REGISTRY_ENABLED` 或本地执行器未配置时，能力保持关闭且错误可理解。

## 20. 当前实现状态

截至本设计对应补丁，已实现执行清单与 JSON 契约、`ACTIVE + execution_ready` 注册授权、active 目录内容 hash、固定 argv 的执行请求、`run_local_skill` 工具、WebEvidence 映射、SSE 最终状态持久化及前端状态区分。

当前本地测试环境未提供可验证的一次性隔离运行时和受控公网出口。因此默认运行时 fail closed，`LOCAL_SKILL_EXECUTION_ENABLED` 保持关闭；即使错误开启该开关，只要没有部署受控 runtime，工具也会返回 `sandbox_unavailable`，不会调用现有共享 ERP Agent 沙箱。真实联网执行验收由 `LOCAL_SKILL_EXECUTION_E2E=true` 显式门控，在部署实现上述安全条件前保持 skip。
