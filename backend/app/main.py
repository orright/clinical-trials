from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.audit.router import router as audit_router
from app.auth.router import router as auth_router
from app.auth.tenant_directory_router import directory_router as tenant_directory_router
from app.auth.tenant_router import router as tenant_router
from app.cases.documents_router import router as case_documents_router
from app.cases.retention_router import router as cases_retention_router
from app.cases.router import router as cases_router
from app.core.config import get_settings
from app.core.database import check_db_connection
from app.core.redis_client import check_redis_connection
from app.ingestion.reconcile_router import router as storage_reconcile_router
from app.projects.criteria_docx_router import router as criteria_docx_router
from app.projects.criteria_router import router as criteria_router
from app.projects.memberships_router import router as memberships_router
from app.projects.router import router as projects_router
from app.reports.router import router as reports_router
from app.workflow_engine.queries_router import router as workflow_queries_router
from app.workflow_engine.router import router as workflow_router


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        openapi_url=f"{settings.api_prefix}/openapi.json",
        docs_url=f"{settings.api_prefix}/docs",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition", "X-Report-Engine"],
    )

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
        db_ok, db_err = await check_db_connection()
        redis_ok, redis_err = await check_redis_connection()
        all_ok = db_ok and redis_ok
        payload = {
            "status": "ready" if all_ok else "degraded",
            "dependencies": {
                "postgres": {"ok": db_ok, "error": db_err},
                "redis": {"ok": redis_ok, "error": redis_err},
            },
        }
        return JSONResponse(status_code=200 if all_ok else 503, content=payload)

    return app


app = create_app()
