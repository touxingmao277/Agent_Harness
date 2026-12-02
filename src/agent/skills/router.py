"""Classify external Skill requests before any download or installation work."""

from urllib.parse import urlparse

from .contracts import SkillRequestType


class SkillRequestClassificationError(ValueError):
    """Raised for URLs that cannot be safely classified into a supported flow."""


class SkillRequestRouter:
    """Keep bootstrap docs, catalogue entries, and packages on distinct paths."""

    def classify(self, *, url: str, skill_name: str = "") -> SkillRequestType:
        del skill_name
        if not isinstance(url, str) or not url.strip():
            raise SkillRequestClassificationError("Skill URL must not be empty")

        parsed = urlparse(url.strip())
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise SkillRequestClassificationError("Skill URL must be an absolute HTTP or HTTPS URL")

        hostname = parsed.hostname.lower()
        path = parsed.path.lower().rstrip("/")
        basename = path.rsplit("/", 1)[-1]

        if basename.endswith((".sh", ".bash")) or basename in {"install", "install.md", "skillhub.md"}:
            return SkillRequestType.CLI_BOOTSTRAP
        if basename.endswith(".md") and basename != "skill.md":
            return SkillRequestType.CLI_BOOTSTRAP
        if hostname == "skillhub.cn" or hostname.endswith(".skillhub.cn"):
            return SkillRequestType.CATALOG_SKILL
        if basename == "skill.md" or basename.endswith((".zip", ".tar", ".tgz", ".tar.gz", ".tar.bz2")):
            return SkillRequestType.PACKAGE_SKILL
        if hostname in {"github.com", "www.github.com"} and len([part for part in path.split("/") if part]) >= 2:
            return SkillRequestType.PACKAGE_SKILL

        raise SkillRequestClassificationError("无法判断该链接是安装说明、商店 Skill 还是标准 Skill 包")
