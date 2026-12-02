# 本地 Skill 受控执行入口实施计划

> For agentic workers: REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** 让符合受控执行契约的已激活本地 Skill 可被 Agent 实际运行、验证并展示结果；不满足条件的下载包必须明确失败，不能被误称为“可用”。

**Architecture:** 保留下载、暂存、确认、激活流程，在注册记录中增加执行清单和 execution_ready。后端用专用 LocalSkillExecutor 通过固定 Python argv 和一次性隔离运行环境执行 ACTIVE 版本；工具层将验证后的结果转换为 SkillOperation 和 WebEvidence，既有 SSE 与前端仅扩展状态显示。

**Tech Stack:** Python 3.13、Pydantic、LangChain tools、FastAPI SSE、MongoDB、Docker 或等价短生命周期隔离运行时、React/Next.js、Vitest、unittest。

**Spec:** doc/本地Skill受控执行入口详细设计.md

## 实施状态（2026-11-06）

| 任务 | 状态 | 说明 |
| --- | --- | --- |
| Task 1：执行契约 | 已完成 | 已限制 manifest、入口、输入与输出 JSON 协议。 |
| Task 2：生命周期授权 | 已完成 | 仅 `ACTIVE + execution_ready` 的唯一记录可执行，并校验 active 目录 hash。 |
| Task 3：隔离执行器 | 已完成 | 固定 argv 与受限运行请求已经实现；默认没有部署运行时会 fail closed。 |
| Task 4：工具与路由 | 已完成 | `run_local_skill` 已注册，且与 SkillHub 和普通网页搜索严格分流。 |
| Task 5：SSE 与前端 | 已完成 | 同一操作的最终状态会覆盖持久化记录，页面区分未就绪、执行中、空结果和环境错误。 |
| Task 6：回归与运行说明 | 部分完成 | 确定性后端、前端和构建验证完成；真实联网执行验收等待部署提供隔离 runtime 与受控公网出口。 |

**Ruling：** 不以现有共享 Agent 沙箱、ERP 服务或 fake runtime 冒充真实联网执行验收。这样会保持功能默认关闭，但避免第三方 Skill 获得项目目录、凭据或不受控网络访问。

## Global Constraints

- 仅在 E:/CODE/Harness/ERP-AGENT-local-test-erp 工作区实施；不修改真实 .env、不写 Token、不占用 8000 端口。
- 保留用户当前未提交改动；每个提交只包含本计划明确列出的任务文件。
- 第一版仅支持 python_stdlib、json_v1、JSON 输入输出和空 dependencies 的本地包；不安装依赖、不支持 Shell、Node、浏览器或系统二进制。
- Agent 只能传 skill_id 和业务 JSON，不能传命令、入口路径、解释器、flags、环境变量、镜像、超时或网络规则。
- 禁止复用 CustomOpenSandbox.execute(command: str) 或长期 ERP Agent 沙箱运行第三方包。
- 隔离运行时、固定镜像或受控公网出口不可用时必须 fail closed；不能静默改走 web_search 或 SkillHub。
- SkillHub @namespace/skill 只走 run_skillhub_skill；普通搜索只走 web_search；本地可执行包只走 run_local_skill。
- 仅含通过 URL/SSRF 校验来源的结果可作为网页证据；空结果只是“执行成功但无可验证来源”。

## 文件职责图

| 文件 | 实施后责任 |
| --- | --- |
| src/agent/skills/execution_contracts.py（新增） | 执行清单、内置输入输出 schema、严格 manifest 解析 |
| src/agent/skills/local_executor.py（新增） | ACTIVE 完整性校验、固定 argv、一次性隔离环境、超时与输出处理 |
| src/agent/skills/contracts.py | SkillRecord 的 manifest、执行就绪与错误字段 |
| src/agent/skills/preflight.py、lifecycle_service.py、registry.py | 预检、激活、hash、execution_ready 与唯一 ACTIVE 查询 |
| src/agent/config.py | 本地执行总开关、固定镜像、超时和输出限制 |
| src/agent/tools/local_skill.py | run_local_skill 工具、结构化失败和 WebEvidence 映射 |
| src/agent/main_agent.py、memory/prompts.py、skills/router.py | 工具注册及三条能力路径的强制分流 |
| src/api_view/api/chat.py、src/agent/schema.py | 复用 artifact/SSE 机制，必要时收紧去重和序列化 |
| frontend/src/components/chat/SkillOperationPanel.tsx | 区分下载、启用、可执行、运行、空结果与失败 |
| src/test/test_local_skill_execution_*.py（新增） | 执行契约、执行器、工具、SSE 的确定性测试 |

---

### Task 1: 执行清单、输入与输出契约

**Files:**

- Create: src/agent/skills/execution_contracts.py
- Modify: src/agent/skills/contracts.py
- Create: src/test/test_local_skill_execution_contracts.py

**Interfaces:**

    class LocalSkillExecutionManifest(BaseModel):
        kind: Literal["local_executable"]
        protocol: Literal["json_v1"]
        runtime: Literal["python_stdlib"]
        entrypoint: str
        input_schema: Literal["local_web_search_request_v1"]
        output_schema: Literal["local_web_search_results_v1"]
        timeout_seconds: int
        max_output_bytes: int
        network_policy: Literal["public_web_v1"]
        dependencies: list[str]

    def parse_execution_manifest(skill_markdown: str) -> LocalSkillExecutionManifest: ...
    def validate_local_skill_input(manifest, payload) -> BaseModel: ...
    def validate_local_skill_output(manifest, stdout: bytes) -> BaseModel: ...

- SkillRecord 新增 execution_manifest: dict | None、execution_ready: bool = False、execution_error_code: str | None。
- query 去空白后长度为 1..500，输入 JSON 不超过 8 KB 且拒绝额外字段；输出最多 20 条结果且 stdout 必须为唯一 UTF-8 JSON 文档。

- [ ] **Step 1: 写失败测试。** 覆盖缺少 erp_agent、未知字段、非空依赖、绝对路径或 .. 或非 .py 入口、超时大于 60、输出上限大于 200 KB、额外输入字段、JSON 前后杂质、非法 URL、超量结果和空结果。

        with self.assertRaisesRegex(ValueError, "dependencies_unsupported"):
            parse_execution_manifest(_manifest(dependencies=["requests"]))
        with self.assertRaisesRegex(ValueError, "invalid_entrypoint"):
            parse_execution_manifest(_manifest(entrypoint="../outside.py"))

- [ ] **Step 2: 运行失败测试。**

    uv run python -m unittest src.test.test_local_skill_execution_contracts -v

Expected: 模块尚不存在，现有代码没有 executable manifest 的强约束。

- [ ] **Step 3: 实现严格解析。** 仅读取 SKILL.md YAML frontmatter 的 erp_agent；所有允许字段、范围、空依赖、相对 .py 入口和内置 schema 名称必须在单一解析点校验。不要接受自定义 schema、命令模板、CLI flags 或环境变量。

- [ ] **Step 4: 实现 JSON 模型校验。** 输入输出使用内置 Pydantic 模型；HTTP/HTTPS、无用户名密码和字段长度在本层检查，DNS、重定向和私网阻断留给 Task 5 的证据策略。

- [ ] **Step 5: 运行通过测试并提交。**

    uv run python -m unittest src.test.test_local_skill_execution_contracts -v
    git add src/agent/skills/execution_contracts.py src/agent/skills/contracts.py src/test/test_local_skill_execution_contracts.py
    git commit -m "feat(skills): define controlled local execution contracts"

### Task 2: 执行就绪生命周期与注册表授权

**Files:**

- Modify: src/agent/skills/package_validator.py
- Modify: src/agent/skills/preflight.py
- Modify: src/agent/skills/lifecycle_service.py
- Modify: src/agent/skills/registry.py
- Test: src/test/test_skill_preflight.py
- Test: src/test/test_skill_lifecycle_service.py
- Test: src/test/test_skill_registry.py

**Interfaces:**

    async def get_active_executable(self, skill_id: str) -> SkillRecord: ...
    async def mark_execution_readiness(
        self, skill_id: str, version: str, *, manifest: dict | None,
        ready: bool, error_code: str | None,
    ) -> SkillRecord: ...

- ACTIVE 只表示当前版本可被说明加载器读取；仅 ACTIVE 加 execution_ready=True 可被执行。

- [ ] **Step 1: 写失败测试。** 断言完整标准库包激活后为可执行；只有 SKILL.md 的说明包可 ACTIVE 但不可执行；requirements.txt 或 manifest dependencies 非空时不可执行；目录 hash 不一致时拒绝；新版本预检失败不能破坏旧 ACTIVE 版本。

        record = await registry.get_active_executable("multi-search")
        self.assertTrue(record.execution_ready)
        self.assertEqual(record.execution_manifest["runtime"], "python_stdlib")

- [ ] **Step 2: 运行失败测试。**

    uv run python -m unittest src.test.test_skill_preflight src.test.test_skill_lifecycle_service src.test.test_skill_registry -v

Expected: 当前 registry 不能表达或查询执行就绪。

- [ ] **Step 3: 扩展静态预检。** 复用 Task 1 parser 读取暂存 SKILL.md，验证入口在包内、是普通 .py 文件且非 symlink；保存 manifest 摘要、风险和不可执行错误码。预检不得执行脚本、访问公网或安装依赖。

- [ ] **Step 4: 激活时维护完整性。** 复制至 active/skill-id/version 后重算版本目录 hash；只在 manifest、入口、schema、依赖与策略均通过时写 execution_ready=True。说明型 Skill 可 ACTIVE，但必须保留不可执行错误码。

- [ ] **Step 5: 实现唯一可执行版本查询。** MongoDB 查询必须使用 status == ACTIVE and execution_ready == true；不扫描目录自动注册历史下载。保留旧 ACTIVE 版本，直到新版本完整激活成功。

- [ ] **Step 6: 运行通过测试并提交。**

    uv run python -m unittest src.test.test_skill_preflight src.test.test_skill_lifecycle_service src.test.test_skill_registry src.test.test_skill_package_validator -v
    git add src/agent/skills/package_validator.py src/agent/skills/preflight.py src/agent/skills/lifecycle_service.py src/agent/skills/registry.py src/test/test_skill_preflight.py src/test/test_skill_lifecycle_service.py src/test/test_skill_registry.py
    git commit -m "feat(skills): track executable local skill versions"

### Task 3: 受控运行时配置与隔离执行器

**Files:**

- Modify: src/agent/config.py
- Create: src/agent/skills/local_executor.py
- Create: src/test/test_local_skill_executor.py

**Interfaces:**

    class LocalSkillExecutor(Protocol):
        async def run(
            self, *, record: SkillRecord,
            execution_manifest: LocalSkillExecutionManifest,
            input_data: LocalWebSearchRequest,
        ) -> LocalSkillExecutionResult: ...

- 新配置：LOCAL_SKILL_EXECUTION_ENABLED=false、LOCAL_SKILL_RUNTIME_IMAGE 默认空、LOCAL_SKILL_TIMEOUT_SECONDS 范围 1..60、LOCAL_SKILL_MAX_OUTPUT_BYTES 范围 1024..204800。
- 服务端固定 argv：["python", "-I", "-B", "/skill/<entrypoint>"]；输入固定为 /run/input.json。

- [ ] **Step 1: 写失败测试。** 使用 fake isolated runtime 记录 argv、挂载和限制，断言无 shell 字符串、只读 Skill 挂载、独立输入目录、非 root、网络策略和资源限制均由服务端决定。覆盖开关关闭、镜像缺失、hash 不一致、超时、stdout 超限、非零退出和非法 JSON。

        result = await executor.run(record=record, execution_manifest=manifest, input_data=request)
        self.assertEqual(result.error_code, "sandbox_unavailable")
        runner.run.assert_not_called()

- [ ] **Step 2: 运行失败测试。**

    uv run python -m unittest src.test.test_local_skill_executor -v

Expected: 专用执行器不存在；不能用现有共享 sandbox 充当替代。

- [ ] **Step 3: 定义窄隔离适配器并实现前置校验。** 创建 IsolatedSkillRuntime.run(argv, mounts, limits, network_policy)；生产实现只能启动短生命周期容器或等价隔离实例，测试可注入 fake。执行前重复检查 ACTIVE、ready、hash、active-root containment 与入口普通文件。

- [ ] **Step 4: 固定资源与敏感数据边界。** 强制只读根和 Skill 挂载、非 root、drop capabilities、CPU/内存/PID/文件/stdout 限制；不得挂载项目目录、用户目录、.env、Mongo、ERP 凭据或 Docker socket。失败诊断只返回安全错误码和摘要。

- [ ] **Step 5: 强制网络 fail-closed。** public_web_v1 必须由隔离 egress adapter 明确实施私网、loopback、metadata、DNS rebinding 和重定向阻断；无法证明可用时返回 network_policy_unavailable。

- [ ] **Step 6: 运行通过测试并提交。**

    uv run python -m unittest src.test.test_local_skill_executor -v
    git add src/agent/config.py src/agent/skills/local_executor.py src/test/test_local_skill_executor.py
    git commit -m "feat(skills): add isolated local skill executor"

### Task 4: run_local_skill 工具与严格路由

**Files:**

- Modify: src/agent/tools/local_skill.py
- Modify: src/agent/main_agent.py
- Modify: src/agent/memory/prompts.py
- Modify: src/agent/skills/router.py
- Test: src/test/test_local_skill_tool.py
- Test: src/test/test_main_agent_custom_tools.py
- Test: src/test/test_skill_request_router.py
- Test: src/test/test_tool_schema_contract.py

**Interface:**

    @tool(response_format="content_and_artifact")
    def run_local_skill(skill_id: str, input_json: str) -> tuple[str, dict]: ...

- artifact 固定为 skill_operation 和 web_evidence；失败不得携带网页证据；版本只能由 registry 选择唯一 ACTIVE 版本。

- [ ] **Step 1: 写失败测试。** 覆盖配置关闭、非法 ID、超长或非 JSON 输入、未注册、未 ACTIVE、ACTIVE 未 ready、执行器失败、空结果、有效来源、SkillHub 名称作为本地 ID，以及本地执行失败后不得自动 web_search。

        result = run_local_skill.invoke({"args": {"skill_id": "multi-search", "input_json": "{\"query\":\"轴承\"}"}})
        self.assertEqual(result.artifact["skill_operation"]["error_code"], "skill_not_active")

- [ ] **Step 2: 运行失败测试。**

    uv run python -m unittest src.test.test_local_skill_tool src.test.test_main_agent_custom_tools src.test.test_skill_request_router src.test.test_tool_schema_contract -v

Expected: 当前 Agent 没有该工具。

- [ ] **Step 3: 实现工具装配。** 增加 registry 和 executor provider；工具只调用 get_active_executable(skill_id) 和 Task 3 executor，绝不接收或构造 shell。SkillOperation 必须传递 skill_ref、稳定错误码和下一步动作。

- [ ] **Step 4: 映射经验证的证据。** 只有 Task 1 输出通过现有 EvidencePolicy 和 SSRF 校验且含来源时才构造 WebEvidence；query 与 searched_at 由服务端生成，provider 为 local_skill:skill-id。空结果 summary 必须写“执行完成，未取得可验证来源”。

- [ ] **Step 5: 注册工具并收紧路由。** 在 get_custom_tools 注册。提示词明确：指定已就绪本地包才调用它；@namespace/skill 仍用 run_skillhub_skill，普通搜索仍用 web_search，失败时不静默换路径。

- [ ] **Step 6: 运行通过测试并提交。**

    uv run python -m unittest src.test.test_local_skill_tool src.test.test_main_agent_custom_tools src.test.test_skill_request_router src.test.test_tool_schema_contract src.test.test_explicit_skill_fallback -v
    git add src/agent/tools/local_skill.py src/agent/main_agent.py src/agent/memory/prompts.py src/agent/skills/router.py src/test/test_local_skill_tool.py src/test/test_main_agent_custom_tools.py src/test/test_skill_request_router.py src/test/test_tool_schema_contract.py
    git commit -m "feat(agent): expose controlled local skill execution"

### Task 5: SSE、持久化与前端状态

**Files:**

- Modify: src/agent/schema.py（仅当状态模型实际需要时）
- Modify: src/api_view/api/chat.py（仅当契约测试证明需要时）
- Modify: frontend/src/components/chat/SkillOperationPanel.tsx
- Modify: frontend/src/components/chat/__tests__/SkillOperationPanel.test.tsx
- Test: src/test/test_skill_operation_contract.py
- Test: src/test/test_chat_stream_contract.py

**Interfaces:**

- SkillOperation 支持 running、succeeded、failed、active、installed_disabled；next_action 为 activate_skill、configure_runtime、retry 或 none。
- 复用既有 skill_operation、web_evidence、final_message SSE 事件，不暴露路径、stderr、token、镜像或容器信息。

- [ ] **Step 1: 写失败测试。** 后端 fake ToolMessage 先返回 running 再返回成功与来源，验证按 operation ID 覆盖状态且 assistant 历史保存最终 skill_operations 和 web_evidence。前端测试覆盖“已启用尚不可执行”“执行中”“成功有来源”“成功空结果”“隔离环境或依赖不支持失败”。

- [ ] **Step 2: 运行失败测试。**

    uv run python -m unittest src.test.test_skill_operation_contract src.test.test_chat_stream_contract -v
    Set-Location frontend
    npm test -- --run src/components/chat/__tests__/SkillOperationPanel.test.tsx

Expected: 现有面板不会区分 execution-ready、空结果和运行时缺失。

- [ ] **Step 3: 最小扩展后端结构化事件。** 保持 chat.py 现有 artifact 提取；仅当同一 operation ID 不能更新、持久化遗漏或 schema 拒绝状态时修复。完整 stderr 只写受控日志。

- [ ] **Step 4: 更新面板语义。** 明确展示“已启用，尚不可执行”“正在受控执行”“执行完成，未取得可验证来源”“隔离运行环境未配置”。不得将 installed_disabled 或 active 描述为可运行。

- [ ] **Step 5: 运行通过测试和构建并提交。**

    uv run python -m unittest src.test.test_skill_operation_contract src.test.test_chat_stream_contract -v
    Set-Location frontend
    npm test -- --run src/components/chat/__tests__/SkillOperationPanel.test.tsx
    npm run build
    git add src/agent/schema.py src/api_view/api/chat.py frontend/src/components/chat/SkillOperationPanel.tsx frontend/src/components/chat/__tests__/SkillOperationPanel.test.tsx src/test/test_skill_operation_contract.py src/test/test_chat_stream_contract.py
    git commit -m "feat(chat): show controlled local skill execution state"

### Task 6: 隔离环境验收、回归与运行说明

**Files:**

- Create: src/test/test_local_skill_execution_e2e.py
- Modify: README.md（仅新增开关与限制说明）
- Modify: doc/本地Skill受控执行入口详细设计.md（仅记录实施时确认的运行时限制）

- [ ] **Step 1: 写隔离 e2e 用例。** 新建仅标准库的 fixture Skill，读取固定 /run/input.json 并输出 JSON。测试：配置缺失返回 sandbox_unavailable；运行时可用时产生经验证来源；尝试访问项目路径、敏感环境变量或私网地址时被隔离策略阻止。

- [ ] **Step 2: 将环境依赖测试显式标记。** 无固定镜像或受控 egress 时 e2e 必须 skip 并报告缺失条件；禁止用共享 sandbox、ERP、真实 MongoDB 或 DashScope 代替验收。

- [ ] **Step 3: 运行项目回归。**

    uv run python -m unittest discover -s src/test -p "test_*.py" -v
    git diff --check
    Set-Location frontend
    npm test -- --run
    npm run build

Expected: 确定性测试全绿；只有真实隔离环境验收可以按依赖条件 skip，不能有未解释失败。

- [ ] **Step 4: 在可用隔离环境运行 e2e。** 不启动 8000 服务。

    uv run python -m unittest src.test.test_local_skill_execution_e2e -v

Expected: 标准库 Skill 的 ACTIVE 加 ready 版本可受控执行；没有基础设施时显示明确 skip，功能保持关闭。

- [ ] **Step 5: 更新最小运行说明并提交。** README 只描述开关、固定镜像、出口策略、支持范围与错误码；不得写 Token、镜像拉取命令或“任意下载 Skill 都能执行”的承诺。

    git add README.md doc/本地Skill受控执行入口详细设计.md src/test/test_local_skill_execution_e2e.py
    git commit -m "test(skills): verify controlled local execution rollout"

## 计划自审

- **设计覆盖：** Task 1 定义 manifest 和 JSON；Task 2 建立执行就绪授权；Task 3 建立隔离边界；Task 4 暴露唯一 Agent 工具和分流；Task 5 交付 SSE/前端状态；Task 6 完成可重复验证与文档。
- **安全边界：** 所有命令、路径、镜像、超时、环境和网络策略由服务端固定；没有任务允许模型或第三方 Skill 执行任意 shell。
- **失败语义：** 未注册、未激活、未就绪、依赖不支持、运行时缺失、网络策略缺失、超时、输出非法和无来源均有独立测试。
- **兼容性：** 新能力默认关闭，ERP、SkillHub 和普通网页搜索保持原路径；新基础设施不可用时安全降级。
- **工作区保护：** 实施前必须重新运行 git status --short；不得暂存、重置或覆盖用户已有改动。
