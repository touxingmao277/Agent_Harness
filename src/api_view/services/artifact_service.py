"""Secure publication and lookup of files created in the active sandbox."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import UUID, uuid4

from ...agent.schema import Attachment


def default_artifact_storage_dir() -> Path:
    """Return the one configured root for published browser artifacts."""
    return Path(os.getenv("ARTIFACT_STORAGE_DIR", "data/artifacts"))


class ArtifactValidationError(ValueError):
    """Raised when a sandbox artifact is outside this service's public contract."""


class ArtifactService:
    ALLOWED_ROOTS = (PurePosixPath("/workspace/charts"), PurePosixPath("/workspace/output"))
    EXTENSION_TO_MIME = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }
    DEFAULT_MAX_BYTES = 10 * 1024 * 1024

    def __init__(self, *, storage_dir: Path, metadata_repository: Any, max_bytes: int = DEFAULT_MAX_BYTES):
        self.storage_dir = Path(storage_dir)
        self.metadata_repository = metadata_repository
        self.max_bytes = max_bytes

    async def publish_sandbox_file(
        self,
        *,
        sandbox: Any,
        sandbox_path: str,
        thread_id: str,
        message_id: str,
        title: str,
        declared_kind: str = "image",
    ) -> Attachment:
        """Copy a validated image from the current sandbox to persistent storage."""
        if declared_kind != "image":
            raise ArtifactValidationError("Only image artifacts are supported")

        source_path, mime_type = self._validate_sandbox_path(sandbox_path)
        try:
            data = sandbox.read_file_bytes(str(source_path))
        except Exception as exc:  # sandbox implementation owns its error type
            raise ArtifactValidationError("Unable to read artifact from the active sandbox") from exc
        if not isinstance(data, bytes):
            raise ArtifactValidationError("Sandbox artifact must be binary data")
        if not data:
            raise ArtifactValidationError("Sandbox artifact is empty")
        if len(data) > self.max_bytes:
            raise ArtifactValidationError("Sandbox artifact exceeds the size limit")
        if not self._matches_mime_signature(data, mime_type):
            raise ArtifactValidationError("Sandbox artifact bytes do not match its image type")

        artifact_id = str(uuid4())
        extension = self._extension_for_mime(mime_type)
        storage_name = f"{artifact_id}{extension}"
        target_path = self.storage_dir / storage_name
        temp_path = self.storage_dir / f".{artifact_id}.tmp"
        self.storage_dir.mkdir(parents=True, exist_ok=True)

        try:
            temp_path.write_bytes(data)
            temp_path.replace(target_path)
            metadata = {
                "_id": artifact_id,
                "thread_id": thread_id,
                "message_id": message_id,
                "kind": "image",
                "title": title.strip(),
                "storage_name": storage_name,
                "mime_type": mime_type,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "source": {"tool": "generate_chart"},
            }
            await self.metadata_repository.save_artifact_metadata(metadata)
        except Exception:
            temp_path.unlink(missing_ok=True)
            target_path.unlink(missing_ok=True)
            raise

        return Attachment(
            id=artifact_id,
            kind="image",
            title=title,
            url=f"/api/artifacts/{artifact_id}",
            download_url=f"/api/artifacts/{artifact_id}?download=1",
            mime_type=mime_type,
            size=len(data),
        )

    async def open_artifact(self, artifact_id: str) -> tuple[dict, Path]:
        """Return verified metadata and its persisted file path."""
        try:
            normalized_id = str(UUID(artifact_id))
        except (TypeError, ValueError) as exc:
            raise ArtifactValidationError("Artifact ID must be a UUID") from exc

        records = await self.metadata_repository.get_artifacts_by_ids([normalized_id])
        metadata = records.get(normalized_id)
        if not metadata:
            raise FileNotFoundError("Artifact metadata was not found")

        path = self.path_for_metadata(metadata)
        if path is None or not path.is_file():
            raise FileNotFoundError("Artifact file was not found")
        return metadata, path

    def path_for_metadata(self, metadata: dict) -> Path | None:
        """Validate a metadata storage name before turning it into a local path."""
        storage_name = metadata.get("storage_name", "")
        if not isinstance(storage_name, str) or Path(storage_name).name != storage_name:
            return None
        path = self.storage_dir / storage_name
        expected_mime = self.EXTENSION_TO_MIME.get(path.suffix.lower())
        if not expected_mime or metadata.get("mime_type") != expected_mime:
            return None
        return path

    async def remove_thread_artifacts(self, thread_id: str) -> None:
        """Remove exactly the published files belonging to one conversation."""
        artifacts = await self.metadata_repository.delete_artifacts_for_thread(thread_id)
        for metadata in artifacts:
            storage_name = metadata.get("storage_name", "")
            if not isinstance(storage_name, str) or Path(storage_name).name != storage_name:
                continue
            path = self.storage_dir / storage_name
            if path.suffix.lower() in self.EXTENSION_TO_MIME:
                path.unlink(missing_ok=True)

    def _validate_sandbox_path(self, sandbox_path: str) -> tuple[PurePosixPath, str]:
        if not isinstance(sandbox_path, str) or not sandbox_path.startswith("/"):
            raise ArtifactValidationError("Sandbox path must be absolute")
        path = PurePosixPath(sandbox_path)
        if ".." in path.parts or path.name in {"", "."}:
            raise ArtifactValidationError("Sandbox path is not a file path")
        if not any(path.is_relative_to(root) for root in self.ALLOWED_ROOTS):
            raise ArtifactValidationError("Sandbox path is outside allowed artifact roots")
        mime_type = self.EXTENSION_TO_MIME.get(path.suffix.lower())
        if not mime_type:
            raise ArtifactValidationError("Unsupported artifact file type")
        return path, mime_type

    @staticmethod
    def _matches_mime_signature(data: bytes, mime_type: str) -> bool:
        if mime_type == "image/png":
            return data.startswith(b"\x89PNG\r\n\x1a\n")
        if mime_type == "image/jpeg":
            return data.startswith(b"\xff\xd8\xff")
        if mime_type == "image/webp":
            return data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP"
        return False

    def _extension_for_mime(self, mime_type: str) -> str:
        for extension, known_mime in self.EXTENSION_TO_MIME.items():
            if known_mime == mime_type:
                return extension
        raise ArtifactValidationError("Unsupported artifact MIME type")
