# 本地测试 ERP 设计与实施计划

## 1. 目标与范围

本计划建设一个本地运行的测试 ERP HTTP 服务，替换当前由 `ERP_BASE_URL` 指向的公网 Java ERP。服务只覆盖采购 Agent 已暴露的业务能力：供应商、零部件、采购订单和库存。

目标是提供稳定、可重置、可自动测试的业务数据与接口，使现有 Agent -> MCP -> ERP 调用链不依赖公网服务，并可验证查询、分析、订单操作及库存变动。

### 1.1 完成标准

- 服务启动后在 `http://localhost:8081` 提供与现有 MCP 工具兼容的 23 个接口。
- 所有接口使用统一响应包：`{"code": 200, "message": "success", "data": ...}`；业务或参数错误使用相应的非 200 `code` 和明确 `message`。
- 数据保存于 SQLite 文件；每次测试前可通过受限的本地重置接口恢复固定演示数据。
- 分页、筛选、状态流转及库存数量变化具备真实业务约束。
- 现有 MCP 测试和 Agent 测试在 `ERP_BASE_URL=http://localhost:8081` 下通过；新增 ERP API 回归测试覆盖成功与失败路径。

### 1.2 明确不在第一版实现

- ERP 管理前端、用户登录、权限、财务、发票或应付账款。
- 多仓调拨、批次、序列号、退货、取消订单与自动收货入库。
- 多供应商报价、质量记录、真实交期或供应商绩效计算。
- 对现有 MCP 工具路径、参数名、返回字段的破坏性调整。

## 2. 总体架构

```text
聊天前端
  -> FastAPI Agent 服务 :8000
  -> MCP Server (SSE) :9000
  -> 本地测试 ERP (FastAPI) :8081
  -> SQLite 数据库文件 data/test_erp.sqlite3
```

测试 ERP 是独立模块，推荐目录为 `src/test_erp/`。它不被 Agent 导入；唯一集成点是环境变量 `ERP_BASE_URL`。MCP Server 继续按现有方式把 HTTP 响应透传为工具结果。

建议采用 FastAPI、Pydantic、SQLAlchemy 2.x 和 Python 标准库 SQLite。项目当前已经依赖 FastAPI 和 Pydantic；SQLAlchemy 是唯一需要新增的运行依赖。自动化测试使用 Python 标准库 `unittest` 和 FastAPI `TestClient`，无需额外测试运行器。数据库 URL 使用 `sqlite:///data/test_erp.sqlite3`，测试使用独立临时文件，防止污染手工演示数据。

## 3. 数据模型

### 3.1 实体和关系

```text
suppliers (1) ----< parts (1) ---- (1) inventory
                       |
                       +----< purchase_order_details >---- (1) purchase_orders
```

每个零部件只有一个 `supplier_id`（默认供应商），这是与当前 MCP 契约一致的测试期约束。一个订单可以包含多个零部件；订单主表不单独保存供应商，供应商由订单明细的零件关联得到。

### 3.2 表定义

| 表 | 必要字段 | 约束与用途 |
|---|---|---|
| `suppliers` | `id`, `supplier_code`, `name`, `contact_person`, `phone`, `email`, `address`, `credit_rating`, `status` | `supplier_code` 唯一；评级为 A/B/C/D；状态为 0 或 1。 |
| `parts` | `id`, `part_code`, `name`, `model`, `specification`, `unit`, `purchase_price`, `suggested_retail_price`, `stock_warning_value`, `supplier_id`, `category`, `description` | `part_code` 唯一；价格和预警值非负；`supplier_id` 外键。 |
| `inventory` | `id`, `part_id`, `current_quantity`, `safety_stock`, `warehouse_location` | `part_id + warehouse_location` 唯一；数量和安全库存非负。第一版每个零件一条默认仓库记录。 |
| `purchase_orders` | `id`, `order_number`, `total_amount`, `status`, `order_time`, `remark` | `order_number` 唯一；状态为 0-4；金额由明细计算，不信任客户端传入值。 |
| `purchase_order_details` | `id`, `order_id`, `part_id`, `quantity`, `unit_price`, `remark` | 两个外键；数量至少 1，单价大于 0。 |

数据库中使用 `Decimal` 语义存储和计算金额，向 JSON 序列化时输出两位小数数值，避免浮点累计误差。

### 3.3 固定演示数据

种子数据必须是确定性的，建议使用显式常量而非随机生成：

| 数据集 | 最小数量 | 覆盖场景 |
|---|---:|---|
| 供应商 | 10 | A/B/C/D 评级；至少 1 家停止合作供应商。 |
| 零部件 | 40 | 发动机、制动、电气、传动四类；每类至少 5 件。 |
| 库存 | 40 | 至少 6 件低于安全库存；至少 1 件库存为 0。 |
| 采购订单 | 25 | 状态 0-4 各至少 3 张；日期跨至少 6 个月。 |
| 订单明细 | 50 | 每张订单至少 1 条；至少 5 张订单有多条明细。 |

数据需包含可以被人工快速核对的固定场景：低库存刹车片、停用的低评级供应商、同类零件的不同价格范围，以及不同月份的采购订单。

## 4. API 契约

### 4.1 通用规则

- 所有成功请求使用 HTTP 200 和 `code=200`。
- 参数格式错误或业务校验失败使用 HTTP 400，资源不存在使用 HTTP 404，重复编码使用 HTTP 409；`code` 与 HTTP 状态一致。
- 分页参数 `current` 和 `size` 必须为正整数，最大 `size=100`。
- 分页先应用所有筛选条件，再计算 `total` 和 `pages`；`pages=ceil(total/size)`，无记录时为 0。超出末页返回空 `records`，但保留正确统计值。
- 时间筛选支持 `yyyy-MM-dd`；开始日期包含当天 00:00:00，结束日期包含当天 23:59:59。
- 返回字段保持 camelCase，以匹配当前 MCP 工具说明；数据库字段可采用 snake_case。

### 4.2 供应商接口

| 方法与路径 | 参数或请求体 | `data` 返回与规则 |
|---|---|---|
| `GET /api/suppliers/search` | `name` | 名称包含匹配的供应商数组。空字符串返回全部供应商。 |
| `GET /api/suppliers/page` | `current`, `size`, `name`, `status`, `creditRating` | `{records,total,current,size,pages}`。 |
| `GET /api/suppliers/get/{id}` | 路径 `id` | 单个供应商。 |
| `POST /api/suppliers/create` | 供应商 JSON | 创建后的供应商；编码唯一，状态默认为 1。 |
| `PATCH /api/suppliers/update-status/{id}` | 查询参数 `status` | 更新后的供应商；状态仅为 0 或 1。 |

供应商响应字段至少包含：`id`、`supplierCode`、`name`、`contactPerson`、`phone`、`email`、`address`、`creditRating`、`status`。

### 4.3 零部件接口

| 方法与路径 | 参数或请求体 | `data` 返回与规则 |
|---|---|---|
| `GET /api/parts/get/{id}` | 路径 `id` | 单个零部件。 |
| `GET /api/parts/search` | `name` | 名称包含匹配的零部件数组。 |
| `GET /api/parts/supplier/{supplier_id}` | 路径 `supplier_id` | 指定供应商的零部件数组；供应商不存在时 404。 |
| `GET /api/parts/page` | `current`, `size`, `name`, `category`, `supplierId` | `{records,total,current,size,pages}`。 |
| `POST /api/parts/create` | 零部件 JSON | 创建后的零部件；若有 `supplierId`，必须存在。 |

零部件响应字段至少包含：`id`、`partCode`、`name`、`model`、`specification`、`unit`、`purchasePrice`、`suggestedRetailPrice`、`stockWarningValue`、`supplierId`、`category`、`description`。

### 4.4 订单接口

| 方法与路径 | 参数或请求体 | `data` 返回与规则 |
|---|---|---|
| `POST /api/orders/create` | 订单及 `orderDetail[]` | 创建的订单详情；订单号唯一，至少一条明细。 |
| `PUT /api/orders/update/{id}` | 订单及 `orderDetail[]` | 更新的订单详情；只有状态 0 的订单可以编辑。 |
| `GET /api/orders/page` | `current`, `size`, `orderNumber`, `status`, `startDate`, `endDate` | `{records,total,current,size,pages}`。 |
| `GET /api/orders/get/{id}` | 路径 `id` | 含 `orderDetail[]` 的订单详情。 |
| `GET /api/orders/search-details` | `partName`, `startDate`, `endDate` | 明细数组，每项嵌入 `part` 与 `supplier` 摘要。 |
| `GET /api/orders/statistics` | `startDate`, `endDate` | `orderCount`、`totalAmount`、`statusCounts`。 |
| `PATCH /api/orders/update-status/{id}` | 查询参数 `status` | 更新后的订单。 |

订单状态为：`0=待审核`、`1=已审核`、`2=已发货`、`3=已收货`、`4=已完成`。仅允许严格相邻的向前转换：`0->1->2->3->4`；跳级、回退、传入相同状态及完成后变更均返回 400。订单状态变更不自动变更库存。

订单创建与更新的验证规则：`orderNumber` 非空且唯一；每个 `partId` 存在；每条 `quantity >= 1` 且 `unitPrice > 0`。`totalAmount` 由服务端使用所有明细 `quantity * unitPrice` 重新计算并覆盖请求值。

### 4.5 库存接口

| 方法与路径 | 参数或请求体 | `data` 返回与规则 |
|---|---|---|
| `GET /api/inventory/warning` | 无 | `currentQuantity < safetyStock` 的库存数组，嵌入 `partDetail`。 |
| `GET /api/inventory/page` | `current`, `size`, `partName`, `warehouseLocation` | `{records,total,current,size,pages}`。 |
| `GET /api/inventory/check` | 无 | `skuCount`、`warningCount`、`totalQuantity`、`totalValue`。 |
| `GET /api/inventory/get/{id}` | 路径 `id` | 单条库存记录，嵌入 `partDetail`。 |
| `POST /api/inventory/inbound` | `partId`, `quantity`, `warehouseLocation` | 更新后的库存记录。 |
| `POST /api/inventory/outbound` | `partId`, `quantity` | 更新后的库存记录。 |

入库和出库都要求 `quantity > 0`。入库可为已有零部件在给定或默认仓库创建库存记录；出库要求库存记录存在且可用量不少于出库量。每次变动在一个数据库事务中完成，失败时不得写入任何数量变化。

## 5. 项目文件设计

| 路径 | 职责 |
|---|---|
| `src/test_erp/__init__.py` | 测试 ERP 包标记。 |
| `src/test_erp/app.py` | FastAPI 应用工厂、路由注册、异常处理。 |
| `src/test_erp/config.py` | 默认端口 8081、数据库路径及重置开关配置。 |
| `src/test_erp/database.py` | SQLAlchemy 引擎、会话工厂、建表和事务依赖。 |
| `src/test_erp/models.py` | 五个 ORM 模型及表级约束。 |
| `src/test_erp/schemas.py` | Pydantic 请求/响应模型和 camelCase 映射。 |
| `src/test_erp/services.py` | 分页、查询、订单金额计算、状态校验、库存事务等业务逻辑。 |
| `src/test_erp/seed.py` | 固定演示数据与数据库重置函数。 |
| `src/test_erp/routes/suppliers.py` | 供应商 5 条路由。 |
| `src/test_erp/routes/parts.py` | 零部件 5 条路由。 |
| `src/test_erp/routes/orders.py` | 订单 7 条路由。 |
| `src/test_erp/routes/inventory.py` | 库存 6 条路由。 |
| `src/test_erp/routes/admin.py` | 仅本地启用的 `POST /api/test/reset`。 |
| `src/test/test_test_erp_api.py` | HTTP API 集成测试，使用临时 SQLite。 |
| `src/test/test_test_erp_contract.py` | MCP 契约字段、分页与错误响应回归测试。 |
| `pyproject.toml`、`requirements.txt` | 新增 `sqlalchemy>=2.0` 运行依赖。 |
| `.env.example`、`README.md` | 本地测试 ERP 配置与启动说明。 |

`POST /api/test/reset` 只允许在 `TEST_ERP_ALLOW_RESET=true` 时生效，生产模式不注册该路由；它不是 MCP 工具，也不应暴露给 Agent。

## 6. 实施计划表

| 阶段 | 任务 | 依赖 | 主要产出 | 验收标准 |
|---|---|---|---|---|
| P0 契约冻结 | 逐项记录现有 23 个 MCP 工具的路径、参数、字段、状态码与样例 | 无 | 本文第 4 章、契约测试基线 | 工具参数均有对应 HTTP 接口，不存在未声明字段。 |
| P1 基础设施 | 建立 `src/test_erp`，配置 FastAPI、SQLAlchemy、SQLite、统一响应和异常映射 | P0 | 可启动空服务、数据库会话和健康检查 | `GET /docs` 可访问；无效路径/参数返回结构化错误。 |
| P2 数据与种子 | 实现五个模型、外键/唯一性约束、固定演示数据、受限重置 | P1 | 可重复生成的 SQLite 数据库 | 连续两次重置后各表数量与固定记录一致。 |
| P3 主数据 API | 实现供应商与零部件的查询、分页、创建、状态更新 | P2 | 10 条主数据接口 | 筛选和第二页结果正确；重复编码、无效评级、无效供应商被拒绝。 |
| P4 订单 API | 实现订单创建、更新、查询、统计、明细搜索和状态机 | P2 | 7 条订单接口 | 服务端金额正确；非法明细、重复订单号、跳级状态均失败且不污染数据。 |
| P5 库存 API | 实现库存查询、预警、盘点、入库和出库事务 | P2 | 6 条库存接口 | 预警满足严格小于；出入库数量可验证；超量出库失败且数量不变。 |
| P6 API 回归测试 | 对全部接口编写成功、边界与失败用例；临时数据库隔离 | P1-P5 | 两个 API/契约测试文件 | 23 条接口均至少有成功用例；关键规则均有负向断言。 |
| P7 MCP 与 Agent 联调 | 配置本地 ERP，启动 ERP/MCP，运行现有与新增测试 | P3-P6 | 更新后的配置文档、测试证据 | MCP 23 工具加载成功；`test_mcp.py`、`test_all_tools.py`、`agent_test.py` 全部通过。 |
| P8 使用文档 | 更新启动顺序、重置方式、故障定位与回归命令 | P7 | README 与 `.env.example` | 新环境仅按文档即可启动并完成一次测试。 |

## 7. 详细执行顺序与验证

### 任务 1：建立应用骨架与测试夹具

1. 在依赖清单加入 `sqlalchemy>=2.0`；创建测试 ERP 包与应用工厂。
2. 在测试中使用 `TestClient` 和临时 SQLite 文件调用应用工厂。
3. 先写统一成功包、404 包和请求参数 422 到 400 的映射断言，再实现异常处理。
4. 启动命令固定为 `uv run uvicorn src.test_erp.app:app --host 127.0.0.1 --port 8081`。

验收：`uv run python -m unittest src.test.test_test_erp_api -v` 可在无 MCP、无 MongoDB、无 Docker 条件下运行。

### 任务 2：实现数据库和固定种子

1. 为五张表写 ORM 模型及唯一/外键/check 约束。
2. 编写 `reset_database(session)`：清空表、按依赖顺序插入固定数据、提交事务。
3. 写断言验证种子数据数量、低库存记录、各订单状态和指定日期范围。
4. 实现仅开发模式可用的重置路由，重复调用结果必须相同。

验收：重置前修改一条库存，重置后该库存恢复到预设数量；不存在孤儿外键记录。

### 任务 3：实现供应商和零部件接口

1. 先为 `supplier_page(current=2,size=3)` 编写失败测试：必须返回不同于第一页的三条记录以及正确 `total/pages`。
2. 实现通用分页函数，筛选后再分页，并设置确定性排序（`id ASC`）。
3. 实现供应商搜索、详情、新增和状态更新，校验编码、评级与状态。
4. 用同一分页逻辑实现零部件列表、搜索、详情、按供应商查询与新增。
5. 为不存在资源、重复编码、无效分页、无效供应商引用分别编写负向测试。

验收：旧 ERP 的“第二页重复第一页、total/pages 为 0”问题在契约测试中被明确防止回归。

### 任务 4：实现订单业务与状态机

1. 定义 `ALLOWED_TRANSITIONS = {0: {1}, 1: {2}, 2: {3}, 3: {4}, 4: set()}`。
2. 先写订单创建测试：请求中的错误 `totalAmount` 必须被明细计算结果覆盖。
3. 在同一事务中校验明细、创建/更新订单行并计算总金额；更新只允许状态 0。
4. 实现详情、分页、按零部件名和日期的明细搜索、按日期统计及状态更新。
5. 写状态跳转、回退、重复订单号、未知零部件、空明细和已完成订单修改的失败测试。

验收：每个状态的合法下一步成功；所有非法转换返回 400 且状态保持不变。

### 任务 5：实现库存规则

1. 先写入库后数量增加、出库后数量减少、超量出库数量不变三个测试。
2. 实现库存详情、分页和预警；预警判断固定为 `currentQuantity < safetyStock`，相等不预警。
3. 实现盘点汇总：SKU 数、预警数、总数量、按零件采购价计算的库存总价值。
4. 在事务内实现入库和出库，出库前锁定或在单事务中读取并更新，防止负库存。
5. 覆盖不存在零件、零/负数量、不存在库存及不同仓库入库的错误/成功情况。

验收：库存 API 的每个写操作都可以由随后 `inventory_get` 或 `inventory_page` 验证结果。

### 任务 6：冻结 API 契约并完成联调

1. 为全部 23 个路由写表驱动的成功请求测试，断言 `code`、关键字段、字段命名及 JSON 可序列化。
2. 将 `.env` 的本地开发值设置为 `ERP_BASE_URL=http://localhost:8081`，公网地址只保留在文档示例中。
3. 启动本地 ERP，再启动 MCP Server，运行 `uv run python src/test/test_mcp.py`。
4. 运行 `uv run python src/test/test_all_tools.py` 与 `uv run python src/test/agent_test.py`；若 Agent 测试失败，保留原断言并根据工具调用、ERP 响应或模型评审日志定位原因。
5. 最终执行 `uv run python -m compileall -q src` 和 `git diff --check`。

验收：所有命令返回退出码 0；测试报告显示真实 MCP 工具调用和本地 ERP 数据，而不是模拟返回值。

## 8. 运行与测试命令（实施完成后）

PowerShell 中启动顺序：

```powershell
$env:ERP_BASE_URL = "http://localhost:8081"
$env:TEST_ERP_ALLOW_RESET = "true"
uv run uvicorn src.test_erp.app:app --host 127.0.0.1 --port 8081
```

另开终端启动 MCP：

```powershell
$env:ERP_BASE_URL = "http://localhost:8081"
uv run python -m src.mcp_server.server_main
```

第三个终端执行回归：

```powershell
$env:PYTHONIOENCODING = "utf-8"
$env:ERP_BASE_URL = "http://localhost:8081"
uv run python -m unittest src.test.test_test_erp_api src.test.test_test_erp_contract -v
uv run python src/test/test_mcp.py
uv run python src/test/test_all_tools.py
uv run python src/test/agent_test.py
```

## 9. 风险与决策记录

| 风险或限制 | 决策 | 验证方式 |
|---|---|---|
| 旧 ERP 分页不正确 | 新服务先筛选再分页，返回真实 `total/pages` | 第一页、第二页、超页的回归测试。 |
| Agent 误称“接口失败” | MCP 与 ERP 分层启动检查；ERP 直接 API 测试与 MCP 测试独立失败 | 分别检查 :8081、:9000 和 `test_mcp.py` 输出。 |
| 订单金额被模型或客户端编造 | 服务端由订单明细计算并覆盖 `totalAmount` | 传入错误金额的测试。 |
| 负库存 | 出库在事务内校验可用量，失败回滚 | 超量出库前后数量一致测试。 |
| 重复测试互相污染 | 每个 API 测试使用临时数据库；联调前调用本地重置接口 | 重复执行同一测试集结果一致。 |
| 数据不足以支撑绩效分析 | 第一版仅提供接口已有字段与演示订单；不产生无来源的交付/质量结论 | Agent 分析测试只断言工具数据支持的结论。 |

## 10. 后续扩展触发条件

当业务需要同一零件向多个供应商询价或比价时，新增 `supplier_part_quotes`，再向 MCP 扩展报价查询工具。当需要收货自动入库、部分收货或追溯库存来源时，新增 `goods_receipts` 和 `inventory_transactions`，并在接口中引入收货数量、仓库和订单关联字段。两者均是新的接口契约，应另立设计和测试计划，不能在当前最小版本中隐式加入。

## 11. 本次实施结果

- 本地测试 ERP 已实现供应商、零部件、订单和库存 23 条 HTTP 接口，SQLite 首次启动会写入固定种子数据。
- API/契约测试：`python -m unittest src.test.test_test_erp_api src.test.test_test_erp_contract -v`，26 项通过。
- MCP 联调：`src/test/test_mcp.py` 加载 23 个工具；本地数据返回 10 家供应商和 8 条库存预警；第二页分页结果正确；入库后出库可恢复初始库存。
- 工具集测试：`src/test/test_all_tools.py` 通过，使用现有 DashScope 凭据及 Docker 沙箱。
- Agent 端到端测试：`src/test/agent_test.py` 通过；真实调用 `supplier_page`，rubric verdict 为 `satisfied`。
- `uv lock --check --offline`、`python -m compileall -q src` 和 `git diff --check` 均通过。
- 由于新 worktree 的完整依赖下载在 PyPI 文件传输阶段停滞，测试进程复用了主工作区已有 Python 环境；所有代码仍从隔离 worktree 加载。新环境首次安装需要能正常访问 Python 包索引。
