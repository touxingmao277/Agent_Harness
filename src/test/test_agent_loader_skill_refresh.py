"""Agent configuration must refresh after a local Skill is activated."""

import unittest
from unittest.mock import AsyncMock, patch

from src.api_view.agent_loader import AgentLoader


class TestAgentLoaderSkillRefresh(unittest.IsolatedAsyncioTestCase):
    async def test_stale_skill_registry_rebuilds_agent_on_next_initialize(self):
        loader = AgentLoader()
        previous_agent = loader.agent
        previous_store = getattr(loader, "_store", None)
        previous_checkpointer = getattr(loader, "_checkpointer", None)
        previous_stale = getattr(loader, "_skill_registry_stale", False)
        replacement = object()
        try:
            loader.agent = object()
            loader._store = object()
            loader._checkpointer = object()
            loader.mark_skill_registry_changed()

            with patch.object(loader, "_build_agent", new=AsyncMock(return_value=replacement)) as build_agent:
                await loader.initialize()

            build_agent.assert_awaited_once()
            self.assertIs(loader.agent, replacement)
            self.assertFalse(loader._skill_registry_stale)
        finally:
            loader.agent = previous_agent
            loader._store = previous_store
            loader._checkpointer = previous_checkpointer
            loader._skill_registry_stale = previous_stale
