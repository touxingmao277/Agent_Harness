"""本地测试 ERP 的 FastAPI 应用工厂。"""
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import DEFAULT_DATABASE_URL, reset_enabled
from .database import create_database_engine, create_session_factory, session_dependency
from .models import Base
from .models import Supplier
from .responses import success
from .seed import reset_database


def _error_response(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"code": status_code, "message": message, "data": None},
    )


def create_app(database_url: str | None = None) -> FastAPI:
    """创建测试 ERP 应用，配置数据库生命周期、错误映射和业务路由。"""
    engine = create_database_engine(database_url or DEFAULT_DATABASE_URL)
    session_factory = create_session_factory(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="Local Test ERP", version="0.1.0", lifespan=lifespan)
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.get_session = session_dependency(session_factory)
    Base.metadata.create_all(engine)
    with session_factory() as session:
        if (session.scalar(select(func.count()).select_from(Supplier)) or 0) == 0:
            reset_database(session)
    if engine.url.database not in (None, ":memory:"):
        engine.dispose()

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        message = str(exc.detail)
        return _error_response(exc.status_code, message)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        return _error_response(400, details or "Invalid request")

    @app.exception_handler(IntegrityError)
    async def integrity_exception_handler(
        _request: Request, _exc: IntegrityError
    ) -> JSONResponse:
        return _error_response(409, "A record violates a unique or related-data constraint")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return success({"status": "ok"})

    if reset_enabled():
        from .routes.admin import router as admin_router

        app.include_router(admin_router)

    from .routes.parts import router as parts_router
    from .routes.orders import router as orders_router
    from .routes.suppliers import router as suppliers_router
    from .routes.inventory import router as inventory_router

    app.include_router(suppliers_router)
    app.include_router(parts_router)
    app.include_router(orders_router)
    app.include_router(inventory_router)

    return app


app = create_app()
