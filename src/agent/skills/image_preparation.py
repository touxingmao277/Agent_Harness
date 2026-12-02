"""Prepare immutable images for the managed Local Skill topology.

The module deliberately exposes a small Docker-client adapter surface so the
validation and cleanup contract can be tested without a daemon.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import uuid
from dataclasses import dataclass
from typing import Any

from .local_executor import _is_digest_pinned_image


_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


@dataclass(frozen=True)
class ImagePreparationRequest:
    runtime_image: str
    base_image: str
    registry_image: str
    proxy_repository: str = "erp-skill-egress-proxy"


@dataclass(frozen=True)
class ImagePreparationResult:
    runtime_image: str = ""
    proxy_image: str = ""
    proxy_repo_digest: str = ""
    base_image: str = ""
    verified: bool = False
    diagnostic_code: str | None = None


def _invalid(request: ImagePreparationRequest, code: str) -> ImagePreparationResult:
    return ImagePreparationResult(
        runtime_image=request.runtime_image,
        base_image=request.base_image,
        diagnostic_code=code,
    )


def _first_host_port(container: Any) -> str | None:
    ports = getattr(container, "attrs", {}).get("NetworkSettings", {}).get("Ports", {})
    bindings = ports.get("5000/tcp") or []
    if not bindings:
        return None
    return str(bindings[0].get("HostPort", "")) or None


def _extract_push_digest(push_result: Any) -> str | None:
    if isinstance(push_result, dict):
        digest = push_result.get("aux", {}).get("Digest")
        return digest if isinstance(digest, str) and _DIGEST.fullmatch(digest) else None
    if isinstance(push_result, (str, bytes)):
        text = push_result.decode("utf-8", errors="replace") if isinstance(push_result, bytes) else push_result
        for line in text.splitlines():
            try:
                payload = json.loads(line)
            except (TypeError, ValueError):
                continue
            digest = payload.get("aux", {}).get("Digest")
            if isinstance(digest, str) and _DIGEST.fullmatch(digest):
                return digest
    if hasattr(push_result, "__iter__"):
        for payload in push_result:
            if not isinstance(payload, dict):
                continue
            if payload.get("error"):
                return None
            digest = payload.get("aux", {}).get("Digest")
            if isinstance(digest, str) and _DIGEST.fullmatch(digest):
                return digest
    return None


def prepare_images(request: ImagePreparationRequest, docker_client: Any) -> ImagePreparationResult:
    """Build and verify the proxy image using only immutable inputs."""

    if not _is_digest_pinned_image(request.runtime_image):
        return _invalid(request, "runtime_image_not_digest_pinned")
    if not _is_digest_pinned_image(request.base_image):
        return _invalid(request, "base_image_not_digest_pinned")
    if not _is_digest_pinned_image(request.registry_image):
        return _invalid(request, "registry_image_not_digest_pinned")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,127}", request.proxy_repository):
        return _invalid(request, "proxy_repository_invalid")

    registry = None
    temporary_tags: list[str] = []
    try:
        docker_client.images.get(request.runtime_image)
        docker_client.images.get(request.base_image)
        docker_client.images.get(request.registry_image)
        suffix = uuid.uuid4().hex
        registry = docker_client.containers.run(
            image=request.registry_image,
            name=f"erp-skill-image-registry-{suffix}",
            detach=True,
            ports={"5000/tcp": ("127.0.0.1", None)},
            read_only=True,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
        )
        port = _first_host_port(registry)
        if not port:
            return _invalid(request, "registry_port_unavailable")

        build_tag = f"{request.proxy_repository}:prep-{suffix}"
        docker_client.images.build(
            path=".",
            dockerfile="docker/skill-egress-proxy/Dockerfile",
            buildargs={"PYTHON_BASE_IMAGE": request.base_image},
            tag=build_tag,
        )
        temporary_tags.append(build_tag)
        registry_repository = f"localhost:{port}/{request.proxy_repository}"
        registry_tag = f"{registry_repository}:prep-{suffix}"
        temporary_tags.append(registry_tag)
        docker_client.images.get(build_tag).tag(registry_repository, tag=f"prep-{suffix}")
        push_result = docker_client.images.push(
            registry_repository,
            tag=f"prep-{suffix}",
            stream=True,
            decode=True,
        )
        digest = _extract_push_digest(push_result)
        if not digest:
            return _invalid(request, "proxy_repo_digest_unavailable")

        proxy_repo_digest = f"localhost:{port}/{request.proxy_repository}@{digest}"
        docker_client.images.pull(proxy_repo_digest)
        try:
            docker_client.images.get(proxy_repo_digest)
        except Exception:
            return _invalid(request, "proxy_repo_digest_unavailable")
        return ImagePreparationResult(
            runtime_image=request.runtime_image,
            proxy_image=proxy_repo_digest,
            proxy_repo_digest=proxy_repo_digest,
            base_image=request.base_image,
            verified=True,
        )
    except Exception:
        return _invalid(request, "image_preparation_failed")
    finally:
        if registry is not None:
            try:
                registry.remove(force=True)
            except Exception:
                pass
        for temporary_tag in temporary_tags:
            try:
                docker_client.images.remove(temporary_tag, force=True)
            except Exception:
                pass


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare digest-pinned Local Skill images")
    parser.add_argument("--runtime-image", default=os.getenv("LOCAL_SKILL_RUNTIME_IMAGE", ""))
    parser.add_argument("--base-image", default=os.getenv("LOCAL_SKILL_IMAGE_BASE_IMAGE", ""))
    parser.add_argument("--registry-image", default=os.getenv("LOCAL_SKILL_IMAGE_REGISTRY_IMAGE", ""))
    parser.add_argument(
        "--proxy-repository",
        default=os.getenv("LOCAL_SKILL_PROXY_REPOSITORY", "erp-skill-egress-proxy"),
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    request = ImagePreparationRequest(
        runtime_image=args.runtime_image,
        base_image=args.base_image,
        registry_image=args.registry_image,
        proxy_repository=args.proxy_repository,
    )
    if not all(
        _is_digest_pinned_image(value)
        for value in (request.runtime_image, request.base_image, request.registry_image)
    ):
        print(json.dumps({"verified": False, "diagnostic_code": "image_inputs_not_digest_pinned"}))
        return 2
    try:
        import docker

        client = docker.from_env()
    except Exception:
        print(json.dumps({"verified": False, "diagnostic_code": "docker_unavailable"}))
        return 2
    result = prepare_images(request, client)
    print(json.dumps(result.__dict__, ensure_ascii=True))
    return 0 if result.verified else 2


if __name__ == "__main__":
    raise SystemExit(main())
