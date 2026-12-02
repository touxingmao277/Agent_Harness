# 普通下载 Skill 兼容推进实现详细设计

> **目的：** 基于仓库当前代码和《普通下载 Skill 兼容推进路线与适配器前置计划》，规定从运行态数据边界治理、锁定依赖 Profile 真实验收、审核适配器 v1，到公开 Python Skill 应用闭环的实现方案。本文用于直接指导本轮兼容推进，不表示尚未执行的 Docker/公开包验收已经完成。

**工作目录：** `E:\CODE\Harness\ERP-AGENT-local-test-erp`
**基线提交：** `367b00d feat: add controlled local skill profiles`
**目标分支：** 当前功能分支 `codex/local-test-erp`；本文不授权合并或推送。
**范围：** 阶段 0.1、A1、B1/B2、B2 后 A1 回归、C1/C2。
**明确不在本轮：** `credential_bound_v1`、Node、MCP/远程服务、浏览器自动化 Profile、Docker daemon 重启验收、阶段 4 完整审计平台。

---

## 1. 项目现状与问题

### 1.1 已有能力

- `instruction_only_v1` 支持说明型 Skill 的暂存、确认启用、按需加载和只读资源读取；公开说明型 Skill 的聊天 SSE、MongoDB 历史和浏览器刷新链路已有验收记录。
- `python_locked_deps_json_v1` 已有受限 `erp_agent.yaml`/`requirements.lock` 解析、wheel SHA-256 校验、固定 Dockerfile、离线 pip 安装、构建镜像和执行前绑定检查；当前覆盖的是离线/fake-Docker 契约，不等于真实 Builder Docker E2E。
- 执行容器由 `DockerIsolatedSkillRuntime` 创建，权限、argv、代理、输出限制和容器清理由服务端固定。
- Mongo Registry 的 `adapter_ref` 字段已预留，但还没有服务端适配器目录、适配器 hash 绑定或容器装载逻辑。

### 1.2 关键约束与缺口

1. `LocalSkillExecutor` 当前固定 argv 为 `python -I -B /skill/<entrypoint>`；Docker runtime 仅挂载原包 `/skill` 和输入 `/run/input.json`。服务端适配器不能写入原包目录，否则原包目录 hash 会改变。
2. 当前 `python_locked_deps_json_v1` 仅接受 `local_web_search_request_v1` 和 `local_web_search_results_v1`，不能把文档示例中的自定义 schema 当作已支持能力。
3. 锁定 Profile 目前读取包内 `erp_agent.yaml` 和 `requirements.lock`；普通公开 Skill 通常没有本项目执行声明。适配器必须提供服务端审核的执行覆盖层，不能要求上游修改 Skill。
4. `SkillRecord.content_hash` 当前在暂存时是归档字节 hash，启用时又被替换成活动目录 hash。适配器需要绑定稳定的源归档 hash，运行时仍需要活动目录 hash，二者必须分字段保存。
5. 工作区存在被 Git 跟踪的验收样本，以及 active/staging/data 中的运行态文件。迁移必须区分已确认 fixture、已知测试产物和归属不明/用户包；本轮不得递归删除 active/staging/data。
6. `.env.example` 缺 Builder 的三个配置变量，真实验收难以从模板复现。

---

## 2. 目标、非目标与成功定义

### 2.1 目标

- 将明确属于验收的运行时 Skill fixture 移到 `src/test/fixtures/`，测试使用临时 active/staging 根；保护真实用户包。
- 将 Builder 的真实 Docker E2E 做成门控、离线、可重复、证据可记录的验收。
- 实现服务端审核适配器 v1：固定公开来源/版本/归档 SHA-256、适配器版本/文件 SHA-256、依赖 lockfile、固定入口、既有 schema、网络和资源策略全部绑定。
- 让适配器包执行失败时不产生或保留 `execution_ready`；满足普通说明型条件的原包仍可 `instruction_only_v1` 加载。
- 选取一个有许可证、固定版本、免密钥、依赖可离线锁定、结果可映射为搜索 JSON 的公开 Python Skill，完成真实应用闭环；若无合规样本或运行环境无法满足，清楚记录阻塞，不伪造通过。
- 建立适配器绑定、hash 错误、schema 错误、版本升级/回滚和 Profile 回归矩阵。

### 2.2 非目标

- 不提供任意命令、Shell、Docker 参数、挂载、环境变量、域名或 schema 扩展。
- 不让下载包、模型或用户输入选择适配器代码路径或 argv。
- 不执行上游安装脚本、构建脚本、包管理器 hook 或在线依赖安装。
- 不读取宿主 `.env`、Cookie、浏览器 profile、Docker socket 或项目工作树。
- 不将静态清单校验称为恶意代码检测或安全认证。
- 不在此补丁实现需要 API Key 的凭据型 Skill。

### 2.3 完成等级

| 等级 | 必要证据 | 可作结论 |
| --- | --- | --- |
| 代码/离线契约完成 | 单元和 fake-Docker 合约测试、负向绑定测试 | 适配器实现有离线回归，尚未证明 Docker/公开样本可用 |
| 平台 Docker 验收 | 实际 Linux 容器完成离线构建、执行、隔离和清理 | 锁定依赖执行平台已验收 |
| 公开应用闭环 | 固定公开包实际下载/校验/适配/构建/聊天/SSE/历史/刷新 | 指定“公开包版本 + 适配器版本 + Profile”已受控执行 |

三种等级不得混称为“普通 Skill 已普遍兼容”。

---

## 3. 方案比较与选定方案

### 方案 A：要求公开包原生提供 `erp_agent.yaml`

上游需增加项目专用执行声明和 lockfile。实现最少，但无法解决用户要求的普通公开 Skill 兼容问题，故不采用。

### 方案 B：服务端审核适配器执行覆盖层（选定）

原包保持不可变；ERP-AGENT 在自身仓库维护与固定原包 hash 绑定的 adapter entry、依赖锁和受限声明。运行时原包与 adapter 分开只读挂载，固定服务端 argv 启动 adapter。适配器只能映射到当前两个 JSON schema，不扩张 Profile 权限。该方案能覆盖部分有价值的上游包，同时保留可审查、可撤销的信任边界。

### 方案 C：将原包与 adapter 合并成一份改写后的 Skill 包

可复用现有执行器，但合并会改变原始来源 hash、模糊上游内容与本项目代码的责任边界，并造成包升级时绑定不清，故不采用。

---

## 4. 运行数据边界设计

### 4.1 目录责任

- `src/skills/main/`、`src/skills/procurement/`：仓库内置、可审查、可版本控制的 Agent instructions/tools。
- `src/skills/active/`、`src/skills/staging/`：运行时用户包和暂存包，不是源码 fixture；不得把新用户下载内容提交到 Git。
- `src/test/fixtures/local_skill_runtime/`：只保存明确属于测试的最小 fixture；测试复制到 `TemporaryDirectory` 后交给生命周期服务。
- `data/`：运行日志、验收脚本、PID/state、数据库和用户本地分析文件；只对明确生成物增加忽略规则，不泛化忽略任意 `*.py`、`*.ps1`。

### 4.2 迁移规则

1. 只读比较 active/staging 中的 `fixture-acceptance-local-topology` 与已存在 `src/test/fixtures/local_skill_runtime/search_skill`；确认 hash、用途、测试引用后，以测试 fixture 为唯一测试来源。
2. 只对 Git 已跟踪的 staging fixture 执行 Git 跟踪迁移；active/staging 中其它目录（例如 `public-deepseek-web-search-acceptance`、`ui-refresh-fixture`）保持原位，来源不明时不删除、不覆盖，并登记为待用户确认的运行数据。
3. `.gitignore` 忽略 active/staging 下运行态内容，以及明确的 `data/acceptance-*` 文件和本次已识别的 PID/state 产物。新增忽略规则后，必须验证当前仍被跟踪的历史文件已迁移/解除跟踪；忽略规则不自动解除 Git 跟踪。
4. `.env.example` 增加 Builder 默认关闭配置：

```dotenv
LOCAL_SKILL_LOCKED_DEPS_BUILDER_ENABLED=false
LOCAL_SKILL_LOCKED_DEPS_BASE_IMAGE=
LOCAL_SKILL_LOCKED_DEPS_WHEELHOUSE=
```

不写本机绝对敏感路径、镜像仓库凭据或密钥。

---

## 5. A1：可重复的真实 Docker 构建验收

### 5.1 Wheelhouse

测试依赖由测试夹具生成器在本地按 Python wheel 规范确定性组装为最小纯 Python wheel；不连接 PyPI、不运行第三方 setup/build 脚本。生成器应固定文件清单、元数据、ZIP 排序/时间戳/权限，输出 wheel SHA-256 和对应 `requirements.lock` 行。若仓库已有合法测试 wheel 可复用，但须在测试中核对 hash。

### 5.2 镜像摘要口径

- Builder 基础镜像配置必须是 `name@sha256:<64 hex>` registry RepoDigest。
- Builder 产物是本地 Docker image config ID (`sha256:<64 hex>`)，记录于 Skill Registry 并用于执行选择；不是第二个 RepoDigest。
- 成功构建且被活动授权引用的镜像不得自动删除；仅清理临时容器、输入文件、构建上下文和明确无 Registry 引用的临时镜像。

### 5.3 正向测试

真实 Docker Linux runtime 下使用内部最小合法 fixture：预检、精确 wheel hash、离线构建、固定 argv 执行、JSON schema 校验、容器清理。对网络为 `none` 的 builder，验证构建上下文无额外宿主目录，Docker daemon 不需要访问包管理源。

### 5.4 负向测试

覆盖缺 wheel、wheel hash 错、缺 hash/范围版本/URL dependency、动态构建脚本、基础镜像未 digest、入口越界/变化、lockfile/package hash 变化、错误输出 schema、运行超时和输出超限。拒绝要发生在相应 build/run 容器创建之前；清理断言检查只属于本次随机标签/名称的资源。

### 5.5 Gate

门控必须同时核实：显式 `LOCAL_SKILL_DOCKER_E2E=true`、Linux Docker daemon、digest runtime/proxy image、Builder 开关和 wheelhouse。前置条件缺失应明确 skip/fail reason，不可以“测试通过”记录真实验收完成。

---

## 6. 审核适配器 v1

### 6.1 Server-owned adapter record

适配器由随应用只读部署的 Python 模块/数据定义，不从 Skill 包加载 Python、YAML 表达式或模板代码。首期目录：

```text
src/agent/skills/adapters/
  __init__.py
  registry.py
  <adapter_id>/
    v1/
      adapter.json
      entry.py
      requirements.lock
```

Adapter record 至少包含：

```json
{
  "adapter_id": "<stable-id>",
  "adapter_version": "1",
  "source_url": "<immutable-source-url>",
  "source_revision": "<commit-or-release>",
  "source_package_sha256": "<64-hex>",
  "adapter_files_sha256": "<64-hex-tree-hash>",
  "profile": "python_locked_deps_json_v1",
  "entrypoint": "entry.py",
  "input_schema": "local_web_search_request_v1",
  "output_schema": "local_web_search_results_v1",
  "network_policy": "public_web_v1",
  "credential_policy": "none",
  "requirements_lock_sha256": "<64-hex>",
  "license": "<reviewed-license-id>"
}
```

Production code pins concrete values; placeholders are documentation only. The registry returns immutable typed records, and validates adapter IDs/versions/path containment at load time.

### 6.2 Hash identities

`SkillRecord` keeps distinct values:

- `content_hash`: deterministic active tree hash, rechecked immediately before execution.
- `source_package_hash`: original downloaded archive bytes SHA-256; immutable across staging/promotion and used for adapter binding.
- `adapter_ref`: `<adapter_id>@<adapter_version>` only after exact source match.
- `adapter_hash`: deterministic tree hash of server adapter files (entry + metadata + lock), rechecked before build/run.
- `lockfile_hash`: exact service adapter lock hash or native package lock hash.
- `runtime_image_digest`: local runtime image config ID produced by the builder.

Adapter hash is over canonical relative paths and file bytes using the same length-prefix deterministic hashing scheme as active packages; symlinks, non-regular files and paths outside the adapter version root reject.

### 6.3 Adapter resolution and fallback

At preflight, the server resolves adapter only by `source_url` normalized by the existing source router plus `source_package_hash` exact equality. No fuzzy name matching, repository default branch lookup or model-selected adapter. The source revision and declared license are checked against the immutable adapter record. If no exact adapter matches, existing native manifest path remains unchanged; otherwise the package may pass as `instruction_only_v1` only when its description loader validation succeeds. Adapter mismatch never grants execution and never deletes the package.

### 6.4 Trusted execution overlay

Native `python_locked_deps_json_v1` remains compatible. For adapter-backed packages:

1. `skill_root` contains the unchanged public package; validate its active tree hash and source package hash.
2. `adapter_root` resolves under the server-owned adapter registry and validates adapter ID, version and tree hash.
3. Builder consumes a typed server execution bundle combining adapter-specified dependency lock and the public package hash; it never parses or trusts package-provided `erp_agent.yaml` when `adapter_ref` is active.
4. The runtime mounts `/skill` (public package, read-only), `/adapter` (server adapter, read-only), and `/run/input.json` (read-only). No other mount is allowed.
5. argv is generated by a server profile branch: native manifest uses `/skill/<native-entry>`; adapter profile uses exactly `python -I -B /adapter/entry.py`. Model input and adapter JSON cannot change argv.
6. The adapter invokes/imports only its fixed public package target and maps the existing request schema to the public tool function; it emits exactly `local_web_search_results_v1` JSON on stdout. Diagnostics may go to stderr only and are size-capped/redacted.

### 6.5 Adapter request contract

Extend `IsolatedRuntimeRequest` with optional `adapter_root`, but do not accept arbitrary mount maps. `DockerIsolatedSkillRuntime` adds the `/adapter` bind only when request includes a validated adapter; rejects adapter roots outside configured server registry root, symlinks, writable mounts, duplicate paths and unrecognized argv. It constructs mounts internally from typed roots.

The executor receives an `AdapterExecutionManifest` union member and an `AdapterRecord`; both must agree on profile/schema/policy/limits and hashes. Unmatched record/manifest combinations fail before health/runtime calls.

### 6.6 Frontend and history

Extend Skill operation contracts with optional `adapter_ref`/`adapter_version` (never full adapter code or local path). SSE and persisted display history use backward-compatible optional fields. `SkillOperationPanel` shows adapter ID/version only on an adapter operation; existing records render unchanged. `succeeded` means controlled execution passed schema and source URL policy; `loaded` continues to mean instructions loaded only.

### 6.7 Upgrade and rollback

- Adding/updating adapter version creates a new registry record; existing authorization does not silently migrate.
- Adapter update or source archive hash change invalidates `adapter_ref`, `execution_ready`, runtime image binding and requires fresh preflight + explicit confirmation.
- Rollback may select only an older reviewed adapter still binding the same `source_package_hash`, lock hash and profile; otherwise adapter execution is disabled while instruction-only loading may remain available.
- No adapter deletion prunes source package or runtime image automatically.

---

## 7. Candidate public Skill selection

Candidate qualification happens before B2 is called complete. Each candidate is evaluated against:

1. Public repository and immutable commit/archive source can be independently fetched and hashed.
2. License is present and permits the intended local test use.
3. Python CLI/library entry can be called without API keys, cookies or user account state.
4. Dependencies have exact versions and wheel artifacts available for local wheelhouse; every artifact hash is recorded.
5. The adapter can call the package through a fixed Python API/entry without subprocess, shell or dynamic import based on user input.
6. Output can deterministically map to the two existing schemas without inventing sources.
7. Network behavior fits `public_web_v1` (proxy-respecting HTTPS; no direct IP, private targets, non-443 CONNECT, or arbitrary redirect bypass).

If no candidate satisfies all criteria, complete adapter framework and A1, but record C1 as blocked with candidate evidence. Do not create a dummy “public” sample or mark the overall public compatibility goal complete.

---

## 8. Files and responsibilities

| File | Responsibility |
| --- | --- |
| `src/agent/skills/contracts.py` | Separate source archive hash, active tree hash and adapter binding metadata. |
| `src/agent/skills/adapters/` | Server-owned adapter catalog, immutable records, adapter tree hash and exact resolution. |
| `src/agent/skills/dependency_builder.py` | Accept native or server adapter build bundle; retain offline wheel and image rules. |
| `src/agent/skills/lifecycle_service.py` | Adapter-aware preflight, binding, execution-ready state and no-destructive fallback. |
| `src/agent/skills/local_executor.py` | Typed adapter execution variant, fixed adapter argv and pre-run hash verification. |
| `src/agent/skills/docker_runtime.py` | Construct fixed read-only mounts including `/adapter` only for validated adapter requests. |
| `src/agent/skills/registry.py` | Persist adapter/source hash bindings and invalidate authorization on changes. |
| `src/agent/tools/local_skill.py` | Resolve adapter service-side and return adapter reference/version in operation artifacts. |
| `src/agent/schema.py`, `frontend/src/lib/types.ts`, `SkillOperationPanel.tsx` | Backward-compatible operation metadata and display. |
| `src/test/fixtures/local_skill_runtime/` | Source-controlled minimum test packages; never executed from repository paths. |
| `src/test/test_skill_adapters.py` | Exact adapter lookup, hash, schema, fallback, version and rollback contracts. |
| `src/test/test_adapter_execution.py` | Executor argv, root containment, file mutation and mismatch rejection. |
| `src/test/test_docker_skill_runtime.py` | Read-only mount and Docker request safety contract. |
| `src/test/test_local_skill_adapter_e2e.py` | Explicit-gated real Docker adapter roundtrip and cleanup. |
| `doc/` | Implementation ledger, real evidence, candidate decision and known limits. |

Existing tests in `test_locked_dependency_profile.py`, lifecycle, registry, operation contract, local skill tool and frontend panel must be updated rather than duplicated.

---

## 9. Test strategy and acceptance

### 9.1 Offline contracts

- Native locked profile behavior remains byte/contract compatible when no adapter is present.
- Exact adapter resolve success; unknown ID, source URL mismatch, archive hash mismatch, adapter hash mismatch, lock mismatch, wrong schema, unknown fields, path traversal and symlink reject before Docker client/health/container call.
- Adapter code/metadata/lock modifications invalidate old authorization.
- Adapter failure preserves eligible `instruction_only_v1`, but `execution_ready=false` and no adapter runtime selected.
- Docker request emits exactly allowed read-only mounts; argv comes from server and never from model/package metadata.
- Registry persistence old documents load with optional adapter fields omitted.
- SSE/display history/frontend old records remain compatible and show the adapter version for new records.
- No unrelated ERP/MCP/chat behavior regression.

### 9.2 A1 real Docker

Use real Linux Docker daemon, fixed RepoDigest base/proxy/runtime prereqs, generated local wheelhouse, explicit gate. Assert positive build/run and negative cases before create, plus container/input/build-context cleanup and correct image retention.

### 9.3 C1 public application closure

Using an isolated test registry/database and temporary services on free ports (never stop/replace port 8000):

```text
fetch immutable public archive
→ verify archive hash/revision/license
→ stage without modifying source
→ resolve exact adapter + preflight + explicit activation
→ build from offline wheelhouse
→ controlled adapter container run
→ validate existing result schema and source policy
→ SSE tool operation + final answer
→ MongoDB history read
→ localhost browser refresh restore
→ clean only resources created by this test
```

The test record stores public URLs, commit, archive/adapter/wheel/base image hashes, command, timestamps and outcomes; it must not store API keys, cookies, MongoDB credentials, full external page bodies or user files.

### 9.4 Completion gates

The compatibility push is not fully complete until all of these pass:

1. Runtime data boundary fixed without losing any user Skill or `data/` artifact.
2. Full backend/frontend/TypeScript/diff-check regression passes.
3. A1 real Docker positive and negative E2E passed; repeat A1 after adapter runtime changes.
4. Adapter B2 offline security matrix passed.
5. One compliant public package passes C1. If no candidate/environment available, report precisely which gate remains blocked and do not declare C1/overall complete.
6. Compatibility matrix and continuous tracking document updated with date, evidence and uncompleted gates.

---

## 10. Rollback and failure containment

- Adapter catalog resolution defaults to disabled when absent; do not affect existing native `python_stdlib_json_v1` or existing native locked-dependency execution.
- Adapter preflight failure writes a non-executable state and safe error code; it must not remove or modify the staged/active package.
- A bad adapter version can be disabled by registry configuration; only exact old reviewed version/hash binding can be reactivated.
- No automatic deletion of Docker images, active/staging packages, adapter assets or `data/` files. Cleanup only exact resources created by the current test run and identified by random test ID.
- Do not switch/merge branches, change user services, or alter the running ERP/Agent ports as part of this implementation.

---

## 11. Open acceptance dependency

At design time, the source tree has no selected, proven candidate for an uncredentialed Python search Skill that meets all criteria in §7. Candidate discovery must happen early and be documented. If it fails, the deliverable is “adapter framework + platform Docker acceptance”; public package application closure remains explicitly blocked rather than silently substituted with a project fixture.

---

## 12. 本轮实施记录（2026-11-24）

### 12.1 已实现并通过离线回归

- 阶段 0.1 已完成：已确认的 topology fixture 已从 Git 跟踪的 `src/skills/active/`、`src/skills/staging/` 迁出；测试 fixture 位于 `src/test/fixtures/local_skill_runtime/`。未知或用户运行时目录未被删除，`data/` 未纳入此次变更。
- `.env.example` 已补充默认关闭的 locked-dependency Builder 配置；`.gitignore` 只忽略 active/staging 的运行内容，不泛化忽略用户的 `data/*.py` 或 `data/*.ps1`。
- 已实现 `AdapterRegistry` 与严格 `adapter.json`：只按精确 `source_url + source_package_sha256` 解析；元数据、adapter tree、adapter lockfile、固定 schema、`public_web_v1` 和无凭据策略均受校验。
- `SkillRecord` 已分别保存原始 `source_package_hash`、active tree `content_hash` 与 `adapter_hash`；激活不再用 active tree hash 覆盖原始归档身份。
- 预检可为命中审核 adapter 的普通包使用服务器维护的 `requirements.lock` 构建；adapter 缺失、篡改、构建器不可用、构建失败或产物 lockfile 不匹配时，包只会回退为 `instruction_only_v1`，不会保留 `execution_ready`，也不会转而解析或信任包内 `erp_agent.yaml`。
- 执行器和 Docker runtime 已实现 `/skill`、`/adapter`、`/run/input.json` 三个固定只读装载；adapter argv 固定为 `python -I -B /adapter/entry.py`，并在健康检查前复核 source binding、adapter tree、lockfile 和 execution manifest。
- Skill operation/SSE/history 数据结构与前端 `SkillOperationPanel` 已支持可选 adapter ID/version；不会暴露本地目录、源码、Docker 参数或凭据。

### 12.2 已验证证据

| 验证范围 | 结果 | 说明 |
| --- | --- | --- |
| 全量后端测试 | `409 passed, 12 skipped` | `uv run python -m unittest discover -s src/test -t . -q`；skip 均为显式环境门控的公网/Docker/应用 E2E，另有 Windows 当前账户不具备创建符号链接权限的安全测试 skip。 |
| 适配器/执行/构建定向回归 | `38 passed, 1 skipped` | 覆盖精确 source hash、tree hash、lockfile hash、adapter 固定 argv、只读 mount、原生 locked Profile 不回归，以及 adapter 构建不可用时不得降级信任包内执行清单。 |
| 前端 Skill panel | `8 passed` | `npx vitest run src/components/chat/__tests__/SkillOperationPanel.test.tsx --reporter=verbose`。 |
| TypeScript | 通过 | `npx tsc --noEmit`。 |
| 前端完整单测 | `46 passed` | `npx vitest run`。 |

### 12.3 仍未完成、不得混称为完成的验收

1. **A1 真实 Docker Builder E2E：** 当前未配置本轮 Builder wheelhouse、Linux Docker gate 与镜像 RepoDigest，因此仅完成 fake-Docker/离线契约；不得称真实 locked-dependency 构建平台已验收。
2. **C1 公开第三方 Skill 应用闭环：** 仓库没有新增虚构或未经审计的生产 adapter。必须先选定满足许可证、固定 revision/archive SHA-256、无凭据、可离线锁定依赖及既有 schema 映射条件的公开包，才可执行下载、构建、Docker、SSE、MongoDB 与浏览器验收。
3. **C2 完整升级/回滚矩阵：** 已覆盖 adapter source/tree/lock 负向绑定和 instruction-only fallback；正式生产 adapter 的升级、同源 rollback 与真实 Docker 组合场景待候选 adapter 固化后补齐。
