"""Deterministic one-shot runtime tests; no daemon, container or network use."""

import asyncio
import json
import os
import stat
import subprocess
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from requests.exceptions import ReadTimeout

from src.agent.config import LocalSkillRuntimeConfig
from src.agent.skills.local_executor import IsolatedRuntimeRequest
from src.agent.skills.runtime_health import RuntimeHealth


IMAGE = "python:3.13-slim@sha256:" + "a" * 64
PRIVATE = "erp-skill-private"
PROXY = "http://skill-egress-proxy:3128"


class LogStream:
    def __init__(self, chunks):
        self.chunks = iter(chunks)
        self.reads = 0
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        self.reads += 1
        chunk = next(self.chunks)
        if isinstance(chunk, Exception):
            raise chunk
        return chunk

    def close(self):
        self.closed = True


class FakeContainer:
    def __init__(self):
        self.stdout = LogStream([b'{"results":[],"warnings":[]}'])
        self.stderr = LogStream([])
        self.kill = Mock(side_effect=self._kill)
        self.remove = Mock()
        self.wait = Mock(return_value={"StatusCode": 0})
        self.log_calls = []
        self.killed = threading.Event()

    def _kill(self):
        self.killed.set()

    def logs(self, **kwargs):
        self.log_calls.append(kwargs)
        if kwargs != {"stdout": kwargs["stdout"], "stderr": not kwargs["stdout"], "stream": True, "follow": True}:
            raise AssertionError("logs must use bounded streams")
        return self.stdout if kwargs["stdout"] else self.stderr


class TestDockerSkillRuntime(unittest.IsolatedAsyncioTestCase):
    async def test_cleanup_events_use_explicit_context_on_success_and_failure(self):
        from src.agent.audit_contracts import OperationContext
        class Writer:
            def __init__(self): self.events = []
            def submit(self, event): self.events.append(event); return True
        writer = Writer()
        context = OperationContext.create(None, None)
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            await self.make_runtime().run(self.request(audit_context=context))
        self.assertEqual([e.event_type for e in writer.events], ["container_started", "container_finished", "cleanup_started", "cleanup_succeeded"])
        self.assertEqual({e.operation_id for e in writer.events}, {context.operation_id})
        self.container.remove.side_effect = RuntimeError("secret")
        writer.events.clear()
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            with self.assertRaises(RuntimeError):
                await self.make_runtime().run(self.request(audit_context=context))
        self.assertEqual(writer.events[-1].event_type, "cleanup_failed")
        self.assertNotIn("secret", str(writer.events))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.skill_root = self.root / "active-skill"
        self.skill_root.mkdir()
        self.config = LocalSkillRuntimeConfig(
            runtime="docker", image=IMAGE, egress_network=PRIVATE,
            egress_proxy_image="erp-skill-egress-proxy@sha256:" + "b" * 64,
            egress_uplink_network="erp-skill-uplink", egress_proxy_url=PROXY,
            proxy_health_url="http://skill-egress-proxy:3128/health",
        )
        self.container = FakeContainer()
        self.client = SimpleNamespace(containers=SimpleNamespace(
            run=Mock(return_value=self.container), get=Mock(return_value=self.container),
        ), close=Mock())
        self.client_factory = Mock(return_value=self.client)
        self.health = Mock(return_value=RuntimeHealth(True))
        self.input_path = None
        self.temp_paths = []

    def make_runtime(self):
        from src.agent.skills.docker_runtime import DockerIsolatedSkillRuntime

        def temp_factory():
            temp = tempfile.TemporaryDirectory(dir=self.root)
            self.temp_paths.append(Path(temp.name))
            return temp

        return DockerIsolatedSkillRuntime(
            config=self.config, client_factory=self.client_factory,
            temp_dir_factory=temp_factory, health_checker=self.health,
        )

    def request(self, **changes):
        request = IsolatedRuntimeRequest(
            image=IMAGE, argv=("python", "-I", "-B", "/skill/scripts/search.py"),
            skill_root=self.skill_root, input_json=b'{"query":"bearing"}',
            timeout_seconds=1, max_output_bytes=1024, network_policy="public_web_v1",
            egress_network=PRIVATE, egress_proxy_url=PROXY,
        )
        return replace(request, **changes)

    def assert_cleaned(self):
        self.assertTrue(all(not path.exists() for path in self.temp_paths))

    async def test_runtime_creates_one_restricted_container_and_removes_it(self):
        def run(**kwargs):
            sources = kwargs["volumes"]
            self.input_path = next(Path(p) for p, mount in sources.items() if mount["bind"] == "/run/input.json")
            self.assertEqual(json.loads(self.input_path.read_bytes()), {"query": "bearing"})
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(self.input_path.stat().st_mode), 0o444)
                self.assertEqual(stat.S_IMODE(self.input_path.parent.stat().st_mode), 0o700)
            return self.container

        self.client.containers.run.side_effect = run
        result = await self.make_runtime().run(self.request())
        self.assertEqual(result.cleanup_status, "succeeded")
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stdout, b'{"results":[],"warnings":[]}')
        self.client.containers.run.assert_called_once()
        kwargs = self.client.containers.run.call_args.kwargs
        self.assertEqual(kwargs["image"], IMAGE)
        self.assertEqual(kwargs["command"], ["python", "-I", "-B", "/skill/scripts/search.py"])
        self.assertEqual(kwargs["entrypoint"], [])
        self.assertEqual(kwargs["user"], "65532:65532")
        self.assertIs(kwargs["read_only"], True)
        self.assertEqual(kwargs["cap_drop"], ["ALL"])
        self.assertEqual(kwargs["security_opt"], ["no-new-privileges:true"])
        self.assertEqual(kwargs["pids_limit"], 64)
        self.assertEqual(kwargs["mem_limit"], "256m")
        self.assertEqual(kwargs["nano_cpus"], 500_000_000)
        self.assertEqual(kwargs["network"], PRIVATE)
        self.assertEqual(kwargs["working_dir"], "/tmp")
        self.assertEqual(kwargs["environment"], {"HTTP_PROXY": PROXY, "HTTPS_PROXY": PROXY, "NO_PROXY": ""})
        self.assertEqual(kwargs["tmpfs"], {"/tmp": "rw,noexec,nosuid,nodev,size=16m"})
        self.assertTrue(kwargs["detach"])
        self.assertRegex(kwargs["name"], r"^erp-local-skill-[0-9a-f]{32}$")
        self.assertEqual(kwargs["volumes"], {
            str(self.skill_root): {"bind": "/skill", "mode": "ro"},
            str(self.input_path): {"bind": "/run/input.json", "mode": "ro"},
        })
        self.container.wait.assert_called_once_with(timeout=1)
        self.container.remove.assert_called_once_with(force=True)
        self.assertFalse(self.input_path.exists())
        self.assert_cleaned()

    async def test_cleanup_failure_preserves_completed_result_without_reporting_success(self):
        from src.agent.skills.local_executor import RuntimeCleanupError
        self.container.remove.side_effect = RuntimeError("private failure")
        with self.assertRaises(RuntimeCleanupError) as raised:
            await self.make_runtime().run(self.request())
        self.assertEqual(raised.exception.result.exit_code, 0)
        self.assertEqual(raised.exception.result.cleanup_status, "failed")
        self.assertNotIn("private", str(raised.exception))

    async def test_adapter_request_mounts_only_read_only_server_adapter(self):
        adapter_root = self.root / "adapters" / "approved" / "v1"
        adapter_root.mkdir(parents=True)
        (adapter_root / "entry.py").write_text("print('{}')\n", encoding="utf-8")
        runtime = self.make_runtime()
        runtime._adapter_root = (self.root / "adapters").resolve()

        result = await runtime.run(self.request(
            argv=("python", "-I", "-B", "/adapter/entry.py"), adapter_root=adapter_root,
        ))

        self.assertEqual(result.exit_code, 0)
        volumes = self.client.containers.run.call_args.kwargs["volumes"]
        self.assertEqual(volumes[str(adapter_root)], {"bind": "/adapter", "mode": "ro"})
        self.assertEqual(volumes[str(self.skill_root)], {"bind": "/skill", "mode": "ro"})
        self.assertEqual(len(volumes), 3)

    async def test_runtime_labels_transient_container_for_its_topology(self):
        self.config = replace(
            self.config,
            topology_project="erp-agent",
            topology_id="local-dev",
        )

        await self.make_runtime().run(self.request())

        labels = self.client.containers.run.call_args.kwargs["labels"]
        self.assertEqual(labels["erp.local-skill.managed"], "true")
        self.assertEqual(labels["erp.local-skill.project"], "erp-agent")
        self.assertEqual(labels["erp.local-skill.topology"], "local-dev")
        self.assertEqual(labels["erp.local-skill.kind"], "transient-skill")
        self.assertRegex(labels["erp.local-skill.created-at"], r"^\d{10}$")

    async def test_health_clients_are_closed_for_success_failure_and_exception(self):
        for health in (RuntimeHealth(True), RuntimeHealth(False, "network_policy_unavailable"), RuntimeError("private")):
            with self.subTest(health=health):
                self.client.close.reset_mock()
                self.health.side_effect = health if isinstance(health, Exception) else None
                self.health.return_value = health
                await self.make_runtime().check_health()
                self.client.close.assert_called_once_with()

    async def test_run_owns_and_closes_a_fresh_client_after_health(self):
        health_client = SimpleNamespace(close=Mock())
        self.client_factory.side_effect = [health_client, self.client]
        result = await self.make_runtime().run(self.request())
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(self.client_factory.call_count, 2)
        health_client.close.assert_called_once_with()
        self.client.close.assert_called_once_with()

    async def test_failed_run_and_temp_setup_still_close_owned_clients(self):
        for failure in ("container", "temp"):
            with self.subTest(failure=failure):
                health_client = SimpleNamespace(close=Mock())
                run_client = SimpleNamespace(containers=self.client.containers, close=Mock())
                self.client_factory.side_effect = [health_client, run_client]
                runtime = self.make_runtime()
                self.client.containers.run.side_effect = None
                if failure == "container":
                    self.client.containers.run.side_effect = RuntimeError("private container error")
                else:
                    runtime._temp_dir_factory = Mock(side_effect=OSError("private path"))
                with self.assertRaisesRegex(RuntimeError, "^isolated_runtime_unavailable$"):
                    await runtime.run(self.request())
                health_client.close.assert_called_once_with()
                run_client.close.assert_called_once_with()
                self.assert_cleaned()

    async def test_runtime_never_reuses_closed_clients_across_concurrent_calls(self):
        clients = [SimpleNamespace(close=Mock()) for _ in range(4)]
        self.client_factory.side_effect = clients
        runtime = self.make_runtime()
        await asyncio.gather(*(runtime.check_health() for _ in clients))
        self.assertEqual(self.client_factory.call_count, 4)
        for client in clients:
            client.close.assert_called_once_with()

    async def test_close_failure_is_private_and_health_fails_closed(self):
        self.client.close.side_effect = RuntimeError("private pool details")
        health = await self.make_runtime().check_health()
        self.assertFalse(health.available)
        self.assertEqual(health.error_code, "sandbox_unavailable")

    async def test_private_input_is_readable_to_unmapped_container_uid(self):
        from unittest.mock import patch
        modes = []
        real_chmod = os.chmod

        def chmod(path, mode):
            if Path(path).name == "input.json":
                modes.append(mode)
            return real_chmod(path, mode)

        with patch("src.agent.skills.docker_runtime.os.chmod", side_effect=chmod):
            await self.make_runtime().run(self.request())
        # Only this read-only file is mounted. Its private parent stays on the
        # host, so other host accounts cannot traverse to its readable inode.
        self.assertIn(0o444, modes)
        kwargs = self.client.containers.run.call_args.kwargs
        self.assertEqual(len(kwargs["volumes"]), 2)
        self.assertEqual(kwargs["user"], "65532:65532")

    async def test_cleanup_joins_stream_threads_before_returning(self):
        started = threading.Event()
        closed = threading.Event()
        exited = threading.Event()

        class SlowClosingStream(LogStream):
            def __next__(self):
                started.set()
                closed.wait(1)
                threading.Event().wait(0.1)
                exited.set()
                raise StopIteration

            def close(self):
                super().close()
                closed.set()

        self.container.stdout = SlowClosingStream([])

        def wait(timeout):
            self.assertTrue(started.wait(timeout))
            raise ReadTimeout()

        self.container.wait.side_effect = wait
        result = await self.make_runtime().run(self.request())
        self.assertTrue(result.timed_out)
        self.assertTrue(exited.is_set(), "cleanup returned while the SDK stream thread was still running")
        self.assertFalse(any(thread.name.startswith("skill-log") for thread in threading.enumerate()))

    async def test_uncooperative_reader_is_daemon_owned_and_quarantines_runtime(self):
        from unittest.mock import patch
        started = threading.Event()
        release = threading.Event()
        worker_threads = []

        class StuckStream(LogStream):
            def __next__(self):
                worker_threads.append(threading.current_thread())
                started.set()
                release.wait(2)
                raise StopIteration

        self.container.stdout = StuckStream([])

        def wait(timeout):
            self.assertTrue(started.wait(timeout))
            raise ReadTimeout()

        self.container.wait.side_effect = wait
        runtime = self.make_runtime()
        try:
            with patch("src.agent.skills.docker_runtime._STREAM_JOIN_SECONDS", 0.05, create=True):
                with self.assertRaisesRegex(RuntimeError, "^isolated_runtime_unavailable$"):
                    await asyncio.wait_for(runtime.run(self.request()), timeout=1)
            self.assertTrue(worker_threads[0].daemon)
            calls = self.client_factory.call_count
            self.assertFalse((await runtime.check_health()).available)
            self.assertEqual(runtime.supported_network_policies, set())
            self.assertEqual(self.client_factory.call_count, calls)
        finally:
            release.set()
            for thread in worker_threads:
                await asyncio.to_thread(thread.join, 1)
        self.assert_cleaned()

    async def test_timeout_kills_and_removes_container_and_input(self):
        self.container.wait.side_effect = ReadTimeout("private host container-id")
        result = await self.make_runtime().run(self.request())
        self.assertTrue(result.timed_out)
        self.assertEqual(result.stderr, b"")
        self.container.kill.assert_called_once_with()
        self.container.remove.assert_called_once_with(force=True)
        self.assert_cleaned()

    async def test_windows_named_pipe_wrapped_read_timeout_is_timeout(self):
        from requests.exceptions import ConnectionError
        from urllib3.exceptions import ReadTimeoutError
        self.container.wait.side_effect = ConnectionError(ReadTimeoutError(None, None, "read timed out"))
        result = await self.make_runtime().run(self.request())
        self.assertTrue(result.timed_out)
        self.container.kill.assert_called_once_with()
        self.assert_cleaned()

    async def test_log_cap_stops_reading_and_kills_while_container_is_running(self):
        for stream_name in ("stdout", "stderr"):
            with self.subTest(stream=stream_name):
                self.container = FakeContainer()
                self.client.containers.run.return_value = self.container
                stream = LogStream([b"x" * 1024, b"y", AssertionError("must not drain oversized output")])
                setattr(self.container, stream_name, stream)

                def wait(timeout):
                    if not self.container.killed.wait(timeout):
                        raise AssertionError("log overflow must terminate before wait completes")
                    return {"StatusCode": 137}

                self.container.wait.side_effect = wait
                result = await self.make_runtime().run(self.request())
                self.assertTrue(result.output_limit_exceeded)
                self.assertLessEqual(len(result.stdout), 1024)
                self.assertLessEqual(len(result.stderr), 1024)
                self.assertEqual(stream.reads, 2)
                self.assertTrue(stream.closed)
                self.container.kill.assert_called_once_with()
                self.container.remove.assert_called_once_with(force=True)
                self.assert_cleaned()

    async def test_sdk_errors_are_sanitized_and_always_clean_up(self):
        for operation in ("run", "wait", "stdout", "remove"):
            with self.subTest(operation=operation):
                self.container = FakeContainer()
                self.client.containers.run.reset_mock(side_effect=True)
                self.client.containers.run.return_value = self.container
                self.client.containers.get.return_value = self.container
                error = RuntimeError("secret-host-path container-id stderr")
                if operation == "run":
                    self.client.containers.run.side_effect = error
                elif operation == "stdout":
                    self.container.stdout = LogStream([error])
                else:
                    getattr(self.container, operation).side_effect = error
                with self.assertRaisesRegex(RuntimeError, "^isolated_runtime_unavailable$"):
                    await self.make_runtime().run(self.request())
                self.container.remove.assert_called_once_with(force=True)
                self.assert_cleaned()

    async def test_unhealthy_runtime_never_creates_skill_container_or_temp_input(self):
        for code in ("sandbox_unavailable", "network_policy_unavailable"):
            with self.subTest(code=code):
                self.health.return_value = RuntimeHealth(False, code)
                runtime = self.make_runtime()
                self.assertEqual(runtime.supported_network_policies, set())
                health = await runtime.check_health()
                self.assertEqual(health.error_code, code)
                self.assertEqual(runtime.supported_network_policies, set())
                with self.assertRaisesRegex(RuntimeError, "^isolated_runtime_unavailable$"):
                    await runtime.run(self.request())
                self.client.containers.run.assert_not_called()
                self.assertEqual(self.temp_paths, [])

    async def test_health_success_advertises_only_public_web_policy(self):
        runtime = self.make_runtime()
        self.assertEqual(runtime.supported_network_policies, set())
        self.assertTrue((await runtime.check_health()).available)
        self.assertEqual(runtime.supported_network_policies, {"public_web_v1"})
        self.health.assert_called_once_with(self.config)

    async def test_request_cannot_override_deployment_network_proxy_or_image(self):
        for changes in (
            {"image": "python:latest"}, {"egress_network": "erp-skill-uplink"},
            {"egress_proxy_url": "http://other-proxy:3128"}, {"network_policy": "unrestricted"},
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(RuntimeError, "^isolated_runtime_unavailable$"):
                await self.make_runtime().run(self.request(**changes))
        self.client.containers.run.assert_not_called()
        self.assertEqual(self.temp_paths, [])

    async def test_client_factory_failure_does_not_expose_sdk_error(self):
        self.client_factory.side_effect = RuntimeError("private host path")
        runtime = self.make_runtime()
        health = await runtime.check_health()
        self.assertFalse(health.available)
        self.assertEqual(health.error_code, "sandbox_unavailable")
        self.client.containers.run.assert_not_called()

    async def test_log_read_timeout_closes_streams_and_cleans_up(self):
        self.container.stderr = LogStream([ReadTimeout("private host")])
        result = await self.make_runtime().run(self.request())
        self.assertTrue(result.timed_out)
        self.container.kill.assert_called_once_with()
        self.container.remove.assert_called_once_with(force=True)
        self.assertTrue(self.container.stdout.closed)
        self.assertTrue(self.container.stderr.closed)
        self.assert_cleaned()

    async def test_stdout_overflow_closes_blocked_stderr_without_waiting_for_deadline(self):
        ready = threading.Event()
        closed = threading.Event()

        class BlockingStream(LogStream):
            def __next__(self):
                ready.set()
                if not closed.wait(2):
                    raise AssertionError("overflow must close the other stream immediately")
                raise StopIteration

            def close(self):
                super().close()
                closed.set()

        def chunks():
            self.assertTrue(ready.wait(1))
            yield b"x" * 1025

        self.container.stdout = LogStream(chunks())
        self.container.stderr = BlockingStream([])
        self.container.wait.side_effect = lambda timeout: (
            self.container.killed.wait(timeout) and {"StatusCode": 137}
        )
        result = await self.make_runtime().run(self.request())
        self.assertTrue(result.output_limit_exceeded)
        self.assertFalse(result.timed_out)
        self.assertTrue(closed.is_set())
        self.assert_cleaned()

    async def test_cancelled_call_does_not_orphan_container_or_input(self):
        started = threading.Event()
        finish = threading.Event()

        def wait(timeout):
            started.set()
            finish.wait(timeout)
            return {"StatusCode": 0}

        self.container.wait.side_effect = wait
        task = asyncio.create_task(self.make_runtime().run(self.request()))
        self.assertTrue(await asyncio.to_thread(started.wait, 1))
        task.cancel()
        finish.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.container.remove.assert_called_once_with(force=True)
        self.assert_cleaned()

    async def test_log_size_exactly_at_cap_does_not_kill_container(self):
        self.container.stdout = LogStream([b"x" * 1024])
        result = await self.make_runtime().run(self.request())
        self.assertEqual(result.stdout, b"x" * 1024)
        self.assertFalse(result.output_limit_exceeded)
        self.container.kill.assert_not_called()
        self.assert_cleaned()

    @unittest.skipUnless(os.name == "nt", "Windows ACL check")
    async def test_windows_temp_directory_has_protected_owner_only_acl(self):
        descriptors = []

        def run(**kwargs):
            input_path = next(Path(p) for p, mount in kwargs["volumes"].items() if mount["bind"] == "/run/input.json")
            # Read the actual ACL independently through the Windows shell.
            command = '$ErrorActionPreference = "Stop"; $acl = Get-Acl -LiteralPath $env:SKILL_TEST_ACL_PATH; $acl.Sddl'
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", command],
                capture_output=True, text=True, check=True,
                env={**{k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"},
                     "SKILL_TEST_ACL_PATH": str(input_path.parent)},
            )
            descriptors.append(result.stdout)
            return self.container

        self.client.containers.run.side_effect = run
        result = await self.make_runtime().run(self.request())
        self.assertEqual(result.exit_code, 0)
        self.assertIn("D:P", descriptors[0])
        self.assertIn(";;;OW)", descriptors[0])
        self.assertEqual(descriptors[0].count("(A;"), 1)
        self.assert_cleaned()
