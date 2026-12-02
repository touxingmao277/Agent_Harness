# 聊天服务内部错误与遗留 Skill 扫描修复实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复触发记忆检索时的 MongoDB Store 接口异常，保证失败对话可诊断、可见，并阻止共享沙箱中的遗留 Skill 绕过受控注册表。

**Architecture:** 先以项目锁定的 LangGraph `BaseStore` 契约为准修复 MongoDB Store，再增强聊天 SSE 错误终态和失败轮次持久化，最后收敛 Agent 的本地 Skill 路由与沙箱同步边界。共享文件后端继续支持图表、报告和普通沙箱工作，不以提示词替代 `run_local_skill` 的运行时授权校验。

**Tech Stack:** Python 3.13、FastAPI、LangGraph 1.2.18、LangGraph Store、MongoDB/PyMongo、DeepAgents、unittest、Next.js 前端、Docker。

**Spec:** [聊天服务内部错误与遗留 Skill 扫描修复详细设计.md](聊天服务内部错误与遗留Skill扫描修复详细设计.md)

## Global Constraints

- 所有工作限定在 `E:\CODE\Harness\ERP-AGENT-local-test-erp`；不得改动另一个 Harness 工作区。
- 不使用或占用 `8000` 端口以外的新增服务端口；真实应用测试优先复用用户已运行服务，若需启动服务先检测端口，且不得停止未知进程。
- 不打印、复制或修改真实 `.env` 中的密钥；日志和 SSE 不得暴露 API Key、Mongo 凭据、完整堆栈或沙箱内部路径。
- 不删除 MongoDB 历史记录、LangGraph 检查点或 `erp-sandbox` 文件；容器遗留 Skill 只盘点和提出经确认的隔离/清理步骤。
- 保持现有 API 路径、MongoDB 文档结构、旧消息读取格式和既有 SSE 事件兼容；新增 SSE 字段必须为可选字段。
- 无全文/向量索引时不得把 Store 的 `query` 参数描述成语义检索；namespace、filter 和分页边界不得放宽。
- 普通 ERP/MCP、订单人工审批、图表/报告、普通文件操作、web_search、SkillHub 与受控本地 Skill 的既有授权边界必须通过回归测试。
- 所有行为修复先写失败测试，确认测试因目标问题失败后再实现；每项任务结束运行其定向测试。
- 真实 Docker/public-network E2E 只有在显式启用、digest 镜像和代理部署前置条件齐全后才运行；缺少前置条件须明确标为未执行，不能记为通过。

---

## 文件责任图

| 文件 | 责任 |
|---|---|
| `src/api_view/mongodb_store.py` | 自定义 LangGraph Store 的同步、异步、批量方法契约和 Mongo 查询实现 |
| `src/api_view/api/chat.py` | SSE 生命周期、错误终态、关联 ID 和失败轮次持久化 |
| `src/api_view/agent_loader.py` | 展示消息与会话读写；仅在失败消息保存需要公共辅助逻辑时调整 |
| `src/agent/memory/prompts.py` | Agent 的 Skill 路由规则和禁止通过共享文件工具发现/执行 Skill 的指令 |
| `src/agent/main_agent.py` | DeepAgent 后端/工具组装边界；保持共享文件功能，不把它当 Skill 授权源 |
| `src/agent/skills/skill_loader.py` | 只加载内置受信 Skill 与 Registry 活跃 Skill 的提示内容 |
| `src/agent/middlewares/skills_sync.py` | 仓库内置 Skill 到共享沙箱的同步；不赋予 Registry 包共享沙箱执行权限 |
| `src/agent/middlewares/skill_discovery_guard.py` | 拦截以共享文件工具发现或执行 Skill 的调用，不影响业务输出目录的正常文件操作 |
| `src/test/test_mongodb_store.py` | BaseStore 签名、结果项、筛选分页和 batch/abatch 契约 |
| `src/test/test_chat_stream_contract.py` | 聊天异常 SSE 终态、历史持久化、脱敏和取消语义 |
| `src/test/test_skill_routing_prompt.py` | Skill 路由提示约束 |
| `src/test/test_skill_prompt_boundary.py` | 只有内置/活跃 Registry Skill 才注入提示词 |
| `src/test/test_skills_sync.py` | 沙箱同步边界和普通文件工作流回归；若无该文件则扩展实际承载同步测试的模块 |
| `src/test/test_skill_discovery_guard.py` | 对根目录/Skill 目录扫描和共享沙箱脚本执行的拒绝，以及普通输出文件操作正向回归 |
| `frontend/src/**` 对应聊天事件处理模块 | 仅在现有 UI 无法展示失败轮次状态或关联 ID 时做向后兼容的最小扩展，实施前先定位真实组件 |
| `doc/遗留沙箱Skill只读盘点与迁移说明.md` | 记录只读盘点、备份、隔离和经确认后清理步骤；不自动执行删除 |

---

## Task 1: 修复 MongoDB Store 契约

**Files:**
- Modify: `src/api_view/mongodb_store.py`
- Create: `src/test/test_mongodb_store.py`

**Interfaces:**
- Consumes: 锁定依赖中的 `langgraph.store.base.BaseStore`。
- Produces: 与当前 BaseStore 兼容的 `search`、`asearch`、`batch`、`abatch` 参数和返回项；按实际 BaseStore 返回模型构造结果，不在方法之间私自采用不同语义。

- [ ] **Step 1: 编写 BaseStore 搜索契约失败测试**

  使用 `unittest` 和可控的假 Mongo collection，验证 `MongoDBStore.search(namespace_prefix, query=..., filter=..., limit=..., offset=..., refresh_ttl=...)` 可调用；同时验证 `asearch` 接受同样参数。断言当前实现因 `query`/`refresh_ttl` 未知参数而失败。

- [ ] **Step 2: 运行定向测试确认复现**

  Run: `uv run python -m unittest src.test.test_mongodb_store -v`

  Expected: 新增调用契约测试因 `unexpected keyword argument` 失败；其他测试不运行或不作为此步骤的验收依据。

- [ ] **Step 3: 覆盖真实结果模型与查询语义测试**

  从锁定环境读取 `BaseStore.search`、`BaseStore.asearch`、`BaseStore.list_namespaces` 和 `SearchItem`/相关项的精确签名与字段。测试应验证：namespace 前缀过滤、filter、排序、分页、`query=None`、非空 `query`、无 TTL 能力时 `refresh_ttl` 的明确行为，以及返回项必需时间戳/score 等字段。非空 `query` 不得改变 Mongo 查询范围或伪造相关度分数。

- [ ] **Step 4: 实现最小兼容层**

  同步与异步搜索采用一致参数并委托到同一查询逻辑；batch/abatch 搜索项完整透传选项。维持 namespace 和 filter 限定。按测试和当前 BaseStore 契约返回兼容的 Search 项。对本 Store 不支持的全文/向量排序明确作为兼容参数处理，代码注释说明其不提供语义排序。

- [ ] **Step 5: 运行 Store 与关联回归测试**

  Run: `uv run python -m unittest src.test.test_mongodb_store src.test.test_agent_loader_skill_refresh -v`

  Expected: 契约测试及 AgentLoader 的偏好/Skill Store 读取测试通过；旧有 namespace、key、value 读写格式保持不变。

- [ ] **Step 6: 提交独立变更**

  ```powershell
  git add src/api_view/mongodb_store.py src/test/test_mongodb_store.py
  git commit -m "fix(store): match LangGraph search contract"
  ```

**Deliverable:** 记忆中间件以 `query` 调用 Store 不再抛 TypeError；搜索参数、返回项与锁定 BaseStore 契约一致。

---

## Task 2: 聊天流错误诊断和失败轮次可见性

**Files:**
- Modify: `src/api_view/api/chat.py`
- Modify: `src/api_view/agent_loader.py`（确有必要时）
- Test: `src/test/test_chat_stream_contract.py`
- Conditionally modify: 实际承载 SSE `error` 事件及失败消息展示的前端组件与对应测试

**Interfaces:**
- Consumes: 现有 `sse_event(event, data)`、`display_messages` schema、历史 API 和 Store 兼容后的 Agent 流。
- Produces: 面向旧前端兼容的 SSE `error` 事件，新增可选 `error_id` 和稳定非敏感 `error_code`；一条失败消息包含用户输入和显式失败状态，不伪装成成功 assistant 答案。

- [ ] **Step 1: 增加错误 SSE 失败测试**

  扩展现有 `FailingAgent` 测试：使模型或 Agent 产生异常，断言唯一 `error` 与终态 `done`、thinking 恰好结束一次；断言 `error_id` 为非空关联标识、`error_code` 属于受控枚举，且错误事件不包含异常正文、堆栈或 `/workspace` 路径。

- [ ] **Step 2: 增加失败消息持久化失败测试**

  用 `_FakeLoader` 触发 Agent 异常，断言 `saved_messages` 中保留本轮 user 消息，assistant 失败状态明确，且未将部分 token 写成成功的完整回答。再令 `save_display_messages` 抛错，断言原 Agent 异常仍被日志/关联 ID 保存，异常处理不会递归或产生第二个未处理 SSE 错误。

- [ ] **Step 3: 运行聊天测试确认目标用例失败**

  Run: `uv run python -m unittest src.test.test_chat_stream_contract -v`

  Expected: 新增的 error_id/error_code 和失败消息持久化断言失败；既有普通回答、中断、同线程并发保护测试结果单独记录。

- [ ] **Step 4: 实现安全错误关联和终态**

  在 Agent 流普通异常路径生成随机 error_id；使用受控异常分类得到 `agent_store_error`、`agent_tool_error`、`agent_model_error` 或 `agent_internal_error`。日志记录 error_id、thread_id、异常类型和 traceback。SSE 只返回通用中文消息、error_id 和稳定错误码。保持 `thinking:end` 在 error 前、`done` 在 error 后，且只发一次。

- [ ] **Step 5: 实现失败轮次持久化**

  在异常路径以现有展示 schema 保存本轮 user 消息和明确的失败状态；若存在部分 assistant 文本，不将它标为成功结果。失败保存需隔离处理，避免持久化异常覆盖首次异常。恢复/中断流程维持现有“不要保存不完整 assistant 正文”的约束。

- [ ] **Step 6: 按需实现前端最小兼容显示**

  先查找实际 SSE error handler 和消息类型。若它只显示通用提示且历史 UI 无法辨别失败轮次，则增加可选 error_id 展示/复制或失败状态标记；旧服务器无新字段时仍使用原提示。使用现有前端测试脚本或新增定向测试覆盖有/无 error_id 两种 payload。

- [ ] **Step 7: 运行聊天和历史相关测试**

  Run: `uv run python -m unittest src.test.test_chat_stream_contract -v`

  Expected: 新旧消息、中断、失败和并发测试通过。历史 API 的真实序列化/页面验证在 Task 5 的应用级验收中执行，不创建并不存在的测试模块。

- [ ] **Step 8: 提交独立变更**

  ```powershell
  git add src/api_view/api/chat.py src/api_view/agent_loader.py src/test/test_chat_stream_contract.py
  git commit -m "fix(chat): persist and identify failed turns"
  ```

  若实际修改了前端文件，在提交前先用 `git status --short` 列出精确路径，再将该路径单独追加到 `git add`；禁止在命令中使用目录级通配或占位符。

**Deliverable:** Agent 运行错误不再让 thinking 状态悬挂；错误可用 error_id 查日志；用户问题失败后仍能在历史中看到明确失败状态。

---

## Task 3: 收敛本地 Skill 路由和沙箱发现边界

**Files:**
- Modify: `src/agent/memory/prompts.py`
- Modify: `src/agent/main_agent.py`（仅当 Agent 工具/后端组装需要最小边界调整）
- Modify: `src/agent/skills/skill_loader.py`（仅当当前活跃记录装载边界不足）
- Modify: `src/agent/middlewares/skills_sync.py`（仅当同步会把非授权包作为执行内容注入共享沙箱）
- Create: `src/agent/middlewares/skill_discovery_guard.py`
- Test: `src/test/test_skill_routing_prompt.py`
- Test: `src/test/test_skill_prompt_boundary.py`
- Test: `src/test/test_main_agent_custom_tools.py`
- Create or extend: `src/test/test_skills_sync.py`（以现有测试布局为准）
- Create: `src/test/test_skill_discovery_guard.py`

**Interfaces:**
- Consumes: `SkillRegistry.list_active()`、`get_active_executable()`、`run_local_skill(skill_id, input_json)` 和现有共享文件后端。
- Produces: 文件系统中存在的 Skill 包不会获得授权；活跃且 execution-ready 的 Skill 仍只通过 `run_local_skill` 调用受控执行器。

- [ ] **Step 1: 增加提示词边界失败测试**

  断言 Agent 规范明确禁止使用 `glob/ls/find/read_file/execute` 扫描或运行 Skill，且未激活/未就绪时不得静默降级到共享沙箱、SkillHub 或普通搜索。保留普通网页搜索和 SkillHub 路由既有断言。

- [ ] **Step 2: 增加遗留目录不授权测试**

  在临时 `skills_dir` 放置 `@legacy/multi-search-engine/SKILL.md` 和脚本，但不提供 active Registry 记录。断言 `load_builtin_and_active_skill_prompt()` 不注入该包；同时断言内置受信 Skill 和明确 ACTIVE 的测试 Skill 仍可注入。

- [ ] **Step 3: 增加同步边界和普通文件正向回归**

  用假 sandbox backend 验证 SkillsSyncMiddleware 只按设计同步仓库内置 Skill，不从容器任意目录扫描/恢复旧包；Agent 构造出的工具库存仍包括生成图表、报告及下载所需的正常文件能力。不要通过移除所有文件工具使测试“通过”。

- [ ] **Step 4: 增加共享沙箱 Skill 发现拦截失败测试**

  为新的 `SkillDiscoveryGuardMiddleware` 编写单元测试。构造 DeepAgent 文件工具调用请求，断言下列调用返回安全的 `ToolMessage(status="error")` 且不调用 handler：`glob` 的 `**/SKILL.md`、`ls` 的 `/`/`/skills`/`/persisted-skills`、读取 `SKILL.md`、以及包含 `/skills/`、`/src/skills/` 或 `/persisted-skills/` 的 `execute` 脚本调用。正向断言：`/workspace/output/report.md` 的普通文件读取和图表/报告输出相关调用仍会到达 handler。

- [ ] **Step 5: 运行定向测试确认失败**

  Run: `uv run python -m unittest src.test.test_skill_routing_prompt src.test.test_skill_prompt_boundary src.test.test_main_agent_custom_tools src.test.test_skills_sync src.test.test_skill_discovery_guard -v`

  Expected: 新增策略断言和 guard 中间件测试在旧实现上失败；其余工具清单正向测试维持现状。若同步测试模块实际名称不同，使用 `rg --files src/test | rg 'skill.*sync|sync.*skill'` 定位真实模块。

- [ ] **Step 6: 增加明确受控路由规则**

  在主提示词中规定：用户显式要求调用 Skill 时，先确认该 Skill 的受控 Registry 状态；活跃、execution-ready 的本地 Skill 只能调用 `run_local_skill`，其输入只包含业务 JSON；找不到授权记录时明确说明，不检查共享沙箱路径、不尝试 shell 执行、不切换工具路径。

- [ ] **Step 7: 实现运行时发现拦截与装载/同步边界**

  新增 `SkillDiscoveryGuardMiddleware`，在主 Agent 的 middleware 链中置于模型能够调用文件工具之前。它只拒绝把共享文件后端用于 Skill 发现或执行的精确定义调用，返回说明“本地 Skill 必须由受控注册表授权并通过 run_local_skill 调用”的安全 ToolMessage；不得执行原 handler。保持 Skill loader 仅遍历 builtin 目录和 Registry active 路径，并审查 SkillsSyncMiddleware/Agent backend 组装，确保旧沙箱文件不能成为隐式提示或执行源。不得删除用户上传文件、图表输出和报告目录，不得把全部普通 filesystem 工具移除。

- [ ] **Step 8: 运行路由和功能回归**

  Run: `uv run python -m unittest src.test.test_skill_routing_prompt src.test.test_skill_prompt_boundary src.test.test_main_agent_custom_tools src.test.test_skill_registry src.test.test_local_skill_tool src.test.test_local_skill_executor src.test.test_skills_sync src.test.test_skill_discovery_guard -v`

  Expected: Registry 未授权拒绝、已授权执行正向路径、web_search/SkillHub 分流、图表/报告文件能力均通过。

- [ ] **Step 9: 提交独立变更**

  ```powershell
  git add src/agent/memory/prompts.py src/agent/main_agent.py src/agent/skills/skill_loader.py src/agent/middlewares/skills_sync.py src/agent/middlewares/skill_discovery_guard.py
  git add src/test/test_skill_routing_prompt.py src/test/test_skill_prompt_boundary.py src/test/test_main_agent_custom_tools.py src/test/test_skills_sync.py src/test/test_skill_discovery_guard.py
  git commit -m "fix(skills): enforce registry-only execution path"
  ```

  仅暂存本任务实际修改的文件；如某个列出的现有文件未修改，`git add` 可以安全跳过它。禁止使用会把其他用户未提交文件一起加入的目录级暂存命令。

**Deliverable:** 共享沙箱目录不再作为 Skill 授权来源；普通文件、图表和报告工作流保留，注册表批准的本地 Skill 仍可受控执行。

---

## Task 4: 遗留沙箱 Skill 只读盘点和迁移说明

**Files:**
- Create: `doc/遗留沙箱Skill只读盘点与迁移说明.md`
- Test/Review: 仅文档自检，不清理容器

**Interfaces:**
- Consumes: `erp-sandbox` 中旧 `/skills/@zcwl/multi-search-engine` 目录这一已观察事实，以及 Task 3 的最终目录边界。
- Produces: 可由用户审阅后手动执行的只读盘点、备份、隔离/删除操作步骤和恢复方案。

- [ ] **Step 1: 写入只读盘点步骤**

  文档列出容器名、目录、文件清单、大小、修改时间、内容摘要的只读命令；说明先核对用户产物和依赖方。不得在盘点步骤运行删除或重建命令。

- [ ] **Step 2: 写入备份与隔离方案**

  明确先复制到独立备份位置并验证文件数/校验和；首选重命名或移出运行目录的可恢复隔离，而不是直接删除。给出只针对该包精确路径的示例，不使用 `/skills`、容器根目录或通配根目录作为递归删除目标。

- [ ] **Step 3: 写入手动清理和恢复门槛**

  把实际删除作为用户确认后的独立操作，列出执行前检查和恢复步骤；明确本修复不会自动清理 `erp-sandbox`、不会重建共享容器，也不会碰 MongoDB 注册表和历史会话。

- [ ] **Step 4: 自检迁移文档**

  检查每条命令目标是明确包路径；确保命令中没有未验证变量、根目录递归删除、数据库清空或容器整体移除。

**Deliverable:** 遗留文件有可审查、可恢复的用户主导迁移方案，不包含任何已执行的容器删除操作。

---

## Task 5: 全量测试与真实应用验收

**Files:**
- Modify: `doc/聊天服务内部错误与遗留Skill扫描修复实施记录.md`（验收完成后新增，记录真实命令和结果）
- No source edits unless verification exposes a failing regression; any such fix must return to its owning task and add a failing test first.

**Interfaces:**
- Consumes: Tasks 1–4 的独立交付和项目已有 MongoDB、后端、前端、Docker 测试环境。
- Produces: 可核验的测试报告、SSE/历史应用级验收记录，以及准确标记的剩余风险。

- [ ] **Step 1: 运行 Store、聊天和 Skill 定向套件**

  Run: `uv run python -m unittest src.test.test_mongodb_store src.test.test_chat_stream_contract src.test.test_skill_routing_prompt src.test.test_skill_prompt_boundary src.test.test_skill_registry src.test.test_local_skill_tool src.test.test_local_skill_executor -v`

  Expected: 全部通过；记录跳过项和原因。

- [ ] **Step 2: 运行完整测试套件**

  Run: `uv run python -m unittest discover -s src/test`

  Expected: 退出码为 0；若失败，保存失败用例/traceback，返回所属任务修复，不得通过删测试或放宽断言消除失败。

- [ ] **Step 3: 检查运行端口和项目实例**

  只读确认后端、前端的 PID、命令行和工作目录均指向 `ERP-AGENT-local-test-erp`。不得停止未知进程，不得占用 `8000`；需要重启时先确认 PID 所属和启动方式。

- [ ] **Step 4: 验证普通聊天及历史**

  使用运行中的本地 Web UI 发送普通问候及一个确实触发 Store 查询的请求。检查 SSE 含唯一 `final_message` 和终态 `done`，页面 thinking 关闭；调用 `/api/history/{thread_id}/messages` 确认 user/assistant 消息落库。

- [ ] **Step 5: 验证失败时的诊断和持久化**

  仅在隔离测试环境通过 mock/fault injection 制造 Store 或 Agent 错误。确认 UI 使用通用安全提示，包含可选 error_id；历史显示失败轮次和用户消息；服务器日志用同一 error_id 找到异常类型和 traceback，未泄露密钥或路径。

- [ ] **Step 6: 验证遗留 Skill 的负向路径**

  Registry 保持空或测试环境未激活该包，旧沙箱包存在时，发起明确的本地 Skill 状态询问。确认 Agent 不发出根目录 `glob/ls/find`，不执行脚本，且不静默 fallback。

- [ ] **Step 7: 验证受控 Skill 正向闭环**

  仅使用测试 Registry 记录和测试输入。确认暂存、预检、用户确认、激活、`run_local_skill`、受控 Docker 执行和结构化结果符合既有确认策略；不借用旧共享目录作为脚本来源。

- [ ] **Step 8: 运行真实 Docker E2E（满足门控时）**

  仅当 runtime 镜像和 egress proxy 镜像都使用 digest、代理健康、private egress network 可用且 `LOCAL_SKILL_DOCKER_E2E=true` 时运行：

  ```powershell
  uv run python -m unittest src.test.test_local_skill_execution_e2e -v
  ```

  Expected: 所有 E2E 测试通过且没有因环境缺失跳过；否则在记录中明确写“未验收”和具体缺失前置条件。

- [ ] **Step 9: 写入实施验收记录并检查工作区**

  记录提交 SHA、Python/依赖版本、真实命令、通过/失败/跳过计数、应用 UI/SSE/历史验证结果、Docker E2E 状态、未处理风险。执行 `git diff --check` 和逐文件 `git status --short`，不触碰无关未提交和未跟踪文件。

- [ ] **Step 10: 提交验收文档**

  ```powershell
  git add doc/聊天服务内部错误与遗留Skill扫描修复实施记录.md
  git commit -m "docs: record chat error repair acceptance"
  ```

**Deliverable:** 端到端测试结果可复现；所有未跑或被跳过的验收明确标记，不以单元测试代替真实 Web 或 Docker 验收。

---

## 依赖顺序与独立审查点

```text
Task 1 Store 契约修复
   └── Task 2 聊天错误持久化/诊断

Task 3 Skill 注册表边界 ── Task 4 遗留目录迁移说明

Task 1 + Task 2 + Task 3 + Task 4 ── Task 5 全量和应用级验收
```

- Task 1、Task 3 可分别审查，但不并行修改共享的 `main_agent.py`、Skill prompt 或测试文件。
- Task 2 依赖 Task 1 的 Store 契约修复，以免把 Store 的原始异常误判为聊天 UI 问题。
- Task 4 根据 Task 3 最终目录边界编写；不包含自动清理动作。
- Task 5 是最终门禁，不能因前四项单测通过而提前声明完成。

## 实施中止条件

- 若当前依赖锁定版本和运行服务的 BaseStore 签名不一致，先记录运行环境差异并确定服务进程依赖来源，再实现兼容；不得只按开发虚拟环境推断运行中服务。
- 若 `query` 无索引语义会影响偏好/Skill 记忆的正确性，暂停 Store 语义实现并回到详细设计澄清；不得把“接收参数但忽略”伪装为完成。
- 若失败消息 schema 需要破坏性历史迁移，停止该方案，改为向后兼容字段；不批量重写旧文档。
- 若只有移除共享文件工具才能阻止扫描，必须先证明对图表/报告文件链路的影响并提出独立设计；本计划不授权整体移除。
- 若需重建、删除 `erp-sandbox` 或删除旧 Skill 包，停止自动操作，向用户提供已验证的精确目标、备份和恢复步骤并等待明确授权。
