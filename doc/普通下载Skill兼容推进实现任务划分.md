# 普通下载 Skill 兼容推进实现任务划分

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**目标：** 在不执行上游安装脚本、不授予下载包额外权限的前提下，为固定来源和固定归档 SHA-256 的公开 Python Skill 提供服务端审核适配器；并完成运行态 fixture 边界治理、真实 Docker 平台门控和兼容性回归。

**架构：** 保持已有 `instruction_only_v1` 与原生 `python_locked_deps_json_v1` 的行为。适配器是仓库内、服务端维护的只读执行覆盖层：下载原包仅挂载至 `/skill`，审核适配器仅挂载至 `/adapter`，argv 固定为 `python -I -B /adapter/entry.py`；适配器只能使用现有 Web-search JSON 输入输出 schema。

**技术栈：** Python、Pydantic、现有 Mongo Skill Registry、Docker SDK、Next.js/SSE 既有契约、`unittest`。

**规格：** [普通下载Skill兼容推进实现详细设计](E:\CODE\Harness\ERP-AGENT-local-test-erp\doc\普通下载Skill兼容推进实现详细设计.md)

## 全局约束

- 先写失败测试并观察其因为缺少目标功能失败，再写最小实现。
- 不执行第三方 `setup.py`、`pyproject.toml`、`install.sh`、`build.sh`、Shell、PowerShell 或批处理。
- 不能让模型、用户输入或下载包选择 adapter、argv、挂载、Docker 选项、代理、网络或凭据。
- 保留固定 argv、非 root、只读根文件系统、capability drop、`no-new-privileges`、资源限制、私网和受控出口代理。
- 不删除或提交 `data/`、未知 active/staging Skill、日志、数据库、下载缓存或密钥；不停止或占用用户的 8000 端口。
- 真实 Docker 与公开样本验收均必须显式门控；离线/fake-Docker 测试不得写成真实公开包验证。

## Review Focus

- 源归档 SHA-256 与 active tree hash 必须分别保存；激活时不能用后者覆盖前者。
- 下载包不能借 `adapter_ref`、路径穿越、符号链接或 metadata 选择任意服务端代码。
- adapter build/run 前的包、lockfile、adapter tree 任一变更必须撤销 `execution_ready`。
- Docker request 只能增加经验证的只读 `/adapter`，不能增加任意 volume 或改写原生 argv。
- 老 Registry 文档、原生 locked Profile、指令型加载和既有 Skill 历史必须保持兼容。

---

### 任务 1：运行态数据边界与 Builder 配置（已完成）

**文件：**

- 修改：`.gitignore`、`.env.example`
- 迁移：`src/skills/{active,staging}/fixture-acceptance-local-topology/1.0.0/*` → `src/test/fixtures/local_skill_runtime/`
- 测试：`src/test/test_local_skill_topology.py`、`src/test/test_local_launcher.py`

**接口：** 测试只从 fixture 复制到临时 active/staging 根；运行态目录不再是 Git fixture。

- [x] 写失败测试，断言 topology fixture 不依赖仓库 active/staging 根且配置模板含三个非秘密 locked-builder 变量。
- [x] 运行定向测试，确认因旧 fixture 路径或缺配置失败。
- [x] 迁移已跟踪 fixture，调整测试，新增精确 ignore 规则及 `LOCAL_SKILL_LOCKED_DEPS_BUILDER_ENABLED`、`LOCAL_SKILL_LOCKED_DEPS_BASE_IMAGE`、`LOCAL_SKILL_LOCKED_DEPS_WHEELHOUSE`。
- [x] 运行 `uv run python -m unittest src.test.test_local_skill_topology src.test.test_local_launcher -v`（27 passed）。

### 任务 2：不可变适配器目录与绑定记录（已完成）

**文件：**

- 新增：`src/agent/skills/adapters/__init__.py`、`src/agent/skills/adapters/registry.py`
- 修改：`src/agent/skills/contracts.py`、`src/agent/skills/registry.py`
- 测试：新增 `src/test/test_skill_adapters.py`，修改 `src/test/test_skill_registry.py`

**接口：** `AdapterRegistry.resolve(source_url: str, source_package_hash: str) -> AdapterRecord | None`；`SkillRecord` 新增可选 `source_package_hash` 与 `adapter_hash`。

- [x] 写失败测试，覆盖精确 source/hash 匹配、未知 adapter、路径穿越、tree hash 篡改和旧 Registry 文档反序列化。
- [x] 运行测试并确认失败原因是模块或字段尚不存在。
- [x] 以 immutable Pydantic record 实现 registry；adapter metadata 必须禁止额外字段，且只接受既有 schema、`public_web_v1` 与 `credential_policy=none`。
- [x] 将 source archive hash 在 stage 时写入，激活时保留它而将 `content_hash` 改为 active tree hash；Registry 持久化 adapter 元数据。
- [x] 运行适配器与 Registry 定向回归。

### 任务 3：适配器感知预检、绑定和失效（已完成，公开候选待定）

**文件：**

- 修改：`src/agent/skills/preflight.py`、`src/agent/skills/lifecycle_service.py`、`src/agent/skills/dependency_builder.py`
- 测试：`src/test/test_skill_adapters.py`、`src/test/test_skill_lifecycle_service.py`、`src/test/test_locked_dependency_profile.py`

**接口：** `StaticSkillPreflight(..., adapter_registry: AdapterRegistry | None)`，adapter build bundle 只能来自 server adapter record。

- [x] 写失败测试：没有原生 manifest 但命中 exact adapter 的包可被预检；hash/lock/schema 不匹配时为 `execution_ready=false` 且仍可保留 instruction-only fallback。
- [x] 运行测试并观察失败。
- [x] 实现 adapter resolution、adapter tree/lock 校验、构建 bundle 和 preflight result 的 `adapter_ref`/`adapter_hash` 传播；保持原生 manifest 流程不变。
- [x] 实现 source 或 adapter 不匹配时撤销执行授权和 runtime image 绑定，绝不删除包。
- [x] 运行适配器、lifecycle、locked-profile 与 registry 回归（26 passed）。

### 任务 4：执行器和 Docker `/adapter` 只读覆盖层（已完成离线契约）

**文件：**

- 修改：`src/agent/skills/execution_contracts.py`、`src/agent/skills/local_executor.py`、`src/agent/skills/docker_runtime.py`
- 测试：新增 `src/test/test_adapter_execution.py`，修改 `src/test/test_local_skill_executor.py`、`src/test/test_docker_skill_runtime.py`

**接口：** `IsolatedRuntimeRequest.adapter_root: Path | None`；只允许经 adapter registry 验证的 root；adapter argv 固定为 `("python", "-I", "-B", "/adapter/entry.py")`。

- [x] 写失败测试，断言 adapter success 会生成唯一固定 argv 和 `/adapter:ro` mount；任意 adapter 路径/argv/hash 不匹配必须在 runtime health/container 前拒绝。
- [x] 运行测试并确认失败。
- [x] 实现 typed adapter manifest、adapter hash 验证、server-owned adapter root containment；原生 Profile 继续只使用 `/skill`。
- [x] Docker runtime 内部拼接唯一允许的 mounts，不接受调用方提供自定义 mounts；所有 adapter mount 必须只读。
- [x] 运行 adapter/locked/executor/Docker 定向回归（48 passed）。真实 Docker E2E 仍由任务 6 显式门控。

### 任务 5：工具 artifact、SSE/历史与前端显示（已完成）

**文件：**

- 修改：`src/agent/tools/local_skill.py`、`src/agent/schema.py`、`src/api_view/services/artifact_service.py`
- 修改：`frontend/src/lib/types.ts`、`frontend/src/components/chat/SkillOperationPanel.tsx`
- 测试：`src/test/test_skill_operation_contract.py`、`src/test/test_local_skill_tool.py`、相关前端组件测试

**接口：** Skill operation 的 `adapter_ref`、`adapter_version` 均为可选显示字段，不能携带本地路径、源码、密钥或任意 metadata。

- [x] 写失败测试，覆盖 adapter artifact 元数据和老历史缺字段时仍能渲染。
- [x] 实施后端与前端的向后兼容 optional 字段；UI 只显示 adapter ID/version，且继续区分 downloaded/loaded/built/executed。
- [x] 运行后端定向测试、前端单测（8 passed）和 TypeScript 检查。

### 任务 6：兼容性 fixture 矩阵与真实 Docker 门控（部分完成）

**文件：**

- 新增/修改：`src/test/fixtures/`、`src/test/test_local_skill_adapter_e2e.py`、`src/test/test_local_skill_execution_e2e.py`
- 修改：`doc/普通下载Skill兼容推进实现详细设计.md`、`doc/Skill能力持续跟进任务计划.md`

- [x] 写离线矩阵的已有部分：合法 adapter、source hash 错误、adapter hash 错误、lockfile 绑定错误、未锁依赖、构建脚本及 schema 错误。
- [x] 为既有真实 E2E 保持显式 gate：Linux daemon、RepoDigest runtime/proxy、builder 配置、隔离 wheelhouse；缺任意项稳定 skip。
- [ ] 使用可重复最小合法 fixture 和本地 wheelhouse完成真实 Docker Builder E2E；当前缺门控环境，未执行。
- [x] 运行离线全量后端矩阵：409 passed、12 个显式环境 gate skipped（其中 1 个为当前 Windows 账户不能创建 symlink）。

### 任务 7：公开候选审查与应用闭环（未开始，受候选与环境门控）

**文件：**

- 新增/修改：`doc/普通下载Skill兼容推进公开候选验收记录.md`
- 修改：本文件、`doc/Skill能力持续跟进任务计划.md`

- [ ] 记录每个候选的不可变来源、revision、archive SHA-256、许可证、依赖 wheel、无凭据条件、schema 映射和网络行为。
- [ ] 仅选择全部达标候选执行：下载→校验→预检→显式启用→构建→Docker→聊天 SSE→MongoDB 历史→浏览器刷新。
- [ ] 无合规候选或真实环境门控不满足时，写出被阻塞 gate；绝不使用项目 fixture 冒充第三方公开 Skill。

### 任务 8：回归、文档状态和交付审查（已完成；真实验收门控仍待满足）

**文件：**

- 修改：三个兼容推进文档及持续跟进计划
- 测试：后端完整 suite、前端 suite、TypeScript、`git diff --check`

- [x] 运行所有离线后端/前端回归，记录门控跳过项的原因。
- [x] 核对 `git status`，确保 `data/` 和用户运行文件未被纳入本次改动。
- [x] 更新完成记录，分别标记“代码/离线契约”“真实 Docker”“公开应用闭环”的证据与阻塞状态，禁止泛称为“普遍兼容”。
- [x] 对整个 diff 做作者自审，发现并修复 adapter 已匹配但构建器不可用时可能转而读取包内执行清单的问题；新增先失败后通过的回归测试，确保只回退为 `instruction_only_v1`。本轮未进行独立审查者复核。
- [x] 重新运行后端全量、前端全量、TypeScript 与 `git diff --check`；后端 `409 passed, 12 skipped`，前端 `46 passed`，TypeScript 通过，diff 检查通过。

## 依赖顺序与完成口径

`任务 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8`。任务 6 和任务 7 可在代码完成后因环境/公开候选门控而保留待验收；这不影响诚实报告代码和离线契约完成度。只有任务 1 至任务 6 全部通过且任务 7 有合规公开样本的真实证据，才可以声称指定公开包通过受控适配器执行。
