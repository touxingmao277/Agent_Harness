"""Deterministic checks that malformed tool arguments do not end the turn."""
import unittest

from langchain.agents import create_agent
from langchain.agents.middleware import TodoListMiddleware
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.messages import HumanMessage

from src.agent.harness import HarnessPhaseMiddleware


class DeterministicToolCallingModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def fake_agent_with_tool_call(arguments):
    model = DeterministicToolCallingModel(messages=iter([
        AIMessage(content="", tool_calls=[{
            "name": "write_todos",
            "args": arguments,
            "id": "todo-call-1",
            "type": "tool_call",
        }]),
        AIMessage(content="The invalid todo arguments were rejected; I can still answer."),
    ]))
    return create_agent(model=model, middleware=[TodoListMiddleware()])


class TestAgentToolRecovery(unittest.IsolatedAsyncioTestCase):
    async def test_order_status_transition_uses_status_specific_rubric(self):
        middleware = HarnessPhaseMiddleware()
        updates = middleware.before_agent({
            "messages": [HumanMessage(content="尝试将订单 1 从待审核跳级到已发货状态 2")],
        }, None)

        rubric = updates["rubric"]
        self.assertIn("order_update_status", rubric)
        self.assertIn("request_order_info", rubric)

    async def test_missing_todos_argument_returns_error_and_agent_continues(self):
        agent = fake_agent_with_tool_call({})

        result = await agent.ainvoke({"messages": [{"role": "user", "content": "Do a task"}]})

        errors = [
            message for message in result["messages"]
            if isinstance(message, ToolMessage) and message.status == "error"
        ]
        self.assertEqual(len(errors), 1)
        self.assertTrue(result["messages"][-1].content.strip())
        self.assertIn("invalid todo arguments were rejected", result["messages"][-1].content)

    async def test_invalid_todo_item_is_recoverable(self):
        agent = fake_agent_with_tool_call({"todos": [{"status": "pending"}]})

        result = await agent.ainvoke({"messages": [{"role": "user", "content": "Do a task"}]})

        self.assertTrue(any(
            isinstance(message, ToolMessage) and message.status == "error"
            for message in result["messages"]
        ))
        self.assertIn("invalid todo arguments were rejected", result["messages"][-1].content)

    async def test_empty_todo_list_is_valid_and_agent_finishes(self):
        agent = fake_agent_with_tool_call({"todos": []})

        result = await agent.ainvoke({"messages": [{"role": "user", "content": "Do a task"}]})

        self.assertFalse(any(
            isinstance(message, ToolMessage) and message.status == "error"
            for message in result["messages"]
        ))
        self.assertIn("invalid todo arguments were rejected", result["messages"][-1].content)


if __name__ == "__main__":
    unittest.main()
