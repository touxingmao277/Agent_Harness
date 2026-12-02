# Agent 业务任务白名单审查详细设计

## 1. 背景与问题

当前 `HarnessPhaseMiddleware` 对除少量正则匹配的问候外的所有输入注入 `default` rubric。`default` rubric 要求真实工具调用、表格、金额/日期格式和可执行建议。

这使不含采购意图的输入也会进入“规划 -> 审查 -> 返工”循环。例如用户输入“你好我叫XXX”后，模型先正常问候；审查器因没有工具和业务数据判定 `needs_revision`，模型为了通过评分自行调用 `inventory_warning`，最终产生无关的库存报告。

本设计将“是否应触发业务审查”改为业务任务白名单判断。它不依赖姓名、自我介绍或任意个体化语句的正则特例。

## 2. 目标与边界

### 2.1 目标

1. 只有确定的采购业务任务才注入 rubric、进入 Planning 和 Review。
2. 自我介绍、致谢、闲聊、能力咨询和无法识别为采购任务的普通问题直接回复，不因评审要求调用 ERP/MCP 工具。
3. 同一 thread 的上一轮业务 rubric 不得污染后一轮普通对话。
4. 订单人工审批恢复仍应继承该订单操作对应的业务审查上下文。
5. 业务答案中的金额、日期、结论都必须能追溯到工具返回或后端明确提供的执行上下文；缺失时不得补造。

### 2.2 非目标

- 不新增用户登录、意图识别模型、向量检索或独立分类服务。
- 不改变 ERP、MCP、SSE、MongoDB 的 API 契约。
- 不把“你好我叫某人”“我叫某人”“我是某人”维护成单独白名单；这些输入因不是业务任务而自然跳过审查。
- 不尝试让 Agent 猜测用户的隐含采购需求。无法确定时，直接回答或提出澄清问题。

## 3. 设计原则

1. **白名单优先。** 审查是有成本且会驱动模型返工的业务流程，只能由已识别的业务类型触发；`default` 不是“所有其他输入都应审查”的兜底。
2. **按本轮输入决策。** 每次 `before_agent` 只根据本轮最新的用户消息判断，不能因 state 中遗留 rubric 再次审查。
3. **不以工具调用补足意图。** 当用户没有请求业务操作时，不得以“获取一些真实数据”为理由调用库存、供应商、订单工具。
4. **来源优先于格式。** 格式正确的日期或金额不等于真实数据；无来源字段必须省略。

## 4. 任务分类与审查门控

### 4.1 可审查业务任务白名单

下列 `task_type` 是本期唯一允许自动注入 rubric 的类型：

| task\_type        | 典型用户意图                 | 审查行为        |
| ----------------- | ---------------------- | ----------- |
| `supplier_lookup` | 查询、分页、列出供应商            | 查询 rubric   |
| `supplier`        | 供应商信用、合作、选择或对比         | 供应商 rubric  |
| `inventory`       | 库存、预警、盘点、入库、出库         | 库存 rubric   |
| `order`           | 创建、修改、审批采购订单           | 订单 rubric   |
| `order_status`    | 查询或变更订单状态              | 订单状态 rubric |
| `analysis`        | 明确要求采购数据分析、统计、趋势、图表或报告 | 分析 rubric   |

白名单从现有 `harness_config.yaml.task_types` 派生，但必须排除 `default`。新增业务类型时，必须同时新增关键词、专用 rubric 和回归测试，才能加入白名单。

### 4.2 非业务与未知输入

`detect_task_type()` 返回 `default` 时，视为“本轮不审查”，而不是“使用默认 rubric”。典型结果：

| 输入        | 任务类型              | rubric | 预期行为         |
| --------- | ----------------- | ------ | ------------ |
| `你好我叫user_a` | `default`         | 不注入    | 简短问候，可使用名称称呼 |
| `谢谢`      | `default`         | 不注入    | 礼貌回应         |
| `你能做什么`   | `default`         | 不注入    | 介绍能力         |
| `你记得我吗`   | `default`         | 不注入    | 说明已知上下文/隐私边界 |
| `查询所有供应商` | `supplier_lookup` | 注入     | 调用供应商查询工具    |
| `查看库存预警`  | `inventory`       | 注入     | 调用库存工具       |

现有 `is_simple_conversation()` 可保留，用于使明显问候更快走直答路径；但正确性不再依赖其覆盖所有闲聊措辞。即使一个新闲聊句式未被该函数识别，只要不是白名单业务任务，也不注入 rubric。

### 4.3 状态决策表

| 条件        | `before_agent` 写入            | RubricMiddleware | 前端阶段                                      |
| --------- | ---------------------------- | ---------------- | ----------------------------------------- |
| 新的白名单业务任务 | 专用 `rubric`、`phase=planning` | 执行               | Planning -> Executing -> Review -> Result |
| 普通/未知用户消息 | 清除本轮自动 rubric、无 Planning 写入  | 不执行              | 直接显示回答，再进入 Result                         |
| 订单审批恢复    | 由最新业务消息重新识别并注入相应 rubric      | 执行               | 保持业务恢复流程                                  |
| 显式内部评审调用  | 仅受内部 `force_review` 标记控制     | 执行               | 与调用者指定流程一致                                |

`force_review` 为内部状态标记，HTTP ChatRequest 不暴露该字段。不能继续以“state 中存在 `rubric`”作为是否复用审查的唯一条件，因为该字段可能来自上一轮自动注入。

## 5. 代码设计

### 5.1 `src/agent/harness.py`

新增纯函数 `is_reviewable_task(task_type: str, config: dict) -> bool`：

- 读取配置中的白名单（建议配置键为 `review.reviewable_task_types`）；
- `default` 永远返回 `False`；
- 只允许配置中有相应非空 rubric 的任务类型返回 `True`。

调整 `HarnessPhaseMiddleware.before_agent()`：

1. 获取最新用户消息并计算 `task_type`。
2. 若是订单恢复，按最后一个业务用户消息重新计算类型，避免恢复请求失去订单 rubric。
3. 若 `force_review` 为真，保留调用方显式 rubric。
4. 若 `is_reviewable_task(task_type)` 为真，注入该任务专用 rubric 并写入 `phase=planning`。
5. 否则清除上一轮自动注入的 rubric 和自动审查来源标记，不写入 `phase=planning`。

为区分自动与显式评审，在 `HarnessPhaseState` 增加可选状态：

```python
review_origin: NotRequired[Literal["auto", "explicit"]]
```

自动业务任务写入 `review_origin="auto"`；普通输入清除 `rubric` 与 `review_origin`。只有 `review_origin="explicit"` 且 `force_review=True` 时才保留调用方的 rubric。这样可以防止业务轮的 rubric 在下一个普通用户消息中残留。

`after_agent()` 对未审查的直接回答仍可写 `phase=result`，但不创建 `review_result`，前端也不得显示“审核通过”。

### 5.2 `src/agent/harness_config.yaml`

增加明确白名单：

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

保留 `rubrics.default` 仅作为配置兼容或显式内部评审的文本，不得由用户普通输入自动选择。每一个白名单类型必须有专用 rubric；加载配置时缺失该 rubric 应拒绝自动审查并记录 warning。

业务 rubric 统一加入数据溯源约束：

```text
只陈述工具返回或后端明确提供的字段；未返回的金额、日期、状态、库存或统计值不得补造。
若没有可追溯的日期，省略日期；不得用“实时数据”或任意日期填充。
```

### 5.3 `src/agent/memory/prompts.py`

在系统提示词中加入硬性行为约束：

```text
当用户当前消息不包含明确采购业务请求时，直接进行自然语言回复或提出澄清问题。
不得为了满足格式、建议或内部审查要求主动调用任何 ERP、MCP 或分析工具。
业务数据、金额、日期和“实时”描述必须来自本轮工具返回或后端注入上下文；没有来源时省略。
```

提示词是辅助层，不作为白名单门控的唯一保障。决定是否启动审查的权威逻辑仍在 `HarnessPhaseMiddleware`。

## 6. 数据流

```text
用户消息
  -> detect_task_type(最新用户消息)
  -> is_reviewable_task
       -> 是：专用 rubric + planning + Agent 工具/审查流程
       -> 否：清理自动 rubric + 直接自然语言回复
  -> after_agent
       -> 有审查：保存 review_result
       -> 无审查：只保存最终回答，不保存 review_result
  -> MongoDB display_messages / harness_traces
```

对“你好我叫user_a”，该链路必须在 `is_reviewable_task("default")` 处结束审查分支；MongoDB 的该轮 `tool_calls` 应为空，`harness_traces` 不得包含 `review` 事件。

## 7. 测试设计

### 7.1 单元测试

扩展或新建 `src/test/test_harness_review_gate.py`，使用 `HumanMessage` 和真实 `HarnessPhaseMiddleware`，不调用模型或 ERP：

| 场景                     | 断言                                       |
| ---------------------- | ---------------------------------------- |
| `你好我叫user_a`              | 无 `rubric`、无 `planning`、任务为 `default`    |
| `我叫user_a`                | 无 `rubric`、无 `planning`                  |
| `谢谢`、`你能做什么`、未知普通问题    | 无 `rubric`                               |
| `查询所有供应商`              | `supplier_lookup` rubric 和 `planning` 存在 |
| `查看库存预警`               | `inventory` rubric 和 `planning` 存在       |
| `创建采购订单`               | `order` rubric 和 `planning` 存在           |
| 先业务任务、后 `谢谢`（同一 state） | 后一轮清理自动 rubric，不产生 review                |
| 订单审批恢复                 | 重新获得 `order` rubric，而不是被当作普通输入           |
| 配置白名单含未知或无 rubric 类型   | 不注入 rubric，并记录受控 warning                 |

现有 `test_all_tools.py::test_harness_rubric_only_for_task_requests` 改为覆盖上述门控函数，避免只测试单一“你好，请介绍功能”正例。

### 7.2 流与持久化契约测试

在 `src/test/test_chat_stream_contract.py` 用 fake Agent 验证：

1. 直接回答轮只发一个 `final_message`，没有 `review_result`、`tool_start` 或 `tool_result`。
2. 白名单库存任务仍可发送工具和 `review_result`。
3. 无审查轮持久化的 assistant `review` 为 `None`，`tool_calls=[]`。
4. 业务轮结束后下一轮普通消息不继承前一轮 rubric。

### 7.3 真实本地回归验收

在后端、MongoDB、本地 ERP 和 MCP 正常运行时，用新 thread 测试：

```text
你好我叫XXX
```

验收：最终回答为正常问候；MongoDB `display_messages` 仅有用户与 assistant 文本；`tool_calls=[]`；`harness_traces` 没有 review；没有库存、供应商、订单写入。

随后在另一新 thread 测试：

```text
查看库存预警
```

验收：调用 `inventory_warning`；报告只使用工具返回的字段；没有工具未返回的“实时日期”；业务审查正常完成。

## 8. 兼容性与风险

1. 白名单外的新业务说法可能暂时不进入审查，但会直接回答或要求澄清，不会擅自执行操作。这是比错误调用 ERP 更安全的降级。
2. 现有 `default` rubric 的自动覆盖行为将被移除；依赖它的内部调用必须改用受控 `force_review` 标记。
3. 已持久化的旧 checkpoint 可能有残留 `rubric`。新门控必须在普通新消息进入时清除自动来源，防止旧状态继续触发评分。
4. 模型提示不能绝对保证零工具调用；本期由“无 rubric 门控 + 明确系统约束 + 流契约测试”形成三层防线。若真实模型仍在普通对话中调用工具，再单独引入工具调用拒绝中间件，而不在本次无证据地扩大改动范围。

## 9. 完成标准

1. 所有单元、流契约和现有回归测试通过。
2. 自我介绍、致谢、能力咨询与未知普通问题不触发 rubric、工具或业务副作用。
3. 供应商、库存、订单、分析等白名单业务任务仍触发相应审查和既有业务流程。
4. 同一会话的上一轮 rubric 不污染下一轮非业务输入；订单恢复不丢失业务审查。
5. 真实本地 MongoDB 验收记录能够证明普通对话无工具调用、库存任务有可追溯工具调用。
