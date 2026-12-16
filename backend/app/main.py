import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.audit.router import router as audit_router
from app.auth.router import router as auth_router
from app.auth.tenant_directory_router import directory_router as tenant_directory_router
from app.auth.tenant_router import router as tenant_router
from app.cases.documents_router import router as case_documents_router
from app.cases.retention_router import router as cases_retention_router
from app.cases.router import router as cases_router
from app.core.config import get_settings
from app.core.database import is_transient_db_error
from app.core.logging import RequestIdMiddleware, configure_logging, get_request_id
from app.core.readiness import evaluate_readiness
from app.ingestion.reconcile_router import router as storage_reconcile_router
from app.privacy.vault import verify_pii_keyring_on_startup
from app.projects.criteria_docx_router import router as criteria_docx_router
from app.projects.criteria_router import router as criteria_router
from app.projects.memberships_router import router as memberships_router
from app.projects.router import router as projects_router
from app.reports.router import router as reports_router
from app.workflow_engine.queries_router import router as workflow_queries_router
from app.workflow_engine.router import router as workflow_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _app_lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await verify_pii_keyring_on_startup()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(
        level=settings.log_level,
        log_format=settings.log_format,
        service=settings.app_name,
        env=settings.app_env,
    )
    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        openapi_url=f"{settings.api_prefix}/openapi.json",
        docs_url=f"{settings.api_prefix}/docs",
        lifespan=_app_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition", "X-Report-Engine", "X-Request-ID"],
    )
    app.add_middleware(RequestIdMiddleware)

    async def _handle_transient_db_error(request: Request, exc: Exception) -> JSONResponse:
        if not is_transient_db_error(exc):
            raise exc
        req_id = get_request_id()
        logger.warning(
            "Transient database error during HTTP request",
            extra={
                "error_type": type(exc).__name__,
                "method": request.method,
                "path": request.url.path,
                "request_id": req_id,
            },
        )
        return JSONResponse(
            status_code=503,
            content={
                "detail": "数据库服务暂时不可用，请稍后重试",
                "request_id": req_id,
            },
            headers={"Retry-After": "2"},
        )

    app.add_exception_handler(SQLAlchemyError, _handle_transient_db_error)
    app.add_exception_handler(asyncpg.PostgresError, _handle_transient_db_error)
    app.add_exception_handler(asyncpg.InterfaceError, _handle_transient_db_error)

    app.include_router(auth_router, prefix=settings.api_prefix)
    app.include_router(tenant_router, prefix=settings.api_prefix)
    app.include_router(tenant_directory_router, prefix=settings.api_prefix)
    app.include_router(projects_router, prefix=settings.api_prefix)
    app.include_router(memberships_router, prefix=settings.api_prefix)
    app.include_router(criteria_router, prefix=settings.api_prefix)
    app.include_router(criteria_docx_router, prefix=settings.api_prefix)
    app.include_router(cases_router, prefix=settings.api_prefix)
    app.include_router(cases_retention_router, prefix=settings.api_prefix)
    app.include_router(case_documents_router, prefix=settings.api_prefix)
    app.include_router(storage_reconcile_router, prefix=settings.api_prefix)
    app.include_router(workflow_router, prefix=settings.api_prefix)
    app.include_router(workflow_queries_router, prefix=settings.api_prefix)
    app.include_router(reports_router, prefix=settings.api_prefix)
    app.include_router(audit_router, prefix=settings.api_prefix)

    @app.get(f"{settings.api_prefix}/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "service": settings.app_name,
            "env": settings.app_env,
        }

    @app.get(f"{settings.api_prefix}/ready", tags=["system"])
    async def ready() -> JSONResponse:
        all_ok, payload = await evaluate_readiness()
        return JSONResponse(status_code=200 if all_ok else 503, content=payload)

    return app


app = create_app()
