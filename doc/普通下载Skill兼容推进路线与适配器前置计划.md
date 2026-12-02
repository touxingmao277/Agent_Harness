# 普通下载 Skill 兼容推进路线与适配器前置计划

> **用途：** 本文将“普通下载 Skill 广泛兼容”中尚未实现或尚未验收的工作拆为两条可独立推进的主线，并明确适配器任务的边界、汇合条件、验收证据与后续扩展顺序。它是后续详细设计和任务划分的路线图，不替代已有的[普通下载 Skill 广泛兼容详细设计](E:\CODE\Harness\ERP-AGENT-local-test-erp\doc\普通下载Skill广泛兼容详细设计.md)与[普通下载 Skill 广泛兼容任务划分](E:\CODE\Harness\ERP-AGENT-local-test-erp\doc\普通下载Skill广泛兼容任务划分.md)。

**工作目录：** `E:\CODE\Harness\ERP-AGENT-local-test-erp`
**更新时间：** 2026-11-19
**当前状态：** 路线已确认，尚未进入适配器实现。阶段 0 的功能提交已完成；运行态 Skill 与验收数据边界仍待阶段 0.1 修复。
**关联持续计划：** [Skill 能力持续跟进任务计划](E:\CODE\Harness\ERP-AGENT-local-test-erp\doc\Skill能力持续跟进任务计划.md) 阶段 3、阶段 4 与阶段 5。

---

## 1. 当前结论与推进原则

当前项目已经完成两类能力：

1. `instruction_only_v1`：真实公开说明型 Skill 可以下载、暂存、预检、确认启用、按需加载到模型上下文，并完成了聊天 SSE、MongoDB 历史和浏览器刷新验收。
2. `python_locked_deps_json_v1`：锁定依赖的 Python 执行 Profile 已有构建、注册、执行约束和离线回归，但尚无公开第三方 Python Skill 的真实构建与聊天闭环证据。

未完成的根本原因不是 Docker 基线缺失，而是公开 Skill 通常不携带本项目所需的 `erp_agent.yaml`、精确 hash lockfile、免密钥固定 JSON 协议等执行契约。不能把内部 fixture 伪装成公开 Skill，也不能为了兼容率降低现有安全边界。

因此后续采用两条并行但不互相阻塞的推进线：

```text
主线 A：执行平台真实验收
    锁定依赖 Profile 的真实 Docker 构建与隔离验证
                    │
                    │ 不依赖适配器
                    ▼
      平台可用性的真实证据

主线 B：审核适配器 v1
    固定公开包 + 固定适配器 + 输入输出映射
                    │
                    │ 不改变主线 A 的安全边界
                    ▼
      可执行公开样本的受控契约

主线 A + 主线 B 汇合
                    ▼
公开 Python Skill 的真实闭环：下载 → 校验 → 构建 → Docker → SSE → 历史 → 浏览器刷新
```

### 1.1 全局硬性约束

1. 不提交 `data/`、下载缓存、日志、数据库文件或密钥；现有未提交成果先审查、按逻辑分批提交。
2. 不修改 ERP 供应商、零部件、库存、订单、MCP 业务接口或正常聊天路径。
3. 不执行第三方 `install.sh`、`setup.py`、`pyproject.toml` 构建、PowerShell、批处理或任意 Shell 安装命令。
4. 不降低固定 argv、非 root、只读根文件系统、`no-new-privileges`、cap-drop、资源限制、私网隔离、受控代理、输出限制、来源校验和容器清理要求。
5. 不允许下载包决定 Docker 参数、镜像、挂载、环境变量、网络 allowlist、代理或凭据。
6. “下载成功”“指令已加载”“构建成功”“代码已执行”必须是前端、SSE、历史和文档中的四个不同状态。
7. 适配器静态扫描不等同于恶意代码检测或安全认证；结论只能表述为“满足本项目受控 Profile 的已审核约束”。

---

## 2. 推进总览与阶段门槛

| 阶段 | 主线 | 交付物 | 可开始条件 | 完成门槛 | 不可宣称的结论 |
| --- | --- | --- | --- | --- | --- |
| 0 | 共用 | 当前功能与文档提交 | 当前工作区存在已实现成果 | 已提交 `367b00d` 并合并至本地 `main` 的 `836aa51`；`data/` 未纳入提交 | 不因提交而称第三方 Skill 可执行 |
| 0.1 | 共用 | 运行态 Skill 与验收数据边界修复 | 先检查活动/暂存目录、注册表引用和生成文件来源 | 测试 fixture 移至测试目录并使用临时根；运行态目录/生成数据有精确忽略规则；`.env.example` 覆盖 Builder 配置；无用户 Skill 被误删 | 不得仅凭 `.gitignore` 将已跟踪包称为已忽略或已清理 |
| A1 | 执行平台 | 锁定依赖 Profile 的真实 Docker 构建验收 | 0.1 完成；固定基础镜像 RepoDigest、可复现 wheelhouse、显式 E2E 门控可用 | 合法内部最小样本可真实构建、运行、清理；拒绝场景真实验证 | 不因内部样本而称公开 Skill 已兼容 |
| B1 | 适配器 | 适配器 v1 详细设计与任务划分 | 0/0.1 完成；选择一个候选公开包类别 | 数据模型、运行时装载、审核规则、回滚规则、测试边界获确认 | 不允许适配器成为任意命令执行器 |
| B2 | 适配器 | 适配器注册与预检实现 | B1 设计确认 | 适配器版本、包 hash、入口、固定 schema、权限全部绑定；不匹配稳定拒绝 | 不可把未适配包标为可执行 |
| C1 | 汇合 | 一个公开 Python 样本真实闭环 | A1 和 B2 完成；存在合规候选样本 | 真实下载到浏览器历史恢复的全链路通过 | 不可扩展为“所有公开 Skill 都能运行” |
| C2 | 汇合 | 兼容性回归样本库 | 可从 B1/B2 测试契约开始；不必等 C1 | 合法、非法、升级、回滚和隔离样本均有自动化回归；公开真实样本在后续补入矩阵 | 不能以单一成功样本替代矩阵 |
| D1 | 扩展 | `credential_bound_v1` | 有真实高价值且需密钥的样本 | 最小授权、短时注入、脱敏审计的闭环通过 | 不读取宿主 `.env` 或浏览器凭据 |
| D2 | 扩展 | `node_locked_deps_json_v1` | Node CLI 为兼容性主要缺口 | 固定 Node 镜像、锁文件、无 postinstall 的闭环通过 | 不将 Python 规则直接套到 Node |
| D3 | 扩展 | MCP / 远程 HTTP / 浏览器 Profile | 有明确业务需求与单独威胁模型 | 各 Profile 的独立安全和真实 E2E 通过 | 不把长期服务和浏览器自动化混入 Python CLI Profile |
| E | 诊断与交付 | 审计、运行诊断、完整交付验收 | 至少一个公开可执行样本已通过 C1 | 错误 ID 可关联脱敏运行摘要；完整回归和交付清单通过 | 不将静态检查包装为安全认证 |

---

## 3. 阶段 0：固化当前成果（已完成）

### 目标

说明型加载能力、锁定依赖 Profile、测试和推进文档已提交并合并。本阶段保留提交证据；不再把已完成提交工作列为当前阻塞。

### 执行步骤

1. 提交 `367b00d feat: add controlled local skill profiles`，合并提交为 `836aa51 Merge branch 'codex/local-test-erp'`。
2. 合并后后端 396 passed、11 skipped；前端 46 passed；TypeScript 检查通过；`git diff --check` 通过。
3. `data/` 未提交；目标 `main` 工作树原有 ERP 文档改动和 `download/` 保持不变。

### 完成证据

- 阶段 0 已完成，不代表运行态目录卫生已完成；后者单独由阶段 0.1 处理。
- 阶段 0.1 前不得运行会清理 `src/skills/active` 或 `src/skills/staging` 的脚本。
- 持续跟进计划的阶段 3 状态仍保持“进行中”，不因代码提交提前标记完成。

## 3.1 阶段 0.1：运行数据边界修复

### 目标

防止验收 fixture、下载 Skill、运行日志和临时数据被误提交；同时保护用户实际安装的 Skill，不把“清理仓库”变成删除用户数据。

### 执行步骤

1. 只读盘点 `src/skills/active/`、`src/skills/staging/`、`data/`、注册表和 MongoDB 中记录的路径/Skill ID；识别已跟踪文件、验收 fixture 和无法判定归属的用户包。
2. 将已确认属于验收用途的 `fixture-acceptance-local-topology` 迁至 `src/test/fixtures/`；修改测试，使其复制到临时 active/staging 根。不得删除或覆盖其他包；来源不明的包保留并报告。
3. 为 `src/skills/active/`、`src/skills/staging/` 和明确的验收产物增加精确 `.gitignore` 规则；对原来已跟踪的验收 fixture，先迁移并审查 Git diff，再解除跟踪。忽略规则本身不能代替迁移和内容审查。
4. 仅忽略明确生成的 `data/acceptance-*`、PID/state、日志和已知临时脚本/产物；不泛化忽略所有 `data/*.py` 或 `data/*.ps1`，以免隐藏用户手工维护的分析脚本。
5. 在 `.env.example` 增加 `LOCAL_SKILL_LOCKED_DEPS_BUILDER_ENABLED`、`LOCAL_SKILL_LOCKED_DEPS_BASE_IMAGE`、`LOCAL_SKILL_LOCKED_DEPS_WHEELHOUSE` 的默认关闭/示例说明；只放非秘密占位值。
6. 更新持续计划和任务划分中的“fixture/目录已清理”表述，使其与实际 Git 跟踪和磁盘状态一致；重新运行相关定向测试、`git diff --check` 和状态检查。

### 完成门槛

- 已知验收 fixture 不再位于或被 Git 跟踪于运行态 active/staging 目录；测试通过临时目录创建运行态数据。
- 用户安装包和来源不明的包没有被删除或覆盖；其归属与处置记录清楚。
- 验收生成的 `data/` 文件按精确规则忽略；`git status` 不会把它们误作产品代码，也不隐藏用户任意脚本。
- `.env.example` 能指引 A1 所需的 Builder 配置，真实值仍由本地环境提供。

---

## 4. 主线 A：锁定依赖 Profile 的真实 Docker 验收

### A1. 目的

验证 `python_locked_deps_json_v1` 的构建器和执行器在真实 Docker 环境中符合代码中的隔离承诺。使用项目受控的最小样本是允许且必要的，因为本阶段验证的是运行平台，而不是公开第三方包兼容性。

### A2. 环境准备

1. 固定并记录 Builder 使用的基础镜像 registry RepoDigest；运行时镜像是 Builder 产出的本地镜像，其 Docker image config ID 以 `sha256:<64 hex>` 形式记录并用于执行绑定。禁止用浮动 tag 作为验收凭据。
2. 用本地可复现、无需 PyPI 的方式生成 A1 专用最小测试 wheel，计算 wheel SHA-256 并生成精确 `requirements.lock`；将生成步骤和 hash 清单纳入测试证据。不得运行第三方包内构建脚本。
3. 启动或检查常驻本地受控 topology：私网、egress uplink、受控代理、受限 DNS/网络策略。
4. 在 `.env.example` 中确认有三个 Builder 变量的非秘密示例；显式设置真实 Docker E2E 门控和锁定依赖 Builder 配置。使用未被用户占用的临时端口，不停止或替换现有 `8000` 服务。

### A3. 正向真实 E2E

1. 使用内部最小合法 Python CLI fixture，其中输入、输出和依赖均固定为 JSON + lockfile 契约。
2. 执行“预检 → 确认启用 → 离线构建 → 运行”的真实容器链路。
3. 验证运行时仅使用记录的 package hash、lockfile hash、runtime image digest 和固定 argv。
4. 验证输出通过既有 schema，执行容器、临时构建上下文和临时网络资源按设计清理。成功生成且仍由 active Skill 注册记录引用的运行镜像必须保留，并记录本地 image config ID；仅删除明确标记为临时、且无注册记录引用的测试镜像。

### A4. 负向真实 E2E

| 场景 | 预期结果 |
| --- | --- |
| wheel 缺失或 hash 不匹配 | 在构建容器启动前或构建阶段明确失败，不生成 `execution_ready` 授权。 |
| lockfile 改为范围版本、缺 hash 或 URL 依赖 | 预检拒绝，不构建。 |
| 包含 `setup.py`、`pyproject.toml`、构建/安装脚本 | 预检拒绝，不构建。 |
| 已构建包的入口、包 hash、lockfile 或镜像 digest 被修改 | 运行前重新校验失败，不创建执行容器。 |
| 输出不符合 JSON schema | 执行受控失败，保留脱敏诊断并清理容器。 |
| 尝试私网、metadata、直连 IP、非 443 CONNECT 或危险重定向 | egress proxy 拒绝，容器和临时资源清理。 |

### A5. A1 完成门槛

完成后可作如下准确结论：

> `python_locked_deps_json_v1` 的真实 Docker 构建与执行平台已验收，可供匹配契约的受控样本使用。

完成后仍不得作如下结论：

> 公开下载的第三方 Python Skill 已普遍可执行。

---

## 5. 主线 B：审核适配器 v1

### B1. 适配器的作用

适配器是 ERP-AGENT 自己维护、审核和版本化的声明，不是修改第三方 Skill 的补丁，也不是通用 Shell 包装器。它的作用是将一个**固定版本的公开包**映射到一个现有的、受控的 Profile。

没有适配器时，公开 Skill 可以继续作为 `instruction_only_v1` 被加载；有适配器且全部绑定一致时，才有资格进入构建和执行预检。

### B2. 适配器 v1 的最小范围

v1 只覆盖以下场景：

- Python CLI；
- 固定公开来源、固定 tag 或 commit、固定包 SHA-256；
- 免密钥；
- `python_locked_deps_json_v1`；
- 将公开包适配到当前固定 JSON schema：`local_web_search_request_v1` → `local_web_search_results_v1`；
- 受现有 `public_web_v1` 网络策略和资源上限约束。

v1 不支持任意自定义 schema 注册。公开 Skill 的原生输入/输出若不同，必须由审核适配器映射到上述既有 schema；无法无损、确定地映射时，该包不得进入此 Profile。

v1 明确不支持 Node、浏览器自动化、MCP stdio、远程服务、长期进程、任意 Shell、任意 Docker 参数、宿主挂载、Docker socket、宿主环境变量及宿主凭据读取。

### B3. 适配器记录的强制字段

```yaml
adapter_id: public-python-example
adapter_version: 1
source:
  url: https://example.invalid/owner/repo/archive/<commit>.tar.gz
  commit: <immutable-commit>
  package_sha256: <sha256>
profile: python_locked_deps_json_v1
entrypoint:
  module_or_file: entry.py
  argv: []
input_schema: local_web_search_request_v1
output_schema: local_web_search_results_v1
network_policy: public_web_v1
credential_policy: none
dependency_lock:
  filename: requirements.lock
  sha256: <sha256>
adapter_files_sha256: <sha256>
limits:
  timeout_seconds: 30
  max_output_bytes: 65536
```

适配器输入/输出映射必须由受审核的代码或受限声明完成，不能由下载包内任意脚本、任意模板表达式或模型生成的参数决定。适配器记录中的 entrypoint、schema 名和权限均由服务端注册表固定；下载包不能覆写它们。

### B3.1 执行覆盖层与容器装载模型

公开包通常没有 `erp_agent.yaml` 和本项目要求的 lockfile，因此 v1 采用由 ERP-AGENT 审核并维护的**适配器执行覆盖层**，而不是修改原包：

- 原始公开 Skill 包按 `package_sha256` 只读挂载至 `/skill`，内容 hash 始终只针对原包计算。
- 适配器入口文件和受限声明存放在服务端审核目录，按 `adapter_id + adapter_version + adapter_files_sha256` 查找并只读挂载至 `/adapter`。
- `requirements.lock`、Profile、固定 schema、权限策略和依赖清单来自该适配器的受控覆盖层，不要求原包含有 `erp_agent.yaml`；构建器使用这一覆盖层作为受信构建声明。
- 原包、适配器代码、适配器锁文件分别计算并绑定 hash；任何一项变化都会使旧预检/授权失效。
- 入口参数由服务端运行器根据已审核 Profile 和适配器版本生成，固定为 `python -I -B /adapter/entry.py`；不接受模型、Skill 包或适配器数据字段传入任意 argv。
- Docker 运行请求只允许原包 `/skill`、适配器 `/adapter` 和只读输入 `/run/input.json` 三类受限挂载；均为只读，禁止项目目录、用户目录、`.env`、Docker socket 和其他宿主路径。
- 适配器入口只负责调用固定原包入口并将固定输入/输出映射至现有 schema；不执行 shell，不调用包管理器，不改变网络策略。

上述模型会修改 `IsolatedRuntimeRequest`、本地执行器和 Docker runtime 的挂载/argv 契约。因此 B2 可以与 A1 的环境准备、wheelhouse 制备和候选包调查并行，但 B2 合入执行层后，A1 的正向、负向 Docker E2E 必须重跑，才能继续引用 A1 的验收结论。

### B4. 适配器 v1 的实现任务

1. **详细设计与审核规范：** 新建适配器详细设计，明确注册位置、数据模型、签名/版本策略、审核清单、错误码、回滚语义和测试矩阵。
2. **注册表：** 建立服务端只读的适配器目录或注册表；运行时只按 `adapter_id + adapter_version` 查找，不从下载包加载适配器逻辑。
3. **绑定校验：** 预检强制校验 `source.url`、commit、package SHA-256、Profile、入口、lockfile hash 与 runtime/base image 绑定；任一变化进入重新预检，旧授权失效。
4. **输入输出映射：** v1 只允许映射至既有 `local_web_search_request_v1` 与 `local_web_search_results_v1`；丢弃未知输入字段；输出先校验再写入聊天 artifact。
5. **权限收敛：** 适配器只能缩小或维持 Profile 权限，不能增加网络域名、文件读写、资源上限、环境变量或凭据权限。
6. **升级和回滚：** 新适配器版本默认未授权；需要重新预检和确认。回滚仅切回仍绑定同一包 hash 的已审核版本，否则停止执行并保留说明型加载能力。
7. **管理界面与历史：** 前端/SSE/历史中显示“适配器已匹配”与版本、来源摘要、拒绝原因；不得把“已下载”显示成“已执行”。
8. **失败回退：** 适配器缺失、hash 不匹配、schema 不兼容或预检失败时，原包仍可在满足说明型校验的前提下作为 `instruction_only_v1` 加载；绝不能授予执行权限，也不应因适配器失败删除或禁用原包。

### B5. 适配器 v1 的完成门槛

- 存在一份可审查的适配器记录，且已绑定一个不可变公开包。
- 原包 hash、commit、Profile、入口、lockfile、适配器版本任一不匹配时，均在构建或执行容器创建前拒绝。
- 适配器不能调用任意 shell，不能扩大 Profile 权限，不能读取宿主凭据。
- 有升级、回滚、错误绑定、协议不匹配的自动化回归。
- 适配器失败不会破坏原包的 `instruction_only_v1` 加载能力，且任何失败都不会保留 `execution_ready` 授权。

---

## 6. 汇合阶段：公开 Python Skill 的真实闭环

当 A1（包括 B2 后的 Docker 回归）和 B5 都完成，才能启动公开 Python Skill 的真实闭环。候选样本必须满足：许可证与来源可核验、固定版本/commit 可下载、无需私密 API Key、依赖可完全锁定并获得 wheelhouse、运行结果能确定地映射为现有固定 JSON schema。

### C1. 验收顺序

```text
不可变公开下载
  → package SHA-256 校验
  → 匹配审核适配器
  → 预检与人工确认
  → 离线 wheelhouse 构建
  → 真实 Docker 受控执行
  → 聊天 SSE Skill 操作与来源
  → MongoDB 历史读取
  → 浏览器刷新恢复
  → 清理临时容器、目录和测试记录
```

### C2. 成功判据

1. 前端准确显示来源、Profile、适配器版本和“已执行”状态；当只加载指令时仍显示“指令已加载”。
2. 聊天最终回答只使用已验证 artifact，不伪造第三方执行成功或来源。
3. MongoDB 历史在刷新后能恢复同一 Skill、适配器版本和操作状态。
4. Docker、临时目录和临时测试数据均清理；不泄漏完整网页正文、密钥、Cookie、Authorization、MongoDB URI 或宿主敏感路径。
5. 失败路径有稳定错误码和脱敏摘要；模型不得静默退回到不受控网页搜索或其他 Skill。

### C3. 阶段 3 可更新的结论

完成 C1 后，可声明：

> 已验证的固定公开 Python Skill 在匹配审核适配器后，可以通过 `python_locked_deps_json_v1` 受控构建和执行，并完成聊天、SSE、历史与浏览器刷新闭环。

仍不得声明：

> 市面上的大部分 Skill 都可以直接下载后执行。

---

## 7. 兼容性回归矩阵

适配器和 Profile 不能只依靠单个成功样本。兼容性回归骨架可在 B1/B2 期间先行，不必等待公开样本闭环；每新增一个 Profile、适配器或公开样本，都至少补充以下测试资产：

| 样本类别 | 验证目的 | 测试层级 |
| --- | --- | --- |
| 最小合法包 | 验证预检、构建、执行和 schema | 离线契约 + 显式 Docker E2E |
| 未锁依赖/错误 hash | 验证供应链约束 | 离线契约 |
| 动态安装/构建脚本 | 验证拒绝包内构建和安装 | 离线契约 |
| 需要凭据 | 验证 v1 不越权进入执行 | 离线契约 |
| 协议/输出不匹配 | 验证输入输出边界 | 离线契约 + Docker E2E |
| 适配器 hash/commit 不匹配 | 验证原包与适配器绑定 | 离线契约 |
| 适配器升级 | 验证旧授权失效、重新预检 | 离线契约 |
| 适配器回滚 | 验证只回退至相同包 hash 的审核版本 | 离线契约 |
| 公开样本真实链路 | 验证下载、构建、Docker、SSE、历史、刷新 | 显式 Docker E2E + HTTP/浏览器验收 |

兼容性矩阵记录的对象是“公开包固定版本 + 适配器固定版本 + Profile 固定版本”，而不是模糊的项目名或仓库主分支。

---

## 8. 后续 Profile 的进入条件与顺序

适配器 v1 只解决一部分 Python CLI 的包装差异，不能替代新的运行 Profile。建议按以下顺序扩展：

1. **`credential_bound_v1`：** 当有真实高价值 Skill 必须调用外部 API 时实施。必须具备按 Skill、域名和用途最小授权，短生命周期注入，脱敏审计，且禁止读取宿主 `.env`、浏览器凭据或 Docker 机密。
2. **`node_locked_deps_json_v1`：** 当兼容性矩阵显示 Node CLI 是主要缺口时实施。Node 的 lockfile、包管理器、生命周期脚本与二进制依赖必须单独设计，默认拒绝 `postinstall`。
3. **`mcp_stdio_v1` / `remote_http_v1`：** 当现有 HTTP/JSON CLI 无法满足远程服务或 MCP 需求时实施。需要单独定义协议 allowlist、身份认证、健康检查、流量限制和生命周期治理。
4. **浏览器自动化 Profile：** 最后实施。必须对目标域名、下载、文件上传、会话隔离、并发、时限、数据保留和审计建立独立模型。
5. **阶段 4 审计与运行诊断：** 与上述扩展并行推进，但至少要在第一个公开可执行样本通过 C1 后落地错误 ID 到脱敏运行摘要的关联。

---

## 9. 每一步的文档和确认方式

| 即将开始的工作 | 先产出什么 | 用户确认后做什么 | 完成后更新 |
| --- | --- | --- | --- |
| 阶段 0.1 运行数据边界 | 只读盘点清单及 fixture 来源确认 | 迁移已确认测试 fixture、补精确 ignore 和环境模板 | 本文、任务划分、持续计划、验收记录 |
| A1 真实 Docker 验收 | wheelhouse 生成规范、hash 清单格式、配置模板和验收步骤 | 配置 RepoDigest、Builder 门控，执行真实 E2E | 任务划分、持续计划、验收记录 |
| B1 适配器 v1 | 独立详细设计文档 | 生成独立任务划分 | 适配器设计、持续计划 |
| B2 适配器实现 | 任务划分中的逐项测试与实现 | 实现 `/adapter` 只读挂载、服务端 argv 与绑定校验；之后重跑 A1 E2E | 任务划分、持续计划、A1 回归证据 |
| C1 公开真实闭环 | 样本选择记录与不可变绑定清单 | 下载、构建、Docker、应用验收 | 兼容性矩阵、持续计划 |
| D/E 新 Profile 与审计 | 每个 Profile 单独详细设计 | 单独任务划分与实现 | 对应设计、任务和持续计划 |

任何涉及新 Profile、凭据、Node、浏览器、MCP 或长期服务的工作都必须新建详细设计和任务划分，不能直接塞进适配器 v1。

---

## 10. 当前建议的下一动作

当前推荐顺序为：

1. 完成阶段 0.1 运行数据边界修复：只读盘点并迁移已确认验收 fixture，保护用户包，补精确 `.gitignore` 和 `.env.example` Builder 配置。
2. 执行主线 A 的真实 Docker 构建/执行验收；使用本地可复现 wheelhouse 与内部最小样本，不把它表述为公开包兼容。
3. 在 A1 准备期间并行做公开 Python 候选清单调查，尽早验证许可证、固定 commit、依赖 wheel 可得性和结果映射可行性。
4. 新建“审核适配器 v1”详细设计，明确原始包与受控覆盖层分离、`/skill` 和 `/adapter` 只读挂载、固定服务端 argv、hash 绑定，以及只复用既有 input/output schema。
5. 用户确认设计后生成独立任务划分并实现；B2 修改 Docker runtime 后重跑 A1 的完整正反 E2E。
6. 选定固定版本公开样本，按 C1 完成真实闭环；若无合规样本，记录阻塞并保持 Profile 默认关闭，不放宽边界。
7. 从 B1/B2 起建立 C2 回归骨架；C1 成功后补入公开真实样本，再评估凭据、Node、MCP/远程服务、浏览器自动化和阶段 4 审计。

---

## 11. 更新记录

| 日期 | 变更 | 说明 |
| --- | --- | --- |
| 2026-11-19 | 新建推进路线 | 明确主线 A（真实 Docker 平台验收）与主线 B（审核适配器 v1）可独立推进，并以公开样本真实闭环作为汇合验收。 |
| 2026-11-19 | 根据外部可行性评审修正路线 | 补充运行态数据边界前置、可复现离线 wheelhouse、镜像摘要口径、适配器执行覆盖层与 `/adapter` 只读挂载、固定 argv、现有 schema 限制、失败回退和 B2 后重跑 A1 的要求；确认阶段 0 提交已完成。 |
