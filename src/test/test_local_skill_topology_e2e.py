"""Explicit-gate acceptance for the persistent Local Skill topology."""

from __future__ import annotations

import os
import time
import unittest
from uuid import uuid4

from src.agent.config import LocalSkillTopologyConfig
from src.agent.skills.local_executor import _is_digest_pinned_image
from src.agent.skills.topology import LocalSkillTopologyManager


_GATE_REASON = "requires LOCAL_SKILL_DOCKER_E2E=true and preloaded digest-pinned images"


@unittest.skipUnless(os.getenv("LOCAL_SKILL_DOCKER_E2E") == "true", _GATE_REASON)
class TestPersistentTopologyE2E(unittest.TestCase):
    def setUp(self) -> None:
        runtime_image = os.getenv("LOCAL_SKILL_RUNTIME_IMAGE", "").strip()
        proxy_image = os.getenv("LOCAL_SKILL_EGRESS_PROXY_IMAGE", "").strip()
        if not _is_digest_pinned_image(runtime_image) or not _is_digest_pinned_image(proxy_image):
            self.skipTest("requires preloaded digest-pinned runtime and proxy images")
        try:
            import docker

            self.client = docker.from_env(timeout=10)
            if not self.client.ping() or self.client.info().get("OSType") != "linux":
                self.skipTest("requires reachable Linux Docker")
            self.client.images.get(runtime_image)
            self.client.images.get(proxy_image)
        except unittest.SkipTest:
            raise
        except Exception:
            self.skipTest("requires reachable Docker with preloaded images")

        token = uuid4().hex[:12]
        self.config = LocalSkillTopologyConfig(
            enabled=True,
            project="erp-agent",
            topology_id=f"e2e-{token}",
            proxy_container=f"erp-skill-proxy-e2e-{token}",
            runtime_image=runtime_image,
            proxy_image=proxy_image,
            private_network=f"erp-skill-private-e2e-{token}",
            uplink_network=f"erp-skill-uplink-e2e-{token}",
            proxy_url="http://skill-egress-proxy:3128",
            proxy_health_url="http://skill-egress-proxy:3128/healthz",
        )
        self.manager = LocalSkillTopologyManager(self.config, self.client)

    def tearDown(self) -> None:
        if hasattr(self, "manager"):
            self.manager.reset()
        if hasattr(self, "client"):
            self.client.close()

    def test_start_is_idempotent_and_proxy_has_no_host_port(self) -> None:
        first = self.manager.start()
        self.assertEqual(first.state, "ready", first.diagnostic_code)
        proxy = self.client.containers.get(self.config.proxy_container)
        proxy_id = proxy.id
        self.assertFalse(proxy.attrs.get("HostConfig", {}).get("PortBindings"))
        self.assertEqual(proxy.attrs["HostConfig"]["RestartPolicy"]["Name"], "unless-stopped")
        self.assertEqual(
            set(proxy.attrs["NetworkSettings"]["Networks"]),
            {self.config.private_network, self.config.uplink_network},
        )

        second = self.manager.start()
        self.assertEqual(second.state, "ready", second.diagnostic_code)
        self.assertEqual(self.client.containers.get(self.config.proxy_container).id, proxy_id)

    def test_lifecycle_start_status_stop_and_reset_preserves_ownership_boundary(self) -> None:
        self.assertEqual(self.manager.start().state, "ready")

        status = self.manager.status()
        self.assertEqual(status.state, "ready", status.diagnostic_code)
        self.assertEqual(status.public_egress, "not_checked")

        stopped = self.manager.stop()
        self.assertEqual(stopped.state, "not_deployed")
        self.assertEqual(stopped.diagnostic_code, "proxy_stopped")
        self.assertIsNotNone(self.client.networks.get(self.config.private_network))
        self.assertIsNotNone(self.client.networks.get(self.config.uplink_network))

        reset = self.manager.reset()
        self.assertEqual(reset.state, "not_deployed")
        with self.assertRaises(Exception):
            self.client.containers.get(self.config.proxy_container)
        with self.assertRaises(Exception):
            self.client.networks.get(self.config.private_network)
        with self.assertRaises(Exception):
            self.client.networks.get(self.config.uplink_network)

    def test_stopped_proxy_is_unhealthy_until_explicit_start_recovers_it(self) -> None:
        self.assertEqual(self.manager.start().state, "ready")
        self.assertEqual(self.manager.stop().diagnostic_code, "proxy_stopped")

        stopped = self.manager.status()
        self.assertEqual(stopped.state, "unhealthy")
        self.assertEqual(stopped.diagnostic_code, "proxy_container_invalid")

        recovered = self.manager.start()
        self.assertEqual(recovered.state, "ready", recovered.diagnostic_code)

    def test_explicit_public_egress_probe_uses_managed_proxy(self) -> None:
        self.assertEqual(self.manager.start().state, "ready")

        status = self.manager.status(verify_public_egress=True)

        self.assertEqual(status.state, "ready", status.diagnostic_code)
        self.assertEqual(status.public_egress, "passed")

    def test_status_counts_matching_transients_and_reset_protects_running_work(self) -> None:
        self.assertEqual(self.manager.start().state, "ready")
        active = self._run_private_container(
            "active",
            ["python", "-I", "-B", "-c", "import time; time.sleep(30)"],
            created_at=int(time.time()),
        )
        stale = self._run_private_container(
            "stale",
            ["python", "-I", "-B", "-c", "import time; time.sleep(30)"],
            created_at=0,
        )
        try:
            status = self.manager.status()
            self.assertEqual(status.state, "ready", status.diagnostic_code)
            self.assertEqual(status.active_transient_count, 1)
            self.assertEqual(status.stale_transient_count, 1)

            reset = self.manager.reset()
            self.assertEqual(reset.state, "conflict")
            self.assertEqual(reset.diagnostic_code, "active_transient_container")
        finally:
            active.remove(force=True)
            stale.remove(force=True)

        self.assertEqual(self.manager.reset().state, "not_deployed")

    def test_status_accepts_two_concurrent_matching_transients(self) -> None:
        self.assertEqual(self.manager.start().state, "ready")
        first = self._run_private_container(
            "concurrent-one",
            ["python", "-I", "-B", "-c", "import time; time.sleep(30)"],
            created_at=int(time.time()),
        )
        second = self._run_private_container(
            "concurrent-two",
            ["python", "-I", "-B", "-c", "import time; time.sleep(30)"],
            created_at=int(time.time()),
        )
        try:
            status = self.manager.status()
            self.assertEqual(status.state, "ready", status.diagnostic_code)
            self.assertEqual(status.active_transient_count, 2)
            self.assertEqual(status.stale_transient_count, 0)
        finally:
            first.remove(force=True)
            second.remove(force=True)

    def test_reset_refuses_unknown_private_peer(self) -> None:
        self.assertEqual(self.manager.start().state, "ready")
        unknown = self.client.containers.run(
            image=self.config.runtime_image,
            name=f"erp-skill-e2e-unknown-{uuid4().hex[:12]}",
            command=["python", "-I", "-B", "-c", "import time; time.sleep(30)"],
            entrypoint=[],
            detach=True,
            network=self.config.private_network,
            user="65532:65532",
            read_only=True,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            pids_limit=64,
            mem_limit="256m",
            nano_cpus=500_000_000,
            tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
        )
        try:
            reset = self.manager.reset()
            self.assertEqual(reset.state, "conflict")
            self.assertEqual(reset.diagnostic_code, "network_has_unknown_peers")
            self.assertIsNotNone(self.client.containers.get(self.config.proxy_container))
        finally:
            unknown.remove(force=True)

        self.assertEqual(self.manager.reset().state, "not_deployed")

    def test_private_only_container_cannot_access_public_web_directly(self) -> None:
        self.assertEqual(self.manager.start().state, "ready")
        probe = self.client.containers.run(
            image=self.config.runtime_image,
            name=f"erp-skill-e2e-direct-{uuid4().hex[:12]}",
            command=[
                "python", "-I", "-B", "-c",
                (
                    "import urllib.request; "
                    "opener=urllib.request.build_opener(urllib.request.ProxyHandler({})); "
                    "opener.open('https://example.com/', timeout=5); "
                    "raise SystemExit(99)"
                ),
            ],
            entrypoint=[],
            detach=True,
            network=self.config.private_network,
            user="65532:65532",
            read_only=True,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            pids_limit=64,
            mem_limit="256m",
            nano_cpus=500_000_000,
            tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
            environment={"HTTP_PROXY": "", "HTTPS_PROXY": "", "NO_PROXY": ""},
        )
        try:
            self.assertNotEqual(probe.wait(timeout=10)["StatusCode"], 99)
        finally:
            probe.remove(force=True)

    def _run_private_container(self, suffix: str, command: list[str], *, created_at: int):
        return self.client.containers.run(
            image=self.config.runtime_image,
            name=f"erp-skill-e2e-{suffix}-{uuid4().hex[:12]}",
            command=command,
            entrypoint=[],
            detach=True,
            network=self.config.private_network,
            user="65532:65532",
            read_only=True,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            pids_limit=64,
            mem_limit="256m",
            nano_cpus=500_000_000,
            tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
            labels={
                "erp.local-skill.managed": "true",
                "erp.local-skill.project": self.config.project,
                "erp.local-skill.topology": self.config.topology_id,
                "erp.local-skill.kind": "transient-skill",
                "erp.local-skill.created-at": str(created_at),
            },
        )


if __name__ == "__main__":
    unittest.main()
