"""FastAPI application factory."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from .. import __version__
from ..audit import AuditLogger
from ..config import DataFerryConfig, load_config
from ..db.registry import DatabaseRegistry
from ..errors import DataFerryError
from .routes import require_api_key, router


@asynccontextmanager
async def _lifespan(app: FastAPI):
    yield
    app.state.registry.dispose()


def create_app(
    config: DataFerryConfig | None = None,
    config_path: str | Path | None = None,
) -> FastAPI:
    resolved = config if config is not None else load_config(config_path or "dataferry.yml")
    registry = DatabaseRegistry(resolved)
    audit = AuditLogger(resolved.audit.path, resolved.audit.enabled)

    app = FastAPI(
        title="DataFerry",
        version=__version__,
        description="A configuration-driven multi-database data gateway.",
        lifespan=_lifespan,
    )
    app.state.config = resolved
    app.state.registry = registry
    app.state.audit = audit

    if resolved.server.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved.server.cors_origins,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["*"],
        )

    @app.exception_handler(DataFerryError)
    async def handle_dataferry_error(request: Request, exc: DataFerryError):
        audit.record(
            {
                "event": "request_error",
                "path": request.url.path,
                "error": exc.message,
                "status": exc.status_code,
            }
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.message},
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_database_error(request: Request, exc: SQLAlchemyError):
        audit.record(
            {
                "event": "database_error",
                "path": request.url.path,
                "error": type(exc).__name__,
                "status": 500,
            }
        )
        return JSONResponse(
            status_code=500,
            content={"error": "Database operation failed."},
        )

    @app.middleware("http")
    async def audit_request(request: Request, call_next):
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            audit.record(
                {
                    "event": "http_request",
                    "method": request.method,
                    "path": request.url.path,
                    "status": 500,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    "client": request.client.host if request.client else None,
                }
            )
            raise
        audit.record(
            {
                "event": "http_request",
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "client": request.client.host if request.client else None,
            }
        )
        return response

    @app.get("/health")
    def health(probe: bool = False) -> dict:
        sources: dict[str, str] = {}
        for name in registry.source_names():
            if not probe:
                sources[name] = "configured"
                continue
            try:
                registry.ping(name)
                sources[name] = "up"
            except DataFerryError:
                sources[name] = "down"
        status = "degraded" if "down" in sources.values() else "ok"
        return {"status": status, "version": __version__, "sources": sources}

    @app.get("/")
    def root() -> dict:
        return {"name": "DataFerry", "docs": "/docs", "health": "/health"}

    app.include_router(
        router,
        prefix="/v1",
        dependencies=[Depends(require_api_key)],
    )
    return app
