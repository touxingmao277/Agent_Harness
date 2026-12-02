"""Async Skill lifecycle registry with an in-memory fallback for local testing."""

from datetime import datetime, timezone
from typing import Any

from .contracts import SkillRecord, SkillStatus
from .preflight import PreflightResult


class SkillRegistry:
    """Store audited versions and expose only explicitly active records."""

    def __init__(self, collection: Any | None = None) -> None:
        self._collection = collection
        self._records: dict[tuple[str, str], SkillRecord] = {}

    @staticmethod
    def _key(skill_id: str, version: str) -> tuple[str, str]:
        return skill_id, version

    async def _persist(self, record: SkillRecord) -> None:
        if self._collection is None:
            return
        payload = record.model_dump(mode="json")
        await self._collection.update_one(
            {"skill_id": record.skill_id, "version": record.version},
            {"$set": payload},
            upsert=True,
        )

    async def _get(self, skill_id: str, version: str) -> SkillRecord:
        key = self._key(skill_id, version)
        if key in self._records:
            return self._records[key]
        if self._collection is not None:
            raw = await self._collection.find_one({"skill_id": skill_id, "version": version})
            if raw:
                raw.pop("_id", None)
                record = SkillRecord.model_validate(raw)
                self._records[key] = record
                return record
        raise KeyError(f"Skill version not found: {skill_id}@{version}")

    async def stage(self, record: SkillRecord) -> SkillRecord:
        staged = record.model_copy(update={"updated_at": datetime.now(timezone.utc).isoformat()})
        self._records[self._key(staged.skill_id, staged.version)] = staged
        await self._persist(staged)
        return staged

    async def get(self, skill_id: str, version: str) -> SkillRecord:
        """Return one registered Skill version without exposing registry internals."""

        return await self._get(skill_id, version)

    async def mark_preflight(
        self,
        skill_id: str,
        version: str,
        result: PreflightResult,
    ) -> SkillRecord:
        record = await self._get(skill_id, version)
        status = SkillStatus.VALIDATED if result.passed else SkillStatus.FAILED
        updated = record.model_copy(
            update={
                "status": status,
                "preflight_summary": result.summary,
                "risks": list(dict.fromkeys([*record.risks, *result.risks])),
                "execution_manifest": result.execution_manifest,
                "capability_profile": result.capability_profile,
                "load_ready": (
                    result.load_ready
                    if result.load_ready is not None
                    else record.load_ready
                ),
                "execution_ready": (
                    result.execution_ready
                    if result.execution_ready is not None
                    else record.execution_ready
                ),
                "execution_error_code": result.execution_error_code,
                "lockfile_hash": result.lockfile_hash,
                "runtime_image_digest": result.runtime_image_digest,
                "adapter_ref": result.adapter_ref,
                "adapter_hash": result.adapter_hash,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self._records[self._key(skill_id, version)] = updated
        await self._persist(updated)
        return updated

    async def activate(self, skill_id: str, version: str) -> SkillRecord:
        record = await self._get(skill_id, version)
        if record.status not in {SkillStatus.VALIDATED, SkillStatus.INSTALLED_DISABLED}:
            raise ValueError("Only validated, disabled Skill versions can be activated")

        for key, current in list(self._records.items()):
            if current.skill_id == skill_id and current.status is SkillStatus.ACTIVE:
                demoted = current.model_copy(
                    update={
                        "status": SkillStatus.INSTALLED_DISABLED,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                self._records[key] = demoted
                await self._persist(demoted)

        active = record.model_copy(
            update={"status": SkillStatus.ACTIVE, "updated_at": datetime.now(timezone.utc).isoformat()}
        )
        self._records[self._key(skill_id, version)] = active
        await self._persist(active)
        return active

    async def rollback(self, skill_id: str) -> SkillRecord:
        candidates = [
            record
            for record in self._records.values()
            if record.skill_id == skill_id and record.status is SkillStatus.INSTALLED_DISABLED
        ]
        if not candidates:
            raise ValueError("No previously active Skill version is available for rollback")
        previous = max(candidates, key=lambda item: item.updated_at)
        return await self.activate(previous.skill_id, previous.version)

    async def list_active(self) -> list[SkillRecord]:
        if self._collection is not None:
            cursor = self._collection.find({"status": SkillStatus.ACTIVE.value})
            records: list[SkillRecord] = []
            async for raw in cursor:
                raw.pop("_id", None)
                records.append(SkillRecord.model_validate(raw))
            return sorted(records, key=lambda item: (item.skill_id, item.version))
        return sorted(
            (record for record in self._records.values() if record.status is SkillStatus.ACTIVE),
            key=lambda item: (item.skill_id, item.version),
        )

    async def get_active_executable(self, skill_id: str) -> SkillRecord:
        """Return the one ACTIVE local Skill version authorized to run code."""

        if self._collection is not None:
            cursor = self._collection.find(
                {
                    "skill_id": skill_id,
                    "status": SkillStatus.ACTIVE.value,
                    "execution_ready": True,
                }
            ).limit(2)
            matches: list[SkillRecord] = []
            async for raw in cursor:
                raw.pop("_id", None)
                matches.append(SkillRecord.model_validate(raw))
        else:
            matches = [
                record
                for record in self._records.values()
                if (
                    record.skill_id == skill_id
                    and record.status is SkillStatus.ACTIVE
                    and record.execution_ready
                )
            ]
        if not matches:
            raise KeyError(f"No executable active Skill version: {skill_id}")
        if len(matches) != 1:
            raise ValueError(f"Multiple executable active Skill versions: {skill_id}")
        return matches[0]

    async def get_active_loadable(self, skill_id: str) -> SkillRecord:
        """Return the one ACTIVE Skill version authorized for instruction loading."""

        if self._collection is not None:
            cursor = self._collection.find(
                {
                    "skill_id": skill_id,
                    "status": SkillStatus.ACTIVE.value,
                    "load_ready": True,
                }
            ).limit(2)
            matches: list[SkillRecord] = []
            async for raw in cursor:
                raw.pop("_id", None)
                matches.append(SkillRecord.model_validate(raw))
        else:
            matches = [
                record
                for record in self._records.values()
                if (
                    record.skill_id == skill_id
                    and record.status is SkillStatus.ACTIVE
                    and record.load_ready
                )
            ]
        if not matches:
            raise KeyError(f"No loadable active Skill version: {skill_id}")
        if len(matches) != 1:
            raise ValueError(f"Multiple loadable active Skill versions: {skill_id}")
        return matches[0]
