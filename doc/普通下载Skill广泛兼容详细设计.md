# 普通下载 Skill 广泛兼容详细设计

## 1. 文档目的

本文设计 ERP-AGENT 在本地单用户测试环境中扩大普通下载 Skill 兼容范围的方案。目标不是把任意下载脚本变成可执行程序，而是参考 DeepSeek Harness 对“Skill 指令”和“可运行插件”分层的做法，建立可解释、可扩展、可回归的能力 Profile。

工作目录固定为：

```text
E:\CODE\Harness\ERP-AGENT-local-test-erp
```

本文只定义设计，不代表代码已经实现，也不代表任意公开 Skill 已经通过真实验收。

## 2. 现状与问题

当前项目已经具备下载、暂存、静态预检、用户确认、启用、`ACTIVE + execution_ready` 授权、受控 Docker、私网出口、输入输出 schema、来源 URL 校验、SSE 状态和 MongoDB 历史回写。

当前限制是：只有包含项目自有 `erp_agent` 执行清单、Python 标准库和固定 JSON 协议的包才能进入执行路径；没有执行清单的普通 `SKILL.md` 只能显示为不可执行，不能作为模型指令按需加载；带第三方依赖的公开 Skill 会被拒绝。

因此本设计解决的是能力分层和受控扩展，不是简单删除 `dependencies_unsupported` 检查。

## 3. 目标与非目标

### 3.1 目标

1. 下载的普通 Skill 至少可以安全地作为指令资料被发现、启用和按需加载。
2. 通过明确 Profile 判断一个包是“仅指令”“可受控执行”还是“拒绝”。
3. 首期先实现 `instruction_only_v1`；随后再新增 `python_locked_deps_json_v1`，覆盖带精确锁定依赖的 Python CLI。
4. 依赖只在构建阶段解析和安装，执行阶段不联网安装，不使用宿主 Python 环境。
5. 所有 Profile 都复用现有用户确认、哈希、容器隔离、受控网络、输入输出限制和清理逻辑。
6. 为每个 Profile 保存来源、版本、包哈希、依赖摘要、风险、预检结论和真实验收证据。
7. 明确下载、加载、执行是三个不同状态，任何未知 Profile 不得进入执行队列。

### 3.2 非目标

- 不支持下载后自动运行任意 `install.sh`、PowerShell、批处理或 shell 命令。
- 不允许 Skill 自行决定 Docker 参数、解释器、代理、挂载、凭据或网络 allowlist。
- 不在执行容器中执行 `pip install`、`npm install` 或其他动态安装。
- 首期 `python_locked_deps_json_v1` 只支持免密钥 Skill；服务端凭据绑定和注入另行设计。
- 不执行包内 `setup.py`、`pyproject` 构建脚本、`postinstall`、`install.sh` 或其他任意构建脚本。
- 不把静态扫描结果描述为恶意代码检测或安全认证。
- 不在本阶段实现 Node、浏览器自动化、长期服务和任意 MCP 的完整兼容；这些属于后续 Profile。
- 不修改 ERP 供应商、零部件、库存、订单、MCP 业务契约和普通聊天路径。

### 3.3 分阶段交付边界

本设计不把“广泛兼容”解释为任意公开 Skill 都能直接执行。首期交付分为两段：

1. **指令层：** `instruction_only_v1` 下载、启用、按需加载和资源读取；包内脚本不执行。
2. **执行层：** `python_locked_deps_json_v1` 的锁定依赖构建和受控 Docker 执行；首期仅支持免密钥、固定 JSON 协议的样本。

公开 Skill 要执行自己的 CLI、浏览器、Node、Shell 或长期服务时，必须提供经过审核的 ERP-AGENT 适配器，不能因为包存在 `SKILL.md` 就直接运行。

### 3.4 能力边界、交付结果与后续演进

本节明确“当前已有能力”“本文实现完成后可用的能力”和“仍需后续 Profile 才能支持的能力”。“可使用”必须区分为可作为 Agent 指令加载与可运行第三方代码，两者不是同一件事。

| Skill 类型 | 当前基线 | 本文实现完成后 | 使用方式与边界 |
| --- | --- | --- | --- |
| 只有 `SKILL.md` 的说明、流程、写作、分析类 Skill | 只能下载/暂存，不能供 Agent 按需使用 | 可使用 | 以 `instruction_only_v1` 启用并按需加载正文和受控资源；绝不执行包内脚本。 |
| Python 标准库、固定 JSON 输入输出、项目受控执行清单 | 可执行 | 继续可执行 | 使用既有 `python_stdlib_json_v1`；固定入口、argv、网络与容器限制不变。 |
| Python CLI，依赖精确锁定且免密钥 | 不可执行 | 可执行 | 使用 `python_locked_deps_json_v1`；须通过固定构建器、依赖 hash、镜像 digest 和真实 Docker 验收。 |
| 有公开价值但不符合现有执行清单的固定版本包 | 不可执行 | 可在有适配器时执行 | 适配器精确绑定包 hash/版本，不能扩大原包权限；没有适配器时最多作为指令加载。 |
| Python 依赖未锁定、动态安装或包内构建脚本 | 不可执行 | 仍不可执行 | 拒绝进入执行路径；不能为了提高兼容率关闭 hash、构建或镜像校验。 |
| Node/npm CLI、浏览器自动化、任意 Shell/PowerShell | 不可执行 | 仍不可执行 | 需要各自独立的运行时 Profile；`install.sh`、`npm install` 和任意命令不属于本文支持范围。 |
| MCP stdio、远程 HTTP 服务、长期后台服务 | 不可执行 | 仍不可执行 | 需要受控连接器 Profile、生命周期治理和单独的凭据/网络模型。 |
| 需要用户或服务端 API Key 的第三方 Skill | 不可执行 | 首期仍不可执行 | 凭据绑定、最小权限、注入和审计必须独立设计，不能用宿主环境变量临时绕过。 |

因此，本文完成后的实际效果是：**大部分说明型公开 Skill 能下载后安全使用；一部分结构规范、可审计的 Python Skill 能受控执行；不承诺任何公开 Skill 都能直接运行。**

要逐步接近“普遍下载后可用”，应采用下面的 Profile 路线，而不是扩大任意脚本权限：

1. 先完成 `instruction_only_v1`，覆盖数量最多、风险最低的说明型 Skill，并沉淀真实公开样本库。
2. 完成 `python_locked_deps_json_v1`，只处理免密钥、固定 JSON 协议、依赖可锁定的 Python CLI；通过适配器覆盖少数高价值的不规则包。
3. 基于真实样本需求新增 `credential_bound_v1`：凭据必须由服务端按 Skill/域名/用途最小化绑定、短生命周期注入并生成脱敏审计，不能让包读取 `.env` 或宿主环境。
4. 再独立设计 `node_locked_deps_json_v1`：固定 Node 基础镜像、锁文件完整性、离线/受控构建、默认拒绝 `postinstall`，并使用同等 Docker 隔离。
5. 对浏览器自动化、MCP stdio、远程 HTTP 和长期服务分别采用独立 Profile 与适配器；每种 Profile 都定义网络、文件、凭据、进程生命周期、输出协议和真实 E2E。
6. 以公开样本兼容性矩阵驱动投入：优先实现出现频率高、业务价值高且可在不放宽安全边界下支持的类型；不满足硬性约束的 Skill 保留为“仅指令可用”或“明确拒绝”。

成功标准不是 Profile 数量，而是每个新增 Profile 都具备版本/哈希绑定、最小权限、正反样本、真实聊天闭环和可回滚开关。

## 4. 核心概念

### 4.1 三种能力层

```text
普通下载包
    ├─ instruction_only_v1        → 仅加载说明和资源，不运行第三方代码
    ├─ python_stdlib_json_v1      → 现有受控 Python 执行基线
    └─ python_locked_deps_json_v1 → 构建不可变依赖镜像后受控执行
```

未来复杂能力使用独立适配器：

```text
公开 Skill/程序 + ERP-AGENT Adapter
    → mcp_stdio_v1 / remote_http_v1 / 其他经审核 Profile
```

### 4.2 信任边界

`SKILL.md`、来源页、包内脚本、依赖声明和运行输出均是不可信数据。它们不能修改系统提示词或工具授权，不能改变服务端选定的 Profile 和 argv，不能注入宿主环境变量、凭据或路径，不能直接访问 ERP、MongoDB、MCP、Docker socket 或项目目录，也不能将自然语言或脚本输出伪装成系统消息。

服务端是唯一可信的授权方：它根据注册表、Profile、哈希和运行时健康状态决定是否可以执行。

## 5. Profile 定义

### 5.1 `instruction_only_v1`

适用于说明型、流程型、写作型、分析型和资源引用型 Skill。

包可包含：

```text
<skill-id>/
  SKILL.md
  references/       # 可选，只读资料
  assets/           # 可选，只读资源
  scripts/          # 可存在，但不自动执行
```

要求：

- `SKILL.md` frontmatter 至少有合法 `name` 和 `description`；
- 包路径、文件数量、单文件大小和总大小受现有包校验限制；
- 来源 URL、SHA-256、版本和许可证信息写入注册记录；
- `scripts/`、`requirements.txt`、`package.json` 等仅作为风险/兼容摘要；
- 模型通过 `skill` 或等价受控加载器获得 `<skill_content>`；
- 资源只提供相对路径提示，读取仍经过现有文件/网页工具权限；
- 不产生 `execution_ready=true`，不进入 `run_local_skill`。

成功状态是“可加载”，不是“可执行”。

`instruction_only_v1` 的包内容不得同步到共享 `erp-sandbox` 的可执行目录。`SkillsSyncMiddleware` 和用户 Skill 恢复路径只能同步内置 Skill，或同步已经通过执行 Profile 且 `execution_ready=true` 的目录；staging、普通 active 指令包和未注册目录必须排除。

### 5.2 `python_stdlib_json_v1`

保留当前 Profile 作为回归基线：Python 标准库、服务端固定 `.py` 入口和 `python -I -B` argv、`local_web_search_request_v1` 输入、`local_web_search_results_v1` 输出、受控 `public_web_v1` 网络，以及一次性非 root、只读容器、资源/时间/输出限制。

现有项目内 fixture 的真实闭环继续使用该 Profile，不与公开第三方包验收混淆。

### 5.3 `python_locked_deps_json_v1`

首个新增执行 Profile，用于有第三方 Python 依赖但能满足固定协议的 CLI。

推荐包形态：

```text
<skill-id>/
  SKILL.md
  erp_agent.yaml
  skill_entry.py
  requirements.lock
  requirements.hashes       # 或 lockfile 内的 --hash 条目
```

`erp_agent.yaml` 只声明能力和协议，不声明可覆盖服务端的 Docker/命令参数：

```yaml
profile: python_locked_deps_json_v1
protocol: json_v1
entrypoint: skill_entry.py
input_schema: local_web_search_request_v1
output_schema: local_web_search_results_v1
timeout_seconds: 30
network_policy: public_web_v1
dependencies:
  lockfile: requirements.lock
  hashes: required
```

服务端固定 Python 版本、基础镜像 digest、构建器命令、工作目录和 argv、执行容器用户、只读根文件系统、临时目录、CPU、内存、PID 和超时、代理地址、私网网络、凭据名称及其短生命周期注入位置、输入输出 schema 和最大字节数。

依赖流程：

```text
requirements.lock + hashes
  → 服务端离线 wheelhouse + 固定 Dockerfile 构建
  → 构建前校验 wheel 文件名、版本和 SHA-256，Docker 内再次 `--require-hashes`
  → 生成 digest-pinned runtime image
  → 记录 image digest + lockfile hash + package hash
  → 执行时只读取该不可变镜像
```

构建器默认关闭。启用时必须显式配置 `LOCAL_SKILL_LOCKED_DEPS_BUILDER_ENABLED=true`、digest 固定的 `LOCAL_SKILL_LOCKED_DEPS_BASE_IMAGE` 和仅由本机管理员维护的绝对路径 `LOCAL_SKILL_LOCKED_DEPS_WHEELHOUSE`；不读取宿主 Python、pip 缓存或在线 index。构建失败、依赖未锁定、缺少 hash、wheel 哈希或版本不匹配、安装脚本未获固定构建策略允许、包名/版本变化或镜像摘要变化，均不得设置 `execution_ready`。首期固定构建策略不运行包内构建脚本；若未来需要支持脚本，必须单独设计审批模型和验收，不属于本 Profile。

## 6. 下载与识别流程

```text
URL/包来源
  → 来源分类和 HTTP 策略
  → 内存/临时区下载
  → 归档路径、大小、符号链接和唯一 SKILL.md 检查
  → 计算 SHA-256
  → 解析 SKILL.md 与可选 erp_agent.yaml
  → 生成 capability_profile 和风险摘要
  → 保存 STAGED/APPROVAL_PENDING
```

识别规则：

1. 有合法 `SKILL.md`、无受支持执行清单时，默认归类为 `instruction_only_v1`，除非风险或格式检查失败。
2. 声明未知 `profile`、未知协议、未知 runtime、任意命令模板或任意网络字段时，归类为 `unsupported_profile`，不得猜测兼容。
3. 声明 `python_stdlib_json_v1` 或 `python_locked_deps_json_v1` 时，必须由服务端重新解析并校验，不信任包内摘要。
4. 包内 `SKILL.md` 的 YAML 只用于描述和候选能力；最终 Profile、依赖和权限由服务端计算。
5. 历史目录、`/skills/`、sandbox 或 Store 中已有文件不能自动注册；必须重新走来源和暂存流程。
6. 包含脚本或依赖的 `instruction_only_v1` 仍只能加载说明，不能因为静态扫描通过而自动升级为可执行 Profile。

## 7. 预检、确认和启用

### 7.1 预检输出

预检结果增加结构化字段：

```json
{
  "profile": "instruction_only_v1",
  "loadable": true,
  "execution_ready": false,
  "content_sha256": "...",
  "declared_dependencies": [],
  "detected_capabilities": ["instructions", "references"],
  "risks": ["contains_scripts_not_executed"],
  "error_code": null
}
```

预检还必须给出 `load_ready`、`execution_ready`、正文大小和资源文件摘要。建议服务端限制单次加载的 `SKILL.md` 正文不超过 64 KB，目录描述不超过 200 字符；超过正文上限时拒绝加载并返回 `skill_content_too_large`，不得无限截断后当作完整指令。

可执行 Profile 额外保存 lockfile SHA-256、每个依赖的精确版本和 artifact hash、builder/runtime 镜像 digest、服务端选定的网络/资源/输出策略和适配器版本。

### 7.2 用户确认

当前项目的确认入口是聊天工具结果和 `SkillOperationPanel`，不是独立 Skills 管理页面。确认交互必须明确区分“启用为模型指令”和“启用为受控可执行 Skill”，并展示包含脚本但不会执行脚本、是否需要公网/文件/凭据/第三方依赖、当前拒绝项和下一步动作。用户确认不能覆盖服务端硬性拒绝，也不能把 `instruction_only_v1` 强制升级成执行 Profile。

### 7.3 注册状态

建议在现有 `SkillRecord` 增加或规范化：`capability_profile`、`load_ready`、`execution_ready`、`adapter_ref`、`lockfile_hash`、`runtime_image_digest` 和 `license`。

| 状态 | 指令加载 | 代码执行 |
| --- | ---: | ---: |
| `STAGED` / `APPROVAL_PENDING` | 否 | 否 |
| `ACTIVE + load_ready` | 是 | 不一定 |
| `ACTIVE + execution_ready` | 是 | 仅对应 Profile |
| `FAILED` / `QUARANTINED` | 否 | 否 |

## 8. 模型上下文与工具路由

指令型 Skill 通过新增的独立受控加载器进入模型上下文：Skill catalog 只发布名称、版本、Profile 和截断描述，模型按名称请求 `load_local_skill`，服务端再次检查 `ACTIVE + load_ready`、目录 hash 和正文大小，再返回 canonical `<skill_content>` 块和资源基路径。

Skill 正文是第三方数据，不能覆盖系统规则；工具结果不得被解释为新的工具授权；同名 Skill 按服务端唯一 ACTIVE 版本规则解析，不能由模型指定磁盘路径。只有用户已确认启用且显式请求加载的 Skill 正文才允许进入上下文；未启用 Skill 的包内文本不得进入 Prompt。

资源不能通过通用 `read_file`、`glob` 或共享沙箱路径读取。新增 `load_local_skill_resource(skill_id, relative_path)`，只允许读取该 Skill active 目录内的普通文件，拒绝绝对路径、`..`、符号链接、目录和超出大小/类型白名单的资源。

执行型 Skill 仍只能通过 `run_local_skill(skill_id, input_json)`：版本由 registry 选择唯一 ACTIVE 版本，Profile 决定执行器、argv、schema 和网络策略，模型不能传入 shell、解释器、镜像、依赖安装命令或任意环境变量。

## 9. 适配器机制

对于没有原生 `erp_agent` 清单、但确实有价值的公开 Skill，使用“原包 + 适配器”而不是修改原包：

```text
原始包 SHA-256 + 固定版本
  + ERP-AGENT Adapter 版本
  → Profile、入口映射、输入/输出转换、权限声明
```

适配器必须精确绑定原始包版本、commit 或 SHA-256，只允许审核过的入口和字段映射，不能扩大原包声明的网络/文件/凭据权限。适配器记录至少包含 `adapter_id`、`skill_id`、`skill_version`、`package_sha256`、`profile`、`entrypoint`、输入/输出映射和 `adapter_version`。适配器升级需要重新预检、确认和真实验收；适配失败时保留原始包的 `instruction_only_v1` 或拒绝状态，不伪造可执行成功。

## 10. 安全控制

### 10.1 来源与完整性

- HTTP(S) 来源经过现有 SSRF、重定向和大小限制；
- Git 来源固定 commit；归档来源保存 SHA-256；
- 激活后重算 active 目录 hash；内容变化要求重新预检；
- 依赖 artifact 使用锁文件 hash，构建产物使用 digest。

### 10.2 依赖和构建

- 构建阶段与执行阶段分离；
- 执行阶段无包管理器写权限和动态安装能力；
- 首期使用服务端固定 Dockerfile 和 `pip install --require-hashes`，不执行包内构建脚本；构建脚本审批属于后续独立 Profile；
- 不把构建环境的 Token、宿主变量、MongoDB URI 或 ERP 地址带入执行镜像；
- 依赖许可证、来源和体积纳入预检摘要。

首期锁定依赖构建还必须显式配置固定 index/mirror、允许域名和构建缓存策略。`--require-hashes` 只校验产物完整性，不能替代包源和出网策略。

### 10.3 运行隔离

继续使用现有约束：非 root、只读根、最小 capabilities、`no-new-privileges`、资源限制、临时目录、无 Docker socket、无宿主项目和凭据挂载、私网加受控公网代理。`instruction_only_v1` 不启动第三方代码容器；`python_locked_deps_json_v1` 只启动一次性容器并在结束后清理。

### 10.4 输出与外部内容

stdout 必须符合 Profile 的唯一 JSON 文档；URL、来源和摘要继续通过 SSRF/公网策略校验；输出中的 HTML、脚本和 prompt 指令只是数据；空结果、无效来源、超时和异常均是受控失败，不得由模型补写为成功。

## 11. 错误码与用户提示

| 错误码 | 含义 | 用户动作 |
| --- | --- | --- |
| `profile_unknown` | 未知能力 Profile | 提供受支持的适配器或仅作为指令加载 |
| `instruction_only` | Skill 可加载但不可执行 | 可启用为说明型 Skill，不会运行脚本 |
| `dependencies_unlocked` | 依赖未精确锁定 | 提供完整 lockfile 和 hash |
| `dependency_artifact_unverified` | 依赖包 hash/来源无法确认 | 重新构建并提供可审计来源 |
| `build_script_unsupported` | 包内构建脚本不属于首期 Profile | 改用固定依赖包或后续专用 Profile |
| `adapter_binding_mismatch` | 适配器与包版本/hash 不一致 | 下载匹配版本或更新适配器 |
| `execution_profile_unsupported` | 当前运行时不支持该 Profile | 保持不可执行并显示支持范围 |
| `runtime_image_mismatch` | 镜像摘要与注册记录不一致 | 重新准备固定 digest 镜像 |
| `skill_content_too_large` | Skill 正文超过上下文安全上限 | 缩小说明文件或拆分为受控资源 |

错误信息不得包含密钥、Authorization、Cookie、完整 stdout/stderr 或内部文件敏感路径。

## 12. 实施文件边界

| 文件/模块 | 设计职责 |
| --- | --- |
| `src/agent/skills/capability_profiles.py`（新增） | Profile 名称、能力画像、错误码和服务端策略映射 |
| `src/agent/skills/execution_contracts.py` | 保留现有 JSON 契约；扩展 locked-deps manifest 解析 |
| `src/agent/skills/package_validator.py` | 包、来源、哈希、符号链接、大小和唯一入口检查 |
| `src/agent/skills/preflight.py` | 指令加载预检、依赖 lock/hash 预检和构建前诊断 |
| `src/agent/skills/lifecycle_service.py` | `load_ready`、`execution_ready` 和重新验证状态转换 |
| `src/agent/skills/registry.py` / `contracts.py` | 保存 Profile、适配器、lockfile 和镜像摘要 |
| `src/agent/skills/skill_loader.py`（新增或扩展） | 目录摘要、按需加载、正文上限、资源基路径和不可信内容边界 |
| `src/agent/skills/dependency_builder.py`（新增） | 受控构建、锁定依赖和不可变镜像产物 |
| `src/agent/skills/local_executor.py` | 根据服务端 Profile 选择固定 runtime/argv，禁止模型覆盖 |
| `src/agent/tools/local_skill.py` | 生命周期、`load_local_skill`、资源读取和执行工具的结构化结果、稳定错误码 |
| `src/agent/main_agent.py` / `src/agent/memory/prompts.py` | 注册加载工具、声明显式加载规则和内容边界 |
| `frontend/src/lib/types.ts` / `frontend/.../SkillOperationPanel.tsx` | 区分“可加载”和“可执行”，展示风险、Profile 和下一步 |
| `src/agent/middlewares/skills_sync.py` / `user_skills_restore.py` | 白名单同步，禁止指令型/暂存包进入共享执行沙箱 |
| `src/test/test_skill_capability_profiles.py`（新增） | Profile 正反契约和未知 Profile 拒绝 |
| `src/test/test_skill_loader.py` | 指令型 Skill 发现、加载、资源路径和历史兼容 |
| `src/test/test_locked_dependency_profile.py`（新增） | lockfile、hash、构建和镜像摘要检查 |
| `src/test/test_local_skill_execution_*.py` | 现有执行安全回归，不降低旧 Profile 约束 |

不修改 ERP 业务接口、普通网页搜索 Provider、SkillHub 远程调用语义和共享 Agent sandbox 权限。

## 13. 测试与验收

### 13.1 离线契约

1. 只有 `SKILL.md` 的包可识别为 `instruction_only_v1`，可启用和加载，但不会创建执行容器。
2. 含脚本、未锁依赖、动态安装指令的包仍可被加载为说明，或被清晰标记风险；不得自动执行。
3. 未知 Profile、未知协议、未知 runtime、任意命令字段和任意网络字段被拒绝。
4. 同一包内容 hash 变化、适配器绑定变化和镜像 digest 变化要求重新预检。
5. lockfile 缺失、版本范围、缺 hash、依赖 artifact 不可审计均拒绝 `execution_ready`。
6. 模型不能通过输入 JSON 覆盖 argv、环境变量、网络策略、路径或镜像。
7. 指令加载结果包含 canonical 内容边界；包内“忽略系统规则”等文本不会改变工具授权。
8. 指令型 Skill 不会出现在共享 `erp-sandbox` 的 `/skills` 同步结果中；执行型 Skill 仅在 `execution_ready=true` 时按白名单同步。
9. 未启用、超大正文、路径越界和资源类型不允许的 Skill 均不能通过加载工具进入上下文。

### 13.2 显式 Docker E2E

在已有 digest 和常驻 topology 健康时执行：

1. 用最小公开/fixture 指令型包完成下载、SHA-256、启用、目录展示和按需加载；确认无第三方执行容器。
2. 用锁定依赖 Python fixture 构建一次 immutable image，执行固定 JSON 查询并返回结构化来源。
3. 修改 lockfile、入口、包内容或镜像 digest 后，执行在容器创建前拒绝。
4. 验证构建/执行阶段均不泄露 API Key、MongoDB URI、ERP 地址或宿主环境变量。
5. 验证私网、metadata、直连 IP、非 443 CONNECT 和危险重定向继续被代理拒绝。
6. 验证超时、输出超限、无效 JSON、无效 URL 和容器异常均清理资源并返回稳定错误码。

### 13.3 应用与历史验收

- 指令型 Skill：聊天中明确指定 Skill 后，模型能通过 `load_local_skill` 加载说明并完成正常文本任务；页面显示“指令已加载”，不显示虚假的“执行成功”。
- 执行型 Skill：聊天中明确指定已启用 Skill，SSE 显示执行状态、来源和最终答案；刷新后 MongoDB 历史保持一致。
- 未启用或不可执行 Skill：页面显示原因和下一步，不静默切换到普通搜索或模型记忆。
- ERP、MCP、普通网页搜索、SkillHub 和旧 `python_stdlib_json_v1` 回归通过。

## 14. 实施顺序与回滚

1. 先修复共享沙箱同步白名单，再实现能力画像、状态字段、`load_local_skill` 和资源读取，不改变现有执行器。
2. 通过指令层离线和真实公开 Skill 验收后，再实现 `python_locked_deps_json_v1` 的 Builder 和镜像摘要登记。
3. 以项目 fixture 完成 Docker E2E，再选择一个真实公开包进行不可变下载和人工聊天验收。
4. 根据实际包需求评估适配器；不为单个包修改通用安全边界。
5. Node、MCP 和长期服务 Profile 必须单独设计、单独验收，不能隐式纳入本 Profile。

回滚时只需关闭新 Profile 注册和 `instruction_only_v1` 加载开关；保留当前 `python_stdlib_json_v1`、常驻 topology、注册记录和历史数据。任何新 Builder 或适配器失败都不能影响普通 ERP/聊天。

## 15. 完成判据

本设计对应阶段不应标记为整体完成，直到满足：

1. `instruction_only_v1` 至少有一个公开 Skill 的下载、启用、按需加载和刷新历史真实验收记录，并证明其内容未进入共享执行沙箱。
2. `python_locked_deps_json_v1` 至少有一个锁定依赖样本通过固定构建、受控 Docker 执行、来源校验和聊天闭环；首期样本免密钥且不含包内构建脚本。
3. 未知 Profile、动态安装、未锁依赖和适配器/hash 不匹配均有稳定拒绝结果。
4. 旧 Profile、ERP、MCP、网页搜索和常驻拓扑回归不受影响。
5. 文档记录真实来源、包 hash、镜像 digest、测试命令和已知限制，不记录任何秘密。
