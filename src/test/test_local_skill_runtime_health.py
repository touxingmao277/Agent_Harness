"""Deterministic health checks: only the Docker boundary is replaced."""
import unittest
from dataclasses import replace
from unittest.mock import MagicMock

from src.agent.config import LocalSkillRuntimeConfig
from src.agent.skills.runtime_health import LocalSkillRuntimeHealth


class TestLocalSkillRuntimeHealth(unittest.TestCase):
    def setUp(self):
        self.config = LocalSkillRuntimeConfig(
            runtime="docker", image="python@sha256:" + "a" * 64,
            egress_proxy_image="erp-skill-egress-proxy@sha256:" + "b" * 64,
            egress_network="skill-private", egress_uplink_network="skill-uplink",
            egress_proxy_url="http://skill-egress-proxy:3128",
            proxy_health_url="http://skill-egress-proxy:3128/healthz",
        )
        self.client = MagicMock()
        self.client.ping.return_value = True
        self.runtime_image = MagicMock(id="sha256:" + "a" * 64)
        self.proxy_image = MagicMock(id="sha256:" + "b" * 64)
        self.client.images.get.side_effect = lambda image: {
            self.config.image: self.runtime_image,
            self.config.egress_proxy_image: self.proxy_image,
        }[image]
        self.private = MagicMock(attrs={"Internal": True, "Containers": {"proxy-id": {"Name": "skill-egress-proxy"}}})
        self.uplink = MagicMock(attrs={"Internal": False})
        self.client.networks.get.side_effect = lambda name: {
            "skill-private": self.private, "skill-uplink": self.uplink,
        }[name]
        self.proxy = MagicMock(attrs={
            "State": {"Running": True},
            "Image": self.proxy_image.id,
            "NetworkSettings": {"Networks": {"skill-private": {}, "skill-uplink": {}}},
        })
        self.client.containers.get.return_value = self.proxy
        self.probe = MagicMock(attrs={"NetworkSettings": {"Networks": {"skill-private": {}}}})
        self.probe.wait.return_value = {"StatusCode": 0}
        self.probe.logs.return_value = b'{"status":200,"body":{"policy":"public_web_v1"}}'
        self.client.containers.create.return_value = self.probe
        self.health = LocalSkillRuntimeHealth(self.client)

    def assert_health(self, code):
        result = self.health.check(self.config)
        self.assertEqual(result.available, code is None)
        self.assertEqual(result.error_code, code)
        self.client.images.pull.assert_not_called()
        return result

    def test_success_uses_restricted_private_probe_and_cleans_it(self):
        self.assert_health(None)
        kwargs = self.client.containers.create.call_args.kwargs
        self.assertEqual(kwargs["image"], self.config.image)
        self.assertEqual(kwargs["network"], "skill-private")
        self.assertEqual(kwargs["user"], "65532:65532")
        self.assertTrue(kwargs["read_only"])
        self.assertEqual(kwargs["cap_drop"], ["ALL"])
        self.assertEqual(kwargs["security_opt"], ["no-new-privileges:true"])
        self.assertEqual(kwargs["pids_limit"], 64)
        self.assertEqual(kwargs["mem_limit"], "256m")
        self.assertEqual(kwargs["nano_cpus"], 500_000_000)
        self.assertNotIn("volumes", kwargs)
        self.assertEqual(kwargs["command"][:3], ["python", "-I", "-B"])
        self.assertIn(self.config.proxy_health_url, kwargs["command"])
        self.probe.remove.assert_called_once_with(force=True)

    def test_docker_ping_and_local_image_fail_as_sandbox_unavailable(self):
        for operation in (self.client.ping, self.client.images.get):
            with self.subTest(operation=operation):
                operation.side_effect = RuntimeError("secret Docker detail")
                self.assert_health("sandbox_unavailable")
                self.client.containers.create.assert_not_called()
                operation.side_effect = None

    def test_false_ping_fails_closed(self):
        self.client.ping.return_value = False
        self.assert_health("sandbox_unavailable")

    def test_missing_or_wrong_networks_fail_closed(self):
        for attrs in ({}, {"Internal": False}):
            with self.subTest(attrs=attrs):
                self.private.attrs = attrs
                self.assert_health("network_policy_unavailable")
        self.private.attrs = {"Internal": True}
        self.uplink.attrs = {"Internal": True}
        self.assert_health("network_policy_unavailable")
        self.client.networks.get.side_effect = RuntimeError("missing network")
        self.assert_health("network_policy_unavailable")
        self.client.containers.create.assert_not_called()

    def test_proxy_requires_running_state_and_exact_networks(self):
        for networks in ({"skill-private": {}}, {"skill-private": {}, "skill-uplink": {}, "bridge": {}}):
            self.proxy.attrs["NetworkSettings"]["Networks"] = networks
            self.assert_health("network_policy_unavailable")
        self.proxy.attrs["NetworkSettings"]["Networks"] = {"skill-private": {}, "skill-uplink": {}}
        self.proxy.attrs["State"]["Running"] = False
        self.assert_health("network_policy_unavailable")
        self.client.containers.create.assert_not_called()

    def test_proxy_requires_pinned_image_and_no_other_private_peer(self):
        self.proxy.attrs["Image"] = "sha256:" + "c" * 64
        self.assert_health("network_policy_unavailable")
        self.client.containers.create.assert_not_called()

        self.proxy.attrs["Image"] = self.proxy_image.id
        self.private.attrs["Containers"]["other-id"] = {"Name": "unrelated-service"}
        self.assert_health("network_policy_unavailable")
        self.client.containers.create.assert_not_called()

    def test_unhealthy_or_malformed_health_always_removes_probe(self):
        for output in (b'{}', b'garbage', b'{"status":503,"body":{"policy":"public_web_v1"}}', b'{"status":200,"body":{"policy":"other"}}', b'[]'):
            with self.subTest(output=output):
                self.probe.reset_mock()
                self.probe.logs.return_value = output
                self.assert_health("network_policy_unavailable")
                self.probe.remove.assert_called_once_with(force=True)

    def test_every_probe_exception_is_cleaned_up(self):
        for operation in (self.probe.reload, self.probe.start, self.probe.wait, self.probe.logs, self.probe.remove):
            with self.subTest(operation=operation):
                self.probe.reset_mock()
                for probe_operation in (self.probe.reload, self.probe.start, self.probe.wait, self.probe.logs, self.probe.remove):
                    probe_operation.side_effect = None
                operation.side_effect = RuntimeError("probe detail")
                self.assert_health("network_policy_unavailable")
                expected_cleanups = 2 if operation is self.probe.start else 1
                self.assertEqual(self.probe.remove.call_count, expected_cleanups)
                self.probe.remove.assert_called_with(force=True)

    def test_probe_with_extra_network_is_never_started(self):
        self.probe.attrs["NetworkSettings"]["Networks"]["skill-uplink"] = {}
        self.assert_health("network_policy_unavailable")
        self.probe.start.assert_not_called()
        self.probe.remove.assert_called_once_with(force=True)

    def test_invalid_direct_config_never_contacts_docker(self):
        from dataclasses import replace
        for change in ({"runtime": "unavailable"}, {"image": "python:latest"}, {"proxy_health_url": "http://localhost/"}):
            result = self.health.check(replace(self.config, **change))
            self.assertFalse(result.available)
            self.assertEqual(result.error_code, "sandbox_unavailable")
            self.assertEqual(result.diagnostic_code, "runtime_config_invalid")
        self.client.ping.assert_not_called()

    def test_missing_private_network_has_specific_internal_diagnostic(self):
        self.client.networks.get.side_effect = RuntimeError("private topology detail")

        result = self.health.check(self.config)

        self.assertFalse(result.available)
        self.assertEqual(result.error_code, "network_policy_unavailable")
        self.assertEqual(result.diagnostic_code, "network_lookup_failed")

    def test_transient_probe_start_failure_retries_once_and_cleans_both_probes(self):
        second_probe = MagicMock(attrs={"NetworkSettings": {"Networks": {"skill-private": {}}}})
        second_probe.wait.return_value = {"StatusCode": 0}
        second_probe.logs.return_value = b'{"status":200,"body":{"policy":"public_web_v1"}}'
        self.client.containers.create.side_effect = [self.probe, second_probe]
        self.probe.start.side_effect = [RuntimeError("transient daemon error")]

        result = self.health.check(self.config)

        self.assertTrue(result.available)
        self.assertEqual(self.client.containers.create.call_count, 2)
        self.probe.remove.assert_called_once_with(force=True)
        second_probe.remove.assert_called_once_with(force=True)

    def test_probe_nonzero_exit_and_missing_proxy_fail_closed(self):
        self.probe.wait.return_value = {"StatusCode": 1}
        self.assert_health("network_policy_unavailable")
        self.probe.remove.assert_called_once_with(force=True)
        self.client.containers.get.side_effect = RuntimeError("missing proxy")
        self.assert_health("network_policy_unavailable")

    def test_oversized_probe_output_fails_closed_and_is_removed(self):
        self.probe.logs.return_value = b" " * 8193
        self.assert_health("network_policy_unavailable")
        self.probe.remove.assert_called_once_with(force=True)

    def test_health_uses_configured_proxy_name_and_labels_probe(self):
        configured = replace(
            self.config,
            egress_proxy_container="erp-skill-proxy-local-dev",
            topology_project="erp-agent",
            topology_id="local-dev",
        )
        self.private.attrs["Containers"] = {"proxy-id": {"Name": "erp-skill-proxy-local-dev"}}

        result = self.health.check(configured)

        self.assertTrue(result.available)
        self.client.containers.get.assert_any_call("erp-skill-proxy-local-dev")
        labels = self.client.containers.create.call_args.kwargs["labels"]
        self.assertEqual(labels["erp.local-skill.kind"], "health-probe")
        self.assertEqual(labels["erp.local-skill.topology"], "local-dev")

    def test_health_allows_owned_active_transient_but_rejects_unknown_peer(self):
        configured = replace(
            self.config,
            topology_project="erp-agent",
            topology_id="local-dev",
        )
        transient = MagicMock(attrs={"Config": {"Labels": {
            "erp.local-skill.managed": "true",
            "erp.local-skill.project": "erp-agent",
            "erp.local-skill.topology": "local-dev",
            "erp.local-skill.kind": "transient-skill",
        }}, "State": {"Running": True}})
        self.private.attrs["Containers"]["transient-id"] = {"Name": "erp-local-skill-running"}

        def get_container(name):
            if name == "skill-egress-proxy":
                return self.proxy
            if name == "transient-id":
                return transient
            raise RuntimeError("not found")

        self.client.containers.get.side_effect = get_container
        self.assertTrue(self.health.check(configured).available)

        self.private.attrs["Containers"]["unknown-id"] = {"Name": "other-service"}
        result = self.health.check(configured)
        self.assertFalse(result.available)
        self.assertEqual(result.diagnostic_code, "unknown_private_peer")

    def test_create_error_after_daemon_creation_removes_probe_by_its_exact_name(self):
        created = {}

        def create_then_raise(**kwargs):
            created[kwargs["name"]] = self.probe
            raise RuntimeError("sensitive SDK error after daemon created probe")

        def get_container(name):
            if name == "skill-egress-proxy":
                return self.proxy
            return created[name]

        self.client.containers.create.side_effect = create_then_raise
        self.client.containers.get.side_effect = get_container
        self.assert_health("network_policy_unavailable")
        self.assertEqual(len(created), 1)
        name = next(iter(created))
        self.assertTrue(name.startswith("erp-skill-health-"))
        self.client.containers.get.assert_any_call(name)
        self.probe.remove.assert_called_once_with(force=True)
        self.probe.start.assert_not_called()
        self.proxy.remove.assert_not_called()

    def test_create_failure_without_container_keeps_cleanup_lookup_failure_private(self):
        self.client.containers.create.side_effect = RuntimeError("creation failed")

        def get_container(name):
            if name == "skill-egress-proxy":
                return self.proxy
            raise RuntimeError("container does not exist")

        self.client.containers.get.side_effect = get_container
        self.assert_health("network_policy_unavailable")
        self.proxy.remove.assert_not_called()
