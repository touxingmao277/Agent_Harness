"""Opt-in acceptance for the deployment-provided Docker Skill runtime."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch
from uuid import uuid4

from src.agent.config import LocalSkillRuntimeConfig
from src.agent.skills.contracts import SkillRecord, SkillStatus
from src.agent.skills.docker_runtime import DockerIsolatedSkillRuntime, _private_temp_root
from src.agent.skills.execution_contracts import (
    LocalWebSearchRequest,
    parse_execution_manifest,
)
from src.agent.skills.local_executor import (
    LocalSkillExecutor,
    LocalSkillRuntimeSettings,
    _hash_directory,
    _is_digest_pinned_image,
)
from src.agent.skills.runtime_health import LocalSkillRuntimeHealth, RuntimeHealth
from src.agent.web.fetch_policy import FetchPolicy


_E2E_GATE_REASON = (
    "requires LOCAL_SKILL_DOCKER_E2E=true, Linux Docker, and preloaded "
    "digest-pinned runtime/proxy images"
)
_FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "local_skill_runtime"
_SKILL_ROOT = _FIXTURE_ROOT / "search_skill"
_PROXY_CLIENT = _FIXTURE_ROOT / "proxy_client.py"


def _import_docker():
    import docker

    return docker


def _load_e2e_prerequisites(environ, docker_loader=_import_docker):
    if environ.get("LOCAL_SKILL_DOCKER_E2E") != "true":
        raise unittest.SkipTest(_E2E_GATE_REASON)
    runtime_image = environ.get("LOCAL_SKILL_RUNTIME_IMAGE", "").strip()
    proxy_image = environ.get("LOCAL_SKILL_EGRESS_PROXY_IMAGE", "").strip()
    if not _is_digest_pinned_image(runtime_image) or not _is_digest_pinned_image(proxy_image):
        raise unittest.SkipTest(
            "requires LOCAL_SKILL_RUNTIME_IMAGE and LOCAL_SKILL_EGRESS_PROXY_IMAGE "
            "as digest-pinned, preloaded image references"
        )

    try:
        docker = docker_loader()
    except ImportError:
        raise unittest.SkipTest("requires the Docker SDK Python package") from None
    client = None
    try:
        client = docker.from_env(timeout=10)
        if not client.ping():
            raise RuntimeError("Docker ping returned false")
        if client.info().get("OSType") != "linux":
            raise unittest.SkipTest("requires Docker in Linux container mode")
        try:
            client.images.get(runtime_image)
        except Exception:
            raise unittest.SkipTest(
                "requires preloaded LOCAL_SKILL_RUNTIME_IMAGE"
            ) from None
        try:
            client.images.get(proxy_image)
        except Exception:
            raise unittest.SkipTest(
                "requires preloaded LOCAL_SKILL_EGRESS_PROXY_IMAGE"
            ) from None
    except unittest.SkipTest:
        if client is not None:
            client.close()
        raise
    except Exception:
        if client is not None:
            client.close()
        raise unittest.SkipTest(
            "requires reachable Linux Docker with both digest-pinned images preloaded"
        ) from None
    return docker, client, runtime_image, proxy_image


def _prove_uplink_route_isolation(
    *, run_probe, endpoint_ip: str, endpoint_port: int,
    uplink_network: str, private_network: str,
) -> None:
    payload = {
        "action": "http_probe",
        "address": endpoint_ip,
        "port": endpoint_port,
        "path": "/healthz",
        "host": "skill-egress-proxy:3128",
    }
    control = run_probe(payload, uplink_network)
    if control != {"connected": True, "status": 200}:
        raise AssertionError("control endpoint was not reachable on the uplink")
    private = run_probe(payload, private_network)
    if private != {"connected": False, "status": None}:
        raise AssertionError("private Skill network reached the controlled uplink endpoint")


class TestLocalSkillDockerE2EContracts(unittest.TestCase):
    def test_enabled_gate_missing_images_stops_before_docker_loading(self) -> None:
        docker_loader = Mock(side_effect=AssertionError("Docker must not be loaded"))
        with patch.dict(
            os.environ,
            {"LOCAL_SKILL_DOCKER_E2E": "true"},
            clear=True,
        ), self.assertRaisesRegex(
            unittest.SkipTest,
            "requires LOCAL_SKILL_RUNTIME_IMAGE and LOCAL_SKILL_EGRESS_PROXY_IMAGE",
        ):
            _load_e2e_prerequisites(os.environ, docker_loader)

        docker_loader.assert_not_called()

    def test_enabled_gate_missing_preloaded_image_names_exact_prerequisite(self) -> None:
        runtime_image = f"runtime@sha256:{'a' * 64}"
        proxy_image = f"proxy@sha256:{'b' * 64}"
        client = Mock()
        client.ping.return_value = True
        client.info.return_value = {"OSType": "linux"}
        client.images.get.side_effect = [object(), LookupError("proxy image absent")]
        docker = Mock()
        docker.from_env.return_value = client

        with patch.dict(
            os.environ,
            {
                "LOCAL_SKILL_DOCKER_E2E": "true",
                "LOCAL_SKILL_RUNTIME_IMAGE": runtime_image,
                "LOCAL_SKILL_EGRESS_PROXY_IMAGE": proxy_image,
            },
            clear=True,
        ), self.assertRaisesRegex(
            unittest.SkipTest,
            "requires preloaded LOCAL_SKILL_EGRESS_PROXY_IMAGE",
        ):
            _load_e2e_prerequisites(os.environ, lambda: docker)

        self.assertEqual(client.images.get.call_args_list, [
            call(runtime_image),
            call(proxy_image),
        ])
        self.assertEqual(client.networks.mock_calls, [])
        self.assertEqual(client.containers.mock_calls, [])
        client.close.assert_called_once_with()

    def test_enabled_gate_missing_docker_sdk_skips_before_client_side_effects(self) -> None:
        runtime_image = f"runtime@sha256:{'a' * 64}"
        proxy_image = f"proxy@sha256:{'b' * 64}"
        docker_loader = Mock(side_effect=ImportError("No module named docker"))

        with patch.dict(
            os.environ,
            {
                "LOCAL_SKILL_DOCKER_E2E": "true",
                "LOCAL_SKILL_RUNTIME_IMAGE": runtime_image,
                "LOCAL_SKILL_EGRESS_PROXY_IMAGE": proxy_image,
            },
            clear=True,
        ), self.assertRaisesRegex(
            unittest.SkipTest,
            "requires the Docker SDK",
        ):
            _load_e2e_prerequisites(os.environ, docker_loader)

        docker_loader.assert_called_once_with()

    def test_direct_bypass_uses_one_numeric_endpoint_with_reachable_control(self) -> None:
        calls = []

        def run_probe(payload, network):
            calls.append((payload, network))
            if network == "uplink-e2e":
                return {"connected": True, "status": 200}
            return {"connected": False, "status": None}

        _prove_uplink_route_isolation(
            run_probe=run_probe,
            endpoint_ip="172.31.0.8",
            endpoint_port=3128,
            uplink_network="uplink-e2e",
            private_network="private-e2e",
        )

        self.assertEqual([network for _, network in calls], ["uplink-e2e", "private-e2e"])
        self.assertEqual(calls[0][0], calls[1][0])
        self.assertEqual(calls[0][0]["address"], "172.31.0.8")
        self.assertNotIn("host.docker.internal", json.dumps(calls))

    def test_direct_bypass_cannot_pass_when_control_endpoint_is_unreachable(self) -> None:
        with self.assertRaisesRegex(AssertionError, "control endpoint was not reachable"):
            _prove_uplink_route_isolation(
                run_probe=lambda _payload, _network: {"connected": False, "status": None},
                endpoint_ip="172.31.0.8",
                endpoint_port=3128,
                uplink_network="uplink-e2e",
                private_network="private-e2e",
            )

    def test_health_client_exposes_random_e2e_proxy_as_deployment_name(self) -> None:
        private_network = Mock()
        private_network.attrs = {
            "Containers": {"container-id": {"Name": "erp-skill-proxy-e2e-random"}}
        }
        delegate = Mock()
        delegate.networks.get.return_value = private_network

        health_client = _HealthClient(
            delegate,
            "erp-skill-proxy-e2e-random",
            set(),
        )

        exposed_network = health_client.networks.get("erp-skill-private-e2e-random")

        self.assertEqual(
            exposed_network.attrs["Containers"]["container-id"]["Name"],
            "skill-egress-proxy",
        )
        self.assertEqual(
            private_network.attrs["Containers"]["container-id"]["Name"],
            "erp-skill-proxy-e2e-random",
        )


class _AliasedContainers:
    """Expose the random proxy under the deployment health-check name."""

    def __init__(self, delegate, proxy_name: str, owned_names: set[str]) -> None:
        self._delegate = delegate
        self._proxy_name = proxy_name
        self._owned_names = owned_names

    def get(self, name: str):
        return self._delegate.get(self._proxy_name if name == "skill-egress-proxy" else name)

    def create(self, **kwargs):
        name = kwargs.get("name")
        if isinstance(name, str):
            self._owned_names.add(name)
        return self._delegate.create(**kwargs)

    def __getattr__(self, name: str):
        return getattr(self._delegate, name)


class _AliasedNetwork:
    """Present the temporary E2E proxy as the fixed deployment peer name."""

    def __init__(self, delegate, proxy_name: str) -> None:
        self._delegate = delegate
        self._proxy_name = proxy_name

    @property
    def attrs(self):
        attrs = dict(self._delegate.attrs)
        containers = attrs.get("Containers")
        if not isinstance(containers, dict):
            return attrs
        exposed_containers = {}
        for container_id, details in containers.items():
            if not isinstance(details, dict):
                exposed_containers[container_id] = details
                continue
            exposed = dict(details)
            if exposed.get("Name") == self._proxy_name:
                exposed["Name"] = "skill-egress-proxy"
            exposed_containers[container_id] = exposed
        attrs["Containers"] = exposed_containers
        return attrs

    def __getattr__(self, name: str):
        return getattr(self._delegate, name)


class _AliasedNetworks:
    def __init__(self, delegate, proxy_name: str) -> None:
        self._delegate = delegate
        self._proxy_name = proxy_name

    def get(self, name: str):
        return _AliasedNetwork(self._delegate.get(name), self._proxy_name)

    def __getattr__(self, name: str):
        return getattr(self._delegate, name)


class _HealthClient:
    def __init__(self, delegate, proxy_name: str, owned_names: set[str]) -> None:
        self._delegate = delegate
        self.containers = _AliasedContainers(delegate.containers, proxy_name, owned_names)
        self.images = delegate.images
        self.networks = _AliasedNetworks(delegate.networks, proxy_name)

    def ping(self):
        return self._delegate.ping()


class _RecordingContainers:
    def __init__(self, delegate, calls: list[dict], owned_names: set[str]) -> None:
        self._delegate = delegate
        self._calls = calls
        self._owned_names = owned_names

    def run(self, **kwargs):
        self._calls.append(kwargs)
        name = kwargs.get("name")
        if isinstance(name, str):
            self._owned_names.add(name)
        return self._delegate.run(**kwargs)

    def __getattr__(self, name: str):
        return getattr(self._delegate, name)


class _RecordingClient:
    def __init__(self, delegate, calls: list[dict], owned_names: set[str]) -> None:
        self._delegate = delegate
        self.containers = _RecordingContainers(delegate.containers, calls, owned_names)

    def close(self):
        self._delegate.close()

    def __getattr__(self, name: str):
        return getattr(self._delegate, name)


@unittest.skipUnless(os.getenv("LOCAL_SKILL_DOCKER_E2E") == "true", _E2E_GATE_REASON)
class TestLocalSkillDockerE2E(unittest.IsolatedAsyncioTestCase):
    """Exercise real Docker only after an operator explicitly opts in."""

    def setUp(self) -> None:
        self._docker = None
        self._client = None
        self._owned_containers: set[str] = set()
        self._owned_networks: set[str] = set()
        self._temp_paths: list[Path] = []
        self._runtime_calls: list[dict] = []
        self._suffix = uuid4().hex[:12]
        self._private_name = f"erp-skill-private-e2e-{self._suffix}"
        self._uplink_name = f"erp-skill-uplink-e2e-{self._suffix}"
        self._proxy_name = f"erp-skill-proxy-e2e-{self._suffix}"
        self._proxy = None
        self._private = None
        self._uplink = None
        self._proxy_uplink_ip = ""

        (
            self._docker,
            self._client,
            self._runtime_image,
            self._proxy_image,
        ) = _load_e2e_prerequisites(os.environ)
        self.addAsyncCleanup(self._cleanup_owned_resources)

    async def test_proxy_path_restrictions_isolation_and_cleanup(self) -> None:
        await asyncio.to_thread(self._create_topology)
        health = await asyncio.to_thread(self._wait_for_runtime_health)
        if not health.available:
            self.skipTest("requires a healthy private-network public_web_v1 egress proxy")

        from src.agent.audit_contracts import OperationContext
        context = OperationContext.create("docker-e2e", None)

        class Writer:
            def __init__(self): self.events = []
            def submit(self, event): self.events.append(event); return True

        writer = Writer()
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            result = await self._run_fixture_skill(health, context)
        self.assertEqual(result.status, "succeeded")
        self.assertIsNone(result.error_code)
        self.assertIsNotNone(result.output)
        self.assertEqual(len(result.output.results), 1)
        self.assertEqual(result.output.results[0].url, "https://example.com/")
        self.assertEqual(result.execution_status, "succeeded")
        self.assertEqual(result.cleanup_status, "succeeded")
        self.assertTrue(writer.events)
        self.assertEqual({event.operation_id for event in writer.events}, {context.operation_id})
        self.assertEqual([event.event_type for event in writer.events][-4:], ["container_started", "container_finished", "cleanup_started", "cleanup_succeeded"])
        verified_source = await asyncio.to_thread(
            FetchPolicy().validate_url, result.output.results[0].url
        )
        self.assertEqual(verified_source.hostname, "example.com")
        self.assertTrue(verified_source.resolved_ips)

        await asyncio.to_thread(self._assert_runtime_request_is_private)
        restricted = await asyncio.to_thread(
            self._run_probe,
            {
                "action": "proxy_requests",
                "requests": [
                    "CONNECT localhost:443 HTTP/1.1\r\nHost: localhost:443\r\n\r\n",
                    "CONNECT 127.0.0.1:443 HTTP/1.1\r\nHost: 127.0.0.1:443\r\n\r\n",
                    "CONNECT 169.254.169.254:443 HTTP/1.1\r\nHost: 169.254.169.254:443\r\n\r\n",
                    "CONNECT service.local:443 HTTP/1.1\r\nHost: service.local:443\r\n\r\n",
                    "CONNECT example.com:22 HTTP/1.1\r\nHost: example.com:22\r\n\r\n",
                ],
            },
        )
        self.assertEqual(restricted["statuses"], [403, 403, 403, 403, 403])

        await asyncio.to_thread(
            _prove_uplink_route_isolation,
            run_probe=self._run_route_probe,
            endpoint_ip=self._proxy_uplink_ip,
            endpoint_port=3128,
            uplink_network=self._uplink_name,
            private_network=self._private_name,
        )
        isolation = await asyncio.to_thread(
            self._run_probe,
            {
                "action": "isolation",
                "paths": ["/workspace/.env", "/var/run/docker.sock"],
            },
        )
        self.assertEqual(
            isolation["readable_paths"],
            {"/workspace/.env": False, "/var/run/docker.sock": False},
        )
        self.assertNotIn("sources", isolation)

    def _create_topology(self) -> None:
        labels = {"erp.local-skill-e2e": self._suffix}
        self._owned_networks.add(self._uplink_name)
        self._uplink = self._client.networks.create(
            self._uplink_name, driver="bridge", internal=False, labels=labels
        )
        self._owned_networks.add(self._private_name)
        self._private = self._client.networks.create(
            self._private_name, driver="bridge", internal=True, labels=labels
        )
        self._owned_containers.add(self._proxy_name)
        self._proxy = self._client.containers.run(
            image=self._proxy_image,
            name=self._proxy_name,
            detach=True,
            network=self._uplink_name,
            read_only=True,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            pids_limit=64,
            mem_limit="256m",
            nano_cpus=500_000_000,
            tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
            labels=labels,
        )
        self._private.connect(self._proxy, aliases=["skill-egress-proxy"])

        self._private.reload()
        self._uplink.reload()
        self._proxy.reload()
        self.assertIs(self._private.attrs.get("Internal"), True)
        self.assertIs(self._uplink.attrs.get("Internal"), False)
        self.assertEqual(
            set(self._proxy.attrs.get("NetworkSettings", {}).get("Networks", {})),
            {self._private_name, self._uplink_name},
        )
        self._proxy_uplink_ip = self._proxy.attrs["NetworkSettings"]["Networks"][
            self._uplink_name
        ]["IPAddress"]
        self.assertTrue(self._proxy_uplink_ip)
        ports = self._proxy.attrs.get("NetworkSettings", {}).get("Ports") or {}
        self.assertTrue(all(bindings is None for bindings in ports.values()))

    def _wait_for_runtime_health(self) -> RuntimeHealth:
        client = _HealthClient(self._client, self._proxy_name, self._owned_containers)
        checker = LocalSkillRuntimeHealth(client)
        config = self._runtime_config()
        health = RuntimeHealth(False, "network_policy_unavailable")
        for _ in range(10):
            health = checker.check(config)
            if health.available:
                return health
            time.sleep(0.2)
        return health

    def _runtime_config(self) -> LocalSkillRuntimeConfig:
        return LocalSkillRuntimeConfig(
            runtime="docker",
            image=self._runtime_image,
            egress_proxy_image=self._proxy_image,
            egress_network=self._private_name,
            egress_uplink_network=self._uplink_name,
            egress_proxy_url="http://skill-egress-proxy:3128",
            proxy_health_url="http://skill-egress-proxy:3128/healthz",
        )

    async def _run_fixture_skill(self, health: RuntimeHealth, audit_context=None):
        manifest = parse_execution_manifest((_SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8"))
        record = SkillRecord(
            skill_id="search-skill-e2e",
            version="1.0.0",
            source_url="https://example.test/search-skill-e2e.zip",
            content_hash=_hash_directory(_SKILL_ROOT),
            status=SkillStatus.ACTIVE,
            storage_path=str(_SKILL_ROOT / "SKILL.md"),
            execution_manifest=manifest.model_dump(mode="json"),
            execution_ready=True,
        )

        def client_factory():
            raw = self._docker.from_env(timeout=10)
            return _RecordingClient(raw, self._runtime_calls, self._owned_containers)

        def temp_dir_factory():
            directory = tempfile.TemporaryDirectory(prefix=f"erp-skill-input-e2e-{self._suffix}-")
            self._temp_paths.append(Path(directory.name))
            return directory

        runtime = DockerIsolatedSkillRuntime(
            config=self._runtime_config(),
            client_factory=client_factory,
            temp_dir_factory=temp_dir_factory,
            health_checker=lambda _config: health,
        )
        executor = LocalSkillExecutor(
            settings=LocalSkillRuntimeSettings(
                enabled=True,
                image=self._runtime_image,
                timeout_seconds=30,
                max_output_bytes=200_000,
                egress_network=self._private_name,
                egress_proxy_url="http://skill-egress-proxy:3128",
            ),
            runtime=runtime,
            active_root=_FIXTURE_ROOT,
        )
        result = await executor.run(
            record=record,
            execution_manifest=manifest,
            input_data=LocalWebSearchRequest(query="isolated fixture"),
            audit_context=audit_context,
        )
        self.assertTrue(all(not path.exists() for path in self._temp_paths))
        return result

    def _assert_runtime_request_is_private(self) -> None:
        self.assertEqual(len(self._runtime_calls), 1)
        request = self._runtime_calls[0]
        self.assertEqual(request["network"], self._private_name)
        self.assertNotEqual(request["network"], self._uplink_name)
        self.assertEqual(
            request["environment"],
            {
                "HTTP_PROXY": "http://skill-egress-proxy:3128",
                "HTTPS_PROXY": "http://skill-egress-proxy:3128",
                "NO_PROXY": "",
            },
        )
        mounts = request["volumes"]
        self.assertEqual(
            {mount["bind"] for mount in mounts.values()},
            {"/skill", "/run/input.json"},
        )
        self.assertNotIn("/workspace", {mount["bind"] for mount in mounts.values()})
        self.assertNotIn("/var/run/docker.sock", mounts)
        input_sources = [
            Path(source) for source, mount in mounts.items() if mount["bind"] == "/run/input.json"
        ]
        self.assertEqual(len(input_sources), 1)
        self.assertFalse(input_sources[0].exists())

    def _run_route_probe(self, payload: dict, network: str) -> dict:
        if network in {self._uplink_name, self._private_name}:
            return self._run_probe(payload, network=network)
        raise AssertionError("unexpected route-probe network")

    def _run_probe(self, payload: dict, network: str | None = None) -> dict:
        directory = tempfile.TemporaryDirectory(prefix=f"erp-skill-probe-e2e-{self._suffix}-")
        root = Path(directory.name)
        self._temp_paths.append(root)
        _private_temp_root(root)
        input_path = root / "input.json"
        input_path.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        os.chmod(input_path, 0o444)
        name = f"erp-skill-probe-e2e-{self._suffix}-{uuid4().hex[:8]}"
        self._owned_containers.add(name)
        container = None
        try:
            container = self._client.containers.create(
                image=self._runtime_image,
                command=["python", "-I", "-B", "/probe/proxy_client.py"],
                entrypoint=[],
                name=name,
                network=network or self._private_name,
                user="65532:65532",
                read_only=True,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                pids_limit=64,
                mem_limit="256m",
                nano_cpus=500_000_000,
                working_dir="/tmp",
                environment={"HTTP_PROXY": "", "HTTPS_PROXY": "", "NO_PROXY": ""},
                tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
                volumes={
                    str(_PROXY_CLIENT): {"bind": "/probe/proxy_client.py", "mode": "ro"},
                    str(input_path): {"bind": "/run/input.json", "mode": "ro"},
                },
            )
            container.reload()
            self.assertEqual(
                set(container.attrs.get("NetworkSettings", {}).get("Networks", {})),
                {network or self._private_name},
            )
            container.start()
            completion = container.wait(timeout=20)
            stdout = container.logs(stdout=True, stderr=False)
            self.assertEqual(completion.get("StatusCode"), 0)
            self.assertLessEqual(len(stdout), 16_384)
            return json.loads(stdout)
        finally:
            removed = False
            try:
                if container is not None:
                    container.remove(force=True)
                    removed = True
            finally:
                if removed:
                    self._owned_containers.discard(name)
                directory.cleanup()
            self.assertFalse(root.exists())

    async def _cleanup_owned_resources(self) -> None:
        if self._client is None:
            return
        cleanup_errors: list[str] = []
        for name in sorted(self._owned_containers, reverse=True):
            try:
                self._client.containers.get(name).remove(force=True)
            except self._docker.errors.NotFound:
                pass
            except Exception:
                cleanup_errors.append(f"container:{name}")
        for name in (self._private_name, self._uplink_name):
            if name not in self._owned_networks:
                continue
            try:
                self._client.networks.get(name).remove()
            except self._docker.errors.NotFound:
                pass
            except Exception:
                cleanup_errors.append(f"network:{name}")

        for name in self._owned_containers:
            try:
                self._client.containers.get(name)
            except self._docker.errors.NotFound:
                continue
            cleanup_errors.append(f"container-remained:{name}")
        for name in self._owned_networks:
            try:
                self._client.networks.get(name)
            except self._docker.errors.NotFound:
                continue
            cleanup_errors.append(f"network-remained:{name}")
        self._client.close()
        self.assertTrue(all(not path.exists() for path in self._temp_paths))
        self.assertEqual(cleanup_errors, [])
