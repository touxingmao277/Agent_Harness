"""Server-owned capability profiles for downloaded local Skill packages.

This module classifies metadata only.  It never runs package code and a
package declaration cannot expand the service-owned execution policy.
"""

from __future__ import annotations

from enum import StrEnum
import re

import yaml
from pydantic import BaseModel

from .execution_contracts import parse_execution_manifest


_FRONTMATTER = re.compile(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", re.DOTALL)


class CapabilityProfile(StrEnum):
    INSTRUCTION_ONLY_V1 = "instruction_only_v1"
    PYTHON_STDLIB_JSON_V1 = "python_stdlib_json_v1"
    PYTHON_LOCKED_DEPS_JSON_V1 = "python_locked_deps_json_v1"


class CapabilityProfileResult(BaseModel):
    """The service's classification of one staged package."""

    profile: CapabilityProfile | None
    load_ready: bool
    execution_ready: bool
    error_code: str | None = None
    execution_manifest: dict | None = None


def _frontmatter(skill_markdown: str) -> dict | None:
    if not isinstance(skill_markdown, str):
        return None
    matched = _FRONTMATTER.match(skill_markdown)
    if matched is None:
        return None
    try:
        parsed = yaml.safe_load(matched.group(1))
    except yaml.YAMLError:
        return None
    return parsed if isinstance(parsed, dict) else None


def resolve_capability_profile(
    skill_markdown: str,
    *,
    dependencies: list[str],
) -> CapabilityProfileResult:
    """Classify a valid SKILL.md into a supported, server-owned profile.

    A package without an execution declaration is instruction-only.  A package
    which attempts an unsupported execution declaration is rejected rather
    than silently treated as either executable or instruction-only.
    """

    frontmatter = _frontmatter(skill_markdown)
    if frontmatter is None:
        return CapabilityProfileResult(
            profile=None,
            load_ready=False,
            execution_ready=False,
            error_code="profile_unknown",
        )
    if "erp_agent" not in frontmatter:
        return CapabilityProfileResult(
            profile=CapabilityProfile.INSTRUCTION_ONLY_V1,
            load_ready=True,
            execution_ready=False,
            error_code="instruction_only",
        )

    try:
        execution = parse_execution_manifest(skill_markdown)
    except ValueError:
        return CapabilityProfileResult(
            profile=None,
            load_ready=False,
            execution_ready=False,
            error_code="profile_unknown",
        )

    if dependencies:
        return CapabilityProfileResult(
            profile=CapabilityProfile.PYTHON_STDLIB_JSON_V1,
            load_ready=False,
            execution_ready=False,
            error_code="dependencies_unsupported",
            execution_manifest=execution.model_dump(mode="json"),
        )
    return CapabilityProfileResult(
        profile=CapabilityProfile.PYTHON_STDLIB_JSON_V1,
        load_ready=True,
        execution_ready=True,
        execution_manifest=execution.model_dump(mode="json"),
    )
