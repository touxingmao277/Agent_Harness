"""在下载或安装之前先分类外部 Skill 请求。"""

from urllib.parse import urlparse

from .contracts import SkillRequestType


class SkillRequestClassificationError(ValueError):
    """URL 无法安全分类到任何受支持流程时抛出的异常。"""


class SkillRequestRouter:
    """将引导文档、目录条目和 Skill 包分别路由到不同处理流程。"""

    def classify(self, *, url: str, skill_name: str = "") -> SkillRequestType:
        """依据主机名与路径把链接分流到安装说明、目录或标准包处理器。"""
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
