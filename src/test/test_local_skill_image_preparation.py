"""本地 Skill 镜像准备测试：验证输入校验和安全失败状态。"""

import unittest
from unittest.mock import Mock

from src.agent.skills.image_preparation import (
    ImagePreparationRequest,
    prepare_images,
)


_RUNTIME = "python@sha256:" + "a" * 64
_BASE = "python@sha256:" + "b" * 64
_REGISTRY = "registry@sha256:" + "c" * 64
_PROXY_DIGEST = "sha256:" + "d" * 64


def valid_request(**overrides):
    values = {
        "runtime_image": _RUNTIME,
        "base_image": _BASE,
        "registry_image": _REGISTRY,
        "proxy_repository": "erp-skill-egress-proxy",
    }
    values.update(overrides)
    return ImagePreparationRequest(**values)


class FakeDocker:
    def __init__(self, *, final_image=True):
        self.images = Mock()
        self.containers = Mock()
        self.registry = Mock()
        self.registry.attrs = {
            "NetworkSettings": {"Ports": {"5000/tcp": [{"HostPort": "45123"}]}}
        }
        self.containers.run.return_value = self.registry
        self.images.push.return_value = '{"aux":{"Digest":"' + _PROXY_DIGEST + '"}}'
        self.images.build.return_value = (Mock(), [])

        def get_image(reference):
            if "@" + _PROXY_DIGEST in reference:
                if not final_image:
                    raise RuntimeError("not found")
            return Mock()

        self.images.get.side_effect = get_image


class TestImagePreparation(unittest.TestCase):
    def test_rejects_floating_base_image_before_docker_calls(self):
        docker = FakeDocker()

        result = prepare_images(valid_request(base_image="python:3.13-slim"), docker)

        self.assertFalse(result.verified)
        self.assertEqual(result.diagnostic_code, "base_image_not_digest_pinned")
        docker.containers.run.assert_not_called()
        docker.images.build.assert_not_called()

    def test_registry_is_loopback_only_and_final_digest_is_verified(self):
        docker = FakeDocker()

        result = prepare_images(valid_request(), docker)

        self.assertTrue(result.verified)
        self.assertEqual(
            result.proxy_repo_digest,
            "localhost:45123/erp-skill-egress-proxy@" + _PROXY_DIGEST,
        )
        self.assertEqual(result.runtime_image, _RUNTIME)
        self.assertEqual(result.base_image, _BASE)
        registry_kwargs = docker.containers.run.call_args.kwargs
        self.assertEqual(registry_kwargs["ports"], {"5000/tcp": ("127.0.0.1", None)})
        self.assertEqual(registry_kwargs["image"], _REGISTRY)
        self.assertEqual(
            docker.images.build.call_args.kwargs["buildargs"],
            {"PYTHON_BASE_IMAGE": _BASE},
        )
        self.assertEqual(docker.images.pull.call_args.args[0], result.proxy_repo_digest)
        self.assertEqual(docker.images.get.call_args_list[-1].args[0], result.proxy_repo_digest)
        docker.registry.remove.assert_called_once_with(force=True)
        self.assertEqual(docker.images.remove.call_count, 2)
    def test_missing_final_repo_digest_fails_and_still_cleans_up(self):
        docker = FakeDocker(final_image=False)

        result = prepare_images(valid_request(), docker)

        self.assertFalse(result.verified)
        self.assertEqual(result.diagnostic_code, "proxy_repo_digest_unavailable")
        docker.registry.remove.assert_called_once_with(force=True)
        self.assertEqual(docker.images.remove.call_count, 2)
