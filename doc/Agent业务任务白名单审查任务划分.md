# Agent 业务任务白名单审查实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 仅让已识别的采购业务任务触发 Harness rubric 审查，避免闲聊、未知输入和上一轮遗留状态驱动无关工具调用或模型返工。

**Architecture:** 在 `HarnessPhaseMiddleware` 中增加配置驱动的业务审查门控。每轮根据当前用户消息识别任务类型；命中白名单时注入专用 rubric，其他输入明确清除自动 rubric，使框架的 `RubricMiddleware` 进入 no-op 路径。保留订单恢复的业务上下文，并通过提示词、配置和流式持久化测试建立数据来源约束。

**Tech Stack:** Python 3.13、LangChain/LangGraph、DeepAgents `RubricMiddleware`、FastAPI SSE、MongoDB、`unittest`、PyYAML。

**Spec:** `doc/Agent业务任务白名单审查详细设计.md`

## Global Constraints

- 仅在 `E:/CODE/Harness/ERP-AGENT-local-test-erp` 工作区实施；不直接改动 `main`。
- 不修改 ERP、MCP、FastAPI HTTP/SSE 字段、MongoDB collection 结构或前端 API 契约。
- 只有 `supplier_lookup`、`supplier`、`inventory`、`order`、`order_status`、`analysis` 可被自动注入 rubric；`default` 绝不自动触发审查。
- 不对姓名、自我介绍、致谢或具体闲聊措辞维护特殊规则；未知输入默认安全降级为直接回答或澄清。
- 不因格式、审查或“数据完整”要求擅自调用 ERP/MCP 工具。
- 业务结果只使用本轮工具返回或后端明确提供的事实；没有来源的日期、金额、库存、状态和“实时”描述必须省略。
- 保留已有用户未提交改动，尤其是 `README.md`、`src/agent/config.py`、`src/api_view/api/chat.py`、现有 Python 测试、`data/` 和前端 Markdown 脚本。
- 不停止或占用 8000 端口；真实验收如需运行服务，复用用户已有进程或使用不冲突端口。

## 文件职责图

| 文件                                         | 实施后责任                                        |
| ------------------------------------------ | -------------------------------------------- |
| `src/agent/harness.py`                     | 当前轮任务类型、白名单判断、自动/显式审查来源、普通输入的 rubric 清理与阶段写入 |
| `src/agent/harness_config.yaml`            | 可审查任务白名单和各业务 rubric 的数据溯源条件                  |
| `src/agent/memory/prompts.py`              | 无业务意图不调用工具、事实必须有来源的模型行为约束                    |
| `src/test/test_harness_review_gate.py`（新增） | 不依赖模型/ERP 的纯门控、状态残留和订单恢复测试                   |
| `src/test/test_chat_stream_contract.py`    | fake Agent 下直接回答和业务回答的 SSE/持久化边界             |
| `src/test/test_all_tools.py`               | 保持开发脚本对“业务才有 rubric”的简要冒烟断言                  |

***

### Task 1: 配置驱动的业务审查门控

**Files:**

- Modify: `src/agent/harness_config.yaml`
- Modify: `src/agent/harness.py`
- Create: `src/test/test_harness_review_gate.py`

**Interfaces:**

- `is_reviewable_task(task_type: str, config: dict[str, Any]) -> bool`：仅当类型在 `review.reviewable_task_types` 中、类型不是 `default`、且存在非空同名专用 rubric 时返回 `True`。
- `build_rubric(task_type, config)` 仍可用于显式评审，但自动路径只在 `is_reviewable_task(...)` 为真时调用。
- 配置新增：

```yaml
review:
  max_iterations: 3
  model: null
  reviewable_task_types:
    - supplier_lookup
    - supplier
    - inventory
    - order
    - order_status
    - analysis
```

- 普通输入的 middleware 更新不含 `phase=planning`，且必须令 `RubricMiddleware` 读取到 falsy 的 `rubric`。
- [ ] **Step 1: 编写白名单门控的失败测试。** 新建 `src/test/test_harness_review_gate.py`，以真实 `HarnessPhaseMiddleware` 和 `HumanMessage` 测试以下行为：

```python
class TestReviewGate(unittest.TestCase):
    def setUp(self):
        self.middleware = HarnessPhaseMiddleware()

    def test_default_task_is_not_reviewable(self):
        updates = self.middleware.before_agent(
            {"messages": [HumanMessage(content="你好我叫user_a")]}, None
        )
        self.assertNotIn("rubric", updates)
        self.assertNotEqual(updates.get("phase"), "planning")

    def test_inventory_task_uses_its_named_rubric(self):
        updates = self.middleware.before_agent(
            {"messages": [HumanMessage(content="查看库存预警")]}, None
        )
        self.assertEqual(updates["phase"], "planning")
        self.assertIn("库存工具", updates["rubric"])

    def test_default_never_becomes_reviewable_when_config_has_default_rubric(self):
        self.assertFalse(is_reviewable_task("default", self.middleware._config))
```

- [ ] **Step 2: 运行失败测试，确认当前行为确实错误。**

Run:

```powershell
uv run python -m unittest src.test.test_harness_review_gate -v
```

Expected: `你好我叫user_a` 仍拿到 `default` rubric 或进入 `planning`，且 `is_reviewable_task` 尚未定义。

- [ ] **Step 3: 声明白名单并实现最小门控函数。** 在 YAML 的 `review` 下加入白名单；在 `harness.py` 的 `_DEFAULT_CONFIG` 同步加入空白名单，避免配置缺失时自动启用 `default`。实现函数时禁止 `default`，并验证类型同时存在于 YAML 的 `task_types` 和 `rubrics`：

```python
def is_reviewable_task(task_type: str, config: dict[str, Any]) -> bool:
    review = config.get("review", {})
    allowed = review.get("reviewable_task_types", []) if isinstance(review, dict) else []
    rubrics = config.get("rubrics", {})
    return (
        task_type != "default"
        and task_type in allowed
        and isinstance(rubrics.get(task_type), str)
        and bool(rubrics[task_type].strip())
    )
```

- [ ] **Step 4: 仅对白名单任务写入 planning/rubric。** 改造 `before_agent` 的自动路径：先计算 `task_type`，若可审查则返回 `{"phase": Phase.planning.value, "rubric": build_rubric(...)}`；否则不写 `phase=planning`，也不以 `build_rubric("default", ...)` 兜底。保留现有 `is_simple_conversation()`，但不要扩展为姓名或自我介绍识别。
- [ ] **Step 5: 运行测试确认通过并扩大覆盖。** 增加 `supplier_lookup`、`supplier`、`order`、`order_status`、`analysis` 的正例，以及 `谢谢`、`你能做什么`、`你记得我吗`、空输入的反例；运行：

```powershell
uv run python -m unittest src.test.test_harness_review_gate -v
```

Expected: 所有白名单类型获得自己的 rubric；所有非业务/未知输入均没有 rubric 且没有 planning。

- [ ] **Step 6: 提交 Task 1。**

```powershell
git add src/agent/harness.py src/agent/harness_config.yaml src/test/test_harness_review_gate.py
git commit -m "fix(harness): gate rubric review to business tasks"
```

### Task 2: 跨轮状态隔离与审批恢复

**Files:**

- Modify: `src/agent/harness.py`
- Modify: `src/test/test_harness_review_gate.py`

**Interfaces:**

- `HarnessPhaseState` 新增：

```python
review_origin: NotRequired[str | None]  # "auto" | "explicit" | None
force_review: NotRequired[bool]
```

- 自动白名单任务写 `review_origin="auto"`。
- 普通/未知新用户消息返回 `{"rubric": None, "review_origin": None}`，确保 `RubricMiddleware._prepare_evaluation()` 因 `not state.get("rubric")` 直接 no-op。
- 仅 `force_review is True` 且 `review_origin == "explicit"` 时保留调用方提供的 rubric。该字段不加入 HTTP 请求模型。
- 对 `Command(resume=...)` 场景，若没有新的 HumanMessage，则从最后一个真实用户消息重新识别业务类型；订单恢复必须获得 `order` rubric。
- [ ] **Step 1: 编写状态残留和恢复的失败测试。** 在同一测试文件加入：

```python
def test_non_business_next_turn_clears_prior_auto_rubric(self):
    state = {
        "messages": [
            HumanMessage(content="查看库存预警"),
            AIMessage(content="库存报告"),
            HumanMessage(content="谢谢"),
        ],
        "rubric": "旧的库存 rubric",
        "review_origin": "auto",
    }
    updates = self.middleware.before_agent(state, None)
    self.assertIsNone(updates["rubric"])
    self.assertIsNone(updates["review_origin"])
    self.assertNotIn("phase", updates)

def test_explicit_forced_rubric_is_preserved(self):
    state = {
        "messages": [HumanMessage(content="普通说明")],
        "rubric": "调用方显式评审标准",
        "review_origin": "explicit",
        "force_review": True,
    }
    updates = self.middleware.before_agent(state, None)
    self.assertNotIn("rubric", updates)
    self.assertEqual(updates["phase"], "planning")
```

为订单恢复构造没有新用户消息、最后一个真实用户消息为“创建采购订单”的 state，断言仍写入 `order` rubric。

- [ ] **Step 2: 运行失败测试。**

```powershell
uv run python -m unittest src.test.test_harness_review_gate.TestReviewGate -v
```

Expected: 当前 middleware 因 `state.get("rubric")` 直接保留旧 rubric，且无法区分自动/显式来源。

- [ ] **Step 3: 实现 review 来源状态和清除逻辑。** 为 `HarnessPhaseState` 增加上述字段。调整 `before_agent` 的顺序：显式强制评审优先；否则判定最新业务用户消息；自动业务任务覆盖旧自动 rubric 并标记 `auto`；非业务新用户消息显式写入 `rubric=None`、`review_origin=None`。不要把 `_rubric_status`、`_rubric_evaluations` 当作业务来源或向 HTTP 层暴露。
- [ ] **Step 4: 实现恢复识别的最小帮助函数。** 新增 `latest_business_task_type(messages, config)`：从末尾向前跳过 `lc_source="rubric_grader"` 的消息；返回最近一个可审查任务类型，找不到返回 `default`。仅当 state 表示恢复且没有新 HumanMessage 时使用它，避免把普通新输入错误绑定到旧订单。
- [ ] **Step 5: 运行门控测试和相关现有单测。**

```powershell
uv run python -m unittest src.test.test_harness_review_gate src.test.test_agent_tool_recovery -v
```

Expected: 普通新消息不会继承审查；订单状态专用 rubric 和订单恢复仍通过。

- [ ] **Step 6: 提交 Task 2。**

```powershell
git add src/agent/harness.py src/test/test_harness_review_gate.py
git commit -m "fix(harness): isolate automatic rubric state per turn"
```

### Task 3: 数据溯源约束与开发冒烟契约

**Files:**

- Modify: `src/agent/harness_config.yaml`
- Modify: `src/agent/memory/prompts.py`
- Modify: `src/test/test_all_tools.py`
- Modify: `src/test/test_harness_review_gate.py`

**Interfaces:**

- 每个自动审查的业务 rubric 都包含同一条事实来源约束：工具返回或后端上下文之外的日期、金额、状态、库存、统计值和“实时”描述必须省略。
- `MAIN_SYSTEM_PROMPT` 明确无业务意图时禁止为格式、建议或评分调用工具。
- `test_all_tools.py` 中的 `test_harness_rubric_only_for_task_requests()` 继续是可手工执行的开发冒烟检查，但断言白名单行为而非单一问候样例。
- [ ] **Step 1: 扩充 rubric 内容验证的失败测试。** 在 `TestReviewGate` 中读取配置并对每一个 `reviewable_task_types` 断言专用 rubric 存在且包含“工具返回”或“后端明确提供”的来源约束：

```python
def test_every_reviewable_rubric_requires_source_grounding(self):
    config = load_harness_config()
    for task_type in config["review"]["reviewable_task_types"]:
        rubric = config["rubrics"][task_type]
        self.assertIn("工具返回", rubric, task_type)
        self.assertIn("不得补造", rubric, task_type)
```

- [ ] **Step 2: 运行失败测试。**

```powershell
uv run python -m unittest src.test.test_harness_review_gate.TestReviewGate.test_every_reviewable_rubric_requires_source_grounding -v
```

Expected: 现有业务 rubric 尚未统一要求来源约束，测试失败。

- [ ] **Step 3: 更新专用 rubric，不激活 default 自动审查。** 为 `order_status`、`analysis`、`order`、`inventory`、`supplier`、`supplier_lookup` 各追加相同的来源约束。保留 `default` 文本仅作显式内部调用兼容，且不得将其加入白名单。
- [ ] **Step 4: 更新主 Agent 的直接对话约束。** 在 `MAIN_SYSTEM_PROMPT` 的核心流程前添加两条明确规则：无明确采购请求时直接答复或澄清，禁止调用 ERP/MCP/分析工具；业务事实无工具或后端来源时必须省略。不得添加姓名、称呼或其他个人信息正则。
- [ ] **Step 5: 更新开发冒烟断言并运行。** 修改 `test_harness_rubric_only_for_task_requests()`，使其验证“你好我叫XXX”无 rubric、“查询所有供应商”有 `supplier_lookup` rubric、“查看库存预警”有 `inventory` rubric。运行：

```powershell
uv run python -m unittest src.test.test_harness_review_gate -v
uv run python src/test/test_all_tools.py
```

Expected: 前一命令全绿；后一命令通过现有依赖检查。若 Docker、联网搜索或 MCP 环境未运行，记录外部环境失败，不以此替代门控单测。

- [ ] **Step 6: 提交 Task 3。**

```powershell
git add src/agent/harness_config.yaml src/agent/memory/prompts.py src/test/test_all_tools.py src/test/test_harness_review_gate.py
git commit -m "fix(agent): require sourced facts in reviewed responses"
```

### Task 4: SSE、持久化与真实环境回归

**Files:**

- Modify: `src/test/test_chat_stream_contract.py`
- Modify: `src/test/test_harness_review_gate.py`（仅在 Task 1-3 覆盖不足时）
- Do not modify: `src/api_view/api/chat.py`，除非契约测试证明无审查回答仍错误生成 review/tool 事件。

**Interfaces:**

- 直接回答的 fake Agent values 流只提供 `final_answer` 与 `phase=result`，不提供 `review_result` 或 ToolMessage。
- 该流结束后的 API 契约为：一条 `final_message`、一条 `done`；持久化 assistant 消息 `review is None`、`tool_calls == []`。
- 业务 fake Agent 保持既有 `review_result={"verdict": "satisfied"}` 与工具结果，证明新门控未改变结构化交付格式。
- [ ] **Step 1: 编写直接回答流的失败测试。** 在 `test_chat_stream_contract.py` 增加无工具 fake Agent：

```python
class _DirectReplyAgent:
    async def astream(self, **_kwargs):
        yield (), "values", {
            "phase": "result",
            "final_answer": "你好，user_a。请告诉我需要处理的采购事项。",
        }

async def test_direct_reply_has_no_review_or_tool_events(self):
    loader = _FakeLoader()
    loader.agent = _DirectReplyAgent()
    with patch("src.api_view.api.chat.agent_loader", loader):
        events = [_decode_sse(item) async for item in stream_chat_response("你好我叫user_a", "direct-1")]
    names = [item["event"] for item in events]
    self.assertEqual(names.count("final_message"), 1)
    self.assertNotIn("review_result", names)
    self.assertNotIn("tool_start", names)
    self.assertEqual(loader.saved_messages[-1]["tool_calls"], [])
    self.assertIsNone(loader.saved_messages[-1]["review"])
```

- [ ] **Step 2: 运行失败测试并确认失败原因。**

```powershell
uv run python -m unittest src.test.test_chat_stream_contract.TestStructuredChatStream.test_direct_reply_has_no_review_or_tool_events -v
```

Expected: 失败仅在 fake Agent 或当前流契约尚未覆盖直接回答分支，不得因真实模型、MongoDB 或 ERP 不可用失败。

- [ ] **Step 3: 以最小改动使契约通过。** 若 `chat.py` 已能从 `final_answer` 保存并发送无 review 的消息，只新增测试 fixture；若测试暴露 `review` 或工具事件由流层伪造，则只修正该伪造分支，不能在 `chat.py` 用文本正则判断“这是问候”。
- [ ] **Step 4: 运行后端自动化回归。**

```powershell
uv run python -m unittest src.test.test_harness_review_gate src.test.test_agent_tool_recovery src.test.test_chat_stream_contract -v
uv run python -m unittest discover -s src/test -p "test_*.py" -v
git diff --check
```

Expected: 全部项目内确定性测试通过；任何现有失败需按是否由本任务引入分类，不能忽略。

- [ ] **Step 5: 执行真实本地回归并查询 MongoDB。** 在用户已启动的本地依赖上，为每个场景使用全新 thread ID，避免旧 checkpoint 干扰：

```text
场景 A：你好我叫XXX
场景 B：查看库存预警
```

使用 `pymongo` 查询 `erp_agent.display_messages`、`erp_agent.harness_traces`：

```python
direct = db.display_messages.find_one({"thread_id": direct_thread})
assert direct["messages"][-1]["tool_calls"] == []
assert direct["messages"][-1]["review"] is None
trace = db.harness_traces.find_one({"thread_id": direct_thread})
assert not any(item["type"] == "review" for item in trace["trace"])
```

对场景 B 断言有 `inventory_warning` 工具记录和 review trace；最终正文不得包含工具未返回的“实时日期”。真实依赖未运行时，记录阻塞的服务与端口，不虚报验收成功。

- [ ] **Step 6: 提交 Task 4。**

```powershell
git add src/test/test_chat_stream_contract.py src/test/test_harness_review_gate.py
git commit -m "test(chat): cover direct replies without review"
```

## 计划自审

- **设计覆盖：** 白名单和 default 降级由 Task 1 实现；跨轮残留及订单恢复由 Task 2 实现；日期/事实来源约束由 Task 3 实现；SSE、MongoDB 和真实流程验收由 Task 4 实现。
- **状态一致性：** 自动审查的来源、显式内部审查和 RubricMiddleware 的 falsy `rubric` no-op 语义都在 Task 2 定义；普通输入不会仅因旧 state 再进入审查。
- **测试先行：** 每个行为变更都先给出确定性失败测试、失败命令、最小实现和通过命令；真实模型验收只作为自动化测试后的最终证明。
- **范围控制：** 未新增分类模型、接口、数据库 schema 或前端改造；`chat.py` 仅在 Task 4 的契约测试实际揭示流层缺陷时才允许最小修改。
- **工作区保护：** 本计划不暂存、回滚或覆盖当前已存在的用户改动；提交命令均只列出本任务文件。
