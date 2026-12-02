"""Configuration for the local test ERP service."""
import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "test_erp.sqlite3"
DEFAULT_DATABASE_URL = f"sqlite:///{DEFAULT_DATABASE_PATH.as_posix()}"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8081


def reset_enabled() -> bool:
    return os.getenv("TEST_ERP_ALLOW_RESET", "false").strip().lower() in {
        "1", "true", "yes", "on"
    }
