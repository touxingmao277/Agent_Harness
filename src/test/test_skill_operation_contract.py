"""Schema contract for user-visible Skill operation states."""

import unittest

from src.agent.schema import SkillOperation


class TestSkillOperationContract(unittest.TestCase):
    def test_adapter_metadata_survives_schema_validation_without_paths(self):
        operation = SkillOperation.model_validate({
            "operation_id": "adapter-run-1", "type": "local_executable_skill", "status": "succeeded",
            "summary": "受控适配器执行完成。", "skill_ref": "public-search@1",
            "adapter_ref": "public-web-search@1", "adapter_version": "1",
        })

        payload = operation.model_dump(mode="json")
        self.assertEqual(payload["adapter_ref"], "public-web-search@1")
        self.assertNotIn("adapter_root", payload)

    def test_instruction_load_profile_survives_schema_validation(self):
        operation = SkillOperation.model_validate({
            "operation_id": "instruction-load-1",
            "type": "local_instruction_skill",
            "status": "loaded",
            "summary": "本地说明型 Skill 已加载。",
            "skill_ref": "writing-guide@1.0.0",
            "provider": "local_skill",
            "profile": "instruction_only_v1",
        })

        self.assertEqual(operation.model_dump(mode="json")["profile"], "instruction_only_v1")

    def test_remote_authentication_state_survives_schema_validation(self):
        operation = SkillOperation.model_validate({
            "operation_id": "skillhub-1",
            "type": "skillhub_service",
            "status": "authentication_required",
            "summary": "该 SkillHub 服务型 Skill 需要配置服务端访问凭据后才能运行。",
            "skill_ref": "@zcwl/multi-search-engine",
            "provider": "skillhub",
            "error_code": "skillhub_credentials_missing",
            "next_action": "configure_credentials",
        })

        payload = operation.model_dump(mode="json")
        self.assertEqual(payload["skill_ref"], "@zcwl/multi-search-engine")
        self.assertEqual(payload["provider"], "skillhub")
        self.assertEqual(payload["next_action"], "configure_credentials")
