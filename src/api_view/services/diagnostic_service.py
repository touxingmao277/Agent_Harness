"""Bounded read-only checks for local ERP Agent dependencies."""

import asyncio
import ipaddress
import hashlib
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from time import monotonic
from typing import Awaitable, Callable
from urllib.parse import urlsplit

import httpx
from pathlib import Path


def _bounded_skill_hash(manifest: Path, trusted_root: Path, skill_id: str, version: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", version or ""):
        raise ValueError("invalid version")
    root = trusted_root / skill_id / version
    if manifest != root / "SKILL.md" or any(path.is_symlink() for path in (trusted_root, root.parent, root, manifest)):
        raise ValueError("invalid path")
    if not root.is_dir() or not manifest.is_file() or root.resolve() != root:
        raise ValueError("invalid path")
    deadline = monotonic() + 0.8
    entries = []
    pending = [root]
    total = 0
    while pending:
        if monotonic() > deadline or len(entries) + len(pending) > 1024:
            raise ValueError("inspection limit")
        directory = pending.pop()
        with os.scandir(directory) as iterator:
            for entry in iterator:
                if entry.is_symlink():
                    raise ValueError("unsupported file")
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    total += entry.stat(follow_symlinks=False).st_size
                    if total > 2 * 1024 * 1024:
                        raise ValueError("inspection limit")
                    entries.append(Path(entry.path))
                else:
                    raise ValueError("unsupported file")
    digest = hashlib.sha256()
    for path in sorted(entries):
        if monotonic() > deadline or path.is_symlink():
            raise ValueError("inspection limit")
        relative = path.relative_to(root).as_posix().encode("utf-8")
        with path.open("rb") as stream:
            content = stream.read(2 * 1024 * 1024 + 1)
        if len(content) > 2 * 1024 * 1024:
            raise ValueError("inspection limit")
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


@dataclass(frozen=True)
class DiagnosticItem:
    component: str
    status: str
    configured: bool
    process_running: str
    connectivity: str
    checked_at: datetime
    check_mode: str
    error_code: str | None
    summary: str
    next_action: str
    duration_ms: int


@dataclass(frozen=True)
class DiagnosticSnapshot:
    status: str
    checked_at: datetime
    items: tuple[DiagnosticItem, ...]
    audit_writer: dict | None = None


def create_basic_diagnostics(mongo_client, *, registry_enabled: bool, erp_base_url: str | None = None,
                             mcp_url: str | None = None,
                             registry_collection=None, docker_client_factory=None,
                             runtime_image: str = "", runtime_enabled: bool = True,
                             active_root: Path | None = None, audit_writer=None) -> "DiagnosticService":
    async def mongo_ping() -> bool:
        response = await mongo_client.admin.command("ping")
        return response.get("ok") == 1

    checkers = {"mongodb": mongo_ping}
    skill_checker = None
    if registry_collection is not None and registry_enabled:
        async def registry_check() -> bool:
            await registry_collection.find_one({}, {"_id": 1})
            return True
        checkers["registry"] = registry_check
        if active_root is not None:
            trusted_root = active_root.resolve()

            async def registered_skill_check(skill_id: str):
                raw = await registry_collection.find_one({"skill_id": skill_id, "status": "active"}, {"_id": 0})
                if raw is None:
                    return None
                try:
                    manifest = Path(raw.get("storage_path", ""))
                    actual = await asyncio.to_thread(_bounded_skill_hash, manifest, trusted_root, skill_id, raw.get("version", ""))
                    if actual != raw.get("content_hash"):
                        return {"status": "unavailable"}
                    return {"status": "healthy"}
                except (OSError, ValueError):
                    return {"status": "unknown"}

            skill_checker = registered_skill_check

    if docker_client_factory is not None and runtime_enabled:
        def docker_check(image: str | None = None) -> bool:
            client = docker_client_factory()
            try:
                if image is None:
                    return client.ping() is True
                client.images.get(image)
                return True
            finally:
                client.close()

        async def docker_ping() -> bool:
            return await asyncio.to_thread(docker_check)

        async def image_check() -> bool:
            return await asyncio.to_thread(docker_check, runtime_image)

        checkers["docker"] = docker_ping
        if runtime_image:
            checkers["runtime_image"] = image_check
    if erp_base_url:
        try:
            url = urlsplit(erp_base_url)
            host = url.hostname
            local = host == "localhost" or (host is not None and ipaddress.ip_address(host).is_loopback)
            valid = (local and url.scheme == "http" and url.username is None and url.password is None
                     and url.path in {"", "/"} and not url.query and not url.fragment)
            port = url.port or 80
        except ValueError:
            valid = False
        if valid:
            # Resolve localhost ourselves to avoid DNS and proxy environment settings.
            target = "127.0.0.1" if host == "localhost" else (f"[{host}]" if ":" in host else host)

            async def erp_health(target=target, port=port) -> bool:
                async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=1.0) as client:
                    response = await client.get(f"http://{target}:{port}/health")
                    return response.status_code == 200

            checkers["erp"] = erp_health

    if mcp_url:
        try:
            url = urlsplit(mcp_url)
            host = url.hostname
            local = host == "localhost" or (host is not None and ipaddress.ip_address(host).is_loopback)
            valid = (local and url.scheme == "http" and url.username is None and url.password is None
                     and url.path in {"", "/"} and not url.query and not url.fragment)
            port = url.port or 80
        except ValueError:
            valid = False
        if valid:
            target = "127.0.0.1" if host == "localhost" else (f"[{host}]" if ":" in host else host)

            async def mcp_sse_headers(target=target, port=port) -> bool:
                async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=1.0) as client:
                    async with client.stream("GET", f"http://{target}:{port}/sse") as response:
                        return response.status_code == 200 and "text/event-stream" in response.headers.get("content-type", "").lower()

            checkers["mcp"] = mcp_sse_headers

    optional = {"registry": registry_enabled}
    if not runtime_enabled:
        optional.update({name: False for name in ("docker", "runtime_image", "proxy", "network_policy")})
    return DiagnosticService(checkers=checkers, optional=optional, skill_checker=skill_checker, audit_writer=audit_writer)


_DISPLAY = {
    "mongodb": ("MongoDB 已响应。", "none", "store_unavailable", True),
    "erp": ("本地 ERP 已响应。", "none", "erp_unavailable", True),
    "mcp": ("MCP 服务已响应。", "start_mcp_service", "mcp_unavailable", False),
    "docker": ("Docker 已响应。", "start_docker", "docker_unavailable", False),
    "registry": ("Skill 注册表可用。", "check_registry_configuration", "registry_unavailable", False),
    "runtime_image": ("Skill 运行镜像可用。", "prepare_runtime_image", "runtime_image_missing", False),
    "proxy": ("本地代理状态未验证。", "start_local_skill_topology", "proxy_not_ready", False),
    "network_policy": ("本地网络策略状态未验证。", "check_local_network", "network_policy_unavailable", False),
}


class DiagnosticService:
    def __init__(self, *, checkers: dict[str, Callable[[], Awaitable[bool]]] | None = None,
                 optional: dict[str, bool] | None = None, timeout_seconds: float = 1.0,
                 skill_checker=None, audit_writer=None):
        if not 0 < timeout_seconds <= 5:
            raise ValueError("diagnostic timeout must be between 0 and 5 seconds")
        self.checkers = checkers or {}
        self.optional = optional or {}
        self.timeout_seconds = timeout_seconds
        self.skill_checker = skill_checker
        self.audit_writer = audit_writer

    async def get_diagnostics(self) -> DiagnosticSnapshot:
        checked = datetime.now(timezone.utc)
        items = await asyncio.gather(*(self._check(name, checker) for name, checker in self._configured_checkers().items()))
        core_unavailable = any(item.status == "unavailable" and item.component in {"mongodb", "erp"} for item in items)
        required_missing = any(item.status in {"unavailable", "unknown"} for item in items)
        statuses = {item.status for item in items}
        if core_unavailable:
            overall = "unavailable"
        elif required_missing or "disabled" in statuses:
            overall = "degraded" if "healthy" in statuses else "unknown"
        else:
            overall = "healthy"
        audit_state = None
        if self.audit_writer is not None:
            audit_state = {
                "queue_depth": int(getattr(self.audit_writer, "queue_depth", 0)),
                "dropped": int(getattr(self.audit_writer, "dropped", 0)),
                "last_write_status": str(getattr(self.audit_writer, "last_write_status", "unknown")),
            }
        return DiagnosticSnapshot(status=overall, checked_at=checked, items=tuple(items), audit_writer=audit_state)

    async def get_skill_diagnostics(self, skill_id: str) -> dict | None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", skill_id) or self.skill_checker is None:
            return None
        try:
            result = await asyncio.wait_for(self.skill_checker(skill_id), timeout=self.timeout_seconds)
        except Exception:
            return {"skill_id": skill_id, "status": "unknown", "summary": "Skill 状态尚未验证。"}
        if result is None:
            return None
        if not isinstance(result, dict) or result.get("status") not in {"healthy", "unavailable", "unknown", "disabled"}:
            return {"skill_id": skill_id, "status": "unknown", "summary": "Skill 状态尚未验证。"}
        return {"skill_id": skill_id, "status": result["status"]}

    def _configured_checkers(self):
        names = set(_DISPLAY) | set(self.checkers) | set(self.optional)
        return {name: self.checkers.get(name) for name in sorted(names)}

    async def _check(self, name: str, checker):
        started = monotonic()
        message, action, error_code, required = _DISPLAY.get(name, ("依赖状态不可用。", "check_configuration", "dependency_unavailable", False))
        enabled = self.optional.get(name)
        if enabled is False:
            status, connectivity, running, code = "disabled", "unknown", "unknown", None
        elif checker is None:
            status, connectivity, running, code = "unknown", "unknown", "unknown", None
            enabled = True if enabled is None else enabled
        else:
            enabled = True if enabled is None else enabled
            try:
                alive = await asyncio.wait_for(checker(), timeout=self.timeout_seconds)
                status = "healthy" if alive else "unavailable"
                connectivity = "connected" if alive else "unavailable"
                running = "running" if alive else "stopped"
                code = None if alive else error_code
                if name == "mcp" and alive:
                    status = "unknown"
            except httpx.ConnectError:
                status, connectivity, running, code = "unavailable", "unavailable", "unknown", error_code
            except Exception:
                status, connectivity, running, code = "unknown", "unknown", "unknown", error_code
        if status == "unknown":
            message = "依赖状态尚未验证。"
        elif status == "disabled":
            message = "该能力未启用。"
        elif status == "unavailable":
            message = "依赖当前不可用。"
        return DiagnosticItem(name, status, enabled, running, connectivity,
                              datetime.now(timezone.utc), "basic", code, message, action,
                              int((monotonic() - started) * 1000))
