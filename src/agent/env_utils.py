"""集中读取项目运行配置。

模块首次导入时加载项目根目录的 `.env`。已有进程环境变量优先，
因此部署环境可以覆盖本地配置；修改 `.env` 后需要重启进程。
"""
import os
from pathlib import Path
from dotenv import load_dotenv


def load_env():
    """加载项目根目录的 .env 文件"""
    # 项目根目录：src/agent/../../.env
    project_root = Path(__file__).parent.parent.parent
    env_file = project_root / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)
    else:
        print(f".env file not found at {ascii(str(env_file))}")


def get_env(key: str, default: str = None) -> str:
    """获取环境变量"""
    return os.getenv(key, default)


def get_env_int(key: str, default: int = 0) -> int:
    """获取整数环境变量"""
    return int(os.getenv(key, str(default)))


def get_env_bool(key: str, default: bool = False) -> bool:
    """严格解析布尔环境变量；遇到无法识别的值时抛错，避免误启用功能。"""
    raw = os.getenv(key)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{key} must be a boolean value")


# 模块加载时自动加载 .env
load_env()
