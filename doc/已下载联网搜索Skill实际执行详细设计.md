# 已下载联网搜索 Skill 实际执行详细设计

## 1. 目标与范围

本设计解决一个实际问题：让用户已经下载、确认并启用的**本地联网搜索 Skill**，通过专用隔离运行时和受控公网出口被 Agent 调用，并返回可验证搜索结果。代码侧调用链已实现；是否可在某个部署中真实调用，仍取决于该部署是否完成 Docker/proxy 前置配置与本节定义的真实验收。

目标闭环：

```text
下载标准 Skill 包
  -> 静态校验与用户确认
  -> ACTIVE + execution_ready 注册
  -> Agent 调用 run_local_skill
  -> 专用一次性隔离运行时执行固定入口
  -> 受控公网出口访问搜索站点
  -> 校验 JSON 搜索结果与来源 URL
  -> 返回 SkillOperation + WebEvidence
```

本期只支持以下协议：

- `runtime: python_stdlib`
- `protocol: json_v1`
- `input_schema: local_web_search_request_v1`
- `output_schema: local_web_search_results_v1`
- `network_policy: public_web_v1`
- `dependencies: []`

本期不支持 Node.js、浏览器自动化、任意 shell、系统二进制、第三方 Python 依赖和泛化插件运行平台。这些能力不能通过放宽现有搜索 Skill 权限来实现，应另行设计。

工作目录固定为：

```text
E:\CODE\Harness\ERP-AGENT-local-test-erp
```

## 2. 当前基础与缺口

已经具备的能力：

- Skill 包可下载到 `src/skills/staging/`，并经基础归档、路径与 `SKILL.md` 校验。
- 注册表记录 Skill ID、版本、状态、active 文件 hash、执行 manifest 和 `execution_ready`。
- `run_local_skill(skill_id, input_json)` 只接受业务 JSON，且不接受命令、入口路径、解释器或环境变量。
- `LocalSkillExecutor` 已校验 ACTIVE 状态、入口约束、active 目录 hash、固定镜像 digest、固定 argv 和结果 JSON。
- `DockerIsolatedSkillRuntime` 已实现一次性容器、只读挂载、非 root/资源限制、受限 stdout/stderr 和清理；不会拉取镜像，也不复用共享 sandbox。
- `SkillEgressProxy` 已实现 `public_web_v1` 的域名、端口、DNS/IP、CONNECT、HTTP 和重定向目标检查；Docker 镜像构建上下文仅包含 proxy 所需文件。
- `LocalSkillRuntimeHealth` 已检查 Docker、预加载固定镜像、internal/private 与 uplink 网络、proxy 双网卡状态，并从 private 网络内运行固定健康探针。
- `run_local_skill` 已在配置有效时延迟装配 Docker runtime，并在实际执行前完成健康检查；失败保持结构化错误且不回退到共享 sandbox、SkillHub 或普通 `web_search`。
- 搜索结果可经过 `FetchPolicy` 校验后转换为 `WebEvidence`，SSE 和前端已能展示运行状态。

已完成的真实运行时验收：

1. 本工作区已预加载 digest 固定的 runtime/proxy 镜像，并以显式 `LOCAL_SKILL_DOCKER_E2E=true` 完成真实 Docker egress 验收。
2. 验收 fixture 通过一次性 private/uplink 双网络和受控 proxy 访问 `https://example.com/`；网络阻断、路径隔离、proxy 限制与临时资源清理均已实际通过。

尚未完成的应用闭环与运维项：

1. 尚未用一个实际下载、激活的搜索 Skill 完成单用户人工闭环并保存脱敏结果。
2. proxy 的安全审计日志持久化与部署侧监控不在 Tasks 1–5 的已实现范围内；不得把单元测试日志当作生产审计记录。

共享 `erp-sandbox` 仍是长期 Agent 容器，接受 shell 字符串并可能同步项目目录，明确禁止复用来执行第三方 Skill。

## 3. 设计结论

采用：**专用短生命周期 Docker 运行时 + 强制受控 egress proxy + 固定标准库 Python 镜像**。

不采用：

- Agent 或 Skill 自行拼接 `python` / `bash` 命令。
- 调用 `CustomOpenSandbox.execute(command: str)`。
- 启动共享 `erp-sandbox` 后通过 `exec_run` 执行包内脚本。
- 只靠 `HTTP_PROXY` 环境变量限制网络。
- 缺少隔离运行时或公网出口时退回 `web_search`、SkillHub 或宿主 Python。

原因是前四种路径都无法保证第三方代码看不到项目文件、ERP/Mongo 凭据和 Docker socket，也无法阻断其直接发起内网连接。

## 4. 总体架构

```text
Agent
  |
  | run_local_skill(skill_id, {"query": "..."})
  v
Local Skill Tool
  |-- registry.get_active_executable()
  |-- manifest / input 校验
  v
LocalSkillExecutor
  |-- active 文件 hash、入口路径、镜像 digest 二次校验
  |-- 创建单次运行请求（固定 argv、资源、网络策略）
  v
DockerIsolatedSkillRuntime
  |-- 启动一次性 skill-run-<uuid> 容器
  |-- 只读挂载 ACTIVE Skill 与输入文件
  |-- 加入只可到 egress proxy 的内部网络
  v
Egress Proxy
  |-- 对每一个 CONNECT / HTTP 请求校验域名、DNS、IP、端口、重定向
  v
Public Web
  |
  v
stdout JSON -> LocalSkillExecutor -> WebEvidence -> SSE / Mongo / 前端
```

模型只负责传入搜索关键词。容器镜像、入口脚本、目录、超时、网络、资源限制、代理地址和容器参数都由服务端决定。

## 5. 专用 Docker 运行时

### 5.1 已实现组件

`DockerIsolatedSkillRuntime` 已实现现有 `IsolatedSkillRuntime` 接口。它只能处理 `IsolatedRuntimeRequest`，不能接收 shell 字符串或任意 Docker 参数。

当前职责如下：

| 组件 | 责任 |
| --- | --- |
| `LocalSkillExecutor` | 授权、完整性校验、固定 argv、输入/输出协议校验 |
| `DockerIsolatedSkillRuntime` | 创建和销毁单次容器，强制 Docker 安全参数 |
| `SkillEgressProxy` | 唯一公网出口；逐连接执行域名、DNS、IP 与端口策略 |
| `LocalSkillRuntimeHealth` | 检查 Docker、固定镜像、内部网络和 proxy 是否就绪 |

`_local_skill_executor()` 只在总开关开启且 Docker runtime 配置通过严格校验时延迟注入 `DockerIsolatedSkillRuntime`；它不会在工具构造阶段创建健康容器。`LocalSkillExecutor.run()` 在第三方 Skill 容器创建前调用 runtime health，失败时返回 `sandbox_unavailable` 或 `network_policy_unavailable`。配置关闭或无效时使用不可用 runtime，并保持 fail closed。

### 5.2 固定容器配置

每次调用创建一个容器，结束后立即删除。下列参数不可由 Agent、Skill manifest 或用户输入覆盖：

```text
image                 LOCAL_SKILL_RUNTIME_IMAGE（必须固定 sha256 digest）
proxy image           LOCAL_SKILL_EGRESS_PROXY_IMAGE（必须固定 sha256 digest）
command               ["python", "-I", "-B", "/skill/<entrypoint>"]
user                  65532:65532（非 root）
read_only             true
cap_drop              ["ALL"]
security_opt          ["no-new-privileges:true"]
pids_limit            64
memory                256 MiB
cpu                   0.5 CPU
timeout               min(manifest, server config)，范围 1..60 秒
stdout / stderr       各自受服务端字节上限限制
生命周期清理          finally 中按唯一容器名兜底 remove
```

挂载策略：

```text
/skill                仅挂载已验证 active/<skill-id>/<version>，只读
/run/input.json       服务端创建的单次输入文件，只读
/tmp                  容器 tmpfs，大小 16 MiB，noexec/nosuid/nodev
```

禁止挂载：项目根目录、`src/skills/staging`、用户目录、`.env`、Mongo 数据文件、ERP SQLite、Docker socket、Git 目录、宿主证书目录、现有 Agent sandbox 的任意卷。

容器不接收 DashScope、SkillHub、Mongo、ERP 或用户 Token。运行环境仅提供 Python 标准库和 egress proxy 所需的无敏感地址配置。

### 5.3 输入输出协议

运行时在宿主私有临时目录写入规范化后的输入：

```json
{"query":"轴承"}
```

文件仅以 `/run/input.json` 只读形式暴露给容器。Skill 从固定路径读取，stdout 必须输出唯一 UTF-8 JSON 文档：

```json
{
  "results": [
    {
      "title": "页面标题",
      "url": "https://example.com/page",
      "snippet": "与查询相关的摘要"
    }
  ],
  "warnings": []
}
```

容器退出后，运行时最多读取受限 stdout/stderr；stderr 仅用于服务端受控日志，绝不直接回传给 Agent 或前端。非零退出、超时、输出超过上限、无效 UTF-8 或无效 JSON 都是失败，不生成 `WebEvidence`。

## 6. 受控公网出口

### 6.1 网络拓扑

Skill 容器不连接默认 Docker bridge，也不暴露主机端口。它只加入 Docker `internal=true` 的内部网络 `erp-skill-private`，该网络只允许连接 `skill-egress-proxy`。proxy 同时加入内部网络和单独的上行网络 `erp-skill-egress-uplink`；只有 proxy 可以从上行网络访问公网。

```text
skill-run container
  |  仅允许 TCP 到 proxy:3128
  v
skill-egress-proxy（private + uplink 双网卡）
  |  逐请求校验后转发
  v
Internet
```

必须在 Docker 网络或宿主防火墙层阻断 Skill 容器到其他地址的连接。Skill 容器只能连 `erp-skill-private`，绝不能加入上行网络；仅 proxy 加入 `erp-skill-egress-uplink`。仅设置 `HTTP_PROXY` 和 `HTTPS_PROXY` 不足够，因为恶意脚本可以忽略或清除环境变量后直连。

### 6.2 Proxy 的强制策略

代理必须对每次 HTTP 请求和 HTTPS CONNECT 做以下检查：

- 仅允许 `http` / `https` 和 80 / 443 端口。
- 拒绝 URL 用户名、密码、空域名和 IP 地址字面量。
- 自行解析域名，拒绝 loopback、RFC1918、link-local、multicast、reserved、unspecified、IPv6 ULA/site-local。
- 显式拒绝云 metadata 与本地名称，例如 `localhost`、`*.localhost`、`*.local`、`169.254.169.254`。
- 对 DNS 解析返回的每一个 A/AAAA 地址校验；连接时绑定已验证地址，避免 DNS rebinding。
- 每次重定向目标重新经过同一策略；不能因为首个 URL 合法而信任后续跳转。
- 限制每个请求体、响应头和连接累计流量，并以 idle timeout 阻断无限流式响应。当前实现不按响应 MIME 类型识别可执行文件或归档包，因而不得将该能力写成已实现保证。
- 部署侧后续应记录安全审计摘要（Skill ID、版本、主机名、结果和错误码），且不得记录查询全文、Token 或响应正文；当前 Tasks 1–5 未实现持久化审计日志。

当前项目的 `FetchPolicy` 可以复用 URL、DNS 与 IP 判定逻辑，但不能替代 proxy：它只能验证结果 URL，无法拦截 Skill 运行时的真实网络连接。

### 6.3 Windows 本地测试可行性

本项目在 Windows 上运行时，应使用 Docker Desktop 的 Linux containers。proxy 与 Skill 容器都运行在 Docker 内部网络中，不在宿主公开端口监听；API 服务仍不占用 8000 端口。

如果 Docker Desktop 未启动、Linux containers 不可用、目标镜像不存在、内部网络不存在或 proxy 未通过健康检查，则调用立即返回 `sandbox_unavailable` 或 `network_policy_unavailable`。不尝试降级执行。

## 7. 配置与运行状态

已实现并严格解析以下服务端配置，真实 `.env` 不写入仓库：

```env
LOCAL_SKILL_EXECUTION_ENABLED=false
LOCAL_SKILL_RUNTIME=docker
LOCAL_SKILL_RUNTIME_IMAGE=registry.example/erp-skill-python@sha256:<64-hex>
LOCAL_SKILL_EGRESS_PROXY_IMAGE=registry.example/erp-skill-egress-proxy@sha256:<64-hex>
LOCAL_SKILL_TIMEOUT_SECONDS=30
LOCAL_SKILL_MAX_OUTPUT_BYTES=200000
LOCAL_SKILL_EGRESS_NETWORK=erp-skill-private
LOCAL_SKILL_EGRESS_UPLINK_NETWORK=erp-skill-egress-uplink
LOCAL_SKILL_EGRESS_PROXY_URL=http://skill-egress-proxy:3128
LOCAL_SKILL_PROXY_HEALTH_URL=http://skill-egress-proxy:3128/healthz
```

说明：

- 默认仍为关闭，防止现有 ERP、MCP、网页搜索和对话流程受到影响。
- 镜像必须以 digest 固定；仅写 `python:3.11-slim` 视为不可用。
- `LOCAL_SKILL_RUNTIME` 只接受 `docker` 或 `unavailable`，不接受 Agent 输入。
- proxy URL 是运行时服务配置，不是用户输入和 Skill manifest 字段。

当前健康检查和工具结果区分：

| 条件 | 工具错误码 | 前端含义 |
| --- | --- | --- |
| 总开关关闭 | `local_skill_execution_disabled` | 受控执行未启用 |
| Docker 或固定镜像不可用 | `sandbox_unavailable` | 隔离运行环境未配置 |
| 内部网络 / proxy 不可用 | `network_policy_unavailable` | 受控公网出口未配置 |
| active 文件变更 | `skill_integrity_mismatch` | Skill 完整性校验失败 |
| 超时 | `skill_timeout` | Skill 执行超时 |
| 输出不合规 | `invalid_skill_output` | Skill 返回格式不符合协议 |

## 8. 调用链与状态语义

1. Agent 仅在用户明确要求使用已启用本地 Skill 时调用 `run_local_skill`。
2. 工具验证 `skill_id` 与 JSON 大小，查询唯一的 `ACTIVE + execution_ready` 记录。
3. 执行器重算 active 目录 hash，验证入口仍在包内且为普通 `.py` 文件。
4. runtime 在创建 Skill 容器前检查 Docker、镜像、网络与 proxy health；health probe 是项目固定代码，不执行 Skill 包代码。
5. `run_local_skill` 返回结构化终态 SkillOperation；Agent 工具调用过程由通用工具调用事件显示为 running，当前实现不单独发送同一个 `operation_id` 的 SkillOperation running 更新。
6. 只有 stdout 通过输出 schema、并且每条来源 URL 通过 `FetchPolicy` 后才创建 `WebEvidence`。
7. 空结果属于 `succeeded`，但摘要固定为“执行完成，未取得可验证来源”；不能说“没有网页结果”或伪造来源。
8. 失败不得自动改走 `web_search`、SkillHub 或共享 sandbox；由用户明确选择下一步。

现有 SSE 按 `operation_id` 合并已发出的 SkillOperation 更新，Mongo 历史保存终态；当前本地 Skill 工具发出终态 SkillOperation，运行中的可见状态来自通用工具调用事件。

## 9. 实施状态与任务边界

当前实施状态：

1. **Task 1 已完成：** Docker runtime 配置、digest/network/proxy URL 校验和 `LocalSkillRuntimeHealth` 已实现并有确定性单元测试。
2. **Task 2 已完成：** 项目内 `SkillEgressProxy`、专用 Dockerfile 和域名/DNS/IP/CONNECT/HTTP/重定向策略测试已实现。
3. **Task 3 已完成：** `DockerIsolatedSkillRuntime` 已实现固定 argv、卷、用户、资源限制、超时、输出上限、取消和资源清理，并由 fake Docker client 覆盖。
4. **Task 4 已完成：** `run_local_skill` 已接入配置有效的 Docker runtime；健康失败返回结构化错误且没有共享 sandbox、ERP/MCP、模型或网页搜索回退。
5. **Task 5 已完成：** 标准库 fixture、显式环境门控、临时 private/uplink/proxy 拓扑、受限目标/受控直连绕过/挂载隔离/清理断言已实现；预加载固定 digest 镜像后，真实 Docker/public-network E2E 已通过 7 项测试。
6. **仍需执行：** 以一个实际下载、激活且符合当前受限协议的 Skill 完成单用户人工闭环；常驻部署拓扑和审计监控属于后续运维补丁。

不修改：ERP 测试服务、MCP 端口、共享 Agent sandbox、SkillHub 适配器、普通 `web_search` 的既有行为。

## 10. 测试与验收

### 10.1 单元测试

- Docker 不可用、镜像非 digest、网络策略未声明时，不创建容器。
- argv 始终为服务端固定列表，不含 shell、模型输入或 manifest flags。
- 容器固定为非 root、只读根、只读 Skill、无 Docker socket、无项目卷、有限资源。
- 任意 active 文件篡改、软链接或入口越界，在创建容器前失败。
- 超时、非零退出、超量 stdout、无效 JSON、无效 URL 都返回稳定错误码。

### 10.2 egress 集成测试

显式启用后，在随机命名的专用 Docker 测试网络中启动 Skill 和 proxy。fixture 使用固定 `https://example.com/`，不依赖搜索引擎；proxy 的 uplink 地址与 `/healthz` 作为可达性控制端点。项目固定的短生命周期控制探针先从 uplink 网络访问同一数值 IP/端口并取得 HTTP 200，再由 private Skill 探针证明无法直连；第三方 Skill 容器始终只加入 private 网络：

- 正常目标经 proxy 返回一条可验证来源。
- 访问 `localhost`、私网、metadata、直接 IP 和被重定向到内网的 URL 被 proxy 拒绝。
- 项目固定控制探针从 uplink 侧以 HTTP 200 访问受控端点，而 Skill 探针从 private 网络直连同一数值 IP/端口失败，证明失败来自路由隔离而非 DNS 或目标不可用。
- 容器内无法读取 `/workspace`、宿主用户目录、`.env` 或敏感环境变量。
- 容器结束后不保留容器、临时输入文件或输出文件。

### 10.3 用户验收

以一个符合标准库协议的搜索 Skill 为样本：

```text
下载 -> 暂存 -> 用户确认 -> 启用 -> 新会话明确指定该 Skill 搜索
```

验收通过条件：前端依次显示已启用、正在受控执行、执行成功；最终回复包含真实 `WebEvidence` 来源。Docker/proxy 任一条件移除后，界面显示明确环境错误，且不会返回伪造搜索结果。

## 11. 风险与回滚

最大风险不是代码执行失败，而是将第三方 Skill 错误放入共享环境，导致读取项目文件或访问内网。因此所有环境异常均采取 fail closed。

回滚只需设置：

```env
LOCAL_SKILL_EXECUTION_ENABLED=false
```

这不会删除已下载包、注册记录或历史对话；普通 ERP 查询、SkillHub 服务调用和项目内置 `web_search` 保持原有路径。

## 12. 完成判定

### 12.1 本工作区验收状态（2026-11-10）

- 已实现环境门控的 Docker egress 验收测试与标准库 fixture；默认未设置 `LOCAL_SKILL_DOCKER_E2E=true` 时，测试仍以明确理由跳过，不连接 Docker、创建网络或访问真实公网。
- 已在预加载 digest 固定 runtime/proxy 镜像的本机设置 `LOCAL_SKILL_DOCKER_E2E=true`，真实运行临时 Docker private/uplink 双网络、proxy 容器和 `https://example.com/` fixture 请求；`src.test.test_local_skill_execution_e2e` 共 7 项测试通过。
- 该验收已覆盖 proxy 健康、受控出口、受限目标、直连绕过阻断、只读挂载隔离和临时资源清理；不会证明任意第三方下载包均可执行。
- 尚未针对实际下载的搜索 Skill 完成单用户手动验收，不能据此声称“下载的搜索 Skill 已可实际调用”。

以下条件仍是对用户作出完成声明的必要条件：

只有下列条件同时成立，才可以对用户声称“下载的搜索 Skill 可以实际调用”：

- 本地 Docker runtime 已真实部署，并运行一次性隔离容器。
- egress proxy 已通过私网、metadata、DNS rebinding 和重定向绕过测试，并以固定 digest 进行身份验证；私有网络除 proxy 外不存在其他 peer。
- 标准库 fixture Skill 能通过 `/run/input.json` 运行并返回经验证来源。
- active hash、入口限制、资源限制和容器清理均有自动化测试。
- Docker/proxy 缺失时功能安全关闭，没有共享 sandbox 或普通搜索回退。
- 已针对一个实际下载的搜索 Skill 进行单用户手动验收并保存不含敏感信息的结果。
