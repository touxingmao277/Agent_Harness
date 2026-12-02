# 网页与 Skill 能力层验收记录

## 范围

本记录覆盖 `doc/网页与Skill能力层详细设计.md` 与 `doc/网页与Skill能力层任务划分.md` 中定义的网页检索、受控抓取、证据展示与 Skill 安全生命周期。实现保持 ERP MCP、订单人工审批及普通聊天工具的既有名称和参数不变。

## 默认配置与回退

| 配置 | 默认值 | 验收结果 |
| --- | --- | --- |
| `WEB_CAPABILITY_MODE` | `legacy` | 已验证。旧 `web_search` / `web_fetch` 路径保持可用。 |
| `SKILL_REGISTRY_ENABLED` | `false` | 已验证。新增注册表默认不启用外部 Skill。 |
| `WEB_FETCH_MAX_BYTES` | `1048576` | 已验证。配置值受上下界校验。 |
| `WEB_FETCH_MAX_REDIRECTS` | `3` | 已验证。每次跳转均重新校验目标。 |

## 自动化验收

| 项目 | 验收输入 | 预期 | 结果 |
| --- | --- | --- | --- |
| Web 契约 | HTTP/HTTPS 来源、空结果、缺失 Provider | 保留结构化来源；空结果不宣称资源不存在 | 通过 |
| SSRF 防护 | localhost、私网、`.local`、凭据 URL、重定向到私网 | 拒绝请求并返回受控状态 | 通过 |
| 受控抓取 | HTML、非文本 MIME、大响应 | 清理 HTML；拒绝不支持内容及超限内容 | 通过 |
| V2 证据 | Fake Search / Fetch Provider | 输出来源编号、URL、检索时间及限制 | 通过 |
| 旧模式 | `WEB_CAPABILITY_MODE=legacy` | 调用旧工具输出，不强制 V2 格式 | 通过 |
| SSE 与历史 | `web_evidence`、`skill_operation` 工具 artifact | 最终消息前发送事件；MongoDB 展示消息可持久化 | 通过 |
| 前端 | 空/非空来源和 Skill 操作 | 仅非空时显示面板；历史字段兼容蛇形与驼峰命名 | 通过 |
| Skill 分类 | `skillhub.md`、`install.sh`、商店页面、ZIP、`SKILL.md` | 正确路由，非包请求不访问网络或沙箱 | 通过 |
| Skill 包校验 | 路径穿越 ZIP、合法带依赖包 | 拒绝危险归档；仅读取 manifest 和依赖声明 | 通过 |
| 生命周期 | 未批准版本、失败新版本、普通 Markdown | 未批准不激活；失败不替换旧版本；普通 Markdown 不进提示词 | 通过 |
| ERP 回归 | MCP 参数、测试 ERP、订单/库存/供应商流程 | 既有行为保持稳定 | 通过 |

## 执行结果

在 Windows PowerShell、项目虚拟环境中执行：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s src/test -p "test_*.py" -v
```

结果：`155` 项后端测试全部通过。

在 `frontend` 目录执行：

```powershell
npm test -- --run --reporter=dot
npm run build
```

结果：`13` 个前端测试文件、`36` 项测试全部通过；Next.js 生产构建通过。

## 人工验证清单

以下验证依赖真实的本地服务或经确认的外部 Provider，未在自动化测试中发起公网搜索、真实安装或 Docker 预检：

1. 设置 `WEB_CAPABILITY_MODE=v2` 和一个可返回 URL 的结构化搜索 Provider，确认消息中的“网页来源”区域包含标题、URL、Provider 和时间。
2. 访问 `http://127.0.0.1`、内网 IP 或重定向到内网的公开测试地址，确认 UI 显示抓取被安全策略阻止。
3. 向 `install_skill` 提供 `https://skillhub.cn/install/skillhub.md`，确认返回 CLI 引导说明，且不创建 Skill 文件或触发沙箱调用。
4. 使用一个经过审核的标准 `SKILL.md` / ZIP 包，确认包校验后依赖仅被记录，不会自动执行 `pip`；预检和启用须通过后续明确确认流程。
5. 切换回 `WEB_CAPABILITY_MODE=legacy`，确认普通供应商查询、库存预警和订单审批不出现额外来源或 Skill 区域。

## 已知边界

- `legacy_dashscope` 的联网结果是模型生成摘要，缺少可验证 URL，因此不会被包装为 V2 证据。
- V2 在未配置可信结构化搜索 Provider 时返回受控的 provider unavailable 结果，而不是伪造来源。
- 注册表已提供 stage、preflight、activate、rollback 与 active 查询契约；实际外部 Skill 启用应继续由显式确认的管理入口调用，不能由网页内容、Store 内容或安装说明自动触发。
