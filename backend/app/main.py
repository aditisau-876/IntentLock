"""IntentLock FastAPI application."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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
        if not settings.database_url.startswith(("postgresql", "postgres")):
            raise RuntimeError("Production requires Supabase PostgreSQL via DATABASE_URL; SQLite is not supported.")
        if settings.auth_enabled and not supabase_auth.configured():
            raise RuntimeError("Production authentication requires SUPABASE_URL and SUPABASE_ANON_KEY.")
        if not supabase_storage.enabled():
            raise RuntimeError("Production repository persistence requires SUPABASE_SERVICE_ROLE_KEY and SUPABASE_STORAGE_BUCKET.")
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    if settings.auto_create_schema:
        init_db()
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
