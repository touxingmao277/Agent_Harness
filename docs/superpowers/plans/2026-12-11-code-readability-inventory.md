# 代码可读性整理清单

本清单用于记录已实际阅读、修改和验证的范围。文件已修改不代表同目录的其他文件已经完成。

## 范围盘点

- `src/agent`：77 个 Python 文件，负责 Agent 组装、中间件、工具、沙箱、Skill 和网页能力。
- `src/api_view`：16 个 Python 文件，负责 HTTP/SSE 接口、会话、审计、诊断和附件。
- `src/mcp_server`：9 个 Python 文件，负责将 ERP HTTP 接口转换为 MCP 工具。
- `frontend/src`：50 个 TypeScript/TSX 文件，负责对话工作台、历史、审批和证据展示，其中包含测试文件。
- `src/test`、`src/test_erp` 和 `scripts`：分别提供后端测试、本地测试 ERP 与本地服务启动脚本。

## 已整理的部分

- Agent：环境变量、主 Agent 组装、Harness 状态和任务分类、日志、工具分组、订单查询与字段来源保护、Skill 边界、MCP 工具加载和部分沙箱基础代码；所有生产 Python 文件已通过 AST 检查确认存在文件级 docstring。
- 网页能力：数据契约、搜索编排、证据策略、官方域名检查、提供方注册、Bocha/legacy/fake 提供方、受控 HTTP 抓取及搜索工具。
- API/MCP：审计、诊断、历史接口、本地访问边界、流事件分类、MongoDB 客户端管理、ERP HTTP 客户端和 MCP 服务入口。
- 前端：API 客户端、SSE 解析及 Hook、历史 Hook、网页证据面板、审批卡、根布局和 Skill 状态面板；TypeScript 类型检查、前端单元测试和 E2E 测试通过。
- 冗余清理：删除确认未使用的导入和 `_install_dependencies`；将重复的 Skill 审计事件提交逻辑合并为共享函数；未删除可能通过动态路径调用的模块。

## 验证记录

- Agent、环境配置及网页证据策略定向测试：32 项通过。
- 网页契约、抓取安全和搜索提供方定向测试：28 项通过。
- 沙箱策略、网页搜索、审计与诊断定向测试：30 项通过。
- Agent 组装、订单只读保护、字段来源与 Skill 边界定向测试：13 项通过。
- 前端 SSE、历史、网页证据和审批卡测试：5 个测试文件、14 项通过。
- 2026-12-11 全量前端 Vitest：16 个文件、59 项通过；TypeScript 类型检查通过；Playwright Edge：3 项通过。
- 2026-12-11 审计、Skill 生命周期/沙箱、拓扑及测试 ERP 定向回归：153 项通过。
- 2026-12-11 Python 语法检查：原 `src` 下 211 个文件通过；本轮扩展全仓 Python 扫描至 212 个文件，均可解析。PowerShell 5 个脚本文件语法检查通过。
- 2026-12-11 后端全量最终复跑：558 项，18 项跳过、2 项错误。失败均在订单字段补充：`test_supplement_resume_reprompts_invalid_then_accepts_valid_values` 和 `test_request_order_info_recomputes_missing_fields_and_accepts_valid_supplement`；这两个失败在本次整理之前也出现过。
- 包含流式对话的 66 项测试运行中，`test_supplement_resume_reprompts_invalid_then_accepts_valid_values` 失败：有效补充后未收到预期的 `final_message`；该失败在本次整理之前的运行中也曾出现。
- 一次测试命令引用了不存在的 `test_stream_message_classifier` 模块，覆盖该服务的实际测试位于 `test_chat_stream_contract.py`。

## 本轮最终复核

- Python 文件级说明：全仓 212 个 `.py` 文件均有中文模块说明；其中 `src/__init__.py` 和 Docker 出网代理入口此前缺少说明，已补齐。
- 英文说明扫描：全仓 AST 检查到纯英文 docstring 为 0；Python 注释 token 扫描到英文注释候选为 0。前端 `src` 下 50 个 TS/TSX 文件，以及配置、浏览器测试和脚本均有用途说明；前端和 PowerShell 源码扫描未发现英文注释候选。英文测试夹具、协议/API 标识、lint 指令和生成的 `next-env.d.ts` 等工具语法保留。
- 主要流程说明：补充了隔离 Skill 预检、暂存、启用、执行、运行时健康检查、出网代理响应过滤、拓扑检查/清理、SkillHub 调用、工具审计包装及测试 ERP 应用/订单/库存分页等流程说明。
- 引用与冗余复核：扫描生产 Python 模块级私有函数，没有只在定义处出现的候选；AST 未发现重复函数体。已将 Skill 工具审计事件提交与容错逻辑合并为共享函数，并添加回归测试覆盖线程关联和允许字段；导入扫描中剩余的未使用名称均为 `__future__.annotations` 或包级有意重导出。此前唯一确认未使用的 `_install_dependencies` 已删除。
- 最终验证：Python AST 212 个文件通过；定向审计与 Skill 回归 153 项通过；前端 Vitest 16 个文件、59 项通过；TypeScript 检查通过；Playwright Edge 3 项通过；PowerShell 5 个脚本解析通过；`git diff --check` 通过。
- 后端全量仍有 2 项已知错误（上文列出），558 项中其余测试通过、18 项跳过。该失败触及订单补充流程，本轮整理前已有相同失败；本轮没有改写订单补充业务行为。

## 保留范围

- 静态工具无法安全判定通过装饰器、框架注册、包导出或运行时名称解析访问的符号；未将这类符号按“疑似无引用”删除。
- 简单访问器、数据模型字段和单个测试用例没有逐个增加重复注释；其职责由所属模块/类说明和测试名称表达，以免注释重复代码本身。
