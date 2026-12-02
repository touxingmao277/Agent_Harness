# 本地测试 ERP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不修改现有 MCP HTTP 契约的前提下，实现一个本地 SQLite 驱动的测试 ERP，并完成 API、MCP 和 Agent 全链路验证。

**Architecture:** 新增独立的 `src/test_erp` FastAPI 服务，默认监听 `127.0.0.1:8081`。该服务通过 SQLAlchemy 访问 SQLite，提供固定种子数据、统一 JSON 响应和 23 条兼容接口；现有 MCP Server 只需通过 `ERP_BASE_URL` 指向该服务。

**Tech Stack:** Python 3.13、FastAPI、Pydantic 2、SQLAlchemy 2、SQLite、unittest、httpx、uvicorn。

**Spec:** `doc/本地测试ERP设计与实施计划.md`

## Global Constraints

- 第一版仅实现供应商、零部件、采购订单、库存四个领域，共 23 条 MCP 已使用的 HTTP 接口。
- HTTP 成功统一为 `200` 和 `{"code":200,"message":"success","data":...}`；业务错误以 HTTP 状态和同值 `code` 表示。
- 现有 MCP 路径、查询参数名、camelCase 返回字段不得变更。
- 数据库为 SQLite；自动化 API 测试必须使用临时数据库，不能读写手工演示数据库。
- 所有金额由服务端用 `Decimal` 语义计算；订单请求中的 `totalAmount` 不能被直接信任。
- 分页必须先筛选后分页，稳定按 `id ASC` 排序，并返回真实 `records`、`total`、`current`、`size`、`pages`。
- 订单状态只允许 `0 -> 1 -> 2 -> 3 -> 4` 的相邻前进；订单状态变化不自动入库。
- 出库不得产生负库存；任何失败的写操作都不得留下部分数据。
- 不实现登录、权限、ERP 管理前端、财务、多供应商报价或自动收货入库。

---

## 执行顺序

```text
T1 工程骨架与测试环境
  -> T2 数据库模型与种子数据
    -> T3 供应商与零部件 API
    -> T4 订单 API 与状态机
    -> T5 库存 API 与事务
      -> T6 API 契约回归
        -> T7 MCP 联调
          -> T8 Agent 端到端联调与文档
```

T3、T4、T5 在 T2 完成后可以并行，但首次实现建议按编号串行，以降低共享数据库和序列化代码的合并风险。

### Task 1: 工程骨架、统一响应与测试夹具

**Files:**

- Modify: `pyproject.toml`
- Modify: `requirements.txt`
- Create: `src/test_erp/__init__.py`
- Create: `src/test_erp/config.py`
- Create: `src/test_erp/database.py`
- Create: `src/test_erp/app.py`
- Create: `src/test/test_test_erp_api.py`

**Consumes:** 当前项目的 FastAPI、Pydantic、`uv` 运行方式。

**Produces:** `create_app(database_url: str | None = None) -> FastAPI`；`get_session()` 数据库依赖；统一响应和错误格式；可运行的临时数据库测试夹具。

- [ ] 在 `pyproject.toml` 和 `requirements.txt` 增加 `sqlalchemy>=2.0`；使用 Python 标准库 `unittest`，不增加测试运行器依赖。
- [ ] 写失败测试：`GET /not-found` 返回 HTTP 404、`code=404`、字符串 `message`、`data=null`。
- [ ] 写失败测试：请求带非法整数参数时，原生 422 被映射为 HTTP 400 和 `code=400`。
- [ ] 建立配置：默认数据库路径 `data/test_erp.sqlite3`、默认端口 8081、布尔环境变量 `TEST_ERP_ALLOW_RESET`。
- [ ] 建立 SQLAlchemy 引擎和会话工厂；SQLite 连接必须启用 foreign keys。
- [ ] 实现 `success(data, message="success")` 与领域异常到统一错误 JSON 的处理。
- [ ] 实现应用工厂，注册一个仅用于启动验证的 `GET /health`，返回 `{"code":200,"message":"success","data":{"status":"ok"}}`。
- [ ] 运行 `uv run python -m unittest src.test.test_test_erp_api -v`，确认错误映射和健康检查测试通过。

**Acceptance:** 可在不启动 MongoDB、Docker、MCP 或旧 ERP 的条件下创建 FastAPI 应用并执行测试。

### Task 2: 数据库模型、固定种子数据与重置能力

**Files:**

- Create: `src/test_erp/models.py`
- Create: `src/test_erp/seed.py`
- Create: `src/test_erp/routes/__init__.py`
- Create: `src/test_erp/routes/admin.py`
- Modify: `src/test_erp/database.py`
- Modify: `src/test_erp/app.py`
- Modify: `src/test/test_test_erp_api.py`

**Consumes:** Task 1 的应用工厂、会话工厂和统一响应。

**Produces:** `Base`、五个 ORM 模型、`reset_database(session)`、受开关保护的 `POST /api/test/reset`。

- [ ] 为 `suppliers`、`parts`、`inventory`、`purchase_orders`、`purchase_order_details` 建模，设置唯一键、外键和数量/状态的检查约束。
- [ ] 写失败测试：创建重复供应商编码时数据库约束触发并转换为 HTTP 409，不暴露原始 SQL 错误。
- [ ] 实现种子常量：10 家供应商、40 个零件、40 条库存、25 张订单、至少 50 条订单明细。
- [ ] 在种子数据中固定至少 6 个低库存项、1 个零库存项、一个停用低评级供应商、五个订单状态及跨 6 个月的日期。
- [ ] 实现 `reset_database(session)`：按依赖反向清空明细/库存/订单/零件/供应商，再按正向顺序插入并提交。
- [ ] 写测试：连续两次重置后的各表记录数相同；手动修改库存后重置会恢复种子数量。
- [ ] 实现仅当 `TEST_ERP_ALLOW_RESET=true` 时注册的重置路由；关闭时请求该路由返回 404。
- [ ] 运行 Task 1 测试及种子数据测试。

**Acceptance:** 任意 API 测试可从同一确定性数据开始；种子数据不存在孤儿外键记录。

### Task 3: 供应商和零部件 API

**Files:**

- Create: `src/test_erp/schemas.py`
- Create: `src/test_erp/services.py`
- Create: `src/test_erp/routes/suppliers.py`
- Create: `src/test_erp/routes/parts.py`
- Modify: `src/test_erp/app.py`
- Modify: `src/test/test_test_erp_api.py`
- Create: `src/test/test_test_erp_contract.py`

**Consumes:** Task 2 的模型、种子数据和会话依赖。

**Produces:** 供应商 5 条接口、零部件 5 条接口、`paginate(query, current, size)` 通用分页逻辑、camelCase 输出模型。

- [ ] 为供应商分页写失败测试：`current=2,size=3` 的 `records` 必须与第一页不同，`total=10`、`pages=4`。
- [ ] 实现通用分页逻辑：校验 `current>=1`、`1<=size<=100`；筛选、`id ASC` 排序、计算总数后切片。
- [ ] 实现 `GET /api/suppliers/search`、`page`、`get/{id}`、`POST create`、`PATCH update-status/{id}`。
- [ ] 写测试：按名称、状态、信用评级筛选；空名称搜索返回全部；未知 ID 返回 404；重复 `supplierCode` 返回 409；无效评级或状态返回 400。
- [ ] 实现 `GET /api/parts/get/{id}`、`search`、`supplier/{supplier_id}`、`page`、`POST create`。
- [ ] 写测试：按名称、分类、`supplierId` 筛选；未知供应商或零件返回 404；创建零件引用未知供应商返回 400；负采购价或负预警值返回 400。
- [ ] 确认所有返回对象至少含有当前 MCP 工具文档声明的字段，且字段是 camelCase。
- [ ] 运行 `uv run python -m unittest src.test.test_test_erp_api src.test.test_test_erp_contract -v`。

**Acceptance:** 10 条主数据接口全部可通过 HTTP 调用；分页回归测试显式阻止旧 ERP 的重复页和总数为 0 问题。

### Task 4: 采购订单 API、金额计算与状态机

**Files:**

- Create: `src/test_erp/routes/orders.py`
- Modify: `src/test_erp/services.py`
- Modify: `src/test_erp/schemas.py`
- Modify: `src/test_erp/app.py`
- Modify: `src/test/test_test_erp_api.py`
- Modify: `src/test/test_test_erp_contract.py`

**Consumes:** Task 2 的订单模型、Task 3 的分页/序列化基础能力。

**Produces:** 7 条订单接口、`ALLOWED_TRANSITIONS`、订单明细验证与服务端总金额计算。

- [ ] 定义 `ALLOWED_TRANSITIONS = {0: {1}, 1: {2}, 2: {3}, 3: {4}, 4: set()}`，并写测试覆盖每个合法转换。
- [ ] 写失败测试：创建订单时提交 `totalAmount=1`、明细实际合计为 125.50，响应和数据库必须保存 125.50。
- [ ] 实现 `POST /api/orders/create`，校验非空唯一订单号、至少一条明细、有效 `partId`、`quantity>=1` 和 `unitPrice>0`；事务内写入订单与明细。
- [ ] 实现 `PUT /api/orders/update/{id}`，仅允许状态 0 的订单更新；更新时替换订单明细并重新计算金额。
- [ ] 实现 `GET /api/orders/page`、`get/{id}`、`search-details`、`statistics`，支持订单号、状态、日期和零件名称筛选。
- [ ] 实现 `PATCH /api/orders/update-status/{id}`，拒绝回退、跳级、同状态和状态 4 的任何变更。
- [ ] 写测试：重复订单号返回 409；空明细、未知零件、零数量、非正单价返回 400；非法状态变更后重新查询仍为原状态。
- [ ] 写测试：统计接口的 `orderCount`、`totalAmount`、`statusCounts` 与指定日期范围的订单明细相一致。
- [ ] 运行订单相关的 API 与契约测试。

**Acceptance:** 创建、修改、查询、明细搜索、统计、状态变更均可用；金额与状态均由 ERP 服务端而非调用方决定。

### Task 5: 库存 API、预警与原子出入库

**Files:**

- Create: `src/test_erp/routes/inventory.py`
- Modify: `src/test_erp/services.py`
- Modify: `src/test_erp/schemas.py`
- Modify: `src/test_erp/app.py`
- Modify: `src/test/test_test_erp_api.py`
- Modify: `src/test/test_test_erp_contract.py`

**Consumes:** Task 2 的库存模型、Task 3 的分页和零件序列化能力。

**Produces:** 6 条库存接口、库存预警/盘点汇总、可回滚的入库和出库业务方法。

- [ ] 写测试：`currentQuantity == safetyStock` 的记录不出现在预警接口；严格小于时出现。
- [ ] 实现 `GET /api/inventory/warning`、`page`、`check`、`get/{id}`，库存响应中嵌入 `partDetail`。
- [ ] 实现 `POST /api/inventory/inbound`：校验正数数量、零件存在；按指定或默认仓库创建/更新库存。
- [ ] 实现 `POST /api/inventory/outbound`：校验正数数量、库存存在、可用量足够；在同一事务中更新库存。
- [ ] 写测试：入库后数量精确增加，出库后精确减少；库存不足、未知零件、零数量和负数量均失败。
- [ ] 写测试：超量出库失败后重新查询，数量与调用前完全一致。
- [ ] 写测试：盘点的 `skuCount`、`warningCount`、`totalQuantity`、`totalValue` 与种子数据和当前库存一致。
- [ ] 运行库存相关的 API 与契约测试。

**Acceptance:** 所有库存变动都能由随后查询验证；失败请求不产生负库存或部分写入。

### Task 6: 23 接口契约回归套件与启动方式

**Files:**

- Modify: `src/test/test_test_erp_contract.py`
- Modify: `src/test/test_test_erp_api.py`
- Modify: `src/test_erp/app.py`
- Modify: `README.md`
- Modify: `.env.example`

**Consumes:** Tasks 1-5 的全部路由。

**Produces:** 覆盖 23 接口的表驱动契约测试、稳定启动命令和本地环境配置说明。

- [ ] 为 23 个接口各写一个最小成功请求，断言 HTTP 200、`code=200`、非空 `message` 和预期 `data` 类型。
- [ ] 为分页接口统一断言 `records`、`total`、`current`、`size`、`pages` 全部存在且数值合理。
- [ ] 为所有写接口增加一个最小失败断言，至少覆盖格式错误、未知资源或违反业务约束中的一种。
- [ ] 将 README 的本地测试 ERP 启动顺序写为：ERP :8081、MCP :9000、Agent/API :8000；明确三者是独立进程。
- [ ] 在 `.env.example` 中注明本地测试值 `ERP_BASE_URL=http://localhost:8081`，但不放入真实密钥或本机路径。
- [ ] 运行 `uv run python -m unittest src.test.test_test_erp_api src.test.test_test_erp_contract -v` 两次，确认测试顺序和重复执行均稳定。

**Acceptance:** 失败能定位到具体接口契约；在不连接公网 ERP 的情况下，API 测试全绿。

### Task 7: MCP 集成测试

**Files:**

- Modify: `src/test/test_mcp.py`（仅在新 ERP 正确但现有断言覆盖不足时）
- Modify: `src/test/test_all_tools.py`（仅在新 ERP 正确但现有断言覆盖不足时）
- Modify: `README.md`

**Consumes:** 本地 ERP :8081、现有 `src/mcp_server/server_main.py` 和 Task 6 的契约测试。

**Produces:** 本地 ERP 到 MCP 的真实联通测试证据；必要时增强的 MCP 断言。

- [ ] 将当前终端的 `ERP_BASE_URL` 设置为 `http://localhost:8081`，启动测试 ERP。
- [ ] 在另一终端以相同 `ERP_BASE_URL` 启动 MCP Server，确认 `http://localhost:9000/sse` 可连通。
- [ ] 运行 `uv run python src/test/test_mcp.py`，确认加载 23 个工具，并真实调用供应商搜索、零部件分页和库存预警。
- [ ] 运行 `uv run python src/test/test_all_tools.py`；若失败与 ERP 无关，保留原问题并单独记录，不通过放宽断言获得假阳性。
- [ ] 若现有 MCP 测试没有验证分页或写操作，补充断言验证 `supplier_page` 第二页和一次库存变动后的读取结果。
- [ ] 记录各服务端口、启动命令与失败定位顺序：先 :8081，再 :9000，最后 Agent。

**Acceptance:** MCP 工具返回来自本地 ERP 的真实数据；MCP 连接故障与 ERP HTTP 故障可以通过独立命令区分。

### Task 8: Agent 端到端回归、文档收尾与交付验证

**Files:**

- Modify: `src/test/agent_test.py`（仅补充 ERP 行为的必要断言）
- Modify: `README.md`
- Modify: `doc/本地测试ERP设计与实施计划.md`（将实施结论和实际命令同步回设计文档）

**Consumes:** Tasks 6-7 的稳定 API 和 MCP 链路、DashScope 可用配置、MongoDB 与 Docker 沙箱（现有 Agent 测试前置条件）。

**Produces:** 可复现的 Agent 全链路测试证据与最终使用文档。

- [ ] 在本地 ERP 和 MCP 都已启动后，运行 `uv run python src/test/agent_test.py`。
- [ ] 断言供应商列表测试确实调用 `supplier_page`，且响应不是模型编造的文本；保留现有 `review_result.verdict == "satisfied"` 断言。
- [ ] 增加或执行库存场景：调用库存预警后，最终回答需基于工具实际返回的低库存条目。
- [ ] 运行基础质量检查：`uv run python -m compileall -q src`、`git diff --check`。
- [ ] 在 README 中说明：测试 ERP 不需要 MySQL；只需启动 SQLite 驱动的 ERP、MCP、MongoDB（用于 Agent 持久化）和按需 Docker 沙箱。
- [ ] 汇总每条测试命令的退出码和关键结果；只有全部通过才宣布本地 ERP 集成完成。

**Acceptance:** API、MCP、Agent 三层均有新鲜的通过证据；文档足以让另一位开发者在本机复现完整链路。

## 任务完成跟踪表

| 任务 | 状态 | 完成判定 |
|---|---|---|
| T1 工程骨架 | 已完成 | 应用工厂、错误映射、测试夹具通过。 |
| T2 数据和重置 | 已完成 | 固定种子数据和受限重置通过。 |
| T3 主数据接口 | 已完成 | 10 个供应商/零件接口和分页回归通过。 |
| T4 订单接口 | 已完成 | 7 个订单接口、金额与状态机通过。 |
| T5 库存接口 | 已完成 | 6 个库存接口和原子出入库通过。 |
| T6 API 契约回归 | 已完成 | 23 个接口成功/失败覆盖并可重复执行。 |
| T7 MCP 联调 | 已完成 | MCP 加载 23 工具并使用本地 ERP 成功。 |
| T8 Agent 联调与交付 | 已完成 | Agent 端到端测试、质量检查和文档完成。 |

## 非阻塞条件与阻塞条件

以下项不阻塞 T1-T6：MongoDB、Docker、DashScope API Key、前端服务，因为 API 层测试不需要它们。

以下项阻塞 T7：本地 ERP :8081 可用、MCP Server :9000 可启动。

以下项阻塞 T8：T7 完成、MongoDB 可用、Docker 沙箱可连接、DashScope API Key 与模型配置可用。若 T8 失败，必须先明确失败归属是 ERP、MCP、MongoDB/Docker 还是模型调用，不能修改 ERP 契约来掩盖外部依赖失败。
