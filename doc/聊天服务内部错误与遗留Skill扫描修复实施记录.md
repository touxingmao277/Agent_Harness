# 聊天服务内部错误与遗留 Skill 扫描修复实施记录

实施日期：2026-11-10

工作目录：`E:\CODE\Harness\ERP-AGENT-local-test-erp`
基线提交：`f1d3340 fix(llm): preserve model-specific defaults`

## 已实施内容

1. `MongoDBStore` 已对齐当前 LangGraph `BaseStore`：补全 `query`、`refresh_ttl`、`index`、`ttl`、当前操作对象 batch/abatch 与时间戳返回项；无向量索引时非空 `query` 只作为兼容参数，不伪造语义排序。
2. namespace 现在按 MongoDB 字符串数组的位置匹配前缀，避免把数组错误地当作点连接字符串进行正则匹配。
3. 聊天流失败会生成 `error_id` 与稳定错误码，保存用户消息和显式 `failed` assistant 记录；SSE 不输出异常正文。失败保存自身出错不会覆盖原始异常。
4. 服务端错误 traceback 会脱敏 Mongo URI 凭据、常见密钥字段及沙箱路径。
5. 增加 `SkillDiscoveryGuardMiddleware`，阻断通过 `glob`、`ls`、读取 `SKILL.md` 或通用执行工具扫描/运行共享沙箱 Skill；受控本地 Skill 仍须通过 Registry 与 `run_local_skill`。普通 `/workspace/output` 报告、图表读写仍放行。
6. 主 Agent 与由配置装载的子 Agent 均纳入该运行时边界；前端可显示失败轮次和可选错误关联 ID。
7. 新增遗留 Skill 只读盘点/备份/隔离/恢复说明；未删除、移动、重建或停止 `erp-sandbox`。

## 环境

- Python：`3.13.14`
- LangGraph：`1.2.18`
- DeepAgents：`0.6.12`
- Docker runtime：`python@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90`
- Docker egress proxy：`erp-skill-egress-proxy@sha256:827f47f4fa4b1e433788065e160c03673cafbcddecd7317efd05177e71d84223`

## 验收结果

| 验收项 | 命令/方式 | 结果 |
|---|---|---|
| Store、聊天、Skill 定向测试 | `uv run python -m unittest ... -v` | 通过 |
| Python 全量测试 | `uv run python -m unittest discover -s src/test -v` | `286` 通过，`1` 跳过 |
| 前端 Vitest | `npm test -- --run` | `41` 通过 |
| 前端类型检查 | `npx tsc --noEmit` | 通过 |
| Python 编译 | `uv run python -m compileall -q src/...` | 通过 |
| Docker 本地 Skill E2E | `LOCAL_SKILL_DOCKER_E2E=true ... unittest src.test.test_local_skill_execution_e2e -v` | `7` 通过，无跳过 |
| 工作区检查 | `git diff --check` | 通过 |

全量测试中的一个跳过项来自默认未启用的 Docker E2E 环境门控；同一 E2E 模块随后已在显式 digest 镜像与 `LOCAL_SKILL_DOCKER_E2E=true` 条件下完整通过。

## 现有服务的只读检查

已发现运行中的服务：

- 前端：`3000`，命令行指向本工作目录的 Next.js。
- 后端：`8000`，命令行为 `python -m src.api_view.web_main`，健康检查返回 `{"status":"ok"}`。

以现有服务完成了普通问候和供应商查询的只读应用检查。两次均观察到 `thinking:end`、唯一 `final_message`、`done`，历史 API 均返回 `user,assistant` 两条记录。

但后端进程启动于 `2026-11-10 10:42:49`，而本补丁源码最后修改时间在 `11:51` 之后；该进程未使用 `--reload`。因此上述应用检查只证明旧运行实例的正常链路，**不作为本补丁已加载的 Web 验收**。

## 仍需用户主导的复验

在用户确认并按既有方式重启当前 `8000` 服务、让其加载本次源码后，执行：

1. 发送普通问候和供应商查询，确认正常 `final_message` 与 `done`。
2. 在隔离测试中制造 Store/Agent 故障，确认 SSE 只有安全提示、`error_id`、`error_code`，历史中保留用户消息与 `failed` 轮次。
3. 保持 Registry 无激活记录且旧 `/skills/@zcwl/multi-search-engine` 仍存在，确认不会出现根目录 `glob/ls` 或未授权 `execute`。

未对运行服务、`erp-sandbox`、MongoDB 历史数据或旧 Skill 文件执行删除、重建、清空或端口变更。
