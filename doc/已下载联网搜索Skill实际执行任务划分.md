# 已下载联网搜索 Skill 实际执行任务划分

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让已下载、已确认、已启用且符合 `python_stdlib/json_v1` 协议的本地联网搜索 Skill，在一次性隔离 Docker 容器内通过受控公网出口实际运行，并返回可验证的网页来源。

**Architecture:** 保留已实现的注册表、manifest、`LocalSkillExecutor` 和 `run_local_skill` 边界。新增一个实际 `DockerIsolatedSkillRuntime`，它只接收已验证的 `IsolatedRuntimeRequest` 并创建短生命周期容器；新增项目内的 `SkillEgressProxy` 与私有 Docker 网络，作为 Skill 容器唯一的公网出口。Docker、固定镜像、私有网络或 proxy 任一不可用时保持 fail closed。

**Tech Stack:** Python 3.13、Docker SDK 7、Docker Desktop Linux containers、Python 标准库 socket/asyncio、Pydantic、httpx、unittest、Next.js/Vitest（仅回归）。

**Spec:** `doc/已下载联网搜索Skill实际执行详细设计.md`

## 实施状态更新（2026-11-10）

- Tasks 1–5 的代码和确定性测试已完成，并已合并到 `main`。
- 真实 Docker/public-network E2E 已在预加载 digest 固定 runtime/proxy 镜像后运行，`src.test.test_local_skill_execution_e2e` 的 7 项测试均通过。
- 本计划中的复选框保留为原始实施步骤记录；当前尚未完成的产品验收仅是“实际下载、启用且符合当前协议的搜索 Skill”的单用户手动闭环。

## 全局约束

- 只在 `E:\CODE\Harness\ERP-AGENT-local-test-erp` 实施；不修改真实 `.env`、不写 Token、不启动或占用 8000 端口。
- 保留用户当前未提交改动；每次提交只包含本计划列出的文件，特别注意 `README.md`、`src/agent/config.py`、`src/test/test_chat_stream_contract.py` 可能已有用户改动。
- 只支持 `python_stdlib`、`json_v1`、空 `dependencies`、`local_web_search_request_v1`、`local_web_search_results_v1` 与 `public_web_v1`。
- 不复用 `CustomOpenSandbox`、`create_secure_sandbox`、`erp-sandbox`、LocalShell、共享 workspace 或其 `execute(command: str)` 路径。
- Agent 只能传 `skill_id` 与受限 JSON；不允许传命令、入口、flags、镜像、环境变量、超时、proxy 或网络策略。
- 生产和本地单用户执行都使用 digest 固定的镜像；镜像 tag、Docker 默认 bridge、只设置 `HTTP_PROXY` 或未校验的代理都不构成安全运行时。
- Skill 只能加入 `internal=true` 的私有网络；proxy 必须同时加入私有网络和上行网络，且只有 proxy 能加入上行网络访问公网。
- Skill 容器只能挂载一个已验证 active Skill（只读）及本次 `/run/input.json`（只读）；不得挂载项目、用户目录、`.env`、Mongo、ERP 数据、Git 或 Docker socket。
- 容器必须非 root、只读根、`cap_drop=["ALL"]`、`no-new-privileges`、`pids_limit=64`、`mem_limit=256m`、`nano_cpus=500_000_000`、`/tmp` 16 MiB tmpfs。
- `public_web_v1` 只能由 proxy 明确实施：阻断 loopback、私网、link-local、metadata、reserved、直接 IP、DNS rebinding 和不受控重定向目标；任一证明缺失即返回 `network_policy_unavailable`。
- 失败不得静默改走项目内置 `web_search`、SkillHub 或宿主 Python。空结果可成功，但不得生成伪造来源。
- 实际 Docker/公网验收必须显式门控，确定性单元测试不依赖 Docker、真实公网、ERP、MCP、DashScope 或 Mongo。

## 文件职责图

| 文件 | 本计划完成后的责任 |
| --- | --- |
| `src/agent/config.py` | 严格解析 local skill Docker runtime、私有网络与 proxy 配置，默认关闭 |
| `src/agent/skills/local_executor.py` | 扩充受控运行请求中的 runtime 资源和 proxy 契约；维持 ACTIVE/hash/固定 argv 校验 |
| `src/agent/skills/docker_runtime.py`（新增） | 只用 Docker SDK 创建、等待、收集并销毁一次性 Skill 容器 |
| `src/agent/skills/egress_proxy.py`（新增） | 仅允许安全 HTTP/HTTPS CONNECT 的项目内 proxy，解析并绑定安全公网 IP |
| `docker/skill-egress-proxy/Dockerfile`（新增） | 构建不含项目、凭据和包管理器的 proxy 镜像 |
| `.dockerignore`（新增） | 将 proxy 镜像构建上下文限制为 proxy 源码和 Docker 构建文件 |
| `src/agent/skills/runtime_health.py`（新增） | 验证 Docker、固定镜像、私有网络和 proxy 健康状态，不创建 Skill 容器 |
| `src/agent/tools/local_skill.py` | 在总开关开启时装配 Docker runtime，保留不可用时的结构化失败 |
| `src/test/test_docker_skill_runtime.py`（新增） | fake Docker client 下验证容器参数、清理和错误映射 |
| `src/test/test_skill_egress_proxy.py`（新增） | 验证域名/DNS/IP/CONNECT/HTTP 策略，不访问真实网络 |
| `src/test/test_local_skill_runtime_health.py`（新增） | 验证运行时健康检查与 fail-closed 状态 |
| `src/test/test_local_skill_execution_e2e.py` | 用环境门控执行真实 Docker 验收；环境缺失时明确 skip |
| `README.md` | 仅补充需要的部署前提、启动顺序和错误语义，不承诺任意下载包可运行 |
| `doc/已下载联网搜索Skill实际执行详细设计.md` | 记录实施后确定的接口、镜像与验收状态 |

---

### Task 1: Docker Runtime 配置与运行健康检查

**Files:**

- Modify: `src/agent/config.py`
- Create: `src/agent/skills/runtime_health.py`
- Create: `src/test/test_local_skill_runtime_health.py`
- Modify: `src/test/test_web_capability_config.py`

**Consumes:** 现有 `WebCapabilitySettings`、`LocalSkillRuntimeSettings`、`LOCAL_SKILL_EXECUTION_ENABLED` 与 `LOCAL_SKILL_RUNTIME_IMAGE`。

**Produces:**

```python
@dataclass(frozen=True)
class LocalSkillRuntimeConfig:
    runtime: Literal["unavailable", "docker"]
    image: str
    egress_network: str
    egress_uplink_network: str
    egress_proxy_url: str
    proxy_health_url: str

@dataclass(frozen=True)
class RuntimeHealth:
    available: bool
    error_code: str | None

class LocalSkillRuntimeHealth:
    def check(self, config: LocalSkillRuntimeConfig) -> RuntimeHealth: ...
```

- [ ] **Step 1: 写失败测试，定义默认关闭与严格配置边界。**

```python
def test_docker_runtime_requires_digest_network_and_proxy_url(self):
    settings = get_web_capability_settings()
    self.assertEqual(settings.local_skill_runtime, "unavailable")

    with patch.dict(os.environ, {
        "LOCAL_SKILL_EXECUTION_ENABLED": "true",
        "LOCAL_SKILL_RUNTIME": "docker",
        "LOCAL_SKILL_RUNTIME_IMAGE": "python:3.13-slim",
        "LOCAL_SKILL_EGRESS_NETWORK": "erp-skill-private",
        "LOCAL_SKILL_EGRESS_PROXY_URL": "http://skill-egress-proxy:3128",
    }, clear=True):
        self.assertFalse(get_web_capability_settings().local_skill_runtime_configured)
```

```python
def test_health_does_not_report_public_web_when_proxy_is_unhealthy(self):
    health = LocalSkillRuntimeHealth(fake_docker, fake_http).check(config)
    self.assertFalse(health.available)
    self.assertEqual(health.error_code, "network_policy_unavailable")
```

- [ ] **Step 2: 运行失败测试。**

```powershell
uv run python -m unittest src.test.test_web_capability_config src.test.test_local_skill_runtime_health -v
```

Expected: `LocalSkillRuntimeConfig` 与 health checker 尚不存在，或 Docker 配置不会拒绝 tag、空网络和无效 proxy。

- [ ] **Step 3: 以最小配置扩展实现。**

在 `WebCapabilitySettings` 增加下列字段，严格固定允许值与默认值：

```python
local_skill_runtime: Literal["unavailable", "docker"] = "unavailable"
local_skill_egress_network: str = ""
local_skill_egress_uplink_network: str = ""
local_skill_egress_proxy_url: str = ""
local_skill_proxy_health_url: str = ""
```

只有满足以下全部条件时 `local_skill_runtime_configured=True`：执行总开关为真、runtime 为 `docker`、image 通过现有 sha256 digest 校验、私有网络和上行网络各自匹配 `^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$` 且名称不同、proxy 和 health URL 都是无凭据 HTTP URL 且主机名为 `skill-egress-proxy`。未知 runtime、携带 URL 用户信息、tag 镜像或配置缺项均返回不可用配置，而不是抛异常。

- [ ] **Step 4: 实现健康检查。**

`LocalSkillRuntimeHealth.check()` 必须依次：

1. 确认 Docker client 可 ping；失败返回 `sandbox_unavailable`。
2. 确认固定 image 已本地存在；失败返回 `sandbox_unavailable`，不得拉取镜像。
3. 确认私有 network 存在、`Internal=true`，并确认上行 network 存在、`Internal=false`；失败返回 `network_policy_unavailable`。
4. 确认 proxy 容器同时连接私有网络与上行网络，而 probe 容器只连接私有网络；仅通过 probe 请求 proxy health 地址，返回 `200` 且 JSON 中 `policy="public_web_v1"` 才报告可用。
5. probe 无论成功失败都必须删除；任何异常默认返回失败，不暴露 Docker 原始错误给 Agent。

健康检查不得运行第三方 Skill、不得使用 `erp-sandbox`、不得连接 ERP 或 Mongo。

- [ ] **Step 5: 运行通过测试。**

```powershell
uv run python -m unittest src.test.test_web_capability_config src.test.test_local_skill_runtime_health -v
```

Expected: Docker、镜像、network 和 proxy 的每个缺失条件均返回对应稳定错误码；测试不连接真实 Docker。

- [ ] **Step 6: 提交。**

```powershell
git add src/agent/config.py src/agent/skills/runtime_health.py src/test/test_local_skill_runtime_health.py src/test/test_web_capability_config.py
git commit -m "feat(skills): validate isolated runtime prerequisites"
```

### Task 2: 项目内受控 Egress Proxy

**Files:**

- Create: `src/agent/skills/egress_proxy.py`
- Create: `docker/skill-egress-proxy/Dockerfile`
- Create: `docker/skill-egress-proxy/entrypoint.py`
- Create: `.dockerignore`
- Create: `src/test/test_skill_egress_proxy.py`

**Consumes:** `FetchPolicy` 的公网 IP 判定规则与 `public_web_v1` 网络策略名。

**Produces:**

```python
class PublicWebEgressPolicy:
    def resolve_and_validate(self, hostname: str) -> tuple[str, ...]: ...
    def allow_connect(self, host: str, port: int) -> tuple[str, int]: ...
    def allow_http_url(self, absolute_url: str) -> tuple[str, int]: ...

class SkillEgressProxy:
    async def serve(self, host: str = "0.0.0.0", port: int = 3128) -> None: ...
```

- [ ] **Step 1: 写失败测试，定义唯一允许的出口语义。**

```python
def test_connect_rejects_direct_ip_private_dns_and_non_web_port(self):
    policy = PublicWebEgressPolicy(resolver=lambda host: ["10.0.0.8"])
    with self.assertRaisesRegex(EgressBlockedError, "non_public_target"):
        policy.allow_connect("search.example", 443)
    with self.assertRaisesRegex(EgressBlockedError, "direct_ip_disallowed"):
        policy.allow_connect("8.8.8.8", 443)
    with self.assertRaisesRegex(EgressBlockedError, "port_not_allowed"):
        policy.allow_connect("search.example", 22)
```

```python
def test_proxy_binds_upstream_to_validated_ip_instead_of_reresolving(self):
    connector = RecordingConnector()
    proxy = SkillEgressProxy(policy=policy, connector=connector)
    await proxy.handle_connect("search.example:443")
    self.assertEqual(connector.calls, [("93.184.216.34", 443)])
```

```python
def test_http_redirect_location_is_checked_before_forwarding(self):
    response = b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/admin\r\n\r\n"
    self.assertEqual(await proxy.filter_http_response(response), b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
```

- [ ] **Step 2: 运行失败测试。**

```powershell
uv run python -m unittest src.test.test_skill_egress_proxy -v
```

Expected: proxy 与策略类尚不存在。

- [ ] **Step 3: 实现 `PublicWebEgressPolicy`。**

策略必须：

- 仅接受域名，不接受 IPv4/IPv6 字面量、空主机、用户名密码或 `.local` / `.localhost` 名称。
- 只允许 `http`/`https` 的 80/443；CONNECT 只允许 443，普通 forward HTTP 只允许 80。
- 使用注入 resolver 取得全部 A/AAAA 地址，复用 `FetchPolicy.validate_resolved_ip()` 拒绝 loopback、private、link-local、multicast、reserved、unspecified 与 IPv6 site-local。
- `resolve_and_validate()` 返回去重的已验证 IP；连接层必须消费该 IP，而不是再次通过域名解析连接。
- 对 HTTP 响应的 `Location` 仅在重定向状态（301/302/303/307/308）出现时检查；非法目标改写为 `502`，不把不安全 Location 交给客户端。
- 对 HTTPS CONNECT，后续跳转会触发新的 CONNECT；每个 CONNECT 都重新验证主机、DNS、端口并绑定对应 IP。

- [ ] **Step 4: 实现最小 HTTP/HTTPS proxy。**

`SkillEgressProxy` 使用 `asyncio.start_server`，只支持：

1. `CONNECT hostname:443 HTTP/1.1`：验证后由 `asyncio.open_connection(validated_ip, 443)` 建立上游 TCP 通道，双向转发并执行 60 秒 idle timeout 和每连接 2 MiB 双向流量上限。
2. `GET/HEAD absolute-http-url HTTP/1.1`：验证 URL 和已验证 IP，向该 IP:80 转发规范化 origin-form 请求；拦截不安全重定向 Location。
3. `GET /healthz`：只允许容器内健康探针，返回 `{"policy":"public_web_v1"}`。

其他 method、HTTP/1.0、chunked 请求体、请求体超过 64 KiB、代理认证、WebSocket、升级协议和未知格式统一返回 `400` 或 `405`。proxy 不保存正文，不接受 Token，不提供命令执行或文件读取功能。

- [ ] **Step 5: 构建 proxy 镜像。**

`docker/skill-egress-proxy/Dockerfile` 必须：

```dockerfile
FROM python:3.13-slim
RUN useradd --uid 65532 --create-home skillproxy
WORKDIR /app
COPY src/agent/skills/egress_proxy.py /app/egress_proxy.py
COPY docker/skill-egress-proxy/entrypoint.py /app/entrypoint.py
USER 65532:65532
EXPOSE 3128
ENTRYPOINT ["python", "-I", "-B", "/app/entrypoint.py"]
```

根目录 `.dockerignore` 必须先排除所有构建上下文，再仅纳入 `src/agent/skills/egress_proxy.py` 和 `docker/skill-egress-proxy/`：

```dockerignore
*
!src/
!src/agent/
!src/agent/skills/
!src/agent/skills/egress_proxy.py
!docker/
!docker/skill-egress-proxy/
!docker/skill-egress-proxy/Dockerfile
!docker/skill-egress-proxy/entrypoint.py
```

不能安装 pip 依赖、不能复制项目根目录、不能暴露 Docker socket 或宿主端口。生产镜像构建后必须推送或导入到本地，并由部署配置使用不可变 digest。

- [ ] **Step 6: 运行通过测试。**

```powershell
uv run python -m unittest src.test.test_skill_egress_proxy -v
docker build -f docker/skill-egress-proxy/Dockerfile -t erp-skill-egress-proxy:test .
```

Expected: 全部策略测试使用 fake resolver/connector，不访问公网；Docker build 成功且镜像进程为非 root。

- [ ] **Step 7: 提交。**

```powershell
git add .dockerignore src/agent/skills/egress_proxy.py docker/skill-egress-proxy/Dockerfile docker/skill-egress-proxy/entrypoint.py src/test/test_skill_egress_proxy.py
git commit -m "feat(skills): add public-web egress proxy"
```

### Task 3: 一次性 Docker Skill Runtime

**Files:**

- Create: `src/agent/skills/docker_runtime.py`
- Modify: `src/agent/skills/local_executor.py`
- Create: `src/test/test_docker_skill_runtime.py`
- Modify: `src/test/test_local_skill_executor.py`

**Consumes:** `IsolatedRuntimeRequest`、`IsolatedRuntimeResult`、`LocalSkillRuntimeConfig`、`RuntimeHealth` 与 Docker SDK。

**Produces:**

```python
class DockerIsolatedSkillRuntime:
    supported_network_policies = {"public_web_v1"}

    async def run(self, request: IsolatedRuntimeRequest) -> IsolatedRuntimeResult: ...
```

- [ ] **Step 1: 写失败测试，锁定 Docker 参数。**

```python
async def test_runtime_creates_one_restricted_container_and_removes_it(self):
    result = await runtime.run(request)
    kwargs = fake_client.containers.run.call_args.kwargs
    self.assertEqual(kwargs["command"], ["python", "-I", "-B", "/skill/scripts/search.py"])
    self.assertEqual(kwargs["user"], "65532:65532")
    self.assertTrue(kwargs["read_only"])
    self.assertEqual(kwargs["cap_drop"], ["ALL"])
    self.assertEqual(kwargs["pids_limit"], 64)
    self.assertEqual(kwargs["mem_limit"], "256m")
    self.assertEqual(kwargs["nano_cpus"], 500_000_000)
    self.assertEqual(kwargs["network"], "erp-skill-private")
    self.assertTrue(kwargs["volumes"][str(request.skill_root)]["bind"] == "/skill")
    fake_container.remove.assert_called_once_with(force=True)
    self.assertEqual(result.exit_code, 0)
```

```python
async def test_runtime_never_mounts_project_home_or_docker_socket(self):
    await runtime.run(request)
    mounted_sources = set(fake_client.containers.run.call_args.kwargs["volumes"])
    self.assertNotIn(str(PROJECT_ROOT), mounted_sources)
    self.assertNotIn("/var/run/docker.sock", mounted_sources)
```

```python
async def test_timeout_kills_and_removes_container(self):
    fake_container.wait.side_effect = ReadTimeout()
    result = await runtime.run(request)
    self.assertTrue(result.timed_out)
    fake_container.kill.assert_called_once()
    fake_container.remove.assert_called_once_with(force=True)
```

- [ ] **Step 2: 运行失败测试。**

```powershell
uv run python -m unittest src.test.test_docker_skill_runtime src.test.test_local_skill_executor -v
```

Expected: `DockerIsolatedSkillRuntime` 尚不存在；现有执行器没有实际容器执行路径。

- [ ] **Step 3: 扩展运行请求，保持服务端固定性。**

在 `IsolatedRuntimeRequest` 新增下列由 `LocalSkillExecutor` 写死的字段：

```python
egress_network: str
egress_proxy_url: str
memory_limit: str = "256m"
nano_cpus: int = 500_000_000
pids_limit: int = 64
tmpfs_size: str = "16m"
```

`LocalSkillExecutor` 仍仅构造：

```python
argv=("python", "-I", "-B", f"/skill/{execution_manifest.entrypoint}")
```

输入由运行时以私有临时文件写入；manifest 不能扩展 argv、挂载、网络、环境、用户、镜像或资源值。

- [ ] **Step 4: 实现 Docker runtime。**

实现必须遵守：

1. 通过构造函数注入 Docker client factory、config 和临时目录 factory，单元测试不需要 Docker daemon。
2. 创建唯一临时目录，写入 `input.json`；文件权限仅允许当前服务账号读取。
3. 调用 `containers.run(..., detach=True)`；容器名使用 `erp-local-skill-<uuid>`，但错误与前端不暴露容器名。
4. Docker 参数固定为：`read_only=True`、`user="65532:65532"`、`cap_drop=["ALL"]`、`security_opt=["no-new-privileges:true"]`、`pids_limit=64`、`mem_limit="256m"`、`nano_cpus=500_000_000`、`network=<internal private network>`、`working_dir="/tmp"`、`environment={"HTTP_PROXY": proxy, "HTTPS_PROXY": proxy, "NO_PROXY": ""}`、`tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"}`。它绝不能连接上行 network。
5. volumes 只能是 `request.skill_root -> /skill:ro` 与单个 `input.json -> /run/input.json:ro`；container 内没有任何挂载写回宿主。
6. 通过 `container.wait(timeout=...)` 等待，超时调用 `kill()`；使用 `logs(stdout=True, stderr=False)` 与 `logs(stdout=False, stderr=True)` 收集限制大小的字节流。
7. 无论成功、失败、超时或 Docker SDK 异常，`finally` 必须 `remove(force=True)` 并删除临时目录。
8. Docker 异常转换为 `IsolatedRuntimeResult(exit_code=1, stdout=b"", stderr=b"")` 或受控运行时异常，由 `LocalSkillExecutor` 映射为 `sandbox_unavailable`；不传播原始路径、Docker 详情或 stderr 给 Agent。

- [ ] **Step 5: 将运行时健康能力接入 `LocalSkillExecutor`。**

只有 `RuntimeHealth.available=True` 时 `DockerIsolatedSkillRuntime.supported_network_policies` 包含 `public_web_v1`。health 不可用时，执行器在创建 Skill 容器前返回 `sandbox_unavailable` 或 `network_policy_unavailable`；它不能“尝试运行后再判断”。

- [ ] **Step 6: 运行通过测试。**

```powershell
uv run python -m unittest src.test.test_docker_skill_runtime src.test.test_local_skill_executor -v
```

Expected: fake Docker client 证明每个执行最多创建一个容器，所有安全参数固定，任意失败都会清理容器和临时文件。

- [ ] **Step 7: 提交。**

```powershell
git add src/agent/skills/docker_runtime.py src/agent/skills/local_executor.py src/test/test_docker_skill_runtime.py src/test/test_local_skill_executor.py
git commit -m "feat(skills): run local search skills in isolated containers"
```

### Task 4: 工具装配、运行状态与服务端诊断

**Files:**

- Modify: `src/agent/tools/local_skill.py`
- Modify: `src/test/test_local_skill_tool.py`
- Modify: `frontend/src/components/chat/SkillOperationPanel.tsx`（仅当状态展示缺项时）
- Modify: `frontend/src/components/chat/__tests__/SkillOperationPanel.test.tsx`（仅当组件修改时）
- Modify: `README.md`（仅增加本期配置与限制段落）

**Consumes:** `DockerIsolatedSkillRuntime`、`LocalSkillRuntimeHealth`、现有 `run_local_skill`、SkillOperation 与 WebEvidence。

**Produces:** `_local_skill_executor()` 根据明确配置选择 `UnavailableIsolatedSkillRuntime` 或 `DockerIsolatedSkillRuntime`；工具保持现有 API：

```python
@tool(response_format="content_and_artifact")
def run_local_skill(skill_id: str, input_json: str) -> tuple[str, dict]: ...
```

- [ ] **Step 1: 写失败测试，验证不安全降级永远不存在。**

```python
def test_configured_docker_runtime_is_selected_only_after_healthy_check(self):
    with patch.object(local_skill, "LocalSkillRuntimeHealth", return_value=healthy):
        executor = local_skill._local_skill_executor()
    self.assertIsInstance(executor._runtime, DockerIsolatedSkillRuntime)

def test_unhealthy_proxy_returns_structured_failure_without_web_fallback(self):
    result = run_local_skill.invoke({
        "skill_id": "multi-search",
        "input_json": '{"query":"轴承"}',
    })
    self.assertEqual(result.artifact["skill_operation"]["error_code"], "network_policy_unavailable")
    self.assertNotIn("web_evidence", result.artifact)
    web_search_mock.assert_not_called()
```

- [ ] **Step 2: 运行失败测试。**

```powershell
uv run python -m unittest src.test.test_local_skill_tool -v
```

Expected: 当前 provider 总是构造 `LocalSkillExecutor` 的 unavailable runtime，不能依据 Docker health 选择真实 runtime。

- [ ] **Step 3: 最小接入实现。**

`_local_skill_executor()` 必须：

1. 读取 `get_web_capability_settings()` 的 Docker runtime config。
2. 总开关关闭、config 不完整或 health 失败时构造 `UnavailableIsolatedSkillRuntime`，并保留对应受控错误码。
3. 仅 health 成功时构造 `DockerIsolatedSkillRuntime`，传入受限 config；不创建容器直至 `run_local_skill` 经注册表授权。
4. 不改变 `run_local_skill` 的参数、不增加命令入口、不改变 SkillHub 或 `web_search` 路由。
5. 对 runtime 不可用结果返回已有 `SkillOperation`，`next_action="configure_runtime"`；失败 artifact 不带 `web_evidence`。

README 只说明：需要 Docker Desktop Linux containers、固定 runtime/proxy image digest、内部网络、proxy health 成功，且不开启这些条件时功能保持关闭。不得提供 Token、允许使用 tag 的示例，或声称任意下载包可运行。

- [ ] **Step 4: 运行通过测试与前端回归。**

```powershell
uv run python -m unittest src.test.test_local_skill_tool src.test.test_skill_operation_contract src.test.test_chat_stream_contract -v
Set-Location frontend
npm test -- --run src/components/chat/__tests__/SkillOperationPanel.test.tsx
npm run build
```

Expected: 无运行环境时用户看到可理解的设置提示；运行失败无网页证据；已有 SkillHub、普通网页搜索和聊天状态测试仍通过。

- [ ] **Step 5: 提交。**

```powershell
git add src/agent/tools/local_skill.py src/test/test_local_skill_tool.py frontend/src/components/chat/SkillOperationPanel.tsx frontend/src/components/chat/__tests__/SkillOperationPanel.test.tsx README.md
git commit -m "feat(agent): execute ready local search skills safely"
```

### Task 5: Docker Egress 集成验收与回归

**Files:**

- Modify: `src/test/test_local_skill_execution_e2e.py`
- Create: `src/test/fixtures/local_skill_runtime/search_skill/SKILL.md`
- Create: `src/test/fixtures/local_skill_runtime/search_skill/scripts/search.py`
- Create: `src/test/fixtures/local_skill_runtime/proxy_client.py`
- Modify: `doc/已下载联网搜索Skill实际执行详细设计.md`

**Consumes:** Docker runtime、proxy 镜像、`LocalSkillExecutor` 与现有 `FetchPolicy`。

**Produces:** 一组仅在明确 Docker 环境条件具备时运行的端到端验收；没有环境时为单一、理由明确的 skip。

- [ ] **Step 1: 写 e2e 失败测试。**

```python
@unittest.skipUnless(os.getenv("LOCAL_SKILL_DOCKER_E2E") == "true", "requires isolated Docker runtime")
class TestLocalSkillDockerE2E(unittest.IsolatedAsyncioTestCase):
    async def test_fixture_skill_reads_fixed_input_and_returns_verified_source(self):
        result = await executor.run(record=record, execution_manifest=manifest, input_data=request)
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.output.results[0].url, "https://example.com/")

    async def test_proxy_rejects_private_and_metadata_targets(self):
        response = await probe_proxy("CONNECT 169.254.169.254:443 HTTP/1.1")
        self.assertTrue(response.startswith(b"HTTP/1.1 403"))
```

- [ ] **Step 2: 运行失败测试。**

```powershell
$env:LOCAL_SKILL_DOCKER_E2E = "true"
uv run python -m unittest src.test.test_local_skill_execution_e2e -v
Remove-Item Env:LOCAL_SKILL_DOCKER_E2E
```

Expected: 在 runtime/proxy 尚未部署时失败并明确指出缺失的镜像、私有网络或 proxy，而不是因 import 或无关服务失败。

- [ ] **Step 3: 实现 fixture 与环境前置检查。**

fixture `search.py` 必须只读取 `/run/input.json`，使用标准库 `urllib.request` 访问 `https://example.com/`，输出固定格式的来源记录；不读取环境变量、不写文件、不调用 shell。

E2E setUp 必须检查：

1. Docker Desktop 处于 Linux container 模式且可 ping。
2. `LOCAL_SKILL_RUNTIME_IMAGE` 与 `LOCAL_SKILL_EGRESS_PROXY_IMAGE` 均为 digest 且镜像已存在。
3. 私有 network 为 internal；proxy 仅同时连接该 private network 和单独的上行 network；Skill 容器从不连接上行 network。
4. runtime health 返回 `available=True`。

任一条件不满足时 `skipTest("requires ...")`，不创建 Skill 容器、不回退共享 sandbox、不调用 ERP/MCP/模型。测试环境只能临时创建带随机后缀的 internal network 和 proxy 容器；`finally` 删除二者。

- [ ] **Step 4: 完成网络阻断与清理验收。**

E2E 必须断言：

- fixture Skill 通过 proxy 返回合法 JSON 和一条 `https://example.com/` 来源。
- proxy 直接拒绝 `localhost`、`127.0.0.1`、`169.254.169.254`、私网 DNS 与端口 22。
- 使用临时 Skill 脚本尝试访问 `http://host.docker.internal/` 失败，且没有来源输出。
- 容器内读取 `/workspace/.env` 与 `/var/run/docker.sock` 失败。
- 所有运行容器、proxy 容器、临时网络与输入目录最终被删除。

- [ ] **Step 5: 运行完整验证。**

```powershell
uv run python -m unittest discover -s src/test -p "test_*.py" -v
git diff --check
Set-Location frontend
npm test -- --run
npm run build
```

在已部署 Docker runtime 的机器额外执行：

```powershell
$env:LOCAL_SKILL_DOCKER_E2E = "true"
uv run python -m unittest src.test.test_local_skill_execution_e2e -v
Remove-Item Env:LOCAL_SKILL_DOCKER_E2E
```

Expected: 确定性全量测试全部通过；无 Docker 环境时 e2e 明确 skip；有环境时 fixture、网络拦截和清理验收全部通过。

- [ ] **Step 6: 更新设计实施状态并提交。**

将 `doc/已下载联网搜索Skill实际执行详细设计.md` 的完成判定改为实际验收结果：若 Docker/proxy e2e 未执行，明确记录为外部部署前置条件，不得写“已实际调用”。

```powershell
git add src/test/test_local_skill_execution_e2e.py src/test/fixtures/local_skill_runtime doc/已下载联网搜索Skill实际执行详细设计.md
git commit -m "test(skills): verify isolated local search execution"
```

## 计划自审

- **设计覆盖：** Task 1 覆盖配置和健康门控；Task 2 覆盖真正的受控网络策略；Task 3 覆盖一次性 Docker 容器与资源/挂载边界；Task 4 将其接入现有 Agent 工具；Task 5 覆盖实际 Docker 运行和回归。
- **独立性：** 每项任务有独立的测试门槛和可审查输出；Task 2 与 Task 3 的接口由 `IsolatedRuntimeRequest`、`PublicWebEgressPolicy` 和 `LocalSkillRuntimeConfig` 明确连接。
- **安全性：** 所有任务禁止共享 `erp-sandbox`、宿主 Python、Docker socket、项目同步和自动网页搜索回退；网络策略由 proxy、internal private network 与仅 proxy 可加入的上行网络三重强制。
- **外部前置条件：** Docker Desktop Linux containers、可用固定 runtime/proxy image digest 与公网连通性不能由代码伪造。缺失时只允许明确 skip/失败，不能宣称实际联网 Skill 已可用。
- **范围控制：** 没有扩展 Python 依赖安装、Node、浏览器、文件输出或通用 Skill 平台；它们不影响本期“下载的搜索 Skill 不能调用”的闭环。
