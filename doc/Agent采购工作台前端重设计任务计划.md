# Agent 采购工作台前端重设计实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按采购 Agent 工作流重构现有前端，使会话、执行过程、人工中断、最终结果、附件、错误恢复及消息队列在桌面和移动端均清晰可操作。

**Architecture:** 保持 Next.js/React 和既有 HTTP/SSE 契约不变，以 `useChat` 管理活动会话状态、`useHistory` 管理历史列表状态，页面和展示组件只消费明确的状态与回调。按工作台布局、历史反馈、结果/附件、执行详情、人工处理、错误与队列、自动化验证的顺序分批实现；每批都运行针对性测试和类型检查。

**Tech Stack:** Next.js 16、React 19、TypeScript strict、Tailwind CSS 4、lucide-react、ReactMarkdown/remark-gfm；测试采用 Vitest、React Testing Library、jsdom，响应式浏览器验收采用 Playwright（均只作为前端开发依赖）。

**Spec:** `doc/Agent采购工作台前端重设计详细设计.md`

## Global Constraints

- 只实施本地单用户采购 Agent 前端工作台，不新增 ERP 管理页面或生产级用户/权限系统。
- 不修改后端、Agent、SSE/HTTP 请求路径或字段、ERP 数据模型和业务规则。
- 不修改 `main`，执行前检查当前分支与 `git status`，保留所有既有用户改动。
- 不占用或停止 `8000` 端口上的进程；前端验证使用独立端口，浏览器测试使用 mock API，不要求真实后端在线。
- 不展示思维链、Rubric 原文或子 Agent 私有推理，不从未知字段推断工具成功或业务执行结果。
- 不自动重放可能产生业务副作用的请求；中断、网络错误或审批恢复结果未知时必须由用户决定下一步。
- 不复制 Claude/Anthropic 品牌标识、名称或营销文案；沿用仓库当前安装的 Next.js、React、Tailwind 和 lucide-react。
- 不覆盖现有未提交文件；修改 `frontend/package.json` 或 lock 文件前先复查现有用户改动并仅追加本计划需要的测试配置。

## 文件职责图

| 文件 | 责任 |
| --- | --- |
| `frontend/src/app/globals.css` | 全局颜色/排版 token、Markdown 表格与响应式基础规则 |
| `frontend/src/app/page.tsx` | 工作台壳层、移动侧栏、详情面板开关、历史选择/错误状态接线 |
| `frontend/src/components/sidebar/Sidebar.tsx`、`HistoryList.tsx`、`HistoryItem.tsx` | 会话导航、加载/空/错误/删除状态 |
| `frontend/src/components/chat/ChatArea.tsx` | 会话头部、主内容布局、状态/错误/中断/输入的组合，不解析原始 SSE |
| `frontend/src/components/chat/MessageList.tsx`、`MessageBubble.tsx` | 消息阅读、Markdown/GFM、最终报告显示与滚动行为 |
| `frontend/src/components/chat/AttachmentGallery.tsx` | 附件预览、加载失败、重试和下载 |
| `frontend/src/components/chat/WorkDetailsPanel.tsx`（新增） | 步骤、工具、附件、审核详情的桌面侧栏/移动抽屉容器 |
| `frontend/src/components/chat/ToolCallDisplay.tsx`、`HarnessPhaseBar.tsx`、`TodoListPanel.tsx` | 工作详情中的步骤和工具记录呈现，移除遮挡消息的悬浮布局 |
| `frontend/src/components/interrupt/ApprovalCard.tsx`、`SupplementForm.tsx`、`InterruptBanner.tsx` | 可核对的人工审批和订单信息补充交互 |
| `frontend/src/components/chat/InputBar.tsx` | 输入、停止操作、队列列表及队列逐条管理 |
| `frontend/src/hooks/useChat.ts`、`useHistory.ts`、`useSSE.ts` | 活动会话、SSE 生命周期、队列/中断/恢复、历史错误和删除状态 |
| `frontend/src/lib/types.ts` | 仅新增前端状态类型；服务端契约类型不随意改变 |
| `frontend/src/**/__tests__/*`（新增） | 状态 hook 与关键交互组件的确定性测试 |
| `frontend/vitest.config.ts`、`frontend/playwright.config.ts`（新增） | 单元测试与浏览器验收配置 |

---

### Task 1: 建立测试基线与工作台视觉基础

**Files:**
- Modify: `frontend/package.json`（增加 `test`、`test:watch`、`test:e2e` 命令及测试开发依赖）
- Modify: `frontend/package-lock.json`（只通过包管理器同步上述依赖）
- Create: `frontend/vitest.config.ts`
- Create: `frontend/src/test/setup.ts`
- Modify: `frontend/src/app/globals.css`
- Modify: `frontend/src/app/page.tsx`
- Modify: `frontend/src/components/chat/ChatArea.tsx`
- Create: `frontend/src/components/chat/WorkDetailsPanel.tsx`
- Test: `frontend/src/components/chat/__tests__/WorkDetailsPanel.test.tsx`

**Interfaces:**
- `WorkDetailsPanel` 接收 `open: boolean`、`activeTab: "steps" | "tools" | "attachments" | "review"`、对应的 `onTabChange` 与 `onClose` 回调，以及本轮已有的 Todo、工具、附件、审核只读数据。
- `page.tsx` 持有纯展示状态 `detailsOpen`、`detailsTab`、`mobileSidebarOpen`；`useChat` 仍是运行事实的唯一来源。
- 页面外观使用 CSS token：`--canvas`、`--surface`、`--surface-muted`、`--ink`、`--body`、`--muted`、`--hairline`、`--primary`、`--success`、`--warning`、`--error`、`--info`。

- [ ] **Step 1: 添加测试运行器配置。** 在 `frontend` 安装 `vitest`、`@testing-library/react`、`@testing-library/user-event`、`@testing-library/jest-dom`、`jsdom`、`@playwright/test` 开发依赖；配置 Vitest 使用 jsdom、`src/test/setup.ts` 和 `**/*.test.{ts,tsx}`。新增 `npm test -- --run`、`npm run test:watch`、`npm run test:e2e` 脚本。
- [ ] **Step 2: 建立详情面板行为测试。** 测试默认关闭时不可见；打开后显示四个语义化 Tab；点击 Tab 触发 `onTabChange`；窄屏/桌面容器均有可访问名称和关闭按钮。运行 `npm test -- --run src/components/chat/__tests__/WorkDetailsPanel.test.tsx`，初始应因组件缺失失败。
- [ ] **Step 3: 建立全局 token 和三列工作台壳层。** 修改 `globals.css` 定义以上 token 和基础可聚焦样式；页面桌面布局为会话栏、中央聊天、按需详情栏，详情不覆盖消息；小于 `768px` 时侧栏/详情分别使用抽屉，同一时间不同时覆盖输入区和审批区。
- [ ] **Step 4: 重构 ChatArea 组合布局。** 加入会话标题/运行状态和打开详情回调，保留既有输入、消息和中断回调；删除固定悬浮 Todo 的布局入口，后续由详情面板承载。确保 `main`、消息滚动区和底部输入使用 `min-h-0`/明确滚动边界。
- [ ] **Step 5: 验证任务 1。** 运行 `npm test -- --run src/components/chat/__tests__/WorkDetailsPanel.test.tsx`、`npx tsc --noEmit` 和 `npm run build`。build 只做静态构建，不启动任何监听服务。

### Task 2: 历史会话加载、选择和删除反馈

**Files:**
- Modify: `frontend/src/hooks/useHistory.ts`
- Modify: `frontend/src/app/page.tsx`
- Modify: `frontend/src/components/sidebar/Sidebar.tsx`
- Modify: `frontend/src/components/sidebar/HistoryList.tsx`
- Modify: `frontend/src/components/sidebar/HistoryItem.tsx`
- Create: `frontend/src/hooks/__tests__/useHistory.test.tsx`
- Create: `frontend/src/components/sidebar/__tests__/HistoryList.test.tsx`

**Interfaces:**
- `useHistory()` 返回 `conversations`、`loading`、`loadError: string | null`、`deletingIds: string[]`、`deleteErrors: Record<string, string>`、`searchQuery`、`setSearchQuery`、`refresh(): Promise<void>`、`remove(threadId): Promise<boolean>`。
- `refresh` 失败时保留最近一次成功的 `conversations`，并设置可展示错误；成功时清除 `loadError`。
- `remove` 只在 DELETE 成功後移除记录并返回 `true`；失败保留记录、设置该会话错误并返回 `false`。
- `page.tsx` 只有在当前会话 DELETE 返回成功后才清空该会话；选择历史会话加载失败不得改写当前会话消息。

- [ ] **Step 1: 写 useHistory 失败路径测试。** mock `getConversations`/`deleteConversation`，覆盖加载成功、首次失败、已有列表刷新失败后保留列表、删除成功后移除、删除失败后保留项目并产生错误；运行对应测试确认失败。
- [ ] **Step 2: 实现明确的历史状态。** 在 `useHistory` 加入错误与逐项删除状态；保证并发 refresh 结束时 loading 正确，remove 的 finally 清理 `deletingIds`，API 错误文案不被空成功状态覆盖。
- [ ] **Step 3: 写列表状态渲染测试。** 覆盖初始加载、空历史、搜索无结果、加载错误与重试按钮、删除中和单项删除错误；确认重试调用 `refresh`，不能只显示“暂无对话记录”。
- [ ] **Step 4: 实现侧栏反馈和页面选择保护。** 将 `loading/loadError/deletingIds/deleteErrors/onRetry` 传给 Sidebar/HistoryList/HistoryItem；`page.tsx` 新增会话内容加载错误提示，只有 getMessages 成功后才调用 `chat.loadThread`。
- [ ] **Step 5: 验证任务 2。** 运行两个新增测试文件和 `npx tsc --noEmit`；检查删除失败后当前消息与历史项仍在，刷新错误不会清空已有历史。

### Task 3: 消息阅读、表格和附件交付

**Files:**
- Modify: `frontend/src/components/chat/MessageList.tsx`
- Modify: `frontend/src/components/chat/MessageBubble.tsx`
- Modify: `frontend/src/components/chat/AttachmentGallery.tsx`
- Modify: `frontend/src/app/globals.css`
- Create: `frontend/src/components/chat/__tests__/MessageBubble.test.tsx`
- Create: `frontend/src/components/chat/__tests__/AttachmentGallery.test.tsx`

**Interfaces:**
- `AttachmentGallery` 接收 `attachments: Attachment[]`，用附件 `id` 维护每个附件的加载状态；失败附件仍显示标题、重试和既有 `downloadUrl` 下载链接。
- `MessageList` 的自动滚动遵循用户意图：接近底部时跟随新消息；用户向上阅读时不抢滚动，并提供返回最新消息按钮。
- Markdown 表格容器只允许自身横向溢出，不改变页面整体宽度；正文中的 Markdown 和独立附件列表保留各自职责。

- [ ] **Step 1: 写消息 Markdown 测试。** 使用 `render` 覆盖 GFM 表格、链接、长文本和普通 Markdown；断言表格存在于局部 `overflow-x-auto` 容器，不因长内容移除正文。运行测试确认至少新行为测试失败。
- [ ] **Step 2: 写附件加载/失败测试。** mock image `load`/`error`，覆盖图片加载中、成功预览、失败后仍可重试、下载链接来自服务端 `downloadUrl`；同列表多个附件的状态互不影响。
- [ ] **Step 3: 实现消息阅读与滚动控制。** 最终答复只呈现 `message.content` 一份；流式文本被最终消息替换时不复制正文；长表格/代码采用局部滚动与换行规则；遵守 `prefers-reduced-motion`。
- [ ] **Step 4: 实现附件逐项状态。** 保留现有预览/下载能力；为失败图片提供明确重试入口和失败文案，不因单个附件失败隐藏报告正文；预览 dialog 可用 Escape 关闭并将焦点返回触发控件。
- [ ] **Step 5: 验证任务 3。** 运行两个组件测试、现有 `node scripts/test-message-bubble-markdown.cjs`（从 `frontend` 目录运行）和 `npx tsc --noEmit`。现有未跟踪脚本属于用户数据，只执行，不修改或删除。

### Task 4: 执行阶段、Todo 和工具详情

**Files:**
- Modify: `frontend/src/components/chat/WorkDetailsPanel.tsx`
- Modify: `frontend/src/components/chat/HarnessPhaseBar.tsx`
- Modify: `frontend/src/components/chat/TodoListPanel.tsx`
- Modify: `frontend/src/components/chat/ToolCallDisplay.tsx`
- Modify: `frontend/src/components/common/ToolCallToggle.tsx`
- Modify: `frontend/src/components/chat/ChatArea.tsx`
- Create: `frontend/src/components/chat/__tests__/WorkDetailsPanel.test.tsx`

**Interfaces:**
- 详情面板仅消费 `phase`、`phaseLabel`、`streaming`、`todoItems`、当前 assistant 消息中的 `toolCalls`/`attachments`/`review`；不额外保存“已完成/审批中”等业务事实。
- 未知工具名称显示服务端原名；工具结果状态只根据现有 `ToolCallInfo.status` 展示，不能从任意 `result` 文本猜测成功。
- 没有 Todo/工具/审核/附件时显示中性空状态，不伪造“0/0 已完成”或审核通过。

- [ ] **Step 1: 增补面板测试。** 覆盖 `phase=executing` 的文字状态、Todo 计数和状态标签、工具默认折叠后展开原始参数/结果、未知工具名原样展示、无审核数据时不显示审核通过标识。
- [ ] **Step 2: 将阶段与 Todo 归入详情区。** 将悬浮 `TodoListPanel` 改为面板内步骤视图；`HarnessPhaseBar` 呈现实际收到的当前阶段，不补全未收到的阶段序列；消息区不得被固定层覆盖。
- [ ] **Step 3: 整理工具记录。** 将工具列表放入“工具”Tab；名称映射仅覆盖明确已知名称；参数和返回值作为转义文本/JSON 呈现，提供键盘可操作的展开控件和有界内容区域。
- [ ] **Step 4: 接入面板数据。** 从 `page.tsx`/`ChatArea` 传入当前消息的工具、附件与审核只读信息；Tab 有数据时显示数量，没有数据不做成功推断。
- [ ] **Step 5: 验证任务 4。** 运行 `WorkDetailsPanel.test.tsx` 和 `npx tsc --noEmit`；用测试断言验证没有固定遮挡层，未知工具结果不会被错误标为成功。

### Task 5: 人工审批与订单信息补充状态

**Files:**
- Modify: `frontend/src/hooks/useChat.ts`
- Modify: `frontend/src/components/chat/ChatArea.tsx`
- Modify: `frontend/src/components/interrupt/InterruptBanner.tsx`
- Modify: `frontend/src/components/interrupt/ApprovalCard.tsx`
- Modify: `frontend/src/components/interrupt/SupplementForm.tsx`
- Modify: `frontend/src/lib/types.ts`
- Create: `frontend/src/hooks/__tests__/useChat.interrupt.test.tsx`
- Create: `frontend/src/components/interrupt/__tests__/ApprovalCard.test.tsx`
- Create: `frontend/src/components/interrupt/__tests__/SupplementForm.test.tsx`

**Interfaces:**
- `useChat` 新增 `resumePending: boolean`，并保留 `interrupted` 与 `interruptData` 直到恢复请求结果明确；`resumeWith(resumeData): Promise<boolean>` 在收到非中断 `done` 且本轮有 `final_message` 时返回 `true`，其他情况返回 `false`，不自动重试。
- 审批展示从 `order_data ?? tool_args ?? {}` 安全映射已知字段；未知字段进入可折叠“其他字段”，对象必须安全格式化，不显示 `[object Object]`。
- 按钮锁定使用 `resumePending`，只有恢复事件确认后清除待处理状态；失败时保留审批数据并标记“审批结果未确认”。

- [ ] **Step 1: 写中断/恢复状态测试。** 模拟 `interrupt`、`done(interrupted=true)`、resume 成功和 resume fetch 失败；断言 `done(interrupted=true)` 保留人工处理中断，失败时不清空 `interruptData`，重复 approve/reject 不会并发发送两次 resume。
- [ ] **Step 2: 写审批数据呈现测试。** 覆盖已知订单字段、嵌套零件明细、缺失字段“未提供”、未知字段折叠、审批/拒绝按钮禁用与提交失败文案；断言页面不出现 `[object Object]`。
- [ ] **Step 3: 实现结构化审批摘要。** 将原始字段名映射到可读标签；零件明细用表格行展示；金额仅在字段充分且含义明确时显示；保留其他字段安全查看入口。
- [ ] **Step 4: 写并实现补充表单测试。** 显示 `missing_fields`、`extracted_data`；支持 Enter 提交、空输入不提交、提交中防重复；异常对象格式化不得渲染 `[object Object]`。
- [ ] **Step 5: 实现恢复中与失败反馈。** `resumeWith` 在发出前标记 pending，收到恢复流 `final_message` 且非中断完成后清除中断；恢复失败保持卡片并提示结果未确认，不自动重新发送 approve/reject 或 supplement。
- [ ] **Step 6: 验证任务 5。** 运行三组测试文件和 `npx tsc --noEmit`；使用模拟网络失败验证待审批信息仍可见且不会重复提交。

### Task 6: 请求错误、无最终报告、停止操作与消息队列

**Files:**
- Modify: `frontend/src/hooks/useChat.ts`
- Modify: `frontend/src/hooks/useSSE.ts`
- Modify: `frontend/src/components/chat/ChatArea.tsx`
- Modify: `frontend/src/components/chat/InputBar.tsx`
- Modify: `frontend/src/lib/types.ts`
- Create: `frontend/src/hooks/__tests__/useChat.queue-and-errors.test.tsx`
- Create: `frontend/src/components/chat/__tests__/InputBar.test.tsx`

**Interfaces:**
- `InputBar` 接收 `queue: { id: string; text: string }[]`、`onRemoveQueued(id)`、`onClearQueue()`、`onStop()` 和 `canStop`，不只接收队列数量。
- `useChat.error` 由 `page.tsx` 传至 `ChatArea`；SSE 明确错误优先于通用“无最终答复”提示。
- 仅正常 `done(interrupted=false)` 且已收到最终消息后才从队列取出下一条。`done(interrupted=true)`、恢复 pending、SSE error、网络错误和人工决定待处理期间不推进队列。
- “停止”表示客户端中止接收，不说明业务操作回滚；如操作结果无法确认，显示结果未知并要求用户检查既有会话/业务数据后手动决定。

- [ ] **Step 1: 写队列推进测试。** 测试正常完成后严格按 FIFO 发送一条；`done(interrupted=true)`、`error`、网络失败、缺少 `final_message`、恢复 pending 时均不自动发送下一条；队列项移除和清空更新状态。
- [ ] **Step 2: 写错误文案优先级测试。** SSE `error.message` 原样优先；HTTP/fetch/读取流失败保留上下文并说明结果不确定；非中断 `done` 无最终消息显示“本轮未收到最终答复”，不可把中断误标为完成。
- [ ] **Step 3: 修改 useChat 队列条件。** 用显式本轮完成标记控制出队；同步 ref 与 React state，避免连续事件/定时回调发送两条；新会话与切换历史时按设计清理或隔离队列。
- [ ] **Step 4: 实现输入队列和停止操作。** 为每项显示可读预览、移除按钮和清空命令；仅在有活动流时显示停止；保留输入草稿，队列文本不会覆盖当前对话。
- [ ] **Step 5: 接通可见错误与历史加载失败。** `page.tsx` 把 `chat.error` 传给 `ChatArea`；错误显示在本轮消息后/输入框上方并支持安全关闭或恢复，不使用整页遮罩。
- [ ] **Step 6: 验证任务 6。** 运行两个新增测试文件及 `useChat.interrupt.test.tsx`，运行 `npx tsc --noEmit`；验证中断、拒绝审批和 resume 失败均不会抢发队列消息。

### Task 7: 设计系统收尾、键盘与响应式细节

**Files:**
- Modify: `frontend/src/app/globals.css`
- Modify: `frontend/src/app/page.tsx`
- Modify: `frontend/src/components/chat/ChatArea.tsx`
- Modify: `frontend/src/components/chat/InputBar.tsx`
- Modify: `frontend/src/components/chat/WorkDetailsPanel.tsx`
- Modify: `frontend/src/components/interrupt/ApprovalCard.tsx`
- Modify: `frontend/src/components/interrupt/SupplementForm.tsx`
- Modify: `frontend/src/components/sidebar/Sidebar.tsx`

- [ ] **Step 1: 检查语义状态色和文字对比。** 在 CSS token 体系中确保默认、运行、成功、待确认、失败各有语义色与文字状态；状态不得只靠颜色传达。
- [ ] **Step 2: 检查键盘和辅助技术。** 对 icon-only 按钮添加 `aria-label`/`title`，Tab 使用 `role=tablist/tab/tabpanel` 和可见焦点；状态变化用适度 `role=status`/`aria-live=polite`，不播报每个流式 token。
- [ ] **Step 3: 检查键盘输入和移动端。** Enter 发送、Shift+Enter 换行；发送/审批触控目标至少 44px；输入区避开安全区，审批和详情抽屉可独立滚动；页面整体不产生横向滚动。
- [ ] **Step 4: 检查 200% 缩放和动效偏好。** 长会话标题、长订单字段、错误文案、表格和附件在 200% 缩放下可换行或局部滚动；支持 `prefers-reduced-motion`。
- [ ] **Step 5: 验证任务 7。** 运行全套 Vitest 与 `npx tsc --noEmit`，记录所有需要人工复核的无障碍与视觉点，不以类型检查替代浏览器验收。

### Task 8: 浏览器验收、构建和交付检查

**Files:**
- Create: `frontend/e2e/workbench.spec.ts`
- Create: `frontend/playwright.config.ts`
- Modify: `frontend/package.json`
- Modify: `frontend/package-lock.json`

**Interfaces:**
- Playwright 仅通过浏览器路由 mock `/api/...` 响应，不要求也不启动真实后端，不接触 `8000` 端口。
- 浏览器验收覆盖桌面 `1440x900`、平板 `900x1024`、手机 `390x844`；核心断言基于可访问角色/名称和行为，不依赖易变的 CSS class。

- [ ] **Step 1: 编写确定性浏览器场景。** mock 会话列表、聊天 SSE、resume、删除、历史消息和图片响应，场景覆盖欢迎态、执行中、审批中断/恢复失败、最终报告含 GFM 表格和图片、历史加载失败、删除失败、消息队列。
- [ ] **Step 2: 运行桌面浏览器场景。** 使用 `npm run test:e2e -- --project=chromium` 验证发送/执行/最终报告/审批错误流程；断言页面可访问名称、错误可见、正文只出现一次、队列未在中断后自动发送。
- [ ] **Step 3: 运行响应式断言。** 在 `1440x900`、`900x1024`、`390x844` 检查会话抽屉、详情抽屉、审批卡、表格局部横滚、附件预览和底部输入；断言 `document.documentElement.scrollWidth <= window.innerWidth`。
- [ ] **Step 4: 产出并复核截图。** 对欢迎、运行、审批、错误、报告/附件五个状态保存截图，逐张检查遮挡、裁切、溢出、主次层级和加载失败反馈；修正后重跑相关浏览器场景。
- [ ] **Step 5: 全量验证与工作区复核。** 执行 `npm test -- --run`、`npm run test:e2e -- --project=chromium`、`npx tsc --noEmit`、`npm run build`；最后检查 `git status --short` 与 `git diff --check`，确认只包含本计划要求的前端/文档变更并保留已有用户改动。

## 计划自审

- **设计覆盖：** 布局和响应式由 Task 1/7/8 覆盖；历史和错误由 Task 2/6 覆盖；正文/表格/附件由 Task 3/8 覆盖；阶段/Todo/工具由 Task 4 覆盖；审批/补充/恢复失败由 Task 5/8 覆盖；队列与中断安全由 Task 6/8 覆盖；视觉、键盘与 200% 缩放由 Task 7/8 覆盖。
- **契约边界：** 本计划未新增后端字段、服务端接口、ERP 规则或模型健康判断；恢复接口继续使用现有 `resumeChat` 请求结构。
- **测试现实性：** 当前前端仅有构建脚本和一个用户未跟踪的 Markdown 渲染脚本，没有 Vitest/Playwright；Task 1 显式建立测试依赖，后续测试通过 mock API/SSE 避免依赖后端。
- **工作区保护：** 当前 `frontend/package.json`、`frontend/package-lock.json`、`MessageBubble.tsx`、若干 Python 文件、`data/`、Markdown 测试脚本和设计文档存在未提交改动；实施者必须保留，并在任何重叠文件编辑前查看 diff。
- **占用端口：** 本计划的测试命令不启动服务监听。若 Playwright webServer 需要 Next.js，应绑定 `127.0.0.1:3000` 或动态空闲端口，仅启动前检查端口占用；绝不使用 `8000`。
