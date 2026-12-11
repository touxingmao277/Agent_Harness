"""Harness 评审门测试：验证任务分类、rubric 注入和阶段状态转换。"""
import unittest

from langchain_core.messages import AIMessage, HumanMessage

from src.agent.harness import HarnessPhaseMiddleware, load_harness_config
from src.agent.memory.prompts import MAIN_SYSTEM_PROMPT


class TestReviewGate(unittest.TestCase):
    def setUp(self):
        self.middleware = HarnessPhaseMiddleware()

    def _updates_for(self, content: str) -> dict:
        return self.middleware.before_agent(
            {"messages": [HumanMessage(content=content)]}, None
        ) or {}

    def test_non_business_introduction_does_not_start_review(self):
        updates = self._updates_for("你好我叫user_a")

        self.assertNotIn("rubric", updates)
        self.assertNotEqual(updates.get("phase"), "planning")

    def test_unknown_message_does_not_start_review(self):
        updates = self._updates_for("你记得我吗")

        self.assertNotIn("rubric", updates)
        self.assertNotEqual(updates.get("phase"), "planning")

    def test_inventory_request_starts_inventory_review(self):
        updates = self._updates_for("查看库存预警")

        self.assertEqual(updates["phase"], "planning")
        self.assertIn("库存工具", updates["rubric"])
        self.assertIn("不得调用 inventory_inbound 或 inventory_outbound", updates["rubric"])

    def test_inventory_lookup_wins_over_generic_query_keyword(self):
        updates = self._updates_for("查询库存")

        self.assertEqual(updates["review_task_type"], "inventory")

    def test_inventory_movement_request_uses_a_failure_aware_rubric(self):
        updates = self._updates_for("将零件 6 出库 999999 件")

        self.assertEqual(updates["phase"], "planning")
        self.assertEqual(updates["review_task_type"], "inventory_movement")
        self.assertIn("code != 200", updates["rubric"])
        self.assertIn("不得声称操作成功", updates["rubric"])
        self.assertIn("不得改成入库", updates["rubric"])

    def test_order_number_lookup_uses_read_only_review(self):
        for message in ("查询订单 PO202601001 详情", "查看订单状态"):
            with self.subTest(message=message):
                updates = self._updates_for(message)
                self.assertEqual(updates["review_task_type"], "order_lookup")
                self.assertIn("order_page", updates["rubric"])
                self.assertIn("精确匹配", updates["rubric"])
                self.assertIn("不得调用 request_order_info", updates["rubric"])

    def test_order_existence_check_with_multiple_numbers_is_read_only(self):
        updates = self._updates_for("检查采购订单是否存在 PO-MANUAL-002 与 PO-MANUAL-003")

        self.assertEqual(updates["review_task_type"], "order_lookup")
        self.assertIn("不得调用 request_order_info", updates["rubric"])

    def test_empty_order_lookup_requires_explicit_not_found_result(self):
        updates = self._updates_for("查询订单 PO-MANUAL-002")

        self.assertIn("records 为空", updates["rubric"])
        self.assertIn("未找到", updates["rubric"])

    def test_order_writes_are_not_misclassified_as_lookups(self):
        for message, task_type in (("查询订单后修改订单", "order"),
                                   ("查询订单并将状态改为已发货", "order_status")):
            with self.subTest(message=message):
                self.assertEqual(self._updates_for(message)["review_task_type"], task_type)

    def test_status_review_does_not_treat_rejection_or_readback_as_failure(self):
        rubric = self._updates_for("把订单 1 直接改为已发货")["rubric"]
        self.assertIn("拒绝是有效结果", rubric)
        self.assertIn("只读", rubric)
        self.assertIn("已发货→已收货", rubric)
        self.assertIn("不得将已完成列为已发货的下一状态", rubric)
        self.assertIn("不得自动推进", rubric)

    def test_every_whitelisted_business_type_starts_its_own_review(self):
        cases = {
            "查询所有供应商": "supplier_lookup",
            "查看供应商信用评级": "supplier",
            "查看库存预警": "inventory",
            "将零件 6 出库 999999 件": "inventory_movement",
            "创建采购订单": "order",
            "将订单状态改为已发货": "order_status",
            "生成采购趋势分析报告": "analysis",
        }

        for message, task_type in cases.items():
            with self.subTest(message=message):
                updates = self._updates_for(message)
                self.assertEqual(updates["phase"], "planning")
                self.assertEqual(updates["review_task_type"], task_type)
                self.assertTrue(updates["rubric"].strip())

    def test_default_task_is_never_reviewable(self):
        review_gate = getattr(self.middleware, "is_reviewable_task", None)
        self.assertTrue(callable(review_gate), "Harness review gate is missing")
        self.assertFalse(review_gate("default", self.middleware._config))

    def test_non_business_next_turn_clears_prior_automatic_rubric(self):
        state = {
            "messages": [
                HumanMessage(content="查看库存预警"),
                AIMessage(content="库存报告"),
                HumanMessage(content="谢谢"),
            ],
            "rubric": "旧的库存 rubric",
            "review_origin": "auto",
            "review_task_type": "inventory",
        }

        updates = self.middleware.before_agent(state, None) or {}

        self.assertIsNone(updates["rubric"])
        self.assertIsNone(updates["review_origin"])
        self.assertIsNone(updates["review_task_type"])
        self.assertNotIn("phase", updates)

    def test_non_business_turn_clears_stale_rubric_middleware_state(self):
        state = {
            "messages": [
                HumanMessage(content="查看库存预警"),
                AIMessage(content="库存报告"),
                HumanMessage(content="谢谢"),
            ],
            "rubric": "旧的库存 rubric",
            "review_origin": "auto",
            "review_task_type": "inventory",
            "_rubric_status": "satisfied",
            "_rubric_iterations": 1,
            "_rubric_evaluations": [{"result": "satisfied"}],
            "_current_grading_run_id": "old-run",
            "_active_rubric": "旧的库存 rubric",
        }

        updates = self.middleware.before_agent(state, None) or {}
        cleared_state = {**state, **updates}
        after_updates = self.middleware.after_agent(cleared_state, None) or {}

        self.assertIsNone(cleared_state["rubric"])
        self.assertIsNone(cleared_state["_rubric_status"])
        self.assertEqual(cleared_state["_rubric_evaluations"], [])
        self.assertNotIn("review_result", after_updates)

    def test_invalid_whitelist_entry_is_not_reviewable_and_logs_warning(self):
        config = {
            "review": {"reviewable_task_types": ["missing_type"]},
            "task_types": {},
            "rubrics": {"missing_type": "有效的专用 rubric"},
        }

        with self.assertLogs("agent", level="WARNING") as logs:
            self.assertFalse(self.middleware.is_reviewable_task("missing_type", config))

        self.assertIn("missing_type", "\n".join(logs.output))

    def test_explicit_forced_rubric_is_preserved_for_non_business_input(self):
        state = {
            "messages": [HumanMessage(content="普通说明")],
            "rubric": "调用方显式评审标准",
            "review_origin": "explicit",
            "force_review": True,
        }

        updates = self.middleware.before_agent(state, None) or {}

        self.assertNotIn("rubric", updates)
        self.assertEqual(updates["phase"], "planning")

    def test_order_resume_uses_last_real_business_message(self):
        state = {
            "messages": [
                HumanMessage(content="创建采购订单"),
                AIMessage(content="等待审批"),
                HumanMessage(
                    content="A grader reviewed your work.",
                    additional_kwargs={"lc_source": "rubric_grader"},
                ),
            ],
            "rubric": "旧的订单 rubric",
            "review_origin": "auto",
            "review_task_type": "order",
        }

        updates = self.middleware.before_agent(state, None) or {}

        self.assertEqual(updates["phase"], "planning")
        self.assertEqual(updates["review_task_type"], "order")

    def test_every_reviewable_rubric_requires_sourced_facts(self):
        config = load_harness_config()
        reviewable_types = config["review"]["reviewable_task_types"]

        for task_type in reviewable_types:
            with self.subTest(task_type=task_type):
                rubric = config["rubrics"][task_type]
                self.assertIn("工具返回", rubric)
                self.assertIn("不得补造", rubric)

    def test_main_prompt_keeps_non_business_messages_tool_free_and_grounded(self):
        self.assertIn("无明确采购请求", MAIN_SYSTEM_PROMPT)
        self.assertIn("不得为了满足格式、建议或内部审查要求主动调用", MAIN_SYSTEM_PROMPT)
        self.assertIn("本轮工具返回或后端明确提供", MAIN_SYSTEM_PROMPT)

    def test_main_prompt_reports_failed_business_writes_without_substitution(self):
        self.assertIn("工具返回明确失败", MAIN_SYSTEM_PROMPT)
        self.assertIn("不得声称该操作成功", MAIN_SYSTEM_PROMPT)
        self.assertIn("不得擅自改成其他写操作", MAIN_SYSTEM_PROMPT)

    def test_order_creation_uses_approval_card_without_duplicate_confirmation(self):
        self.assertIn("直接调用 `order_create` 或 `order_update`", MAIN_SYSTEM_PROMPT)
        self.assertIn("不要在正文再次询问是否确认", MAIN_SYSTEM_PROMPT)
        self.assertIn("不得计算或展示 `totalAmount`", MAIN_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
