# 聊天服务内部错误与遗留 Skill 扫描修复详细设计

## 1. 文档目的

本文针对 2026-11-10 实际对话出现的“服务内部错误，请稍后重试。”制定修复设计。目标不是仅隐藏错误提示，而是修正存储接口不兼容导致的对话中断，并收敛 Agent 对本地 Skill 的发现和执行路径，避免旧沙箱文件被误当成已授权 Skill。

本阶段只定义设计和验收要求，不在本文阶段修改应用代码、清理 Docker 容器或变更 MongoDB 数据。

## 2. 本次故障证据与根因

### 2.1 已证实的故障链

1. 用户在当前 Web 页面发送消息，页面显示通用错误“服务内部错误，请稍后重试。”
2. 活动 Agent 通过通用沙箱文件工具调用 `glob("**/SKILL.md")`，搜索沙箱根目录。执行超过文件工具的 20 秒上限后超时；随后又尝试枚举 `/`、`/skills` 和 `/persisted-skills`。
3. 当前 Docker 沙箱 `erp-sandbox` 中仍有旧包 `/skills/@zcwl/multi-search-engine/SKILL.md`。但 MongoDB `erp_agent.skill_registry` 集合为空，故该目录不是受控注册表授权的活跃 Skill。
4. 当前任务的 LangGraph 检查点中存在工具/模型多轮执行记录，最终待处理错误为：

   ```text
   TypeError: MongoDBStore.search() got an unexpected keyword argument 'query'
   ```

5. 本地 `MongoDBStore.search()` 和 `asearch()` 未接收 LangGraph `BaseStore` 当前支持的 `query` 参数。记忆中间件以 `query=...` 搜索记忆时触发 `TypeError`，错误越过 Agent 图并进入聊天流通用异常处理。
6. `stream_chat_response()` 的异常分支只发送通用 SSE `error` 和 `done`，没有持久化当前用户消息、部分工具轨迹或可诊断错误状态。因此该失败轮次没有出现在 `display_messages` 和会话列表中。

### 2.2 主根因与伴随问题

**主根因：** 自定义 MongoDB Store 的公开方法签名落后于运行时 `langgraph.store.base.BaseStore`，缺少 `query` 参数，导致真实 Web 对话流程在记忆检索阶段抛异常。

**伴随问题 A：** Agent 通过共享 Docker 沙箱的通用文件工具自行搜索 Skill。旧包位于 `/skills`，但当前 Skill 注册表没有授权记录，说明旧文件目录与新的受控 Skill 生命周期并存，容易诱发错误发现、错误执行和无界扫描。

**伴随问题 B：** 聊天异常只返回不可诊断的通用提示，且失败轮次没有持久化为可见历史。用户无法从 UI 判断失败位置，维护者也无法仅凭会话记录诊断。

`glob` 超时是一次不必要的调用，不是检查点中确认的最终异常；即使消除该扫描，Store 接口不兼容仍会使部分请求失败。

## 3. 目标与非目标

### 3.1 目标

- 使 `MongoDBStore` 的同步、异步和批量搜索入口与当前安装版本的 LangGraph Store 调用契约兼容。
- 明确定义当前 Store 没有向量/全文索引时 `query` 的行为，不伪装成语义检索。
- 让聊天流中的单轮模型/工具/存储异常被捕获、可观察，并尽可能保留失败轮次的用户消息和已产生的安全展示信息。
- 在 UI 保持通用用户提示的同时，使用关联 ID 记录服务器端异常详情；不得把堆栈、路径、凭据或内部异常原文泄露给用户。
- 将受控本地 Skill 注册表作为本地 Skill 的唯一授权来源；禁止通过扫描文件系统推断“已安装/已激活/可执行”。
- 建立升级、重启、回归及容器遗留文件处理的可重复验收流程。

### 3.2 非目标

- 不实现 MongoDB 向量索引、Embedding 或新的语义搜索能力。
- 不扩大公开网页搜索、SkillHub 服务 Skill 或本地 Skill 的权限。
- 不将所有 Agent 文件系统工具一概移除；图表、报告和其他既有沙箱文件工作流仍需保留。
- 不自动删除或覆盖运行中的 `erp-sandbox` 中用户可能需要的文件。
- 不迁移或删除历史会话、检查点、Skill 包或用户数据。
- 不更改主分支策略、端口配置或部署方式。

## 4. 设计原则

1. **接口遵循运行时契约：** 以项目锁定依赖中的 `BaseStore` 方法签名及测试为准；所有同步/异步/批量调用行为保持一致。
2. **能力边界显式：** 无索引时不能宣称支持语义查询；未在 Registry 中激活的包不可执行。
3. **失败可恢复、可追踪：** 一个文件工具失败不应无条件终止整条对话；真正无法继续时应终结本轮并留下关联诊断信息。
4. **保持兼容：** 现有只传 `namespace_prefix`、`filter`、`limit`、`offset` 的调用行为和 MongoDB 文档格式不变。
5. **不破坏性迁移：** 沙箱遗留包先盘点并隔离，只有经过确认的定向清理才可删除。

## 5. 修复设计

### 5.1 MongoDBStore 接口兼容

涉及模块：`src/api_view/mongodb_store.py`。

#### 5.1.1 方法契约

检查并对齐当前锁定版本 `BaseStore` 的下列方法：

- `search(namespace_prefix, *, query=None, filter=None, limit=..., offset=..., refresh_ttl=...)`
- `asearch(...)` 对应异步签名
- `batch()` / `abatch()` 对 `search` 操作的参数透传
- 必要时检查 `list_namespaces()`、`get()`、`put()`、`delete()` 的抽象签名与返回类型

不能只在 `search()` 上加一个形参而遗漏 `asearch()` 或批量路径，否则记忆中间件或 Store 的其他消费者仍可能在不同调用方式下失败。

#### 5.1.2 `query` 语义

当前实现仅按 namespace 前缀和结构化 `filter` 查询 MongoDB，没有向量索引或全文索引。因此：

- `query=None`：保持现有 namespace + filter 查询行为。
- `query` 为非空字符串：在无索引配置下将其视为兼容性查询提示，不执行虚假的向量/语义排序；通过明确注释和日志说明本 Store 未配置语义检索，仍以 namespace/filter 约束及既有更新时间排序返回记录。
- `filter`、namespace 前缀、分页必须继续由 MongoDB 端执行，不能为了接收 `query` 而忽略授权 namespace 或放宽查询范围。
- `refresh_ttl`：若此 Store 不实现 TTL 刷新，则显式接收并记录为无操作，或在契约要求下给出一致的文档说明；不得因未知关键字再次抛 `TypeError`。
- 不把 `query` 文本拼入 Mongo 查询表达式，也不构造未经验证的正则表达式。

若依赖升级后 `BaseStore` 对无索引 query 的默认行为有变化，应按实际锁定版本调整本文契约，并增加精确测试；不得在实现时默默假设框架语义。

#### 5.1.3 返回类型和兼容性

- 返回值仍为 `Item`/当前 BaseStore 规定的兼容项类型，namespace、key、value 保持原数据。
- 默认 limit 以当前框架契约校准；若项目需要保留旧默认值，应确认调用点显式传入或文档化差异，防止无意扩大返回集合。
- `batch()` 中 Search 操作的选项必须完整传给同一套搜索实现。
- Store API 测试应使用真实 BaseStore 签名/类型检查，避免只用本地方法之间互相验证造成假阳性。

### 5.2 聊天流异常处理与历史可见性

涉及模块：`src/api_view/api/chat.py`、`src/api_view/agent_loader.py`，以及相应 SSE/历史 API 测试。

#### 5.2.1 异常状态流

- 对 Agent 流异常生成服务器端 `error_id`（随机、不可推断）并关联 `thread_id`。
- 日志记录 `error_id`、`thread_id`、异常类型和完整 traceback；对用户输入、API Key、Mongo URI 凭据、Skill 包内容进行必要脱敏。
- SSE 仍发送稳定、通用的用户文案；附带 `error_id` 供用户反馈与日志检索。不得返回异常字符串或堆栈。
- 明确发送 `thinking: end` 和一次终态 `done`，使前端不持续显示“正在思考”。
- 区分 Agent 运行错误和前端断开/任务取消。客户端取消不应被误记为服务内部错误；不要把 `CancelledError` 当成普通成功完成。

#### 5.2.2 失败轮次持久化

- 在进入 Agent 前记录本轮用户消息，避免模型/Store 错误后用户问题完全消失。
- 正常结束时继续按现有格式保存 user + assistant 消息。
- 异常结束时保留 user 消息；若已产生工具调用、可安全展示的工具结果或部分文本，按现有 schema 规范保存，并将本轮标记为 `failed`/错误状态（需选择与前端 schema 兼容的字段，不覆盖已存在的旧消息）。
- 不把部分 assistant token 当作已完成答案；UI 必须显式显示本轮失败，而不是看起来像有效完整回答。
- `save_display_messages` 或 `save_conversation` 自身失败时，仍需保留原始异常日志，不能让二次持久化错误掩盖根因；应有有限、可测试的异常边界。

#### 5.2.3 错误码

为前端和运维使用稳定、非敏感的错误分类，例如：

- `agent_store_error`
- `agent_tool_error`
- `agent_model_error`
- `agent_internal_error`

本次 `MongoDBStore.search()` 签名异常记录为 `agent_store_error`。无需把 Python 类路径暴露给浏览器。

### 5.3 本地 Skill 发现和执行隔离

涉及模块：`src/agent/main_agent.py`、`src/agent/memory/prompts.py`、`src/agent/skills/skill_loader.py`、`src/agent/middlewares/skills_sync.py`、`src/agent/tools/local_skill.py`，以及对应测试和本地启动/迁移说明。

#### 5.3.1 权威来源

- 受控本地 Skill 的身份、版本、激活状态和执行授权只读取 MongoDB `skill_registry` 中有效记录。
- 指令文件仅由内置受信 Skill 和 Registry 明确标记 ACTIVE 的版本注入。
- 用户明确要求执行本地 Skill 时，使用 `run_local_skill(skill_id, input_json)`；工具本身继续验证 Registry 状态、执行清单、隔离环境和输入 schema。
- 下载暂存、预检、激活和执行继续遵守既有人工确认工作流。
- 共享沙箱 `/skills` 中“存在文件”不等同于已安装、已激活或允许执行。

#### 5.3.2 Agent 指令

- 在主提示词及相关内置技能说明中明确：不得通过 `glob("**/SKILL.md")`、`ls /`、`find /skills`、读取路径等方式发现、判断或执行本地 Skill。
- 对本地 Skill 的能力查询必须依据当前 Registry/界面已提供状态；未提供状态时使用受控工具或向用户澄清。
- 普通对话不得因沙箱中存在 Skill 目录而自动调用 shell/文件工具。
- 保持普通文件操作可用于当前业务任务，但明确限制其不能用于取得 Skill 授权或执行入口。

#### 5.3.3 沙箱文件同步边界

- 区分应用仓库内置 Skill、受控 Registry 包、历史遗留 Skill 三类目录；确认 `SkillsSyncMiddleware` 不会把旧 `/skills/@...` 目录视作活跃授权来源。
- 在受控 Registry 包不需要共享 `/skills` 执行的前提下，优先只向受控运行器准备必需的 Skill 内容；不得将 Registry 的执行授权隐含地赋予整个共享沙箱。
- 不在本补丁中自动递归删除容器文件。交付时提供只读盘点步骤、备份建议及精确隔离/清理命令，由用户在明确确认后单独执行。
- 如果实现必须重建沙箱，先确认 `erp-sandbox` 中项目外文件、用户产物和需要保留的数据；无确认不执行破坏性清理。

#### 5.3.4 默认文件后端

保留 DeepAgent 通用 filesystem 能力供现有图表和报告工作流使用，但通过提示、目录访问封装和工具策略避免 Skill 授权/发现依赖其通用文件后端。若审查发现仅凭提示约束仍无法阻止根目录扫描，则实现最小范围的能力限制或受控目录路由，并证明不会破坏 `/workspace/output`、图表、报告及普通沙箱读写能力。不得为修复本问题直接把后端降级为 LocalShell，也不得移除所有文件工具。

### 5.4 异常诊断和运行时版本确认

- 启动时记录应用版本、Python 依赖版本（至少 LangGraph Store/DeepAgents）及 Store 兼容层版本，不记录密钥。
- 日志保留可按 `error_id` 查找单次 SSE 失败的完整 traceback。
- MongoDB 检查点只作为诊断依据，不替代 UI 展示消息；检查点含业务内容时继续遵循现有访问控制和隐私要求。
- 启动/健康检查可以验证 MongoDB 可连接，但不能在普通健康检查中执行会改动数据的 Store 查询或重置操作。

## 6. 影响文件与边界

预期实施触及：

- `src/api_view/mongodb_store.py`：BaseStore 搜索签名、query/TTL 兼容、批量调用。
- `src/api_view/api/chat.py`：SSE 异常终态、错误关联 ID、失败轮次保存。
- `src/api_view/agent_loader.py`：消息/会话持久化辅助逻辑（仅在需要时）。
- `src/agent/main_agent.py` 与 `src/agent/memory/prompts.py`：Skill 操作边界，不改变正常 ERP 路由。
- `src/agent/skills/skill_loader.py` 与 `src/agent/middlewares/skills_sync.py`：受信 Skill 加载与共享沙箱同步边界。
- `src/test/test_mongodb_store.py`（新建或扩展）：同步/异步/批量接口契约。
- `src/test/test_chat_stream_contract.py`（扩展）：异常消息保存、SSE 终态和取消语义。
- `src/test/test_skill_routing_prompt.py`、Agent 组装/技能同步测试（扩展）：禁止把旧文件视为授权来源。
- `doc/`：本设计与经确认后的实施任务拆分、迁移/验收说明。

本设计不要求更改 MongoDB 既有文档 schema、清理旧会话、在当前进程中热替换 Agent 或默认占用/变更端口。

## 7. 测试设计

### 7.1 单元与接口契约测试

1. `search()` 接受当前 BaseStore 所有关键字参数，包括 `query`、`filter`、分页和 `refresh_ttl`。
2. `asearch()` 接受相同参数并与同步搜索结果一致。
3. `query=None`、非空 query、namespace 前缀、filter、limit/offset 的行为明确且稳定；query 不会扩大 namespace 范围。
4. `batch()` 和 `abatch()` 的 search 选项完整透传，不再产生 unexpected keyword `TypeError`。
5. `Item`/`SearchItem` 返回结构满足项目锁定版本 BaseStore 消费者的实际要求。
6. 现有用户偏好、活跃 Skill 记录的 Store 读写用例不回归。

### 7.2 聊天流测试

1. 注入 `MongoDBStore.search(query=...)` 等效调用，完整主流程返回 final/done，不产生通用内部错误。
2. 注入模型、工具、Store 异常时：SSE 发送通用 error + error_id + 终态 done；thinking 结束。
3. 异常后用户消息和失败状态可通过历史 API 读取；不能把半截回答显示为成功。
4. 日志可用 error_id 检索异常类型/traceback，响应不泄露异常正文、API Key 或 Mongo URI 凭据。
5. 客户端取消不会错误地产生服务内部错误或留下“思考中”状态。
6. 消息/会话二次持久化失败时不会无限递归或吞掉原始错误。

### 7.3 Skill 路由和沙箱回归

1. Registry 为空、沙箱遗留 `/skills/@.../SKILL.md` 存在时，Agent 不将它报告为激活 Skill，也不通过 `glob/ls/read_file/execute` 执行它。
2. 明确指定且 ACTIVE、`execution_ready=true` 的本地 Skill 调用 `run_local_skill` 并经过受控 Docker 执行器。
3. 未激活、未就绪、Registry 不可用时受控工具返回明确失败状态，不降级到共享沙箱、SkillHub 或普通搜索。
4. 普通 ERP 查询、表格/图表生成、报告附件和共享沙箱既有文件工作流仍可用。
5. 对旧目录的扫描、隔离、清理流程不做隐式容器删除；测试默认使用临时容器/fixture。

### 7.4 真实验收

- 在项目指定工作区启动后端和前端，发送普通对话及一次需要调用 Store 的请求。
- 通过实际前端 SSE 和历史接口确认完整返回及持久化，不只直接调用 Python 函数。
- 以 Registry 为空、旧 Skill 目录存在作为负向验证，确认不会发生根目录扫描和未授权执行。
- 以已激活的测试 Skill 和测试输入完成受控执行正向验证；确认运行记录、结构化结果和证据符合当前合约。
- 全量 `src/test` 通过；真实 Docker E2E 在明确启用和 digest 镜像条件下执行并记录结果。未执行时必须标记未验收，不能将其等同于通过。

## 8. 实施顺序建议

1. 锁定正在运行服务使用的依赖版本和 `BaseStore` 契约，新增失败测试复现 `query` TypeError。
2. 修正 MongoDB Store 同步、异步、批量方法并通过契约测试。
3. 为聊天异常流增加关联 ID、终止状态和失败消息持久化测试，再实现最小代码变更。
4. 盘点旧 Skill 加载、同步、提示词与共享沙箱路径，添加 Registry 为空但遗留目录存在的失败测试。
5. 收敛提示词和沙箱/Skill 路由边界，运行已有普通文件、图表、下载和受控 Skill 执行回归。
6. 在本地运行完整测试及应用级验收；如涉及容器旧文件的迁移/删除，单独形成经用户确认的操作步骤，不与代码部署隐式绑定。

## 9. 兼容、风险和回滚

### 9.1 兼容要求

- 保持现有 API 路径、SSE 事件顺序约定、会话 MongoDB schema 和旧消息读取兼容。
- 新增 SSE 错误字段必须为可选字段，旧前端仍能显示通用错误。
- 不改变普通采购问答、订单人工审批、图表附件、普通 `web_search`、SkillHub 调用的授权规则。

### 9.2 主要风险

- 对 `query` 仅做兼容而不实现语义检索，可能使调用方以为搜索结果按 query 相关性排序。必须在代码文档/日志中清楚声明，且本补丁不得宣传语义检索已解决。
- 失败消息持久化若在同一流异常处理中再次失败，会掩盖原错误；需隔离二次持久化异常并保留原始 error_id。
- 过度限制文件工具会破坏图表、报告和其他通用文件流程；必须增加正向回归测试。
- 共享沙箱是长期复用容器，目录清理可能删除用户产物；迁移操作需先盘点、备份并精确限定路径。
- 只补提示词无法提供强安全边界；授权必须由运行时工具和 Registry 校验保障。

### 9.3 回滚策略

- 代码通过单独、可审查提交交付；若聊天流处理导致前端不兼容，可回滚 SSE 新字段/展示逻辑，但 Store 签名修复应保留。
- 不对 MongoDB 历史数据执行 schema 迁移，因此应用代码回滚不需数据回滚。
- 不自动清理 Docker 目录；如执行隔离迁移，保留备份路径并单独记录恢复步骤。

## 10. 验收标准

补丁仅在全部满足以下条件后视为完成：

- `MongoDBStore` 的同步、异步和批量搜索均兼容当前锁定版本 `BaseStore` 参数，现场 TypeError 可由回归测试稳定复现为已修复。
- 普通对话及触发记忆检索的真实 Web 请求可以结束并写入历史。
- 任意 Agent 流异常均结束 thinking 状态；错误可由 error_id 在服务日志中定位；用户看到安全提示，失败轮次至少保留用户消息。
- Registry 为空而共享沙箱留有旧联网搜索包时，不会通过 `glob/ls` 发现并尝试执行该包。
- 已激活的可执行本地 Skill 仍只经 `run_local_skill` 和受控 Docker 运行时完成应用级闭环。
- 普通 ERP/MCP、订单审批、图表/报告与文件输出回归通过。
- `src/test` 全量通过，真实 Docker E2E 结果如实记录；未跑项目不得标记验收通过。
- 交付说明清楚列出遗留沙箱文件处理方式，并且没有未经确认的数据删除、容器重建或端口占用变更。

## 11. 当前尚需实施阶段确认的细节

- `BaseStore.search(query=...)` 在项目锁定依赖版本中的精确消费语义，以及本项目接受“兼容但不做语义排序”还是应另行实现受限文本匹配。
- 前端消息 schema 对失败状态的现有呈现能力；若暂无失败消息状态，应采用向后兼容的可选字段并最小扩展前端。
- 遗留 `/skills/@zcwl/multi-search-engine` 是可隔离、备份后删除，还是由用户保留用于离线参考；默认不删除。
- 是否需要把 Store、聊天错误持久化、Skill 隔离拆为独立补丁/提交；建议分开验证与提交，但以任务划分文档为准。
