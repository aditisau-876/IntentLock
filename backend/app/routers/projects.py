"""Project CRUD and per-project summaries."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import require_user, scoped_project
from ..models import Criterion, Project, Repository, Requirement, User, utcnow
from ..schemas import ProjectCreate, ProjectUpdate
from ..services.supabase_storage import delete_archive

router = APIRouter(prefix="/api/projects", tags=["projects"])


def project_summary(db: Session, project: Project) -> dict:
    criteria = (
        db.query(Criterion)
        .join(Requirement, Criterion.requirement_id == Requirement.id)
        .filter(Requirement.project_id == project.id)
        .all()
    )
    counts = {"satisfied": 0, "partial": 0, "missing": 0, "unverified": 0}
    for criterion in criteria:
        counts[criterion.status] = counts.get(criterion.status, 0) + 1
    total = len(criteria)
    repository = db.query(Repository).filter(Repository.project_id == project.id).first()
    version = repository.latest_version if repository else None
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "created_at": project.created_at.isoformat(),
        "updated_at": project.updated_at.isoformat(),
        "criteria": total,
        **counts,
        "verification_coverage": round(counts["satisfied"] / total * 100, 1) if total else 0.0,
        "repository": (
            {
                "name": repository.name,
                "version": version.version_number if version else None,
                "file_count": version.file_count if version else 0,
                "languages": version.languages if version else [],
                "uploaded_at": version.uploaded_at.isoformat() if version else None,
            }
            if repository
            else None
        ),
    }


@router.get("")
def list_projects(
    db: Session = Depends(get_db), user: User | None = Depends(require_user)
) -> list[dict]:
    query = db.query(Project)
    if settings.auth_enabled and user is not None:
        query = query.filter(Project.user_id == user.id)
    projects = query.order_by(Project.updated_at.desc()).all()
    return [project_summary(db, project) for project in projects]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = Project(
        name=payload.name,
        description=payload.description,
        user_id=user.id if user else None,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project_summary(db, project)


@router.get("/{project_id}")
def get_project(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    return project_summary(db, project)


@router.patch("/{project_id}")
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    if payload.name is not None:
        project.name = payload.name.strip()
    if payload.description is not None:
        project.description = payload.description
    project.updated_at = utcnow()
    db.commit()
    return project_summary(db, project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> None:
    project = scoped_project(db, project_id, user)
    repository = db.query(Repository).filter(Repository.project_id == project.id).first()
    if repository:
        for version in repository.versions:
            if version.storage_path:
                delete_archive(version.storage_path)
    db.delete(project)
    db.commit()
    shutil.rmtree(Path(settings.upload_dir) / project_id, ignore_errors=True)
