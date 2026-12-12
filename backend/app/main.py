"""IntentLock FastAPI application."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from sqlalchemy import inspect, text
from .db import engine

from .config import settings
from .db import init_db
from .errors import register_error_handlers
from .routers import auth, meta, projects, reports, repositories, requirements, tests, traceability
from .services import supabase_auth, supabase_storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("intentlock")

DESCRIPTION = """
IntentLock independently verifies what an AI coding agent actually built.

* **Requirement compiler** turns natural language into atomic acceptance criteria
  (LLM-backed when configured, deterministic locally).
* **Repository analysis** extracts functions, classes, routes and tests from an
  uploaded ZIP with exact line numbers.
* **Traceability** layers symbol, logic, test and execution evidence to assign
  `satisfied`, `partial`, `missing` or `unverified` per criterion.
* **Isolated execution** runs selected pytest files in a locked-down container.
* **Reports** export a complete evidence trail as JSON or PDF.
"""


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.environment.lower() == "production":
        if settings.auto_create_schema:
            raise RuntimeError("Production requires AUTO_CREATE_SCHEMA=false and an explicit `alembic upgrade head` migration step.")
        if not settings.auth_enabled:
            raise RuntimeError("Production requires AUTH_ENABLED=true; anonymous shared workspaces are not supported.")
        if "*" in settings.cors_origins:
            raise RuntimeError("Production CORS_ORIGINS must list explicit frontend origins; wildcard origins are not allowed.")
        if not settings.database_url.startswith(("postgresql", "postgres")):
            raise RuntimeError("Production requires Supabase PostgreSQL via DATABASE_URL; SQLite is not supported.")
        if settings.auth_enabled and not supabase_auth.configured():
            raise RuntimeError("Production authentication requires SUPABASE_URL and SUPABASE_ANON_KEY.")
        if not supabase_storage.enabled():
            raise RuntimeError("Production repository persistence requires SUPABASE_SERVICE_ROLE_KEY and SUPABASE_STORAGE_BUCKET.")
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    if settings.auto_create_schema:
        init_db()
    elif settings.environment.lower() == "production":
        with engine.connect() as connection:
            if not inspect(connection).has_table("alembic_version"):
                raise RuntimeError("Database migrations are missing. Run `alembic upgrade head` from backend/ before starting production.")
    logger.info(
        "IntentLock %s starting (auth=%s, llm=%s, docker_tests=%s)",
        settings.version,
        settings.auth_enabled and supabase_auth.configured(),
        settings.llm_configured,
        settings.enable_docker_tests,
    )
    yield


app = FastAPI(
    title="IntentLock API",
    version=settings.version,
    description=DESCRIPTION,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
        if settings.environment.lower() == "production":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.url.path.startswith("/api/auth/"):
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("Pragma", "no-cache")
        return response


app.add_middleware(SecurityHeadersMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

register_error_handlers(app)

app.include_router(auth.router)
app.include_router(meta.router)
app.include_router(projects.router)
app.include_router(requirements.router)
app.include_router(repositories.router)
app.include_router(traceability.router)
app.include_router(tests.router)
app.include_router(reports.router)


@app.get("/health", tags=["meta"])
def health() -> dict:
    return {
        "status": "ok",
        "service": "IntentLock API",
        "version": settings.version,
        "auth_enabled": settings.auth_enabled,
        "auth_provider": "supabase" if supabase_auth.configured() else "not_configured",
        "database_provider": "supabase_postgres" if settings.database_url.startswith(("postgresql", "postgres")) else "local_sqlite",
        "repository_storage": "supabase_storage" if supabase_storage.enabled() else "local_disk",
    }


@app.get("/", tags=["meta"])
def root() -> dict:
    return {
        "name": "IntentLock API",
        "tagline": "Prove what your AI coding agent actually built.",
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/ready", tags=["meta"])
def readiness() -> dict:
    """Readiness probe: verify the database is reachable and required config exists."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning("Readiness check failed: database unavailable (%s)", type(exc).__name__)
        from fastapi import HTTPException
        raise HTTPException(status_code=503, detail="Database is unavailable.") from exc
    checks = {
        "database": "ok",
        "supabase_auth": "configured" if not settings.auth_enabled or supabase_auth.configured() else "missing",
        "repository_storage": "configured" if not settings.supabase_storage_required or supabase_storage.enabled() else "missing",
    }
    if "missing" in checks.values():
        from fastapi import HTTPException
        raise HTTPException(status_code=503, detail={"status": "not_ready", "checks": checks})
    return {"status": "ready", "checks": checks, "version": settings.version}
