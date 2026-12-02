"""
MongoDB 持久化 Store（替代 InMemoryStore）

基于 LangGraph BaseStore 接口，使用 MongoDB 作为后端存储。
支持用户偏好、技能持久化等跨会话数据的持久化存储。

设计：
- 继承 BaseStore，实现 put/get/search/delete 接口
- 使用 pymongo 同步客户端（LangGraph store 需要同步接口）
- 数据格式：每个 namespace + key 组合为一条 MongoDB 文档
- 支持 TTL（可选）
"""
from typing import Any, Literal, Mapping, Optional, Sequence
from datetime import datetime

from pymongo import MongoClient
from langgraph.store.base import (
    BaseStore,
    GetOp,
    Item,
    ListNamespacesOp,
    NOT_PROVIDED,
    NotProvided,
    Op,
    PutOp,
    SearchItem,
    SearchOp,
)

from ..agent.log_utils import web_logger


class MongoDBStore(BaseStore):
    """
    MongoDB 持久化 Store

    数据存储格式：
    {
        "_id": "namespace_tuple::key",
        "namespace": ["tuple", "of", "strings"],
        "key": "item_key",
        "value": { ... },  # 任意 JSON-serializable 值
        "created_at": "2024-01-01T00:00:00",
        "updated_at": "2024-01-01T00:00:00",
    }
    """

    supports_ttl = False

    def __init__(
        self,
        uri: str = "mongodb://localhost:27017",
        db_name: str = "erp_agent",
        collection_name: str = "langgraph_store",
    ):
        super().__init__()
        self._client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        self._db = self._client[db_name]
        self._collection = self._db[collection_name]

        # 创建索引
        self._collection.create_index([("namespace", 1), ("key", 1)], unique=True)
        self._collection.create_index("updated_at")

        web_logger.info(
            f"MongoDBStore initialized: {db_name}.{collection_name}"
        )

    def _namespace_key(self, namespace: tuple[str, ...], key: str) -> str:
        """生成唯一文档 ID"""
        ns_str = "::".join(namespace)
        return f"{ns_str}::{key}"

    # ============================================================
    # 核心 CRUD 接口
    # ============================================================

    def get(
        self,
        namespace: tuple[str, ...],
        key: str,
        *,
        refresh_ttl: Optional[bool] = None,
    ) -> Optional[Item]:
        """获取单个存储项"""
        doc_id = self._namespace_key(namespace, key)
        doc = self._collection.find_one({"_id": doc_id})
        if doc is None:
            return None
        return self._doc_to_item(doc)

    def put(
        self,
        namespace: tuple[str, ...],
        key: str,
        value: Mapping[str, Any],
        index: Literal[False] | list[str] | None = None,
        *,
        ttl: float | None | NotProvided = NOT_PROVIDED,
    ) -> None:
        """写入/更新存储项"""
        if ttl not in (NOT_PROVIDED, None):
            raise NotImplementedError("TTL is not supported by MongoDBStore")

        doc_id = self._namespace_key(namespace, key)
        now = datetime.now().isoformat()

        doc = {
            "_id": doc_id,
            "namespace": list(namespace),
            "key": key,
            "value": self._serialize_value(value),
            "created_at": now,
            "updated_at": now,
        }

        # Upsert（保留 created_at）
        self._collection.update_one(
            {"_id": doc_id},
            {
                "$set": {
                    "namespace": list(namespace),
                    "key": key,
                    "value": self._serialize_value(value),
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )

    def search(
        self,
        namespace_prefix: tuple[str, ...],
        *,
        query: Optional[str] = None,
        filter: Optional[dict] = None,
        limit: int = 10,
        offset: int = 0,
        refresh_ttl: Optional[bool] = None,
    ) -> list[SearchItem]:
        """Search by namespace and filter; text query is accepted but not ranked."""
        mongo_query = self._namespace_prefix_query(namespace_prefix)

        if filter:
            for k, v in filter.items():
                mongo_query[f"value.{k}"] = v

        cursor = self._collection.find(mongo_query).sort("updated_at", -1)

        matching = [doc for doc in cursor if self._matches_namespace_prefix(doc, namespace_prefix)]
        return [self._doc_to_search_item(doc) for doc in matching[offset:offset + limit]]

    def delete(self, namespace: tuple[str, ...], key: str) -> None:
        """删除存储项"""
        doc_id = self._namespace_key(namespace, key)
        self._collection.delete_one({"_id": doc_id})

    def list_namespaces(
        self,
        *,
        prefix: Optional[tuple[str, ...]] = None,
        suffix: Optional[tuple[str, ...]] = None,
        max_depth: Optional[int] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[tuple[str, ...]]:
        """列出所有 namespace"""
        conditions = []
        if prefix:
            conditions.append(self._namespace_prefix_query(prefix))
        mongo_query = {"$and": conditions} if len(conditions) > 1 else (conditions[0] if conditions else {})
        namespaces = set()
        for doc in self._collection.find(mongo_query, {"namespace": 1}):
            full_namespace = tuple(doc.get("namespace", []))
            if suffix and (len(full_namespace) < len(suffix) or full_namespace[-len(suffix):] != suffix):
                continue
            ns = full_namespace
            if prefix and (len(ns) < len(prefix) or ns[:len(prefix)] != prefix):
                continue
            if max_depth is not None:
                ns = ns[:max_depth]
            namespaces.add(ns)

        ordered = sorted(namespaces)
        return ordered[offset:offset + limit]

    # ============================================================
    # 异步接口（委托给同步实现）
    # ============================================================

    async def aget(
        self,
        namespace: tuple[str, ...],
        key: str,
        *,
        refresh_ttl: Optional[bool] = None,
    ) -> Optional[Item]:
        return self.get(namespace, key, refresh_ttl=refresh_ttl)

    async def aput(
        self,
        namespace: tuple[str, ...],
        key: str,
        value: Mapping[str, Any],
        index: Literal[False] | list[str] | None = None,
        *,
        ttl: float | None | NotProvided = NOT_PROVIDED,
    ) -> None:
        return self.put(namespace, key, value, index=index, ttl=ttl)

    async def asearch(
        self,
        namespace_prefix: tuple[str, ...],
        *,
        query: Optional[str] = None,
        filter: Optional[dict] = None,
        limit: int = 10,
        offset: int = 0,
        refresh_ttl: Optional[bool] = None,
    ) -> list[SearchItem]:
        return self.search(
            namespace_prefix,
            query=query,
            filter=filter,
            limit=limit,
            offset=offset,
            refresh_ttl=refresh_ttl,
        )

    async def adelete(self, namespace: tuple[str, ...], key: str) -> None:
        return self.delete(namespace, key)

    async def alist_namespaces(
        self,
        *,
        prefix: Optional[tuple[str, ...]] = None,
        suffix: Optional[tuple[str, ...]] = None,
        max_depth: Optional[int] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[tuple[str, ...]]:
        return self.list_namespaces(
            prefix=prefix,
            suffix=suffix,
            max_depth=max_depth,
            limit=limit,
            offset=offset,
        )

    # ============================================================
    # 批量接口
    # ============================================================

    def batch(self, ops: Sequence[Op]) -> list[Any]:
        """Execute the LangGraph Store operation objects in order."""
        results = []
        for op in ops:
            if isinstance(op, GetOp):
                results.append(self.get(op.namespace, op.key, refresh_ttl=op.refresh_ttl))
            elif isinstance(op, PutOp):
                if op.value is None:
                    self.delete(op.namespace, op.key)
                else:
                    self.put(op.namespace, op.key, op.value, index=op.index, ttl=op.ttl)
                results.append(None)
            elif isinstance(op, SearchOp):
                results.append(
                    self.search(
                        op.namespace_prefix,
                        query=op.query,
                        filter=op.filter,
                        limit=op.limit,
                        offset=op.offset,
                        refresh_ttl=op.refresh_ttl,
                    )
                )
            elif isinstance(op, ListNamespacesOp):
                prefix = None
                suffix = None
                for condition in op.match_conditions or ():
                    if condition.match_type == "prefix":
                        prefix = condition.path
                    elif condition.match_type == "suffix":
                        suffix = condition.path
                results.append(
                    self.list_namespaces(
                        prefix=prefix,
                        suffix=suffix,
                        max_depth=op.max_depth,
                        limit=op.limit,
                        offset=op.offset,
                    )
                )
            else:
                raise TypeError(f"Unsupported LangGraph Store operation: {type(op).__name__}")
        return results

    async def abatch(self, ops: Sequence[Op]) -> list[Any]:
        return self.batch(ops)

    # ============================================================
    # 内部工具
    # ============================================================

    @staticmethod
    def _serialize_value(value: Any) -> Any:
        """序列化值（确保 JSON 兼容）"""
        if isinstance(value, (str, int, float, bool, type(None))):
            return value
        if isinstance(value, dict):
            return value
        if isinstance(value, (list, tuple)):
            return list(value)
        # 其他类型转为字符串
        return str(value)

    @staticmethod
    def _doc_to_item(doc: dict) -> Item:
        """将 MongoDB 文档转为 Item"""
        namespace = tuple(doc.get("namespace", []))
        return Item(
            namespace=namespace,
            key=doc.get("key", ""),
            value=doc.get("value"),
            created_at=doc.get("created_at", doc.get("updated_at")),
            updated_at=doc.get("updated_at", doc.get("created_at")),
        )

    @staticmethod
    def _doc_to_search_item(doc: dict) -> SearchItem:
        """Convert one MongoDB document into the BaseStore search result type."""
        namespace = tuple(doc.get("namespace", []))
        return SearchItem(
            namespace=namespace,
            key=doc.get("key", ""),
            value=doc.get("value"),
            created_at=doc.get("created_at", doc.get("updated_at")),
            updated_at=doc.get("updated_at", doc.get("created_at")),
            score=None,
        )

    @staticmethod
    def _namespace_prefix_query(prefix: tuple[str, ...]) -> dict:
        """Match ordered namespace components stored as a MongoDB string array."""
        return {f"namespace.{index}": component for index, component in enumerate(prefix)}

    @staticmethod
    def _matches_namespace_prefix(doc: dict, prefix: tuple[str, ...]) -> bool:
        namespace = tuple(doc.get("namespace", []))
        return len(namespace) >= len(prefix) and namespace[:len(prefix)] == prefix

    def close(self):
        """关闭 MongoDB 连接"""
        if self._client:
            self._client.close()
            self._client = None
