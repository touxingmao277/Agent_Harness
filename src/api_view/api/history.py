"""
历史会话管理
会话列表 / 消息查询 / 会话删除
"""
from fastapi import APIRouter, Query

from ..agent_loader import agent_loader
from ...agent.schema import Attachment
from ..services.artifact_service import ArtifactService, default_artifact_storage_dir

router = APIRouter(prefix="/api/history", tags=["history"])
artifact_service = ArtifactService(
    storage_dir=default_artifact_storage_dir(),
    metadata_repository=agent_loader,
)


@router.get("")
async def list_conversations(user_id: str = Query(default="default_user")):
    """获取会话列表"""
    conversations = await agent_loader.get_conversations(user_id)
    return {"conversations": conversations}


@router.get("/{thread_id}/messages")
async def get_messages(thread_id: str):
    """获取指定会话的消息列表"""
    messages = await agent_loader.get_display_messages(thread_id)
    artifact_ids = [
        artifact_id
        for message in messages
        if message.get("role") == "assistant"
        for artifact_id in message.get("attachments", [])
        if isinstance(artifact_id, str)
    ]
    artifacts = await agent_loader.get_artifacts_by_ids(list(dict.fromkeys(artifact_ids)))
    unavailable_count = 0
    serialized_messages = []
    for message in messages:
        serialized = dict(message)
        attachment_refs = serialized.get("attachments", [])
        resolved_attachments = []
        for artifact_id in attachment_refs:
            metadata = artifacts.get(artifact_id)
            artifact_path = artifact_service.path_for_metadata(metadata) if metadata else None
            if artifact_path is None or not artifact_path.is_file():
                unavailable_count += 1
                continue
            try:
                resolved_attachments.append(
                    Attachment(
                        id=artifact_id,
                        kind=metadata.get("kind", "image"),
                        title=metadata["title"],
                        file_name=metadata.get("filename", ""),
                        url=f"/api/artifacts/{artifact_id}",
                        download_url=f"/api/artifacts/{artifact_id}?download=1",
                        mime_type=metadata["mime_type"],
                        size=metadata["size"],
                    ).to_api_dict()
                )
            except (KeyError, ValueError):
                unavailable_count += 1
        serialized["attachments"] = resolved_attachments
        serialized_messages.append(serialized)
    return {
        "thread_id": thread_id,
        "messages": serialized_messages,
        "attachmentUnavailableCount": unavailable_count,
    }


@router.delete("/{thread_id}")
async def delete_conversation(thread_id: str):
    """删除会话"""
    await agent_loader.delete_conversation(thread_id)
    return {"success": True, "message": f"会话 {thread_id} 已删除"}
