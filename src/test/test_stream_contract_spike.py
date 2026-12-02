"""Contract probes that must stay true before changing the chat stream."""
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from src.agent.backends import sandbox_holder
from src.agent.harness import extract_final_answer


@tool(response_format="content_and_artifact")
def _chart_probe() -> tuple[str, dict]:
    """Return a chart result in the same shape planned for generate_chart."""
    return (
        "Chart generated successfully.",
        {
            "sandbox_path": "/workspace/charts/probe.png",
            "title": "Probe chart",
            "kind": "image",
            "mime_type": "image/png",
        },
    )


class TestStreamContractSpike(unittest.TestCase):
    def test_content_and_artifact_tool_response_keeps_sandbox_path_out_of_content(self):
        message = _chart_probe.invoke({"id": "call-probe", "type": "tool_call", "args": {}})

        self.assertIsInstance(message, ToolMessage)
        self.assertEqual(message.content, "Chart generated successfully.")
        self.assertEqual(
            message.artifact,
            {
                "sandbox_path": "/workspace/charts/probe.png",
                "title": "Probe chart",
                "kind": "image",
                "mime_type": "image/png",
            },
        )
        self.assertNotIn("/workspace", str(message.content))

    def test_final_answer_is_the_last_main_ai_message_without_tool_calls(self):
        messages = [
            HumanMessage(content="Analyze suppliers."),
            AIMessage(
                content="I will query the suppliers first.",
                tool_calls=[{"name": "list_suppliers", "args": {}, "id": "call-1"}],
            ),
            ToolMessage(content="54 suppliers", tool_call_id="call-1"),
            HumanMessage(
                content="A grader reviewed your work.",
                additional_kwargs={"lc_source": "rubric_grader"},
            ),
            AIMessage(content="## Supplier analysis\nUse supplier A."),
        ]

        self.assertEqual(
            extract_final_answer(messages),
            "## Supplier analysis\nUse supplier A.",
        )

    def test_final_answer_is_missing_when_no_completed_ai_message_exists(self):
        messages = [
            HumanMessage(content="Analyze suppliers."),
            AIMessage(
                content="I will query the suppliers first.",
                tool_calls=[{"name": "list_suppliers", "args": {}, "id": "call-1"}],
            ),
        ]

        self.assertIsNone(extract_final_answer(messages))

    def test_sandbox_holder_exposes_one_global_active_sandbox(self):
        previous = sandbox_holder.get_sandbox()
        first = object()
        second = object()
        try:
            sandbox_holder.set_sandbox(first)
            self.assertIs(sandbox_holder.get_sandbox(), first)
            sandbox_holder.set_sandbox(second)
            self.assertIs(sandbox_holder.get_sandbox(), second)
        finally:
            sandbox_holder.set_sandbox(previous)

