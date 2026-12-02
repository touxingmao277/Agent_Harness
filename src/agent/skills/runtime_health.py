"""Fail-closed prerequisite checks, without running third-party Skill code."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from uuid import uuid4

from requests.exceptions import Timeout as RequestTimeout

from ..config import LocalSkillRuntimeConfig


@dataclass(frozen=True)
class RuntimeHealth:
    available: bool
    error_code: str | None = None
    diagnostic_code: str | None = None


# This is project-owned, fixed code; neither Skill manifests nor Agent inputs
# can supply probe commands. Disable inherited proxies and HTTP redirects.
_PROBE = """
import json, sys, urllib.request
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
with opener.open(sys.argv[1], timeout=5) as response:
    body = response.read(4097)
    if len(body) > 4096:
        raise ValueError('health response too large')
    print(json.dumps({'status': response.status, 'body': json.loads(body)}))
"""


class LocalSkillRuntimeHealth:
    """Only local images and an inspected private-network probe are used.

    Inject a Docker SDK-compatible client for deterministic tests. No host HTTP
    client is used: the health request must originate inside the private network.
    """

    def __init__(self, docker_client=None):
        self._client = docker_client

    def check(self, config: LocalSkillRuntimeConfig) -> RuntimeHealth:
        if not config.configured:
            return RuntimeHealth(False, "sandbox_unavailable", "runtime_config_invalid")
        try:
            client = self._client
            if client is None:
                import docker

                client = docker.from_env(timeout=10)
            if not client.ping():
                return RuntimeHealth(False, "sandbox_unavailable", "docker_client_unavailable")
        except Exception:
            return RuntimeHealth(False, "sandbox_unavailable", "docker_client_unavailable")

        try:
            client.images.get(config.image)
        except Exception:
            return RuntimeHealth(False, "sandbox_unavailable", "runtime_image_missing")
        try:
            expected_proxy_image = client.images.get(config.egress_proxy_image)
        except Exception:
            return RuntimeHealth(False, "sandbox_unavailable", "proxy_image_missing")

        for attempt in range(2):
            result = self._check_network_path(client, config, expected_proxy_image)
            if result.available or result.diagnostic_code not in {
                "health_probe_start_failed", "health_probe_timeout",
            } or attempt == 1:
                return result
        return result

    def _check_network_path(self, client, config, expected_proxy_image) -> RuntimeHealth:
        probe = None
        probe_name = None
        result = RuntimeHealth(False, "network_policy_unavailable", "network_lookup_failed")
        try:
            private = client.networks.get(config.egress_network)
        except Exception:
            return result
        try:
            uplink = client.networks.get(config.egress_uplink_network)
        except Exception:
            return result
        if private.attrs.get("Internal") is not True:
            return RuntimeHealth(False, "network_policy_unavailable", "private_network_invalid")
        if uplink.attrs.get("Internal") is not False:
            return RuntimeHealth(False, "network_policy_unavailable", "uplink_network_invalid")
        try:
            proxy = client.containers.get(config.egress_proxy_container)
            proxy.reload()
        except Exception:
            return RuntimeHealth(False, "network_policy_unavailable", "proxy_container_missing")
        try:
            peer_result = _validate_private_peers(client, private, config)
            if peer_result is not None:
                return peer_result
            expected_proxy_networks = {config.egress_network, config.egress_uplink_network}
            if (
                proxy.attrs.get("State", {}).get("Running") is not True
                or proxy.attrs.get("Image") != expected_proxy_image.id
                or set(proxy.attrs.get("NetworkSettings", {}).get("Networks", {})) != expected_proxy_networks
            ):
                return RuntimeHealth(False, "network_policy_unavailable", "proxy_container_invalid")
            # Create before start so network membership is checked before code
            # executes. No mounts, project files, credentials or Skill inputs.
            probe_name = f"erp-skill-health-{uuid4().hex}"
        except Exception:
            return RuntimeHealth(False, "network_policy_unavailable", "proxy_container_invalid")
        try:
            probe = client.containers.create(
                image=config.image,
                command=["python", "-I", "-B", "-c", _PROBE, config.proxy_health_url],
                entrypoint=[],
                name=probe_name,
                network=config.egress_network,
                user="65532:65532",
                read_only=True,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                pids_limit=64,
                mem_limit="256m",
                nano_cpus=500_000_000,
                tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
                working_dir="/tmp",
                environment={"HTTP_PROXY": "", "HTTPS_PROXY": "", "NO_PROXY": ""},
                labels=_transient_labels(config, "health-probe"),
            )
        except Exception:
            result = RuntimeHealth(False, "network_policy_unavailable", "health_probe_create_failed")
        if probe is not None:
            try:
                probe.reload()
                if set(probe.attrs.get("NetworkSettings", {}).get("Networks", {})) != {config.egress_network}:
                    result = RuntimeHealth(False, "network_policy_unavailable", "health_probe_network_invalid")
                else:
                    try:
                        probe.start()
                    except Exception:
                        result = RuntimeHealth(False, "network_policy_unavailable", "health_probe_start_failed")
                    else:
                        try:
                            completion = probe.wait(timeout=10)
                        except (RequestTimeout, TimeoutError):
                            result = RuntimeHealth(False, "network_policy_unavailable", "health_probe_timeout")
                        except Exception:
                            result = RuntimeHealth(False, "network_policy_unavailable", "health_probe_exit_failed")
                        else:
                            if completion.get("StatusCode") != 0:
                                result = RuntimeHealth(False, "network_policy_unavailable", "health_probe_exit_failed")
                            else:
                                try:
                                    output = probe.logs(stdout=True, stderr=False)
                                    if len(output) > 8192:
                                        raise ValueError("health_probe_output_too_large")
                                    response = json.loads(output)
                                except Exception:
                                    result = RuntimeHealth(False, "network_policy_unavailable", "health_probe_response_invalid")
                                else:
                                    if (
                                        isinstance(response, dict)
                                        and response.get("status") == 200
                                        and isinstance(response.get("body"), dict)
                                        and response["body"].get("policy") == "public_web_v1"
                                    ):
                                        result = RuntimeHealth(True)
                                    else:
                                        result = RuntimeHealth(False, "network_policy_unavailable", "health_probe_response_invalid")
            except Exception:
                result = RuntimeHealth(False, "network_policy_unavailable", "health_probe_response_invalid")
        try:
            if result.diagnostic_code == "health_probe_create_failed" and probe_name:
                probe = client.containers.get(probe_name)
            if probe is not None:
                probe.remove(force=True)
        except Exception:
            result = RuntimeHealth(False, "network_policy_unavailable", "health_probe_cleanup_failed")
        return result


def _transient_labels(config: LocalSkillRuntimeConfig, kind: str) -> dict[str, str]:
    if not config.topology_project or not config.topology_id:
        return {}
    return {
        "erp.local-skill.managed": "true",
        "erp.local-skill.project": config.topology_project,
        "erp.local-skill.topology": config.topology_id,
        "erp.local-skill.kind": kind,
        "erp.local-skill.created-at": str(int(time.time())),
    }


def _validate_private_peers(client, private, config: LocalSkillRuntimeConfig) -> RuntimeHealth | None:
    private_peers = private.attrs.get("Containers", {})
    if not isinstance(private_peers, dict):
        return RuntimeHealth(False, "network_policy_unavailable", "proxy_container_invalid")
    proxy_count = 0
    for container_id, details in private_peers.items():
        name = str(details.get("Name", "")).lstrip("/") if isinstance(details, dict) else ""
        if name == config.egress_proxy_container:
            proxy_count += 1
            continue
        if not config.topology_project or not config.topology_id:
            return RuntimeHealth(False, "network_policy_unavailable", "unknown_private_peer")
        try:
            peer = client.containers.get(str(container_id))
        except Exception:
            return RuntimeHealth(False, "network_policy_unavailable", "unknown_private_peer")
        labels = (peer.attrs.get("Config", {}).get("Labels") or {})
        if (
            labels.get("erp.local-skill.managed") != "true"
            or labels.get("erp.local-skill.project") != config.topology_project
            or labels.get("erp.local-skill.topology") != config.topology_id
            or labels.get("erp.local-skill.kind") not in {"transient-skill", "health-probe"}
        ):
            return RuntimeHealth(False, "network_policy_unavailable", "unknown_private_peer")
    if proxy_count != 1:
        return RuntimeHealth(False, "network_policy_unavailable", "proxy_container_invalid")
    return None
