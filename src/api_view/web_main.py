"""
FastAPI 应用入口
CORS 全开、路由注册、startup/shutdown 事件
"""
import sys
import os
import asyncio
from pathlib import Path
from contextlib import asynccontextmanager

# 确保项目根目录在 path 中
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .api.chat import router as chat_router
from .api.history import router as history_router
from .api.audit import router as audit_router
from .api.diagnostics import router as diagnostics_router
from .agent_loader import agent_loader
from .services.artifact_service import (
    ArtifactService,
    ArtifactValidationError,
    default_artifact_storage_dir,
)
from .web_config import close_mongo_client
from .web_config import get_db, get_mongo_client
from .services.audit_service import AuditRepository, AuditWriter, set_active_writer, audit_retention_days_from_env
from .services.local_access import LocalReadOnlyAccessMiddleware
from ..agent.log_utils import web_logger
from ..agent.config import get_local_skill_runtime_diagnostics


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    web_logger.info("Starting ERP Agent Web Server...")
    diagnostics = get_local_skill_runtime_diagnostics()
    if diagnostics["execution_enabled"]:
        web_logger.info("Local Skill runtime configuration diagnostics: %s", diagnostics)
    try:
        retention_days = audit_retention_days_from_env()
    except ValueError:
        retention_days = 30
        web_logger.warning("invalid_audit_retention_configuration")
    audit_writer = AuditWriter(AuditRepository(get_db().skill_audit_events, retention_days), require_indexes=True)
    audit_writer.start()
    app.state.audit_writer = audit_writer
    app.state.audit_repository = audit_writer.repository
    from .services.diagnostic_service import create_basic_diagnostics
    from ..agent.config import get_web_capability_settings
    from ..mcp_server.server_config import ERP_BASE_URL
    from ..agent.config import MCP_SERVER_URL
    from ..agent.skills.docker_runtime import _docker_client
    settings = get_web_capability_settings()
    app.state.diagnostic_service = create_basic_diagnostics(
        get_mongo_client(), registry_enabled=settings.skill_registry_enabled, erp_base_url=ERP_BASE_URL,
        mcp_url=MCP_SERVER_URL,
        registry_collection=get_db().skill_registry, docker_client_factory=_docker_client,
        runtime_image=settings.local_skill_runtime_image, runtime_enabled=settings.local_skill_execution_enabled,
        active_root=Path(__file__).resolve().parents[1] / "skills" / "active",
        audit_writer=audit_writer,
    )
    set_active_writer(audit_writer)
    try:
        yield
    finally:
        web_logger.info("Shutting down ERP Agent Web Server...")
        await audit_writer.stop(timeout=2.0)
        set_active_writer(None)
        await close_mongo_client()


app = FastAPI(
    title="DeepAgent 智能采购助手",
    description="基于 Harness Engineering 架构的摩托车零部件采购智能助手 API",
    version="1.0.0",
    lifespan=lifespan,
)

# The browser UI is local-only; CORS is not an authentication mechanism.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(
    LocalReadOnlyAccessMiddleware,
    allowed_hosts={"localhost", "127.0.0.1", "::1"},
    allowed_origins={"http://localhost:3000", "http://127.0.0.1:3000"},
)

# 注册路由
app.include_router(chat_router)
app.include_router(history_router)
app.include_router(audit_router)
app.include_router(diagnostics_router)

# 文件下载目录（图表等生成文件）
DOWNLOAD_DIR = Path(__file__).resolve().parent.parent / "download"
DOWNLOAD_DIR.mkdir(exist_ok=True)
artifact_service = ArtifactService(
    storage_dir=default_artifact_storage_dir(),
    metadata_repository=agent_loader,
)


@app.get("/api/artifacts/{artifact_id}")
async def get_artifact(
    artifact_id: str,
    request: Request,
    download: bool = Query(default=False),
):
    """Serve a published artifact without exposing its storage location."""
    if set(request.query_params) - {"download"}:
        raise HTTPException(status_code=422, detail="Unsupported artifact query parameter")
    try:
        metadata, file_path = await artifact_service.open_artifact(artifact_id)
    except (ArtifactValidationError, FileNotFoundError):
        raise HTTPException(status_code=404, detail="Artifact not found") from None

    original_name = metadata.get("filename")
    if not isinstance(original_name, str) or Path(original_name).name != original_name or original_name in {".", ".."}:
        original_name = f"{artifact_id}{file_path.suffix.lower()}"
    return FileResponse(
        path=file_path,
        filename=original_name,
        media_type=metadata["mime_type"],
        content_disposition_type="attachment" if download else "inline",
    )


@app.get("/api/download/{filename}")
async def download_file(filename: str):
    """提供生成文件（图表PNG等）的HTTP下载"""
    if (
        not filename
        or filename in {".", ".."}
        or any(char in filename for char in ("/", "\\", ":"))
        or any(ord(char) < 32 or ord(char) == 127 for char in filename)
    ):
        raise HTTPException(status_code=404, detail="File not found")
    try:
        root = DOWNLOAD_DIR.resolve(strict=True)
        file_path = (root / filename).resolve(strict=True)
        file_path.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(status_code=404, detail="File not found") from None
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(
        path=str(file_path),
        filename=filename,
        media_type="application/octet-stream",
    )


@app.get("/")
async def root():
    return {"message": "DeepAgent 智能采购助手 API", "version": "1.0.0"}


@app.get("/health")
@app.get("/health/live")
async def health():
    return {"status": "ok"}


@app.get("/health/ready")
async def readiness(request: Request):
    """Return a bounded readiness summary without exposing dependency details."""
    from fastapi.responses import JSONResponse
    from ..agent.backends.sandbox_holder import get_sandbox_state

    service = getattr(request.app.state, "diagnostic_service", None)
    if service is None:
        payload = {"status": "unknown", "checked_at": None,
                   "agent_backend": get_sandbox_state(), "components": {}, "error_codes": {}}
        return JSONResponse(status_code=503, content=payload)
    loader = getattr(request.app.state, "agent_loader", agent_loader)
    if loader.agent is None:
        try:
            await loader.initialize()
        except Exception:
            snapshot = await service.get_diagnostics()
            payload = {
                "status": "unavailable",
                "checked_at": snapshot.checked_at.isoformat(),
                "agent_backend": get_sandbox_state(),
                "components": {},
                "error_codes": {"agent_backend": "agent_initialization_failed"},
            }
            return JSONResponse(status_code=503, content=payload)
    snapshot = await service.get_diagnostics()
    selected_items = {
        item.component: item
        for item in snapshot.items
        if item.component in {"mongodb", "erp", "mcp"}
    }
    components = {name: item.status for name, item in selected_items.items()}
    error_codes = {name: item.error_code for name, item in selected_items.items() if item.error_code}
    backend = get_sandbox_state()
    if backend == "docker_sandbox":
        from ..agent.backends.sandbox_holder import get_sandbox

        sandbox = get_sandbox()
        try:
            if sandbox is None or not await asyncio.wait_for(asyncio.to_thread(sandbox.ping), timeout=1.0):
                raise TimeoutError
            components["agent_backend"] = "healthy"
        except Exception:
            components["agent_backend"] = "unavailable"
            error_codes["agent_backend"] = "docker_unavailable"
    elif backend == "local_shell_unisolated":
        components["agent_backend"] = "degraded"
    else:
        components["agent_backend"] = "unavailable"
        error_codes["agent_backend"] = "sandbox_unavailable"
    if components.get("mongodb") in {"unavailable", "unknown"}:
        status = "unavailable"
    elif components.get("erp") in {"unavailable", "unknown"}:
        status = "unavailable"
    elif components.get("agent_backend") == "unavailable":
        status = "unavailable"
    elif backend == "local_shell_unisolated" or components.get("mcp") in {"unavailable", "unknown"}:
        status = "degraded"
    else:
        status = "ready"
    payload = {
        "status": status,
        "checked_at": snapshot.checked_at.isoformat(),
        "agent_backend": backend,
        "components": components,
        "error_codes": error_codes,
    }
    return JSONResponse(status_code=200 if status in {"ready", "degraded"} else 503, content=payload)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
