"""Lifecycle management for the opt-in Local Skill Docker topology."""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass
from typing import Any, Literal

from ..config import LocalSkillTopologyConfig


MANAGED_LABEL = "erp.local-skill.managed"
TOPOLOGY_LABEL = "erp.local-skill.topology"
PROJECT_LABEL = "erp.local-skill.project"
KIND_LABEL = "erp.local-skill.kind"
MANAGED_VALUE = "true"
_TRANSIENT_KINDS = frozenset({"transient-skill", "health-probe"})
_TRANSIENT_STALE_GRACE_SECONDS = 30
_PUBLIC_EGRESS_URL = "https://example.com/"
_PUBLIC_EGRESS_PROBE = """
import json
import urllib.request

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

opener = urllib.request.build_opener(urllib.request.ProxyHandler(), NoRedirect())
with opener.open(%r, timeout=5) as response:
    body = response.read(4097)
    if response.status != 200 or len(body) > 4096:
        raise ValueError("public egress probe failed")
print(json.dumps({"status": 200}))
""" % _PUBLIC_EGRESS_URL

TopologyState = Literal["disabled", "not_deployed", "unhealthy", "ready", "conflict"]


@dataclass(frozen=True)
class TopologyStatus:
    state: TopologyState
    diagnostic_code: str | None = None
    active_transient_count: int = 0
    stale_transient_count: int = 0
    public_egress: Literal["not_checked", "passed", "failed"] = "not_checked"


@dataclass(frozen=True)
class _PrivatePeerSummary:
    active_transient_count: int = 0
    stale_transient_count: int = 0
    has_unknown_peer: bool = False


def managed_labels(config: LocalSkillTopologyConfig, kind: str) -> dict[str, str]:
    return {
        MANAGED_LABEL: MANAGED_VALUE,
        TOPOLOGY_LABEL: config.topology_id,
        PROJECT_LABEL: config.project,
        KIND_LABEL: kind,
    }


def _labels(resource: Any) -> dict[str, str]:
    attrs = getattr(resource, "attrs", {}) or {}
    return attrs.get("Config", {}).get("Labels") or attrs.get("Labels") or {}


def _is_owned(resource: Any, config: LocalSkillTopologyConfig, kind: str | None = None) -> bool:
    labels = _labels(resource)
    if labels.get(MANAGED_LABEL) != MANAGED_VALUE:
        return False
    if labels.get(TOPOLOGY_LABEL) != config.topology_id:
        return False
    if labels.get(PROJECT_LABEL) != config.project:
        return False
    return kind is None or labels.get(KIND_LABEL) == kind


def _find_or_none(collection: Any, name: str) -> Any | None:
    try:
        return collection.get(name)
    except Exception:
        return None


class LocalSkillTopologyManager:
    """Own only resources with an exact topology identity label set."""

    def __init__(
        self, config: LocalSkillTopologyConfig, docker_client: Any,
        public_egress_verifier=None,
    ):
        self._config = config
        self._client = docker_client
        self._public_egress_verifier = public_egress_verifier or _verify_public_egress

    def start(self) -> TopologyStatus:
        if not self._config.enabled:
            return TopologyStatus("disabled", "topology_disabled")
        if not self._config.configured:
            return TopologyStatus("unhealthy", "topology_config_invalid")
        try:
            self._client.ping()
            self._client.images.get(self._config.runtime_image)
            self._client.images.get(self._config.proxy_image)
        except Exception:
            return TopologyStatus("unhealthy", "image_missing")

        existing_proxy = _find_or_none(self._client.containers, self._config.proxy_container)
        if existing_proxy is not None:
            if not _is_owned(existing_proxy, self._config, "egress-proxy"):
                return TopologyStatus("conflict", "resource_conflict")
            image = _config_image(existing_proxy)
            if image != self._config.proxy_image:
                return TopologyStatus("conflict", "proxy_image_conflict")

        private = self._ensure_network(self._config.private_network, internal=True)
        if isinstance(private, TopologyStatus):
            return private
        uplink = self._ensure_network(self._config.uplink_network, internal=False)
        if isinstance(uplink, TopologyStatus):
            return uplink

        proxy = existing_proxy
        if proxy is None:
            try:
                proxy = self._client.containers.run(
                    image=self._config.proxy_image,
                    name=self._config.proxy_container,
                    detach=True,
                    network=self._config.uplink_network,
                    labels=managed_labels(self._config, "egress-proxy"),
                    ports={},
                    user="65532:65532",
                    read_only=True,
                    cap_drop=["ALL"],
                    security_opt=["no-new-privileges:true"],
                    pids_limit=64,
                    mem_limit="256m",
                    nano_cpus=500_000_000,
                    tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
                    restart_policy={"Name": "unless-stopped"},
                )
                private.connect(proxy, aliases=["skill-egress-proxy"])
                # Docker SDK caches inspect data; network.connect() does not
                # update this instance's attrs until it is explicitly reloaded.
                proxy.reload()
            except Exception:
                return TopologyStatus("unhealthy", "proxy_start_failed")
        else:
            try:
                proxy.reload()
                if not _is_running(proxy):
                    proxy.start()
                private_networks = set(
                    (getattr(proxy, "attrs", {}) or {})
                    .get("NetworkSettings", {})
                    .get("Networks", {})
                )
                if self._config.private_network not in private_networks:
                    private.connect(proxy, aliases=["skill-egress-proxy"])
                proxy.reload()
            except Exception:
                return TopologyStatus("unhealthy", "proxy_start_failed")
        if not _proxy_matches_topology(proxy, self._config):
            return TopologyStatus("unhealthy", "proxy_container_invalid")
        return TopologyStatus("ready")

    def status(self, *, verify_public_egress: bool = False) -> TopologyStatus:
        if not self._config.enabled:
            return TopologyStatus("disabled", "topology_disabled")
        if not self._config.configured:
            return TopologyStatus("unhealthy", "topology_config_invalid")
        try:
            self._client.ping()
            self._client.images.get(self._config.runtime_image)
            self._client.images.get(self._config.proxy_image)
        except Exception:
            return TopologyStatus("unhealthy", "image_missing")
        private = _find_or_none(self._client.networks, self._config.private_network)
        uplink = _find_or_none(self._client.networks, self._config.uplink_network)
        if private is None or uplink is None:
            return TopologyStatus("not_deployed", "network_missing")
        for network, internal in ((private, True), (uplink, False)):
            if not _is_owned(network, self._config, "network"):
                return TopologyStatus("conflict", "resource_conflict")
            if (getattr(network, "attrs", {}) or {}).get("Internal") is not internal:
                return TopologyStatus("unhealthy", "network_policy_invalid")
        proxy = _find_or_none(self._client.containers, self._config.proxy_container)
        if proxy is None:
            return TopologyStatus("not_deployed", "proxy_missing")
        if not _is_owned(proxy, self._config, "egress-proxy"):
            return TopologyStatus("conflict", "resource_conflict")
        if not _proxy_matches_topology(proxy, self._config):
            return TopologyStatus("unhealthy", "proxy_container_invalid")
        peers = self._private_peer_summary(private)
        if peers.has_unknown_peer:
            return TopologyStatus("conflict", "network_has_unknown_peers")
        if verify_public_egress:
            if not self._public_egress_verifier(self._client, self._config):
                return TopologyStatus(
                    "unhealthy",
                    "public_egress_failed",
                    active_transient_count=peers.active_transient_count,
                    stale_transient_count=peers.stale_transient_count,
                    public_egress="failed",
                )
            return TopologyStatus(
                "ready",
                active_transient_count=peers.active_transient_count,
                stale_transient_count=peers.stale_transient_count,
                public_egress="passed",
            )
        return TopologyStatus(
            "ready",
            active_transient_count=peers.active_transient_count,
            stale_transient_count=peers.stale_transient_count,
        )

    def stop(self) -> TopologyStatus:
        if not self._config.enabled:
            return TopologyStatus("disabled", "topology_disabled")
        proxy = _find_or_none(self._client.containers, self._config.proxy_container)
        if proxy is None:
            return TopologyStatus("not_deployed", "proxy_missing")
        if not _is_owned(proxy, self._config, "egress-proxy"):
            return TopologyStatus("conflict", "resource_conflict")
        try:
            proxy.stop()
        except Exception:
            return TopologyStatus("unhealthy", "proxy_stop_failed")
        return TopologyStatus("not_deployed", "proxy_stopped")

    def reset(self) -> TopologyStatus:
        if not self._config.enabled:
            return TopologyStatus("disabled", "topology_disabled")
        try:
            containers = self._client.containers.list(all=True)
        except Exception:
            return TopologyStatus("unhealthy", "docker_unavailable")

        transient: list[tuple[Any, Literal["active", "stale", "unknown"]]] = []
        for container in containers:
            labels = _labels(container)
            if (
                labels.get(MANAGED_LABEL) == MANAGED_VALUE
                and labels.get(TOPOLOGY_LABEL) == self._config.topology_id
                and labels.get(PROJECT_LABEL) == self._config.project
                and labels.get(KIND_LABEL) in _TRANSIENT_KINDS
            ):
                transient.append((container, _classify_transient(container, self._config)))
        active = [container for container, state in transient if state == "active"]
        if active:
            return TopologyStatus("conflict", "active_transient_container", len(active))
        stale_running = [
            container for container, state in transient
            if state == "stale" and _is_running(container)
        ]
        if stale_running:
            return TopologyStatus(
                "conflict",
                "stale_transient_container",
                stale_transient_count=len(stale_running),
            )
        if any(state == "unknown" for _container, state in transient):
            return TopologyStatus("conflict", "transient_identity_invalid")

        try:
            proxy = _find_or_none(self._client.containers, self._config.proxy_container)
            if proxy is not None:
                if not _is_owned(proxy, self._config, "egress-proxy"):
                    return TopologyStatus("conflict", "resource_conflict")

            networks = []
            for name, internal in (
                (self._config.private_network, True),
                (self._config.uplink_network, False),
            ):
                network = _find_or_none(self._client.networks, name)
                if network is None:
                    continue
                if not _is_owned(network, self._config, "network"):
                    return TopologyStatus("conflict", "resource_conflict")
                attrs = getattr(network, "attrs", {}) or {}
                if attrs.get("Internal") is not internal:
                    return TopologyStatus("conflict", "network_policy_invalid")
                if self._private_peer_summary(network).has_unknown_peer:
                    return TopologyStatus("conflict", "network_has_unknown_peers")
                networks.append(network)

            for container, _state in transient:
                container.remove(force=True)
            if proxy is not None:
                proxy.remove(force=True)
            for network in networks:
                network.remove()
        except Exception:
            return TopologyStatus("unhealthy", "topology_reset_failed")
        return TopologyStatus("not_deployed", "topology_reset")

    def _ensure_network(self, name: str, *, internal: bool) -> Any | TopologyStatus:
        network = _find_or_none(self._client.networks, name)
        if network is None:
            try:
                return self._client.networks.create(
                    name,
                    internal=internal,
                    labels=managed_labels(self._config, "network"),
                )
            except Exception:
                return TopologyStatus("unhealthy", "network_create_failed")
        if not _is_owned(network, self._config, "network"):
            return TopologyStatus("conflict", "resource_conflict")
        attrs = getattr(network, "attrs", {}) or {}
        if attrs.get("Internal") is not internal:
            return TopologyStatus("conflict", "network_policy_invalid")
        return network

    def _private_peer_summary(self, network: Any) -> _PrivatePeerSummary:
        peers = (getattr(network, "attrs", {}) or {}).get("Containers") or {}
        active = 0
        stale = 0
        for container_id, details in peers.items():
            name = str((details or {}).get("Name", "")).lstrip("/")
            if name == self._config.proxy_container:
                continue
            container = _find_or_none(self._client.containers, str(container_id))
            if container is None:
                return _PrivatePeerSummary(active, stale, True)
            state = _classify_transient(container, self._config)
            if state == "unknown":
                return _PrivatePeerSummary(active, stale, True)
            if state == "active":
                active += 1
            else:
                stale += 1
        return _PrivatePeerSummary(active, stale)


def _config_image(container: Any) -> str:
    return str((getattr(container, "attrs", {}) or {}).get("Config", {}).get("Image", ""))


def _proxy_matches_topology(container: Any, config: LocalSkillTopologyConfig) -> bool:
    attrs = getattr(container, "attrs", {}) or {}
    networks = set(attrs.get("NetworkSettings", {}).get("Networks", {}))
    ports = attrs.get("HostConfig", {}).get("PortBindings") or {}
    return (
        _is_owned(container, config, "egress-proxy")
        and _config_image(container) == config.proxy_image
        and _is_running(container)
        and networks == {config.private_network, config.uplink_network}
        and not ports
    )


def _is_running(container: Any) -> bool:
    attrs = getattr(container, "attrs", {}) or {}
    if "Running" in attrs.get("State", {}):
        return bool(attrs["State"]["Running"])
    return getattr(container, "status", "") == "running"


def _classify_transient(
    container: Any, config: LocalSkillTopologyConfig,
) -> Literal["active", "stale", "unknown"]:
    if not _is_owned(container, config):
        return "unknown"
    labels = _labels(container)
    if labels.get(KIND_LABEL) not in _TRANSIENT_KINDS:
        return "unknown"
    if not _is_running(container):
        return "stale"
    created_at = _transient_created_at(container)
    if created_at is None:
        return "unknown"
    threshold = max(1, config.transient_timeout_seconds) + _TRANSIENT_STALE_GRACE_SECONDS
    return "stale" if time.time() - created_at > threshold else "active"


def _transient_created_at(container: Any) -> float | None:
    value = _labels(container).get("erp.local-skill.created-at", "")
    try:
        timestamp = float(value)
    except (TypeError, ValueError):
        return None
    return timestamp if timestamp >= 0 else None


def _verify_public_egress(client: Any, config: LocalSkillTopologyConfig) -> bool:
    """Run one fixed, bounded request through the managed proxy.

    This check is never part of the default status path. Its target, command,
    network, proxy and resource limits are project-owned constants rather than
    deployment or model input.
    """

    probe = None
    probe_name = f"erp-skill-public-egress-{time.time_ns():x}"
    try:
        probe = client.containers.create(
            image=config.runtime_image,
            command=["python", "-I", "-B", "-c", _PUBLIC_EGRESS_PROBE],
            entrypoint=[],
            name=probe_name,
            network=config.private_network,
            user="65532:65532",
            read_only=True,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            pids_limit=64,
            mem_limit="256m",
            nano_cpus=500_000_000,
            tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
            working_dir="/tmp",
            environment={
                "HTTP_PROXY": config.proxy_url,
                "HTTPS_PROXY": config.proxy_url,
                "NO_PROXY": "",
            },
            labels={
                **managed_labels(config, "health-probe"),
                "erp.local-skill.created-at": str(int(time.time())),
            },
        )
        probe.reload()
        networks = (getattr(probe, "attrs", {}) or {}).get("NetworkSettings", {}).get("Networks", {})
        if set(networks) != {config.private_network}:
            return False
        probe.start()
        completion = probe.wait(timeout=10)
        if completion.get("StatusCode") != 0:
            return False
        output = probe.logs(stdout=True, stderr=False)
        if len(output) > 8192:
            return False
        payload = json.loads(output)
        return isinstance(payload, dict) and payload.get("status") == 200
    except Exception:
        return False
    finally:
        if probe is not None:
            try:
                probe.remove(force=True)
            except Exception:
                pass


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Manage the Local Skill Docker topology")
    parser.add_argument("--action", required=True, choices=("Start", "Status", "Stop", "Reset"))
    parser.add_argument("--verify-public-egress", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    from ..config import get_web_capability_settings

    config = get_web_capability_settings().local_skill_topology_config
    if not config.enabled:
        status = TopologyStatus("disabled", "topology_disabled")
    elif not config.configured:
        status = TopologyStatus("unhealthy", "topology_config_invalid")
    else:
        try:
            import docker

            client = docker.from_env(timeout=10)
        except Exception:
            status = TopologyStatus("unhealthy", "docker_unavailable")
        else:
            manager = LocalSkillTopologyManager(config, client)
            action = args.action.lower()
            if action == "start":
                status = manager.start()
            elif action == "status":
                status = manager.status(verify_public_egress=args.verify_public_egress)
            elif action == "stop":
                status = manager.stop()
            else:
                status = manager.reset()
            try:
                client.close()
            except Exception:
                pass
    payload = {
        "state": status.state,
        "diagnostic_code": status.diagnostic_code,
        "active_transient_count": status.active_transient_count,
        "stale_transient_count": status.stale_transient_count,
        "public_egress": status.public_egress,
    }
    print(json.dumps(payload, ensure_ascii=True) if args.json else payload)
    return 0 if status.state in {"disabled", "not_deployed", "ready"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
