"""Load only trusted builtin or explicitly active Skill instructions."""

from pathlib import Path
import re

from pydantic import ValidationError

from .contracts import SkillRecord, SkillStatus
from .execution_contracts import parse_registered_execution_manifest


_CATALOG_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")


def _read_skill(path: Path, label: str) -> str:
    try:
        content = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""
    return f"### Skill: {label}\n{content}" if content else ""


def render_active_local_execution_catalog(active_skills: list[SkillRecord]) -> str:
    """Render only validated execution metadata for active downloaded Skills.

    Package files are untrusted input.  The prompt may describe the fixed
    server-side tool contract but must never include package prose or paths.
    """

    entries: list[str] = []
    for record in active_skills:
        if record.status is not SkillStatus.ACTIVE or not record.execution_ready:
            continue
        if not _CATALOG_TOKEN.fullmatch(record.skill_id) or not _CATALOG_TOKEN.fullmatch(record.version):
            continue
        try:
            manifest = parse_registered_execution_manifest(
                record.execution_manifest,
                capability_profile=record.capability_profile,
            )
        except (TypeError, ValueError, ValidationError):
            continue
        entries.append(
            "\n".join(
                (
                    f"- {record.skill_id}@{record.version}：仅在用户明确指定 `{record.skill_id}` 时调用 "
                    "`run_local_skill`；",
                    f"  输入仅为 JSON `{{\"query\":\"<1..500 个字符>\"}}`（{manifest.input_schema}）；",
                    f"  输出为 `{manifest.output_schema}`；网络策略为 `{manifest.network_policy}`。",
                )
            )
        )
    return "\n".join(entries)


def render_active_instruction_catalog(active_skills: list[SkillRecord]) -> str:
    """Render metadata-only entries for explicitly loadable instruction Skills."""

    entries: list[str] = []
    for record in active_skills:
        if (
            record.status is not SkillStatus.ACTIVE
            or not record.load_ready
            or record.capability_profile != "instruction_only_v1"
        ):
            continue
        if not _CATALOG_TOKEN.fullmatch(record.skill_id) or not _CATALOG_TOKEN.fullmatch(record.version):
            continue
        entries.append(
            f"- {record.skill_id}@{record.version}：Profile 为 `instruction_only_v1`；"
            f"仅当用户明确指定 `{record.skill_id}` 时调用 `load_local_skill`，不执行包内代码。"
        )
    return "\n".join(entries)


def load_builtin_and_active_skill_prompt(
    skills_dir: Path,
    *,
    active_skills: list[SkillRecord],
) -> str:
    """Return prompt material from two whitelisted locations only.

    Arbitrary Markdown, staged content, and disabled package files are never
    traversed or interpreted as system instructions.
    """

    sections: list[str] = []
    builtin_root = skills_dir / "builtin"
    if builtin_root.is_dir():
        for skill_path in sorted(builtin_root.rglob("SKILL.md")):
            section = _read_skill(skill_path, str(skill_path.relative_to(skills_dir)))
            if section:
                sections.append(section)

    catalog = render_active_local_execution_catalog(active_skills)
    if catalog:
        sections.append(f"### 本地可执行 Skill 目录\n\n{catalog}")

    instruction_catalog = render_active_instruction_catalog(active_skills)
    if instruction_catalog:
        sections.append(f"### 本地说明型 Skill 目录\n\n{instruction_catalog}")

    if not sections:
        return ""
    return "\n\n---\n\n## 可用技能 (Skills)\n\n" + "\n\n".join(sections)
