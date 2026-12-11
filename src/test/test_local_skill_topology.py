"""本地 Skill 网络拓扑测试：验证代理、私网和固定配置边界。"""

import time
import unittest
from unittest.mock import Mock

from src.agent.config import LocalSkillTopologyConfig
from src.agent.skills.topology import LocalSkillTopologyManager


def valid_config(**overrides):
    values = {
        "enabled": True,
        "project": "erp-agent",
        "topology_id": "local-dev",
        "proxy_container": "erp-skill-proxy",
        "runtime_image": "python@sha256:" + "a" * 64,
        "proxy_image": "erp-skill-egress-proxy@sha256:" + "b" * 64,
        "private_network": "erp-skill-private",
        "uplink_network": "erp-skill-egress-uplink",
        "proxy_url": "http://skill-egress-proxy:3128",
        "proxy_health_url": "http://skill-egress-proxy:3128/healthz",
    }
    values.update(overrides)
    return LocalSkillTopologyConfig(**values)


class FakeNetworks:
    def __init__(self):
        self.resources = {}
        self.create_calls = []

    def get(self, name):
        if name not in self.resources:
            raise RuntimeError("not found")
        return self.resources[name]

    def create(self, name, **kwargs):
        self.create_calls.append((name, kwargs))
        network = Mock()
        network.name = name
        network.attrs = {
            "Name": name,
            "Internal": kwargs["internal"],
            "Labels": kwargs["labels"],
            "Containers": {},
        }
        def connect(container, aliases=None):
            container.attrs.setdefault("NetworkSettings", {}).setdefault("Networks", {})[name] = {
                "Aliases": aliases or [],
            }

        network.connect.side_effect = connect
        self.resources[name] = network
        return network


class FakeContainers:
    def __init__(self):
        self.resources = {}
        self.run_calls = []

    def get(self, name):
        if name not in self.resources:
            raise RuntimeError("not found")
        return self.resources[name]

    def run(self, **kwargs):
        self.run_calls.append(kwargs)
        proxy = Mock()
        proxy.name = kwargs["name"]
        proxy.attrs = {
            "Name": "/" + kwargs["name"],
            "Config": {"Image": kwargs["image"], "Labels": kwargs["labels"]},
            "HostConfig": {"PortBindings": {}},
            "NetworkSettings": {"Networks": {kwargs["network"]: {}}},
            "State": {"Running": True},
        }
        self.resources[proxy.name] = proxy
        return proxy

    def list(self, **_kwargs):
        return list(self.resources.values())


class FakeDocker:
    def __init__(self):
        self.networks = FakeNetworks()
        self.containers = FakeContainers()
        self.images = Mock()
        self.ping = Mock()


class TestLocalSkillTopologyManager(unittest.TestCase):
    def test_disabled_start_does_not_call_docker(self):
        docker = FakeDocker()

        result = LocalSkillTopologyManager(valid_config(enabled=False), docker).start()

        self.assertEqual(result.state, "disabled")
        docker.ping.assert_not_called()
        self.assertEqual(docker.networks.create_calls, [])
        self.assertEqual(docker.containers.run_calls, [])

    def test_start_creates_tagged_double_homed_proxy(self):
        docker = FakeDocker()

        result = LocalSkillTopologyManager(valid_config(), docker).start()

        self.assertEqual(result.state, "ready")
        self.assertEqual(len(docker.networks.create_calls), 2)
        private_name, private_kwargs = docker.networks.create_calls[0]
        uplink_name, uplink_kwargs = docker.networks.create_calls[1]
        self.assertEqual(private_name, "erp-skill-private")
        self.assertTrue(private_kwargs["internal"])
        self.assertEqual(uplink_name, "erp-skill-egress-uplink")
        self.assertFalse(uplink_kwargs["internal"])
        run_kwargs = docker.containers.run_calls[0]
        self.assertEqual(run_kwargs["restart_policy"], {"Name": "unless-stopped"})
        self.assertEqual(run_kwargs["network"], "erp-skill-egress-uplink")
        self.assertEqual(run_kwargs["ports"], {})
        self.assertEqual(run_kwargs["labels"]["erp.local-skill.topology"], "local-dev")
        docker.networks.resources["erp-skill-private"].connect.assert_called_once()
        docker.containers.resources["erp-skill-proxy"].reload.assert_called_once()

    def test_start_reloads_new_proxy_after_connecting_private_network(self):
        docker = FakeDocker()
        original_create = docker.networks.create
        original_run = docker.containers.run

        def create_network(name, **kwargs):
            network = original_create(name, **kwargs)
            if kwargs["internal"]:
                def connect(container, aliases=None):
                    container._pending_networks = {
                        **container.attrs["NetworkSettings"]["Networks"],
                        name: {"Aliases": aliases or []},
                    }

                network.connect.side_effect = connect
            return network

        def run_proxy(**kwargs):
            proxy = original_run(**kwargs)

            def reload_proxy():
                pending = getattr(proxy, "_pending_networks", None)
                if pending is not None:
                    proxy.attrs["NetworkSettings"]["Networks"] = pending

            proxy.reload.side_effect = reload_proxy
            return proxy

        docker.networks.create = create_network
        docker.containers.run = run_proxy

        result = LocalSkillTopologyManager(valid_config(), docker).start()

        self.assertEqual(result.state, "ready", result.diagnostic_code)

    def test_start_refuses_same_name_unmanaged_proxy(self):
        docker = FakeDocker()
        unmanaged = Mock()
        unmanaged.name = "erp-skill-proxy"
        unmanaged.attrs = {"Config": {"Labels": {}}, "State": {"Running": True}}
        docker.containers.resources[unmanaged.name] = unmanaged

        result = LocalSkillTopologyManager(valid_config(), docker).start()

        self.assertEqual(result.state, "conflict")
        self.assertEqual(result.diagnostic_code, "resource_conflict")
        unmanaged.remove.assert_not_called()
        self.assertEqual(docker.containers.run_calls, [])

    def test_start_refuses_managed_proxy_with_changed_digest(self):
        docker = FakeDocker()
        labels = {
            "erp.local-skill.managed": "true",
            "erp.local-skill.topology": "local-dev",
            "erp.local-skill.project": "erp-agent",
            "erp.local-skill.kind": "egress-proxy",
        }
        proxy = Mock()
        proxy.name = "erp-skill-proxy"
        proxy.attrs = {
            "Config": {"Image": "proxy@sha256:" + "c" * 64, "Labels": labels},
            "State": {"Running": True},
        }
        docker.containers.resources[proxy.name] = proxy

        result = LocalSkillTopologyManager(valid_config(), docker).start()

        self.assertEqual(result.state, "conflict")
        self.assertEqual(result.diagnostic_code, "proxy_image_conflict")
        proxy.remove.assert_not_called()

    def test_repeated_start_reuses_matching_topology_resources(self):
        docker = FakeDocker()
        manager = LocalSkillTopologyManager(valid_config(), docker)

        self.assertEqual(manager.start().state, "ready")
        self.assertEqual(manager.start().state, "ready")

        self.assertEqual(len(docker.networks.create_calls), 2)
        self.assertEqual(len(docker.containers.run_calls), 1)

    def test_stop_only_stops_matching_proxy_and_retains_networks(self):
        docker = FakeDocker()
        manager = LocalSkillTopologyManager(valid_config(), docker)
        manager.start()
        proxy = docker.containers.resources["erp-skill-proxy"]

        result = manager.stop()

        self.assertEqual(result.diagnostic_code, "proxy_stopped")
        proxy.stop.assert_called_once()
        self.assertFalse(docker.networks.resources["erp-skill-private"].remove.called)
        self.assertFalse(docker.networks.resources["erp-skill-egress-uplink"].remove.called)

    def test_reset_refuses_active_matching_transient(self):
        docker = FakeDocker()
        manager = LocalSkillTopologyManager(valid_config(), docker)
        manager.start()
        transient = Mock()
        transient.attrs = {
            "Config": {"Labels": {
                "erp.local-skill.managed": "true",
                "erp.local-skill.topology": "local-dev",
                "erp.local-skill.project": "erp-agent",
                "erp.local-skill.kind": "transient-skill",
                "erp.local-skill.created-at": str(int(time.time())),
            }},
            "State": {"Running": True},
        }
        docker.containers.resources["erp-local-skill-active"] = transient

        result = manager.reset()

        self.assertEqual(result.state, "conflict")
        self.assertEqual(result.diagnostic_code, "active_transient_container")
        transient.remove.assert_not_called()
        docker.containers.resources["erp-skill-proxy"].remove.assert_not_called()

    def test_reset_removes_only_exited_matching_transient_and_resources(self):
        docker = FakeDocker()
        manager = LocalSkillTopologyManager(valid_config(), docker)
        manager.start()
        transient = Mock()
        transient.attrs = {
            "Config": {"Labels": {
                "erp.local-skill.managed": "true",
                "erp.local-skill.topology": "local-dev",
                "erp.local-skill.project": "erp-agent",
                "erp.local-skill.kind": "health-probe",
            }},
            "State": {"Running": False},
        }
        docker.containers.resources["erp-local-skill-exited"] = transient

        result = manager.reset()

        self.assertEqual(result.state, "not_deployed")
        transient.remove.assert_called_once_with(force=True)
        docker.containers.resources["erp-skill-proxy"].remove.assert_called_once_with(force=True)
        docker.networks.resources["erp-skill-private"].remove.assert_called_once()
        docker.networks.resources["erp-skill-egress-uplink"].remove.assert_called_once()

    def test_status_counts_matching_active_and_stale_transients_without_conflict(self):
        docker = FakeDocker()
        config = valid_config()
        manager = LocalSkillTopologyManager(config, docker)
        manager.start()
        labels = {
            "erp.local-skill.managed": "true",
            "erp.local-skill.topology": config.topology_id,
            "erp.local-skill.project": config.project,
            "erp.local-skill.kind": "transient-skill",
        }
        active = Mock()
        active.attrs = {
            "Config": {"Labels": {**labels, "erp.local-skill.created-at": str(int(time.time()))}},
            "State": {"Running": True},
        }
        stale = Mock()
        stale.attrs = {
            "Config": {"Labels": {**labels, "erp.local-skill.created-at": "0"}},
            "State": {"Running": True},
        }
        docker.containers.resources["active-id"] = active
        docker.containers.resources["stale-id"] = stale
        docker.networks.resources["erp-skill-private"].attrs["Containers"] = {
            "active-id": {"Name": "erp-local-skill-active"},
            "stale-id": {"Name": "erp-local-skill-stale"},
        }

        result = manager.status()

        self.assertEqual(result.state, "ready")
        self.assertEqual(result.active_transient_count, 1)
        self.assertEqual(result.stale_transient_count, 1)

    def test_reset_refuses_running_stale_transient(self):
        docker = FakeDocker()
        config = valid_config()
        manager = LocalSkillTopologyManager(config, docker)
        manager.start()
        stale = Mock()
        stale.attrs = {
            "Config": {"Labels": {
                "erp.local-skill.managed": "true",
                "erp.local-skill.topology": config.topology_id,
                "erp.local-skill.project": config.project,
                "erp.local-skill.kind": "transient-skill",
                "erp.local-skill.created-at": "0",
            }},
            "State": {"Running": True},
        }
        docker.containers.resources["stale-id"] = stale

        result = manager.reset()

        self.assertEqual(result.state, "conflict")
        self.assertEqual(result.diagnostic_code, "stale_transient_container")
        self.assertEqual(result.stale_transient_count, 1)
        stale.remove.assert_not_called()
        docker.containers.resources["erp-skill-proxy"].remove.assert_not_called()

    def test_reset_refuses_unknown_network_peer_before_removing_proxy(self):
        docker = FakeDocker()
        manager = LocalSkillTopologyManager(valid_config(), docker)
        manager.start()
        docker.networks.resources["erp-skill-private"].attrs["Containers"] = {
            "unmanaged-id": {"Name": "unmanaged-container"}
        }

        result = manager.reset()

        self.assertEqual(result.state, "conflict")
        self.assertEqual(result.diagnostic_code, "network_has_unknown_peers")
        docker.containers.resources["erp-skill-proxy"].remove.assert_not_called()
        docker.networks.resources["erp-skill-private"].remove.assert_not_called()

    def test_status_reports_not_deployed_without_managed_resources(self):
        docker = FakeDocker()

        result = LocalSkillTopologyManager(valid_config(), docker).status()

        self.assertEqual(result.state, "not_deployed")
        self.assertEqual(result.diagnostic_code, "network_missing")

    def test_status_rejects_proxy_with_published_port(self):
        docker = FakeDocker()
        config = valid_config()
        labels = {
            "erp.local-skill.managed": "true",
            "erp.local-skill.topology": "local-dev",
            "erp.local-skill.project": "erp-agent",
            "erp.local-skill.kind": "egress-proxy",
        }
        for name, internal in ((config.private_network, True), (config.uplink_network, False)):
            network = Mock()
            network.attrs = {"Internal": internal, "Labels": {
                **labels, "erp.local-skill.kind": "network"
            }, "Containers": {}}
            docker.networks.resources[name] = network
        proxy = Mock()
        proxy.attrs = {
            "Config": {"Image": config.proxy_image, "Labels": labels},
            "State": {"Running": True},
            "HostConfig": {"PortBindings": {"3128/tcp": [{"HostPort": "3128"}]}},
            "NetworkSettings": {"Networks": {
                config.private_network: {}, config.uplink_network: {},
            }},
        }
        docker.containers.resources[config.proxy_container] = proxy

        result = LocalSkillTopologyManager(config, docker).status()

        self.assertEqual(result.state, "unhealthy")
        self.assertEqual(result.diagnostic_code, "proxy_container_invalid")

    def test_status_does_not_probe_public_egress_by_default(self):
        docker = FakeDocker()
        public_egress_verifier = Mock(return_value=True)
        manager = LocalSkillTopologyManager(
            valid_config(), docker, public_egress_verifier=public_egress_verifier,
        )
        manager.start()

        result = manager.status()

        self.assertEqual(result.state, "ready")
        self.assertEqual(result.public_egress, "not_checked")
        public_egress_verifier.assert_not_called()

    def test_status_runs_bounded_public_egress_probe_only_when_requested(self):
        docker = FakeDocker()
        public_egress_verifier = Mock(return_value=True)
        manager = LocalSkillTopologyManager(
            valid_config(), docker, public_egress_verifier=public_egress_verifier,
        )
        manager.start()

        result = manager.status(verify_public_egress=True)

        self.assertEqual(result.state, "ready")
        self.assertEqual(result.public_egress, "passed")
        public_egress_verifier.assert_called_once_with(docker, valid_config())

    def test_status_reports_controlled_failure_when_public_egress_probe_fails(self):
        docker = FakeDocker()
        manager = LocalSkillTopologyManager(
            valid_config(), docker, public_egress_verifier=lambda *_args: False,
        )
        manager.start()

        result = manager.status(verify_public_egress=True)

        self.assertEqual(result.state, "unhealthy")
        self.assertEqual(result.diagnostic_code, "public_egress_failed")
        self.assertEqual(result.public_egress, "failed")
