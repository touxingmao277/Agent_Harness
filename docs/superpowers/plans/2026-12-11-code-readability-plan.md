# 代码可读性整理实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不改变现有业务行为的前提下，提高 ERP Agent 项目的代码可读性，统一中文注释、模块说明、Python 代码块说明，并删除经引用分析和测试证明没有用途的冗余代码。

**Architecture:** 采用分阶段整理。先建立文件清单和测试基线，再按后端核心、后端服务与工具、前端、启动脚本四个边界补充模块说明和关键流程注释。冗余删除只处理可证明未引用的私有代码、重复分支和过时注释，不进行未经验证的业务重写。

**Tech Stack:** Python 3.13、FastAPI、LangGraph/LangChain、MCP、Next.js、React、TypeScript、PowerShell、unittest、Vitest、Playwright。

**Spec:** 本次用户需求：阅读全部代码，删除多余代码；所有注释使用中文；每个代码文件添加文件级说明；Python 文件为每个主要代码块添加中文说明。

## Global Constraints

- 不改变公开接口、工具参数、SSE 事件结构、数据库字段和现有业务流程。
- 不修改 `.env`、密钥、依赖目录、构建产物和运行数据。
- 删除代码前必须通过 `rg`、导入关系或测试确认没有有效调用方。
- 注释说明设计目的、输入输出和关键边界，避免逐行复述语句。
- 代码注释统一使用中文；第三方 API 名称、协议名称和必要的英文标识保留原文。
- 每个阶段完成后运行对应后端或前端测试。

## Review Focus

- 注释批量添加不能破坏 Python 语法、TypeScript JSX 或 PowerShell 字符串。
- Python 异步流、LangGraph 中间件和中断恢复流程必须保持事件顺序不变。
- Web 搜索、审批、文件导出等安全边界不能因删代码而放宽。
- 前端注释不能被 Next.js 客户端/服务端边界误解释为代码或指令。
- 删除“看似重复”的工具适配器前必须确认其测试和动态加载路径仍可达。

### Task 1: 建立基线与文件责任清单

**Files:**
- Create: `docs/superpowers/plans/2026-12-11-code-readability-inventory.md`
- Test: existing backend and frontend test commands

- [x] 统计生产代码、测试代码、配置和脚本文件，记录每个目录的责任。
- [x] 运行后端和前端现有测试，保存基线结果。
- [x] 标记现有中文、英文和缺失模块说明的文件。

### Task 2: 整理后端 Agent 核心代码

**Files:**
- Modify: `src/agent/*.py`
- Modify: `src/agent/memory/*.py`
- Modify: `src/agent/middlewares/*.py`
- Test: `src/test/test_harness_review_gate.py`, `src/test/test_agent_loader_skill_refresh.py` and related backend tests

- [x] 为每个 Python 模块补充中文文件级说明，说明职责、输入输出和依赖边界。
- [x] 为配置加载、状态转换、中间件钩子、异常处理等主要代码块补充中文说明。
- [x] 只删除经过引用搜索确认无调用方的私有辅助代码或重复注释。
- [x] 运行核心 Agent 测试和完整后端测试。

### Task 3: 整理 API、工具、MCP 和 Web Provider

**Files:**
- Modify: `src/api_view/**/*.py`
- Modify: `src/agent/tools/**/*.py`
- Modify: `src/agent/web/**/*.py`
- Modify: `src/mcp_server/**/*.py`
- Test: corresponding API, tool, MCP and Web tests

- [x] 为每个模块补充中文设计说明。
- [x] 解释流式 SSE、审批中断、工具注册、证据约束和错误映射等关键代码块。
- [x] 删除已被新路径替代且无动态引用的遗留分支，保留兼容路径的测试。
- [x] 运行对应测试和完整后端测试。

### Task 4: 整理前端组件、Hooks 和 API 客户端

**Files:**
- Modify: `frontend/src/**/*.ts`
- Modify: `frontend/src/**/*.tsx`
- Test: Vitest and Playwright tests

- [x] 为每个 TypeScript/TSX 模块补充中文文件说明。
- [x] 为状态管理、SSE 解析、审批卡、补充表单和历史恢复流程补充中文说明。
- [x] 删除无引用组件、重复类型和不可达分支，保留页面行为和响应式布局。
- [x] 运行 Vitest、TypeScript 检查和 Playwright `edge` 项目测试。

### Task 5: 整理启动脚本与项目入口

**Files:**
- Modify: `scripts/*.ps1`
- Modify: `scripts/*.psm1`
- Modify: `main.py`, `README.md`, `.env.example`

- [x] 为脚本和入口补充中文用途、参数和副作用说明。
- [x] 删除重复的参数解析和无效日志分支。
- [x] 运行 `start-local.ps1 -CheckOnly`、脚本语法检查和项目测试。

### Task 6: 全量复核与交付

- [x] 扫描全仓 Python、前端 TypeScript/TSX 和 PowerShell 文件，确认模块级中文说明齐全。
- [x] 扫描英文 docstring 和注释；保留英文测试输入、协议/API 标识和 lint 指令。
- [x] 运行完整后端测试、前端单元测试和 E2E 测试；结果及两个已知后端订单补充错误见 `2026-12-11-code-readability-inventory.md`。
- [x] 复核静态引用、重复函数体和 `git diff --check`；未发现新的安全删除候选。
