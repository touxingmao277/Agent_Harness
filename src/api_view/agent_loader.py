"""
AgentLoader 单例
持有 agent 实例、MongoDB 连接、create_config、save/get_display_messages
"""
import uuid
from typing import Optional
from datetime import datetime

from ..agent.log_utils import web_logger
from ..agent.schema import ProcurementContext
from ..agent.config import get_web_capability_settings
from ..agent.skills.registry import SkillRegistry
from .web_config import get_db


class AgentLoader:
    """Agent 加载器单例 - 管理 Agent 生命周期."""

    _instance: Optional['AgentLoader'] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self.agent = None
        self._checkpointer = None
        self._store = None
        self._mongo_client = None
        self._skill_registry_stale = False
        web_logger.info("AgentLoader initialized")

    async def initialize(self):
        """初始化 Agent（延迟加载）"""
        if self.agent is not None and not self._skill_registry_stale:
            return

        web_logger.info(
            "Reloading agent after Skill registry change..."
            if self._skill_registry_stale
            else "Initializing agent..."
        )
        try:
            self._initialize_runtime_storage()
            self.agent = await self._build_agent()
            self._skill_registry_stale = False
            web_logger.info("Agent initialized successfully")
        except Exception as e:
            web_logger.error("agent_initialization_failed")
            raise

    def _initialize_runtime_storage(self) -> None:
        """Create persistent runtime resources once and reuse them across reloads."""

        if self._checkpointer is not None and self._store is not None:
            return

        try:
            from langgraph.checkpoint.mongodb import MongoDBSaver
            from .mongodb_store import MongoDBStore
            from .web_config import MONGODB_URI, MONGODB_DB_NAME

            # 生产级存储：MongoDB 持久化
            from pymongo import MongoClient
            mongo_client = MongoClient(MONGODB_URI)
            self._checkpointer = MongoDBSaver(mongo_client)
            self._mongo_client = mongo_client
            self._store = MongoDBStore(
                uri=MONGODB_URI,
                db_name=MONGODB_DB_NAME,
                collection_name="langgraph_store",
            )
        except Exception:
            self._checkpointer = None
            self._store = None
            self._mongo_client = None
            raise

    async def _build_agent(self):
        """Build an Agent from the current enabled Skill registry records."""

        from ..agent.main_agent import create_main_agent

        context = ProcurementContext()
        active_skills = []
        if get_web_capability_settings().skill_registry_enabled:
            try:
                active_skills = await SkillRegistry(get_db().skill_registry).list_active()
            except Exception as exc:
                web_logger.warning("active_skill_registry_load_failed")
        return create_main_agent(
            user_context=context,
            checkpointer=self._checkpointer,
            store=self._store,
            active_skills=active_skills,
        )

    def mark_skill_registry_changed(self) -> None:
        """Reload active Skill instructions before the next chat request begins."""

        self._skill_registry_stale = True

    def create_config(self, thread_id: str) -> dict:
        """创建 LangGraph 运行配置"""
        return {
            "configurable": {
                "thread_id": thread_id,
            }
        }

    async def clear_thread_state(self, thread_id: str) -> None:
        """Clear persisted graph state after a terminally rejected approval."""
        if self._checkpointer is None:
            raise RuntimeError("Checkpoint storage is unavailable")
        delete_thread = getattr(self._checkpointer, "delete_thread", None)
        if not callable(delete_thread):
            raise RuntimeError("Checkpoint deletion is unavailable")
        delete_thread(thread_id)

    def generate_thread_id(self) -> str:
        """生成新的会话线程ID"""
        return str(uuid.uuid4())

    async def save_display_messages(self, thread_id: str, messages: list):
        """保存前端展示消息到 MongoDB"""
        db = get_db()
        await db.display_messages.update_one(
            {"thread_id": thread_id},
            {"$set": {"messages": messages, "updated_at": datetime.now().isoformat()}},
            upsert=True,
        )

    async def get_display_messages(self, thread_id: str) -> list:
        """获取前端展示消息"""
        db = get_db()
        doc = await db.display_messages.find_one({"thread_id": thread_id})
        raw_messages = doc.get("messages", []) if doc else []
        normalized_messages = []
        for message in raw_messages:
            if not isinstance(message, dict):
                continue
            normalized = dict(message)
            # Read legacy messages without needing a destructive migration.
            normalized["tool_calls"] = normalized.get("tool_calls", normalized.get("toolCalls", []))
            if not isinstance(normalized["tool_calls"], list):
                normalized["tool_calls"] = []
            if not isinstance(normalized.get("attachments"), list):
                normalized["attachments"] = []
            normalized.setdefault("attachments", [])
            normalized.setdefault("review", None)
            normalized["web_evidence"] = normalized.get("web_evidence", normalized.get("webEvidence", []))
            if not isinstance(normalized["web_evidence"], list):
                normalized["web_evidence"] = []
            else:
                normalized["web_evidence"] = [
                    self._normalize_web_evidence(item)
                    for item in normalized["web_evidence"]
                    if isinstance(item, dict)
                ]
            normalized["skill_operations"] = normalized.get("skill_operations", normalized.get("skillOperations", []))
            if not isinstance(normalized["skill_operations"], list):
                normalized["skill_operations"] = []
            normalized.setdefault("schema_version", 3)
            normalized_messages.append(normalized)
        return normalized_messages

    @staticmethod
    def _normalize_web_evidence(value: dict) -> dict:
        """Read old camelCase evidence while preserving only display metadata."""

        normalized = dict(value)
        normalized["searched_at"] = normalized.get("searched_at", normalized.get("searchedAt", ""))
        normalized.setdefault("intent", "general")
        normalized.setdefault("status", "success")
        sources = normalized.get("sources", [])
        normalized_sources = []
        if isinstance(sources, list):
            for source in sources:
                if not isinstance(source, dict):
                    continue
                item = dict(source)
                item["source_kind"] = item.get("source_kind", item.get("sourceKind"))
                item["official_domain_match"] = bool(
                    item.get("official_domain_match", item.get("officialDomainMatch", False))
                )
                item["fetch_status"] = item.get("fetch_status", item.get("fetchStatus"))
                item["fetched_at"] = item.get("fetched_at", item.get("fetchedAt"))
                item["published_at"] = item.get("published_at", item.get("publishedAt"))
                item["last_crawled_at"] = item.get("last_crawled_at", item.get("lastCrawledAt"))
                normalized_sources.append(item)
        normalized["sources"] = normalized_sources
        return normalized

    async def save_artifact_metadata(self, metadata: dict) -> None:
        """Persist one artifact's metadata without storing its binary in MongoDB."""
        required = {"_id", "thread_id", "storage_name", "mime_type"}
        missing = required - metadata.keys()
        if missing:
            raise ValueError(f"Artifact metadata missing required fields: {sorted(missing)}")

        db = get_db()
        document = dict(metadata)
        created_at = document.pop("created_at", datetime.now().isoformat())
        await db.artifacts.update_one(
            {"_id": document["_id"]},
            {
                "$set": document,
                "$setOnInsert": {"created_at": created_at},
            },
            upsert=True,
        )

    async def get_artifacts_by_ids(self, artifact_ids: list[str]) -> dict[str, dict]:
        """Fetch artifacts in one query, keyed by stable artifact ID."""
        if not artifact_ids:
            return {}

        db = get_db()
        cursor = db.artifacts.find({"_id": {"$in": artifact_ids}})
        artifacts: dict[str, dict] = {}
        async for document in cursor:
            document["_id"] = str(document["_id"])
            artifacts[document["_id"]] = document
        return artifacts

    async def delete_artifacts_for_thread(self, thread_id: str) -> list[dict]:
        """Return a thread's metadata and remove it from the collection."""
        db = get_db()
        cursor = db.artifacts.find({"thread_id": thread_id})
        artifacts = [document async for document in cursor]
        await db.artifacts.delete_many({"thread_id": thread_id})
        return artifacts

    async def save_conversation(self, thread_id: str, user_id: str, title: str = "新对话"):
        """保存/更新会话记录"""
        db = get_db()
        await db.conversations.update_one(
            {"thread_id": thread_id},
            {"$set": {"user_id": user_id, "title": title, "updated_at": datetime.now().isoformat()},
             "$setOnInsert": {"created_at": datetime.now().isoformat()}},
            upsert=True,
        )

    async def get_conversations(self, user_id: str) -> list:
        """获取用户的会话列表"""
        db = get_db()
        cursor = db.conversations.find({"user_id": user_id}).sort("updated_at", -1)
        conversations = []
        async for doc in cursor:
            doc["_id"] = str(doc["_id"])
            conversations.append(doc)
        return conversations

    async def delete_conversation(self, thread_id: str):
        """Delete a conversation and exactly its published artifacts."""
        from .services.artifact_service import ArtifactService, default_artifact_storage_dir

        await ArtifactService(
            storage_dir=default_artifact_storage_dir(),
            metadata_repository=self,
        ).remove_thread_artifacts(thread_id)
        db = get_db()
        await db.conversations.delete_one({"thread_id": thread_id})
        await db.display_messages.delete_one({"thread_id": thread_id})
        await db.harness_traces.delete_one({"thread_id": thread_id})

    async def save_harness_trace(self, thread_id: str, trace: list):
        """保存 Harness 阶段流转 trace 到 MongoDB（可观测/审计）

        记录 Planning → Executing → Review → Result 各阶段的流转时间线，
        以及评审器的结构化判定结果，支持事后审计"哪一步卡住了"。
        """
        db = get_db()
        await db.harness_traces.update_one(
            {"thread_id": thread_id},
            {"$set": {"trace": trace, "updated_at": datetime.now().isoformat()}},
            upsert=True,
        )


# 全局单例
agent_loader = AgentLoader()
