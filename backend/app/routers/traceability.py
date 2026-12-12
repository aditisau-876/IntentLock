"""Verification, traceability and graph endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_user, scoped_project
from ..models import User
from ..services.graph import build_graph
from ..services.reporting import build_report
from ..services.traceability import summarise
from ..services.verification import persist_report_snapshot, verify_project

router = APIRouter(prefix="/api/projects", tags=["traceability"])


@router.post("/{project_id}/verify")
async def verify(
    project_id: str,
    use_llm: bool = Query(default=True),
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    results, warnings = await verify_project(db, project, use_llm=use_llm)
    persist_report_snapshot(db, project, results)
    return {
        "criteria": [result.as_dict() for result in results],
        "summary": summarise(results),
        "warnings": warnings,
        "report": build_report(db, project),
    }


@router.get("/{project_id}/traceability")
def get_traceability(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    report = build_report(db, project)
    return {
        "criteria": report["criteria"],
        "summary": report["summary"],
        "analysis": report["analysis"],
        "execution": report["execution"],
    }


@router.get("/{project_id}/graph")
def get_graph(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    return build_graph(db, project)
