# ERP 智能采购助手 — Harness Engineering 架构

> 基于 DeepAgent、LangGraph 与 MCP 的摩托车零部件采购智能助手，严格遵循 **Harness Engineering** 工作流（Planning → Executing → Review → Result）。仓库内置可重复重置的本地测试 ERP，适合在单机完成 Agent、MCP、网页搜索和受控本地 Skill 的联调。

***

## 项目简介

本项目是一个面向摩托车零部件采购管理场景的 **AI Agent 系统**。Agent 通过 MCP 调用 ERP 工具；默认开发链路使用仓库内的 SQLite 测试 ERP，也可以按 MCP 接口契约对接外部 ERP。除采购能力外，项目还提供可追溯的网页搜索和经过授权的本地 Skill 执行路径。

- 供应商智能分析（信用评级、供货能力对比）
- 采购订单全生命周期管理（创建/修改/审批）
- 库存预警与出入库管理
- 零部件搜索与供应商关联查询
- 数据可视化图表生成（26 种图表类型）
- 结构化文档输出（Markdown/HTML/CSV/JSON）
- 人工审批流程（HITL — Human-in-the-Loop）

***

## 技术栈

| 层级           | 技术                                    | 说明                      |
| ------------ | ------------------------------------- | ----------------------- |
| **LLM**      | 通义千问 qwen3.8-flash（默认）                | DashScope，可通过环境变量配置     |
| **Agent 框架** | DeepAgent + LangGraph                 | 状态图引擎，支持中断/恢复/子Agent    |
| **MCP 协议**   | FastMCP + SSE                         | Agent ↔ ERP 的工具桥接层      |
| **Web 框架**   | FastAPI + Uvicorn                     | SSE 流式响应                |
| **前端**       | Next.js 16 + React 19 + TailwindCSS 4 | 流式对话 UI + 中断交互          |
| **数据库**      | MongoDB (Motor/Pymongo)               | 会话/消息/Store 持久化         |
| **沙箱**       | Docker SDK                            | Agent 工具与本地 Skill 隔离执行  |
| **图表**       | Matplotlib + Pandas                   | 26 种图表生成                |
| **语言**       | Python 3.13+ / TypeScript             | 后端 Python，前端 TypeScript |

***

## 系统架构

```
┌─────────────────────────────────────────────────────────────────┐
│                    Frontend (Next.js :3000)                       │
│              SSE 流式对话 + HITL 中断交互 + 历史管理              │
└────────────────────────────┬────────────────────────────────────┘
                             │ HTTP / SSE
┌────────────────────────────▼────────────────────────────────────┐
│              Backend API (FastAPI :8000)                          │
│   chat.py (SSE流) + history.py (会话CRUD) + agent_loader.py      │
│   MongoDBStore + MongoDBSaver（会话与状态持久化）                 │
└────────────────────────────┬────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────┐
│              Agent Core (DeepAgent)                               │
│  ┌──────────┐ ┌───────────────┐ ┌─────────────┐ ┌────────────┐ │
│  │ LLM      │ │ Composite     │ │ 9 中间件     │ │ 2 子Agent  │ │
│  │ qwen3.8- │ │ Backend       │ │ Harness与   │ │ analyst    │ │
│  │ flash    │ │ (Docker+Store)│ │ 中间件      │ │ order      │ │
│  └──────────┘ └───────────────┘ └─────────────┘ └────────────┘ │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │ Tools: MCP 注册工具 + 主 Agent 自定义工具                      ││
│  │ 图表/文档/文件 + 网页搜索/抓取 + SkillHub + 本地 Skill        ││
│  └─────────────────────────────────────────────────────────────┘│
└────────────────────────────┬────────────────────────────────────┘
                             │ MCP (SSE)
┌────────────────────────────▼────────────────────────────────────┐
│              MCP Server (FastMCP :9000)                           │
│   suppliers(5) + parts(5) + orders(7) + inventory(6) = 23 tools │
└────────────────────────────┬────────────────────────────────────┘
                             │ HTTP REST
┌────────────────────────────▼────────────────────────────────────┐
│              本地测试 ERP (:8081)                                 │
│        SQLite 演示数据 / 通过 MCP 接口契约可替换为外部 ERP          │
└─────────────────────────────────────────────────────────────────┘
```

***

## 核心功能

### 1. Harness 工作流（Planning → Executing → Review → Result）

Agent 围绕四阶段 Harness 工作流组织过程；具体阶段和业务审查由任务类型及配置决定：

- **Planning**：分析用户意图，生成任务规划（前端展示 TodoList）
- **Executing**：调用 MCP 工具 / 沙箱执行代码 / 委派子Agent
- **Review**：审查执行结果，验证数据完整性
- **Result**：结构化输出最终结果

### 2. Docker 沙箱与 Skill 隔离

项目工具使用共享 Agent 沙箱；第三方本地 Skill 使用另外的短生命周期受控容器。两者采用不同的权限边界，Skill 运行时限制镜像、网络出口、资源、输入和输出。不要将其理解为可运行任意语言或任意第三方依赖的通用执行平台。

### 3. 本地测试 ERP

仓库内置 FastAPI + SQLite 测试 ERP，并在首次启动时准备固定演示数据。它实现 MCP 所需的供应商、零部件、订单和库存接口，供本地功能验证使用；不包含生产 ERP 的财务、权限或多仓管理能力。

### 4. HITL 人工审批

- 订单创建/更新触发 `interrupt_on` 中断
- 前端展示审批卡片，用户批准后恢复执行
- 缺少字段时触发信息补充中断

HITL 只约束 Agent 调用路径。直接调用本地测试 ERP REST API 不会经过聊天审批；订单 REST 创建固定待审核状态，状态更新由服务端逐步校验。该测试 ERP 不提供生产级身份、角色或数据权限。

### 本地运行边界

- 默认 API、MCP、测试 ERP 和启动脚本只绑定 `127.0.0.1`；Web CORS 只允许 `http://localhost:3000`。CORS 不是身份验证或本机进程访问控制。
- Web API 按单 worker 运行；MongoDB 会话并发锁仍是进程内单例，不支持多 worker 或多实例。
- `/health` 与 `/health/live` 只表示进程存活；`/health/ready` 检查 MongoDB、测试 ERP、MCP 和 Agent backend。未隔离 LocalShell fallback 会标记为 degraded。
- Docker 失败默认不降级。只有显式设置 `ALLOW_UNSANDBOXED_FALLBACK=true` 才启用宿主机 LocalShell，并失去 Docker 隔离保证；默认值为 `false`。
- 共享机器、局域网访问、反向代理或公网访问超出当前单机单用户范围，需先补认证、会话所有权、代理信任边界和部署安全设计。

### 5. 子Agent 委派

- **procurement-analyst**：采购分析师（数据分析 + 图表生成）
- **procurement-order**：订单专家（订单 CRUD + 审批流程）

### 6. 9 层自定义中间件栈

| # | 中间件                             | 职责              |
| - | ------------------------------- | --------------- |
| 1 | SandboxHealthMiddleware         | 沙箱健康检查          |
| 2 | HarnessPhaseMiddleware          | 阶段状态与 rubric 注入 |
| 3 | ContextInjectionMiddleware      | 用户上下文注入         |
| 4 | SkillsSyncMiddleware            | 内置技能同步          |
| 5 | UserSkillsRestoreMiddleware     | 用户技能恢复          |
| 6 | SkillDiscoveryGuardMiddleware   | 限制本地 Skill 调用路径 |
| 7 | ToolsSummarizationMiddleware    | 工具调用摘要          |
| 8 | MemoryUpdateMiddleware          | 用户偏好提取          |
| 9 | SandboxCircuitBreakerMiddleware | 沙箱连续失败熔断        |

模型调用和工具调用上限由框架中间件单独控制，不计入上述 9 层。

### 7. 工具与可扩展能力

- **23 个 MCP 工具**：供应商(5) + 零部件(5) + 订单(7) + 库存(6)
- 主 Agent 自定义工具以 `src/agent/main_agent.py` 的 `get_custom_tools()` 为准；MCP 工具以 MCP server 实际注册清单为准，不在文档固定总数。
- **外部能力分流**：普通网页查询走 `web_search`；明确指定 `@命名空间/技能名` 时走 SkillHub；明确指定已启用的本地 Skill 时才走本地 Skill 运行时。三条路径不会在失败后静默互相替换。

***

## 项目结构

```
ERP-AGENT-local-test-erp/
├── frontend/                          # Next.js 前端
│   ├── src/
│   │   ├── app/                       # App Router
│   │   ├── components/                # UI 组件
│   │   │   ├── chat/                  # 对话区（消息/输入/工具调用/思考动画）
│   │   │   ├── interrupt/             # HITL 中断交互（审批/补充信息）
│   │   │   ├── sidebar/               # 侧边栏（历史/搜索）
│   │   │   └── common/                # 通用组件
│   │   ├── hooks/                     # useChat / useSSE / useHistory
│   │   └── lib/                       # API / SSE解析 / 类型定义
│   └── package.json
│
├── src/                               # Python 后端
│   ├── agent/                         # Agent 核心
│   │   ├── main_agent.py              # 主入口：create_main_agent() 7步组装
│   │   ├── config.py                  # 全局配置
│   │   ├── middleware_config.py       # 子Agent中间件工厂
│   │   ├── backends/                  # Docker 沙箱后端
│   │   │   ├── custom_opensandbox.py  # Docker SDK 封装（30+ 方法）
│   │   │   ├── sandbox_setup.py       # 共享 Agent 沙箱创建
│   │   │   ├── sandbox_manager.py     # 沙箱实例管理
│   │   │   ├── sandbox_proxy.py       # 代理层（热替换）
│   │   │   └── seccomp.json           # seccomp 安全策略
│   │   ├── middlewares/               # 自定义中间件
│   │   ├── tools/                     # Agent 自定义工具
│   │   │   ├── document_generator.py  # 文档生成（MD/HTML/CSV/JSON）
│   │   │   ├── download_sandbox_file.py # 沙箱文件下载
│   │   │   ├── chart_generator.py     # 26 种图表
│   │   │   ├── web_fetch.py           # 受限 URL 抓取 + 兼容安装入口
│   │   │   ├── web_search.py          # 结构化网页搜索与证据输出
│   │   │   ├── local_skill.py         # 本地 Skill 暂存/启用/受控执行
│   │   │   └── hitl_tools.py          # HITL 人工介入
│   │   ├── subagents/                 # 子Agent（YAML声明式）
│   │   └── memory/                    # 系统提示词 + 操作手册
│   ├── api_view/                      # FastAPI Web 层
│   │   ├── web_main.py                # 应用入口
│   │   ├── agent_loader.py            # Agent 单例（MongoDB持久化）
│   │   ├── mongodb_store.py           # LangGraph Store（MongoDB实现）
│   │   └── api/                       # 路由（chat + history）
│   ├── mcp_server/                    # MCP 网关（23个ERP工具）
│   ├── skills/                        # 技能文件（文件夹级）
│   └── download/                      # 生成文件下载目录
│
├── .env                               # 环境变量配置
├── pyproject.toml / uv.lock           # Python 依赖与锁定版本
├── scripts/                           # Windows 本地启动与停止入口
└── doc/PYTHON_BACKEND_GUIDE.md        # 后端历史代码解析，可能与当前实现有差异
```

***

## 快速启动

### Windows 推荐方式：一键启动

项目根目录提供本地单用户联调入口。首次使用前完成一次依赖安装、`.env` 配置、MongoDB 启动和 `erp-sandbox` 容器创建；之后通过以下命令启动或停止整套服务：

```powershell
.\scripts\start-local.ps1
.\scripts\stop-local.ps1
```

启动器按顺序启动本地测试 ERP（`8081`）、MCP（`9000`）、API（`8000`）和前端（`3000`），并将它实际启动的 PID 与日志写入 `data/local-dev-state.json` 和 `data/logs/`。成功后访问：

```text
http://127.0.0.1:3000
```

`localhost` 通常也会指向同一台机器，但本项目的服务绑定和启动器输出都使用 `127.0.0.1`；本地联调时建议统一使用该地址，避免浏览器开发服务器的跨源提示干扰排查。

启动器不会替换、终止或接管未知的端口占用进程，尤其不会强制结束其他程序占用的 `8000` 端口。若端口已被健康服务使用，启动器会复用它；若端口由未知或异常进程占用，则会停止并报告 PID。仅检查前置条件和端口状态：

```powershell
.\scripts\start-local.ps1 -CheckOnly
```

需要在启动后自动打开浏览器：

```powershell
.\scripts\start-local.ps1 -OpenBrowser
```

### Local Skill 常驻受控出口（可选）

Local Skill Docker 拓扑默认关闭，不影响普通 ERP/聊天。先在本机 `.env` 配置完整的 runtime、基础镜像和 registry 工具镜像 `name@sha256:<64位摘要>`，再运行镜像准备入口：

```powershell
$env:LOCAL_SKILL_RUNTIME_IMAGE = "<runtime name@sha256:digest>"
$env:LOCAL_SKILL_IMAGE_BASE_IMAGE = "<python base name@sha256:digest>"
$env:LOCAL_SKILL_IMAGE_REGISTRY_IMAGE = "<registry name@sha256:digest>"
.\scripts\prepare-skill-images.ps1
```

该流程使用只绑定本机回环地址的临时 registry，验证 Docker SDK 可按最终 RepoDigest 查找镜像，并清理临时容器和临时 tag。最终 runtime/proxy RepoDigest 需写入本机 `.env` 的 `LOCAL_SKILL_RUNTIME_IMAGE` 与 `LOCAL_SKILL_EGRESS_PROXY_IMAGE`。不得改用浮动 tag 或把本机摘要提交到 Git。

设置 `LOCAL_SKILL_TOPOLOGY_ENABLED=true` 后，可单独管理基础设施：

```powershell
.\scripts\manage-local-skill-topology.ps1 -Action Start
.\scripts\manage-local-skill-topology.ps1 -Action Status
.\scripts\manage-local-skill-topology.ps1 -Action Status -VerifyPublicEgress
.\scripts\manage-local-skill-topology.ps1 -Action Stop
.\scripts\manage-local-skill-topology.ps1 -Action Reset
```

日常启动器只有显式带 `-WithLocalSkillTopology` 才会先启动并检查该拓扑；该参数不会启用 `LOCAL_SKILL_EXECUTION_ENABLED`。执行授权仍需单独配置。代理不发布宿主机端口；Skill 容器只加入 internal private 网络，通过固定别名访问代理。`Reset` 仅删除精确标签匹配的本项目资源，发现未知或活动容器会拒绝清理。`Stop` 默认只停止本轮应用进程；只有显式指定 `-StopLocalSkillTopology` 才同时停止代理。`8000` 已被其他进程占用时启动器不会停止、替换或迁移该进程。

### 首次准备

以下步骤仅需首次配置时执行；完成后日常使用 `start-local.ps1` 即可。

### 环境要求

- Python 3.13+
- Node.js 18+
- MongoDB 6.0+
- Docker Desktop（已启动）
- 通义千问 API Key（DashScope）

### 1. 克隆项目 & 安装依赖

```powershell
# 克隆项目
git clone <repo-url>
cd ERP-AGENT

# Python 依赖与虚拟环境
uv sync --locked

# 前端依赖（使用锁定版本）
cd frontend
npm ci
cd ..
```

### 2. 配置环境变量

编辑项目根目录 `.env` 文件：

```env
# 通义千问 API Key（阿里云 DashScope）
DASHSCOPE_API_KEY=sk-your-api-key

# MongoDB 连接
MONGODB_URI=mongodb://localhost:27017
MONGODB_DB_NAME=erp_agent

# 本地 SQLite 测试 ERP
ERP_BASE_URL=http://127.0.0.1:8081

# MCP Server 地址（本地）
MCP_SERVER_URL=http://127.0.0.1:9000

# 共享 Agent 沙箱 Docker 镜像
SANDBOX_IMAGE=python:3.11-slim
```

会话、前端历史、展示消息和 LangGraph 状态都保存在 `MONGODB_URI` 指向的 `MONGODB_DB_NAME` 中。更换 URI 或数据库名会显示另一套历史记录；本地测试 ERP 的 SQLite 数据与这些聊天记录无关。

### 3. 启动 MongoDB

```powershell
# 确保 MongoDB 正在运行
mongod --dbpath /path/to/data

# 或使用 Docker
docker run -d --name mongodb -p 27017:27017 mongo:6.0
```

### 4. 启动 Docker 沙箱容器

```powershell
docker run -d \
  --name erp-sandbox \
  -w /workspace \
  python:3.11-slim \
  sleep infinity
```

### 手工启动与排障

以下命令仅用于定位单个服务问题；日常联调优先使用一键启动。所有命令都在项目根目录、已激活 `.venv` 的 PowerShell 中运行。

#### 1. 启动本地测试 ERP（端口 8081）

```powershell
$env:TEST_ERP_ALLOW_RESET = "true"
uv run python -m uvicorn src.test_erp.app:app --host 127.0.0.1 --port 8081
```

首次启动会创建 `data/test_erp.sqlite3` 并写入固定演示数据。仅本地开发时设置 `TEST_ERP_ALLOW_RESET=true` 才会注册 `POST /api/test/reset`；请求仍须来自 loopback client，且 Host 必须为 loopback/localhost。

#### 2. 启动 MCP Server（端口 9000）

```powershell
uv run python -m src.mcp_server.server_main
```

看到以下输出表示成功：

```
Starting MCP Server on 127.0.0.1:9000 (SSE transport)
Uvicorn running on http://127.0.0.1:9000
```

#### 3. 启动后端 API（端口 8000）

```powershell
uv run python -m src.api_view.web_main
```

看到以下输出表示成功：

```
AgentLoader initialized
Starting ERP Agent Web Server...
Uvicorn running on http://127.0.0.1:8000
```

#### 4. 启动前端（端口 3000）

```powershell
cd frontend
npm run dev
```

#### 5. 访问应用

浏览器打开 <http://127.0.0.1:3000> 即可使用。

***

> 注意：本地测试 ERP 必须先于 MCP Server 启动；MCP Server 必须先于 Backend API 启动，因为 Agent 初始化时会连接 MCP Server 加载 23 个 ERP 工具。测试 ERP 不需要 MySQL；Agent 对话持久化仍需要 MongoDB。

本地测试 ERP 的接口文档位于 <http://127.0.0.1:8081/docs>。开发时可在另一个终端运行 API 回归：

```bash
uv run python -m unittest discover -s src/test -t . -q
```

项目后端测试使用 Python 标准库 `unittest`，不需要安装 pytest。固定环境要求为 Python 3.13+；依赖使用 `uv sync --locked` 安装。前端使用 Node.js 18+ 和锁定依赖：

```powershell
cd frontend
npm ci
npm test -- --run
npm run build
cd ..
```

真实 MongoDB、Docker、DashScope、MCP 和 Local Skill 应用测试不属于普通单元测试。只有在本机明确启动相应依赖并设置项目已有门控环境变量时才运行；未满足门控必须显示为 skipped/unknown，不得把 mock 或静态检查描述为真实依赖验收。

## 本地 ERP 回归测试

1. 启动本地 ERP：`uv run python -m uvicorn src.test_erp.app:app --host 127.0.0.1 --port 8081`
2. 启动 MCP：`uv run python -m src.mcp_server.server_main`
3. 运行 MCP 工具测试：`uv run python src/test/test_mcp.py`
4. 运行 Agent 端到端测试：`uv run python src/test/agent_test.py`

所有终端使用同一 `.env`，其中 `ERP_BASE_URL=http://127.0.0.1:8081`。若 9000 端口已有 MCP 进程占用，可在启动 MCP 前设置 `MCP_PORT=9001`，并设置 `MCP_SERVER_URL=http://127.0.0.1:9001` 后再运行 Agent/MCP 测试。测试数据重置仅通过本机启用 `TEST_ERP_ALLOW_RESET=true` 后调用 `POST /api/test/reset`。

## 网页搜索与证据验证（博查）

默认 `WEB_CAPABILITY_MODE=legacy`，保留原有网页查询兼容路径，不影响 ERP 工具。启用 V2 后，`web_search` 使用博查 Web Search API 产生候选来源，`web_fetch` 只通过受限抓取器读取允许的公共 URL；它们都会输出结构化证据，而不是把模型记忆或搜索摘要当作事实。

只在本机 `.env` 或部署密钥管理中配置密钥，切勿把真实密钥提交到仓库：

```env
WEB_CAPABILITY_MODE=v2
WEB_SEARCH_PROVIDER=bocha_web_search
WEB_FETCH_PROVIDER=guarded_http
BOCHA_API_KEY=<secret>
WEB_OFFICIAL_DOMAINS=deepseek.com,api-docs.deepseek.com
```

对于“最新”“官方”这类时间敏感或权威性声明，系统必须成功抓取并验证允许的官方域名页面；搜索摘要、页面版权年份、抓取时间和模型回答本身都不足以单独支持该结论。没有成功的官方抓取时，最终答复应明确说明无法确认。

前端会在对话中展示来源 URL、抓取状态、官方域名匹配和限制说明，并将这些 `web_evidence` 与最终答复一起保存到 MongoDB 历史。刷新页面后再次打开同一会话，应能恢复这些证据卡片。

真实博查验收默认关闭。仅在已安全配置 `BOCHA_API_KEY` 的本机环境中执行：

```powershell
$env:BOCHA_WEB_SEARCH_E2E = "true"
uv run python -m unittest src.test.test_bocha_web_search_e2e -v
```

该测试只查询公开文档，并且不输出认证头、Provider 原始响应或页面正文。未设置开关时测试会被跳过；不需要启动后端 API，因此不会占用 `8000` 端口。

## 本地 Skill：下载、启用与受控执行

下载本地 Skill 不等于它已启用，更不等于它可执行。完整生命周期为：

```text
来源 URL → 暂存（stage）→ 静态预检 → 用户明确确认 → 启用（active）→
执行就绪（execution_ready）→ 受控 Docker 运行 → 结构化来源与结果回写历史
```

本项目只允许符合 `python_stdlib + json_v1` 固定协议、没有第三方依赖并且通过预检的包进入受控 Docker 运行时。普通“搜索一下”不会自动改用下载的 Skill；只有用户在聊天中明确指定已启用的 `skill_id`，系统才会调用本地 Skill 路径。

常见状态与处理方式：

| 状态 / 错误码                      | 含义                   | 下一步                  |
| ----------------------------- | -------------------- | -------------------- |
| `installed_disabled`          | 包已暂存，尚未获得启用确认        | 查看预检结果并明确确认启用        |
| `active` 但非 `execution_ready` | 仅描述型 Skill 或执行清单不受支持 | 不可执行；改用支持的包或其他明确指定路径 |
| `skill_not_found`             | 指定的 Skill ID 或版本不存在  | 检查暂存记录和版本            |
| `sandbox_unavailable`         | Docker 运行镜像或沙箱不可用    | 修复本地 Docker/镜像配置     |
| `network_policy_unavailable`  | 受控代理、私网隔离或健康检查不满足    | 修复 proxy 与双网络拓扑      |
| `dependencies_unsupported`    | 包声明了第三方依赖            | 当前版本会安全拒绝，不自动安装依赖    |

本地 Skill、普通网页搜索和 SkillHub 是三条独立路径。`@namespace/skill` 只使用 SkillHub 服务型 Skill；本地 Skill 失败时不会静默改用网页搜索或共享 Agent 沙箱。

默认关闭本地包执行。先在本机完成现有受控 Docker/proxy 拓扑配置，再在本机环境变量中设置以下非秘密 E2E 参数：

```powershell
$env:LOCAL_SKILL_EXECUTION_ENABLED = "true"
$env:SKILL_REGISTRY_ENABLED = "true"
$env:LOCAL_SKILL_RUNTIME = "docker"
$env:LOCAL_SKILL_RUNTIME_IMAGE = "<digest-pinned-runtime-image>"
$env:LOCAL_SKILL_EGRESS_PROXY_IMAGE = "<digest-pinned-proxy-image>"
$env:LOCAL_SKILL_EGRESS_NETWORK = "<existing-private-network>"
$env:LOCAL_SKILL_EGRESS_UPLINK_NETWORK = "<existing-uplink-network>"
$env:LOCAL_SKILL_EGRESS_PROXY_URL = "http://skill-egress-proxy:3128"
$env:LOCAL_SKILL_PROXY_HEALTH_URL = "http://skill-egress-proxy:3128/healthz"
$env:LOCAL_SKILL_APPLICATION_E2E = "true"
$env:LOCAL_SKILL_APPLICATION_E2E_URL = "<immutable-public-https-archive-url>"
$env:LOCAL_SKILL_APPLICATION_E2E_SHA256 = "<64-lowercase-hex-sha256>"
$env:LOCAL_SKILL_APPLICATION_E2E_SKILL_ID = "<safe-skill-id>"
$env:LOCAL_SKILL_APPLICATION_E2E_VERSION = "<safe-version>"
$env:LOCAL_SKILL_APPLICATION_E2E_QUERY = "<public-non-sensitive-query>"

uv run python -m unittest src.test.test_local_skill_application_e2e -v
```

该测试先下载一次公开包并校验 SHA-256；只有校验成功后，才把相同字节交给真实暂存、启用和 `run_local_skill` 路径。它不连接 MongoDB、不启动 Web 服务、不占用 `8000`，也不会创建常驻网络或代理容器。若 E2E 门控未开启，真实用例会跳过，离线配置与哈希契约测试仍会执行。

人工聊天验收应在已运行的本地服务中输入：

```text
请使用已启用的本地 Skill <skill_id> 搜索：<公开查询>
```

界面应依次显示终态 Skill 操作、经过 URL 策略过滤的网页来源、最终回复，并在刷新后从历史中恢复。需要立即停止本地包执行时，仅设置：

```powershell
$env:LOCAL_SKILL_EXECUTION_ENABLED = "false"
```

不要把 `.env`、API Key、代理内部地址、认证头、包内容或运行日志提交到仓库或截图中。

***

## 项目亮点

### 1. 真正的 Harness Engineering 架构

不是简单的 ChatBot，而是严格遵循 **Planning → Executing → Review → Result** 四阶段工作流。前端实时展示每个阶段的状态变化（Phase Bar + TodoList），用户可清晰看到 Agent 的思考和执行过程。

### 2. Docker 沙箱与隔离本地 Skill

Agent 共享沙箱用于项目工具工作区。本地第三方 Skill 使用独立、短生命周期的受控容器，并要求固定 digest 镜像、受限资源、私网隔离及受控公网代理；两种运行路径不混用。未满足配置时，本地 Skill 执行会失败关闭。

### 3. 可复现的本地开发环境

本地测试 ERP 使用 SQLite 和固定演示数据，启动时可自动初始化；Agent 的聊天、历史和图状态仍保存在 MongoDB。Windows 一键启动器负责启动/停止 ERP、MCP、API 和前端，并保留端口占用保护。

### 4. 完整的 HITL 审批流程

订单创建/更新需人工审批，缺少字段时触发信息补充中断。基于 LangGraph 的 interrupt/resume 机制，前端展示审批卡片和信息补充表单。

### 5. Harness 与中间件

系统组合任务规划、执行、白名单业务审查和结果输出，并通过中间件处理沙箱健康、用户上下文、Skill 边界、工具摘要、记忆及调用限制等横切职责。具体审查范围由 `src/agent/harness.py` 的白名单和 rubric 决定，不代表所有对话都会进入审查。

### 6. MCP 协议解耦

Agent 不直接调用 ERP API，而是通过 MCP Server 提供的 23 个标准化工具交互。MCP 层可独立部署、独立扩展，Agent 侧无需关心 ERP 接口细节。

### 7. MongoDB 全链路持久化

- **MongoDBSaver**：LangGraph Checkpointer（会话状态持久化）
- **MongoDBStore**：LangGraph Store（跨会话用户偏好/技能存储）
- **display\_messages**：前端展示消息持久化
- **conversations**：会话列表管理

### 8. 子Agent 委派

采购分析和订单处理任务可按配置委派给专用子Agent；是否委派取决于当前任务与 Agent 的执行策略。

### 9. SSE 流式协议

完整的 SSE 事件协议：`thinking` → `token` → `tool_start` → `tool_result` → `phase` → `todo_update` → `interrupt` → `done`。前端逐 token 渲染，实时展示工具调用和阶段变化。

### 10. 网页证据与 Skill 路径隔离

网页搜索可将结构化来源、抓取状态和限制条件随对话持久化；本地 Skill 和 SkillHub 分别经过独立授权与执行入口。下载内容不会自动成为 Agent 指令或可执行代码。

***

## API 端点

| 方法     | 路径                               | 说明                  |
| ------ | -------------------------------- | ------------------- |
| POST   | `/api/chat/stream`               | SSE 流式对话            |
| POST   | `/api/chat/{thread_id}/resume`   | 中断恢复                |
| GET    | `/api/chat/{thread_id}/state`    | 获取中断状态              |
| GET    | `/api/chat/{thread_id}/history`  | 获取消息历史              |
| GET    | `/api/history?user_id={user_id}` | 获取会话列表              |
| DELETE | `/api/history/{thread_id}`       | 删除会话                |
| GET    | `/api/download/{filename}`       | 下载生成文件              |
| GET    | `/health`                        | liveness 兼容端点       |
| GET    | `/health/live`                   | liveness            |
| GET    | `/health/ready`                  | 依赖与 Agent readiness |

***

## 开发说明

- 后端历史代码解析见 [PYTHON\_BACKEND\_GUIDE.md](./doc/PYTHON_BACKEND_GUIDE.md)；当前实现以源码和运行机制文档为准。
- 修改 Agent 行为：编辑 `src/agent/memory/prompts.py`（系统提示词）
- 添加新工具：在 `src/agent/tools/` 创建工具文件，在 `main_agent.py` 注册
- 添加新中间件：在 `src/agent/middlewares/` 创建，在 `main_agent.py` 中间件栈中添加
- 修改子Agent：编辑 `src/agent/subagents/configs/*.yaml`

本地 Skill 执行默认关闭；E2E 测试的配置和安全前置条件见上文“本地 Skill：下载、启用与受控执行”。不要将 `.env`、API Key、代理内部地址、认证头、包内容或运行日志提交到仓库或截图中。
