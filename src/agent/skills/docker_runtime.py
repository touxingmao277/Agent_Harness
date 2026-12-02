"""One-shot Docker adapter for already validated, approved local Skills."""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
import threading
import time
from dataclasses import replace
from concurrent.futures import Future
from pathlib import Path
from uuid import uuid4

from requests.exceptions import Timeout as DockerTimeout
from requests.exceptions import ConnectionError as DockerConnectionError
from urllib3.exceptions import ReadTimeoutError

from ..config import LocalSkillRuntimeConfig
from ..log_utils import sandbox_logger
from .local_executor import IsolatedRuntimeRequest, IsolatedRuntimeResult, RuntimeCleanupError
from .runtime_health import LocalSkillRuntimeHealth, RuntimeHealth


_STREAM_JOIN_SECONDS = 1.0


def _is_wrapped_read_timeout(error: Exception) -> bool:
    return isinstance(error, DockerConnectionError) and any(
        isinstance(item, ReadTimeoutError) for item in (*error.args, error.__cause__, error.__context__)
    )


def _docker_client():
    import docker

    return docker.from_env(timeout=10)


def _private_temp_root(path: Path) -> None:
    os.chmod(path, 0o700)
    if os.name != "nt":
        return
    # chmod on Windows changes only the read-only attribute. Protect the DACL
    # and inherit a single OWNER RIGHTS ACE into the input file instead.
    import ctypes
    from ctypes import wintypes

    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    convert = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    convert.restype = wintypes.BOOL
    set_security = security.SetFileSecurityW
    set_security.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
    set_security.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    descriptor = ctypes.c_void_p()
    if not convert("D:P(A;OICI;FA;;;OW)", 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not set_security(str(path), 0x80000004, descriptor):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.LocalFree(descriptor)


class DockerIsolatedSkillRuntime:
    """Only the deployment config supplies image, private network and proxy.

    The client and health dependencies are lazy, so constructing a disabled
    deployment never contacts Docker. Blocking SDK operations run off-loop.
    """

    def __init__(
        self, *, config: LocalSkillRuntimeConfig, client_factory=_docker_client,
        temp_dir_factory=tempfile.TemporaryDirectory, health_checker=None, adapter_root: Path | None = None,
    ) -> None:
        self._config = config
        self._client_factory = client_factory
        self._temp_dir_factory = temp_dir_factory
        self._health_checker = health_checker
        self._adapter_root = (adapter_root or Path(__file__).resolve().parent / "adapters").resolve()
        self._health = RuntimeHealth(False, "sandbox_unavailable")
        self._unusable = threading.Event()
        self._operation_lock = threading.Lock()

    @property
    def supported_network_policies(self) -> set[str]:
        return {"public_web_v1"} if self._health.available and not self._unusable.is_set() else set()

    async def check_health(self) -> RuntimeHealth:
        self._health = await asyncio.to_thread(self._check_health)
        return self._health

    def _check_health(self) -> RuntimeHealth:
        with self._operation_lock:
            return self._owned_health_check()

    def _owned_health_check(self) -> RuntimeHealth:
        client = None
        result = RuntimeHealth(False, "sandbox_unavailable")
        health_check_id = uuid4().hex
        try:
            if not self._config.configured or self._unusable.is_set():
                result = RuntimeHealth(False, "sandbox_unavailable", "runtime_config_invalid")
                return result
            client = self._client_factory()
            checker = self._health_checker or LocalSkillRuntimeHealth(client).check
            health = checker(self._config)
            if health.available is True:
                result = RuntimeHealth(True)
            else:
                code = "network_policy_unavailable" if health.error_code == "network_policy_unavailable" else "sandbox_unavailable"
                result = RuntimeHealth(False, code, health.diagnostic_code)
        except Exception:
            result = RuntimeHealth(False, "sandbox_unavailable", "docker_client_unavailable")
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    result = RuntimeHealth(False, "sandbox_unavailable", "docker_client_unavailable")
        if not result.available:
            sandbox_logger.warning(
                "Local Skill runtime health unavailable operation_id=%s error_code=%s diagnostic_code=%s",
                health_check_id,
                result.error_code,
                result.diagnostic_code or "unknown",
            )
        return result

    async def run(self, request: IsolatedRuntimeRequest) -> IsolatedRuntimeResult:
        if not self._health.available:
            await self.check_health()
        if (
            not self._health.available
            or self._unusable.is_set()
            or request.image != self._config.image
            or request.egress_network != self._config.egress_network
            or request.egress_proxy_url != self._config.egress_proxy_url
            or request.network_policy != "public_web_v1"
        ):
            raise RuntimeError("isolated_runtime_unavailable")
        task = asyncio.create_task(asyncio.to_thread(self._run_guarded, request))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # Cancellation must not orphan the worker's container or input.
            try:
                await asyncio.shield(task)
            finally:
                raise

    def _run_guarded(self, request: IsolatedRuntimeRequest) -> IsolatedRuntimeResult:
        try:
            with self._operation_lock:
                if self._unusable.is_set():
                    raise RuntimeError("isolated_runtime_unavailable")
                client = self._client_factory()
                closed = False

                def close_client():
                    nonlocal closed
                    if not closed:
                        closed = True
                        client.close()

                try:
                    result = self._run(request, client, close_client)
                    close_client()
                    self._audit_cleanup(request, "cleanup_succeeded", "succeeded")
                    return replace(result, cleanup_status="succeeded")
                finally:
                    close_client()
        except RuntimeCleanupError:
            raise
        except Exception:
            self._audit_cleanup(request, "cleanup_failed", "failed")
            raise RuntimeError("isolated_runtime_unavailable") from None

    @staticmethod
    def _audit_cleanup(request: IsolatedRuntimeRequest, event_type: str, status: str) -> None:
        if request.audit_context is None:
            return
        try:
            from ..audit_contracts import build_audit_event
            from ...api_view.services.audit_service import get_active_writer
            writer = get_active_writer()
            if writer is not None:
                writer.submit(build_audit_event(request.audit_context, event_type, status, fields={}))
        except Exception:
            pass

    def _run(self, request: IsolatedRuntimeRequest, client, close_client) -> IsolatedRuntimeResult:
        def audit(event_type: str, status: str) -> None:
            if request.audit_context is None:
                return
            try:
                from ..audit_contracts import build_audit_event
                from ...api_view.services.audit_service import get_active_writer
                writer = get_active_writer()
                if writer is not None:
                    writer.submit(build_audit_event(request.audit_context, event_type, status, fields={}))
            except Exception:
                pass
        if request.adapter_root is not None:
            try:
                adapter_root = request.adapter_root.resolve(strict=True)
                adapter_root.relative_to(self._adapter_root)
                entrypoint = (adapter_root / "entry.py").resolve(strict=True)
                entrypoint.relative_to(adapter_root)
            except (OSError, ValueError):
                raise RuntimeError("isolated_runtime_unavailable") from None
            if adapter_root.is_symlink() or entrypoint.is_symlink() or not entrypoint.is_file():
                raise RuntimeError("isolated_runtime_unavailable")
            if request.argv != ("python", "-I", "-B", "/adapter/entry.py"):
                raise RuntimeError("isolated_runtime_unavailable")
        elif request.argv[:3] != ("python", "-I", "-B") or not request.argv[3].startswith("/skill/"):
            raise RuntimeError("isolated_runtime_unavailable")
        with self._temp_dir_factory() as temp_dir:
            temp_root = Path(temp_dir)
            _private_temp_root(temp_root)
            input_path = temp_root / "input.json"
            descriptor = os.open(input_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as input_file:
                input_file.write(request.input_json)
            # Bind-mount only the file: the container bypasses the host-only
            # 0700 parent and can read it as uid 65532 even with user remapping.
            # Other host users cannot traverse that parent. Windows additionally
            # retains its inherited owner-only DACL on this read-only file.
            os.chmod(input_path, 0o444)
            container = None
            completed_result = None
            name = f"erp-local-skill-{uuid4().hex}"
            collectors = []
            streams = []
            stream_lock = threading.Lock()
            kill_lock = threading.Lock()
            stopped = threading.Event()
            capped = threading.Event()
            timed_out = threading.Event()
            killed = False

            def kill():
                nonlocal killed
                with kill_lock:
                    if not killed:
                        killed = True
                        container.kill()

            def stop_logs():
                stopped.set()
                with stream_lock:
                    open_streams = list(streams)
                failed = False
                for stream in open_streams:
                    try:
                        stream.close()
                    except Exception:
                        failed = True
                return failed

            def read_log(stdout: bool) -> bytes:
                stream = None
                data = bytearray()
                try:
                    stream = container.logs(stdout=stdout, stderr=not stdout, stream=True, follow=True)
                    with stream_lock:
                        streams.append(stream)
                    if stopped.is_set():
                        return b""
                    for chunk in stream:
                        if stopped.is_set():
                            break
                        remaining = request.max_output_bytes - len(data)
                        data.extend(chunk[:remaining])
                        if len(chunk) > remaining:
                            capped.set()
                            kill()
                            stop_logs()
                            break
                    return bytes(data)
                except (DockerTimeout, TimeoutError):
                    timed_out.set()
                    kill()
                    stop_logs()
                    return b""
                except DockerConnectionError as exc:
                    if not _is_wrapped_read_timeout(exc):
                        kill()
                        stop_logs()
                        raise
                    timed_out.set()
                    kill()
                    stop_logs()
                    return b""
                except Exception:
                    kill()
                    stop_logs()
                    raise
                finally:
                    if stream is not None:
                        stream.close()

            def start_collector(stdout: bool):
                future = Future()

                def collect():
                    try:
                        future.set_result(read_log(stdout))
                    except BaseException as error:
                        future.set_exception(error)

                thread = threading.Thread(
                    target=collect, name=f"skill-log-{name}-{stdout}", daemon=True,
                )
                collectors.append(thread)
                thread.start()
                return future

            try:
                labels = {}
                if self._config.topology_project and self._config.topology_id:
                    labels = {
                        "erp.local-skill.managed": "true",
                        "erp.local-skill.project": self._config.topology_project,
                        "erp.local-skill.topology": self._config.topology_id,
                        "erp.local-skill.kind": "transient-skill",
                        "erp.local-skill.created-at": str(int(time.time())),
                    }
                volumes = {
                    str(request.skill_root): {"bind": "/skill", "mode": "ro"},
                    str(input_path): {"bind": "/run/input.json", "mode": "ro"},
                }
                if request.adapter_root is not None:
                    volumes[str(request.adapter_root)] = {"bind": "/adapter", "mode": "ro"}
                container = client.containers.run(
                    image=self._config.image, command=list(request.argv), entrypoint=[],
                    name=name, detach=True, user="65532:65532", read_only=True,
                    labels=labels,
                    cap_drop=["ALL"], security_opt=["no-new-privileges:true"],
                    pids_limit=64, mem_limit="256m", nano_cpus=500_000_000,
                    network=self._config.egress_network, working_dir="/tmp",
                    environment={"HTTP_PROXY": self._config.egress_proxy_url,
                                 "HTTPS_PROXY": self._config.egress_proxy_url, "NO_PROXY": ""},
                    tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
                    volumes=volumes,
                )
                audit("container_started", "succeeded")
                deadline = time.monotonic() + request.timeout_seconds
                stdout_future = start_collector(True)
                stderr_future = start_collector(False)
                try:
                    completion = container.wait(timeout=request.timeout_seconds)
                    audit("container_finished", "succeeded" if completion["StatusCode"] == 0 else "failed")
                    stdout = stdout_future.result(timeout=max(0, deadline - time.monotonic()))
                    stderr = stderr_future.result(timeout=max(0, deadline - time.monotonic()))
                except (DockerTimeout, TimeoutError, DockerConnectionError) as exc:
                    if isinstance(exc, DockerConnectionError) and not _is_wrapped_read_timeout(exc):
                        raise
                    timed_out.set()
                    kill()
                    audit("container_finished", "failed")
                    completed_result = IsolatedRuntimeResult(1, b"", b"", timed_out=True)
                    return completed_result
                completed_result = IsolatedRuntimeResult(
                    exit_code=completion["StatusCode"], stdout=stdout, stderr=stderr,
                    timed_out=timed_out.is_set(), output_limit_exceeded=capped.is_set(),
                )
                return completed_result
            finally:
                audit("cleanup_started", "started")
                cleanup_failed = stop_logs()
                try:
                    if container is None:
                        # An SDK error may follow daemon creation. Recover by
                        # this attempt's unique name only; never enumerate.
                        container = client.containers.get(name)
                    container.remove(force=True)
                except Exception:
                    cleanup_failed = True
                try:
                    # Release owned HTTP pools/sockets before joining readers.
                    close_client()
                except Exception:
                    cleanup_failed = True
                join_deadline = time.monotonic() + _STREAM_JOIN_SECONDS
                for thread in collectors:
                    thread.join(timeout=max(0, join_deadline - time.monotonic()))
                if any(thread.is_alive() for thread in collectors):
                    # Python cannot forcibly stop a broken native SDK reader.
                    # Daemon ownership prevents interpreter/executor hangs;
                    # quarantine forbids this instance from accumulating any
                    # further readers or reporting a healthy network policy.
                    self._unusable.set()
                    cleanup_failed = True
                if cleanup_failed:
                    audit("cleanup_failed", "failed")
                    raise RuntimeCleanupError(replace(completed_result, cleanup_status="failed") if completed_result else None) from None
