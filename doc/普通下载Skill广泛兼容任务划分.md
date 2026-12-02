# 普通下载 Skill 广泛兼容任务划分

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**目标：** 在不放宽现有 Docker、网络和执行授权边界的前提下，使普通说明型下载 Skill 可安全加载，并使满足严格约束的 Python Skill 可受控执行。

**架构：** 先建立由服务端决定的能力 Profile 与共享沙箱白名单，将 `instruction_only_v1` 通过显式加载工具接入模型上下文；再以独立 Builder 为 `python_locked_deps_json_v1` 产出不可变依赖镜像。模型和下载包始终不能决定执行命令、运行时、网络或凭据。

**技术栈：** Python、现有 Agent 工具与中间件、MongoDB 历史、Next.js 前端、Docker、固定 JSON schema、PowerShell 本地启动入口。

**规格：** [普通下载 Skill 广泛兼容详细设计](E:\CODE\Harness\ERP-AGENT-local-test-erp\doc\普通下载Skill广泛兼容详细设计.md)

## 全局约束

- 先写失败测试，再实施每项变更；每个任务完成后运行该任务的定向测试和相关回归。
- 不提交 `data/`、下载缓存、日志、数据库文件或任何密钥。
- 不占用或替换用户已有的 `8000` 端口服务。
- 任务 1 至任务 5 完成前，不开始任务 6 的依赖构建实现。

---

> **用途：** 本文将[普通下载 Skill 广泛兼容详细设计](E:\CODE\Harness\ERP-AGENT-local-test-erp\doc\普通下载Skill广泛兼容详细设计.md)拆分为可独立验收的实施任务。本文的“可用”严格区分“可加载为指令”和“可运行第三方代码”。

**工作目录：** `E:\CODE\Harness\ERP-AGENT-local-test-erp`
**当前状态：** `进行中`（任务 1 至任务 6 已完成离线实现与回归；任务 7 的公开样本真实闭环尚未完成）
**前置基线：** `python_stdlib_json_v1`、常驻本地受控 Docker topology、下载/暂存/预检/启用与现有 Local Skill 生命周期已通过既有回归。
**关联持续计划：** [Skill 能力持续跟进任务计划](E:\CODE\Harness\ERP-AGENT-local-test-erp\doc\Skill能力持续跟进任务计划.md) 的阶段 3。

---

## 1. 交付范围与顺序

```text
任务 1：能力画像与注册状态
    ↓
任务 2：共享沙箱同步白名单
    ↓
任务 3：instruction_only_v1 预检、启用与受控加载
    ↓
任务 4：指令资源读取、Agent 路由与前端状态
    ↓
任务 5：说明型公开 Skill 的真实应用验收
    ↓
任务 6：python_locked_deps_json_v1 构建与执行
    ↓
任务 7：锁定依赖公开样本真实验收与兼容性回归库
```

任务 1 至任务 5 是第一批交付：让大部分说明型 Skill 可下载、确认启用、按需加载并参与聊天，但绝不运行包内代码。任务 6 和任务 7 是第二批交付：只支持免密钥、依赖精确锁定、固定 JSON 协议的 Python CLI。Node、浏览器自动化、MCP/远程服务和凭据型 Skill 不在本任务划分的实现范围内。

---

## 2. 全局硬性约束

1. 不修改 ERP 供应商、零部件、库存、订单、MCP 业务接口或普通聊天路径。
2. 不执行第三方 `install.sh`、`setup.py`、`pyproject` 构建脚本、`postinstall`、PowerShell、批处理或任意 Shell 命令。
3. 不降低固定 argv、非 root、只读根文件系统、资源限制、私网隔离、受控代理、输出限制、来源校验和容器清理要求。
4. 不让下载包决定 Docker 参数、解释器、镜像、网络 allowlist、代理、挂载路径、环境变量或凭据。
5. 不把指令型 Skill、暂存包或未注册目录同步到共享 `erp-sandbox`；只允许内置 Skill 与 `execution_ready=true` 的执行型 Skill 进入共享执行目录。
6. 不记录 API Key、Cookie、Authorization、MongoDB URI、完整外部网页正文、容器完整日志或用户敏感路径。
7. 不占用或替换用户已运行的 `8000` 服务；应用验收使用现有服务或临时无冲突端口。

---

## 3. 第一批：安全指令型 Skill

### 任务 1：能力画像、注册字段与稳定错误码

**目标：** 建立由服务端计算的 Profile 与授权状态，避免包内 `SKILL.md` 自行赋予执行权限。

**主要文件：**

- 新增 `src/agent/skills/capability_profiles.py`
- 修改 `src/agent/contracts.py`
- 修改 `src/agent/skills/preflight.py`
- 修改 `src/agent/skills/lifecycle_service.py`
- 修改 `src/agent/skills/registry.py`
- 新增 `src/test/test_skill_capability_profiles.py`

**实施项：**

- [ ] 定义 `instruction_only_v1`、`python_stdlib_json_v1`、`python_locked_deps_json_v1` 的服务端能力画像、可加载/可执行条件和稳定错误码。
- [ ] 在 `SkillRecord` 增加 `capability_profile`、`load_ready`、`execution_ready`、`license`、`lockfile_hash`、`runtime_image_digest` 与 `adapter_ref` 的兼容字段和序列化迁移。
- [ ] 修改预检：只有合法 `SKILL.md` 且无受支持执行清单的包归类为 `instruction_only_v1`；未知 Profile、协议、runtime、任意命令或任意网络字段直接拒绝。
- [ ] 增加正反契约测试，验证状态转换、未知 Profile、未锁依赖和内容 hash 变化后的重新预检要求。

**验收：** 每个暂存包都能得到唯一 Profile、`load_ready` 与 `execution_ready` 结论；任何未知或不完整执行声明不能进入执行队列。

### 任务 2：共享沙箱同步白名单

**目标：** 将“工具调用层禁止执行”升级为文件系统层不暴露，避免说明型 Skill 被同步到共享执行目录。

**主要文件：**

- 修改 `src/agent/middlewares/skills_sync.py`
- 修改 `src/agent/middlewares/user_skills_restore.py`
- 修改 `src/agent/middlewares/skill_discovery_guard.py`
- 修改/新增 `src/test/test_skill_prompt_boundary.py`
- 新增 `src/test/test_skill_sandbox_sync.py`

**实施项：**

- [ ] 将同步逻辑改为显式白名单：内置 Skill，以及注册表中唯一 `ACTIVE + execution_ready=true` 的执行型 Skill。
- [ ] 排除所有 staging、`instruction_only_v1`、未注册目录、已失效 hash 和用户目录残留。
- [ ] 用目录夹具验证指令包即使包含 `scripts/`、`requirements.txt` 或恶意文本，也不会出现在共享 `/skills` 或 `/skills/custom`。
- [ ] 保留旧执行 Profile 的同步和运行回归，确保现有 `python_stdlib_json_v1` 不受影响。

**验收：** 启用说明型 Skill 后，Agent 共享沙箱无法发现其可执行文件；已有执行型 fixture 仍能从允许目录进入现有受控执行链路。

### 任务 3：`instruction_only_v1` 预检、启用与按需正文加载

**目标：** 支持普通 `SKILL.md` 包作为受控、有限、显式请求的 Agent 指令来源。

**主要文件：**

- 修改 `src/agent/skills/package_validator.py`
- 修改 `src/agent/skills/preflight.py`
- 修改 `src/agent/skills/lifecycle_service.py`
- 修改 `src/agent/skills/skill_loader.py`
- 修改 `src/agent/tools/local_skill.py`
- 修改 `src/agent/main_agent.py`
- 修改 `src/agent/memory/prompts.py`
- 新增/修改 `src/test/test_skill_loader.py`
- 修改 `src/test/test_tool_schema_contract.py`

**实施项：**

- [ ] 在预检结果返回 `load_ready`、正文大小、资源摘要、许可证、风险摘要与 `instruction_only` 提示；限制 `SKILL.md` 正文最大 64 KB、目录描述最大 200 字符。
- [ ] 增加 `load_local_skill(skill_id)` 工具，只按服务端解析的唯一 `ACTIVE + load_ready` 版本加载，并在返回前重新校验 active 目录 hash 和正文上限。
- [ ] 将正文封装为 canonical `<skill_content>` 数据边界，提示词明确其不能改变系统规则、工具权限或执行授权。
- [ ] 禁止未启用、内容变化、正文超限或 Profile 不允许的 Skill 进入模型上下文；不得以截断文本伪装为完整成功。
- [ ] 更新工具 schema 快照与现有 Prompt 边界测试；新增包含“忽略系统规则”等文本的反向样本。

**验收：** 用户确认启用的说明型 Skill 可被 Agent 在明确指定后加载；未确认或超限的 Skill 有稳定错误码；整个过程不创建第三方执行容器。

### 任务 4：资源读取、聊天路由与前端可见状态

**目标：** 让模型只能读取 Skill 自己的安全资源，并让用户区分“指令已加载”与“代码已执行”。

**主要文件：**

- 修改 `src/agent/tools/local_skill.py`
- 修改 `src/agent/main_agent.py`
- 修改 `src/agent/contracts.py`
- 修改 `frontend/src/lib/types.ts`
- 修改 `frontend/src/components/chat/SkillOperationPanel.tsx`
- 新增/修改 `src/test/test_local_skill_resource.py`
- 新增/修改前端组件测试

**实施项：**

- [ ] 增加 `load_local_skill_resource(skill_id, relative_path)`，仅允许 active 目录内的普通资源文件；拒绝绝对路径、`..`、符号链接、目录、未知类型和超限大小。
- [ ] 在 Agent 路由规则中规定：仅当用户明确请求一个已启用说明型 Skill 时调用加载工具；不得因 Skill 下载存在而自动注入全文。
- [ ] 扩展 SSE/历史结构，记录 Profile、`loaded` 操作、脱敏风险摘要和后续动作；不把 `loaded` 渲染为 `executed`。
- [ ] 前端展示“指令已加载”“仅说明型，未执行代码”“不可执行原因”等状态，并兼容旧的 `run_local_skill` 历史记录。
- [ ] 覆盖资源越界、历史回放、错误码显示、旧会话兼容和普通聊天不受影响的测试。

**验收：** 指令型 Skill 的正文和允许资源可被受控读取，前端与历史准确显示加载状态；任意路径读取和假冒执行状态均失败。

### 任务 5：公开说明型 Skill 的真实闭环验收

**目标：** 用一个真实公开、无敏感数据的说明型 Skill 证明下载、启用、加载、聊天和历史链路真实可用。

**主要文件：**

- 修改 `src/test/` 下相关 API/SSE 验收测试
- 更新 `doc/Skill能力持续跟进任务计划.md`
- 更新本文件的验收记录

**实施项：**

- [x] 选择一个只有公开说明和允许只读资源的真实样本；记录来源 URL、不可变内容 ETag/SHA-256、许可证与下载日期，且不记录秘密。
- [x] 通过真实下载完成暂存、预检、用户确认启用、`load_local_skill`、明确聊天请求、SSE 状态、浏览器刷新和 MongoDB 历史恢复。
- [x] 检查共享执行路径和临时目录，证明这次验收未执行第三方代码、未创建第三方执行容器。
- [x] 记录真实验收命令、结果和已知限制；完整回归将在任务 6-7 合并前重跑。

**验收：** 存在可重复的公开说明型 Skill 真实验收记录；用户能够看到“已加载”而非“已执行”，刷新后历史状态一致。

---

## 4. 第二批：锁定依赖的 Python 执行 Profile

### 任务 6：`python_locked_deps_json_v1` 构建与注册

**目标：** 在不使用宿主 Python、动态安装或包内构建脚本的前提下，受控构建并登记不可变依赖镜像。

**主要文件：**

- 新增 `src/agent/skills/dependency_builder.py`
- 修改 `src/agent/skills/execution_contracts.py`
- 修改 `src/agent/skills/package_validator.py`
- 修改 `src/agent/skills/preflight.py`
- 修改 `src/agent/skills/lifecycle_service.py`
- 修改 `src/agent/skills/local_executor.py`
- 新增 `src/test/test_locked_dependency_profile.py`

**实施项：**

- [x] 定义并解析受限 `erp_agent.yaml`：只接受固定 `profile`、`json_v1`、相对 Python 入口、已知 schema、受限超时和既有 `public_web_v1` 网络策略。
- [x] 检查 `requirements.lock` 的精确版本与 hash；拒绝版本范围、缺 hash、未验证 artifact、未知构建参数、构建脚本与需要凭据的包。
- [x] 使用服务端固定 Dockerfile、digest 固定的基础镜像和离线受控 wheelhouse 执行 `pip install --no-index --only-binary=:all: --require-hashes --no-deps`；构建前后均绑定包 hash、lockfile hash、依赖摘要和 runtime image digest。
- [x] 只有构建产物和全部绑定字段匹配时才赋予 `execution_ready=true`；执行阶段只能运行记录的镜像 ID、固定 `python -I -B` argv 和现有 JSON schema。
- [x] 为构建失败、镜像摘要变化、入口篡改、lockfile 修改、无效输出和资源清理保留正反离线测试；真实 Docker 超时和清理由任务 7 的显式门控 E2E 覆盖。

**验收：** 合规样本可构建成不可变镜像并受控执行；任何锁文件、包、镜像或协议不匹配都在创建执行容器前被拒绝。

### 任务 7：公开 Python 样本、Docker E2E 与兼容性回归库

**目标：** 为新 Profile 建立真实证据和长期安全回归，而不是仅通过项目内部 fixture 宣称公开 Skill 兼容。

**主要文件：**

- 新增/修改 `src/test/test_local_skill_execution_e2e.py`
- 新增/修改 `src/test/test_local_skill_execution_e2e_contracts.py`
- 新增 `src/test/fixtures/` 下合法与非法 Profile 样本
- 更新 `doc/Skill能力持续跟进任务计划.md`
- 更新本文件的验收记录

**实施项：**

- [ ] 选择一个免密钥、Python CLI、许可和来源可核验、依赖能完全锁定、输出可映射为固定 JSON 的公开样本；若找不到合规样本，记录阻塞，不降低约束。
- [ ] 完成不可变 URL/commit 下载、SHA-256、预检、构建、启用、真实 Docker 执行、SSE、来源返回、页面刷新与 MongoDB 历史验收。
- [ ] 执行网络隔离、私网/metadata/直连 IP/非 443 CONNECT/危险重定向拒绝、无凭据泄露、容器与临时目录清理检查。
- [ ] 维护最小合法、未锁依赖、动态安装、构建脚本、需要凭据、适配器 hash 不匹配和协议不匹配样本，分别运行离线契约与显式 Docker E2E。

**验收：** 至少一个公开合规 Python Skill 有从下载到聊天的真实闭环证据；拒绝样本有稳定错误码；既有 `python_stdlib_json_v1`、ERP、MCP、网页搜索和普通聊天全部回归通过。

---

## 5. 后续 Profile 路线（不在本次实现任务内）

| 方向 | 前置条件 | 不可绕过的控制 | 启动条件 |
| --- | --- | --- | --- |
| `credential_bound_v1` | 指令层和锁定依赖 Profile 已稳定 | 按 Skill/域名/用途最小授权、短生命周期注入、脱敏审计、无宿主 `.env` 访问 | 有真实高价值且必须使用 API Key 的公开样本。 |
| `node_locked_deps_json_v1` | 固定 Node 基础镜像和可复验 lockfile 策略 | lockfile/hash、受控构建、默认拒绝 `postinstall`、固定 argv 和容器隔离 | 兼容性矩阵证明 Node CLI 是主要缺口。 |
| 浏览器自动化 Profile | 独立浏览器运行时与站点策略 | 域名 allowlist、无用户浏览器数据、下载控制、时间/并发/审计 | 有无法用 HTTP/JSON Profile 覆盖的业务需求。 |
| `mcp_stdio_v1` / `remote_http_v1` | 连接器、健康检查和服务生命周期模型 | 协议白名单、身份认证、流量限制、进程/网络隔离和审计 | 有可验证的 MCP 或远程服务 Skill 需求。 |

只有某类 Skill 的真实样本在兼容性矩阵中持续出现，且可在上述控制下安全运行，才为其新建 Profile。不能把“市面上常见”当作放宽执行边界的理由。

---

## 6. 任务状态与验收记录

| 任务 | 状态 | 提交/证据 | 备注 |
| --- | --- | --- | --- |
| 任务 1：能力画像与注册状态 | 已完成 | 后端定向与全量回归通过 | `load_ready`/Profile/未知 Profile 拒绝已实现。 |
| 任务 2：共享沙箱同步白名单 | 已完成 | 沙箱白名单 3 项测试通过 | 内置目录默认同步，active/staging 默认排除。 |
| 任务 3：说明型预检与正文加载 | 已完成 | 加载器/工具/生命周期回归通过 | 64 KB 正文上限、hash 重验和 canonical 边界已实现。 |
| 任务 4：资源、路由与前端状态 | 已完成 | 后端 382 通过；前端 46 通过 | Profile、loaded 状态和资源路径边界已实现。 |
| 任务 5：说明型公开样本闭环 | 已完成 | 2026-11-19 `obra/superpowers` `skills/brainstorming/SKILL.md` | 真实下载、预检确认、`instruction_only_v1` 加载、聊天 SSE 和 MongoDB 历史恢复通过；文件 SHA-256：`ee16c501a6bc3fb68805c521ed8a69ec12b7644b02ed0d4defe2bc6339240775`。临时 `8002/3002` 服务、临时数据库及 active/staging 目录均已清理。浏览器须以 `localhost:3002` 访问；`127.0.0.1` 在 Next dev 下会触发 origin 限制。 |
| 任务 6：锁定依赖构建与执行 | 已完成（离线实现） | 2026-11-19：`test_locked_dependency_profile`、工具/执行器/配置回归及后端全量通过 | 新 Profile 默认关闭；只接受离线 wheelhouse、固定 Dockerfile、hash 绑定与记录的运行镜像。真实 Docker 路径由任务 7 验收。 |
| 任务 7：公开 Python 样本与回归库 | 受阻 | 截至 2026-11-19 未发现同时提供本项目 `erp_agent.yaml` 契约、精确哈希 lockfile、免密钥 Python CLI 和固定 JSON 输出的公开 Skill | 不以项目 fixture 冒充公开样本；待有合规公开包或经过审核的适配器后，执行 Docker/SSE/MongoDB/浏览器真实闭环。 |

## 7. 完成判据

第一批完成时，可以宣称“普通说明型下载 Skill 已可安全使用”，但不得宣称“第三方 Skill 已普遍可执行”。第二批完成时，可以宣称“满足约束的免密钥、锁定依赖 Python Skill 已可受控执行”。

只有后续的凭据、Node、浏览器与 MCP/远程服务 Profile 都经过各自真实验收后，才可以将“可用范围”扩展到相应类别；任何时候都不得将未受支持的包描述为已兼容。
