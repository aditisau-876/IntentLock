"""Metadata, capabilities and cross-project dashboard statistics."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import settings
from ..constants import (
    CRITERION_STATUSES,
    EVIDENCE_LAYERS,
    EVIDENCE_TYPES,
    PRIORITIES,
    SUPPORTED_LANGUAGES,
    TEST_OUTCOMES,
    VERIFICATION_METHODS,
)
from ..db import get_db
from ..deps import require_user
from ..models import Project, User
from ..services.reporting import build_dashboard
from ..services.runner import docker_status
from ..services import supabase_auth, supabase_storage

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/meta")
def meta() -> dict:
    return {
        "product": {"name": "IntentLock", "tagline": "Prove what your AI coding agent actually built."},
        "version": settings.version,
        "environment": settings.environment,
        "statuses": list(CRITERION_STATUSES),
        "priorities": list(PRIORITIES),
        "verification_methods": list(VERIFICATION_METHODS),
        "test_outcomes": list(TEST_OUTCOMES),
        "evidence_layers": list(EVIDENCE_LAYERS),
        "evidence_types": list(EVIDENCE_TYPES),
        "supported_languages": sorted(set(SUPPORTED_LANGUAGES.values())),
        "features": {
            "llm_configured": settings.llm_configured,
            "auth_enabled": settings.auth_enabled,
            "auth_provider": "supabase" if supabase_auth.configured() else "not_configured",
            "database_provider": "supabase_postgres" if settings.database_url.startswith(("postgresql", "postgres")) else "local_sqlite",
            "repository_storage": "supabase_storage" if supabase_storage.enabled() else "local_disk",
            "docker_tests_enabled": settings.enable_docker_tests,
            "max_upload_mb": settings.max_upload_bytes // (1024 * 1024),
            "max_files": settings.analysis_max_files,
        },
        "test_runner": docker_status(),
    }


@router.get("/dashboard")
def dashboard(
    db: Session = Depends(get_db), user: User | None = Depends(require_user)
) -> dict:
    query = db.query(Project)
    if settings.auth_enabled and user is not None:
        query = query.filter(Project.user_id == user.id)
    projects = query.order_by(Project.updated_at.desc()).all()
    data = build_dashboard(db, [project.id for project in projects])
    names = {project.id: project.name for project in projects}
    for item in data["recent_activity"]:
        item["project_name"] = names.get(item["project_id"], "Unknown project")
    for item in data["recent_repositories"]:
        item["project_name"] = names.get(item["project_id"], "Unknown project")
    for item in data["latest_reports"]:
        item["project_name"] = names.get(item["project_id"], "Unknown project")
    data["project_list"] = [
        {"id": project.id, "name": project.name, "updated_at": project.updated_at.isoformat()}
        for project in projects
    ]
    return data
