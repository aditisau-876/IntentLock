"""Verification report retrieval and export."""

from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_user, scoped_project
from ..models import User, VerificationReport
from ..services.reporting import build_report, render_report_pdf

router = APIRouter(prefix="/api/projects", tags=["reports"])


def _filename(name: str, extension: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-").lower() or "intentlock"
    return f"{slug}-verification-report.{extension}"


@router.get("/{project_id}/report")
def get_report(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    return build_report(db, project)


@router.get("/{project_id}/report/export.json")
def export_json(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> Response:
    project = scoped_project(db, project_id, user)
    report = build_report(db, project)
    body = json.dumps(report, indent=2, default=str)
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{_filename(project.name, "json")}"'
        },
    )


@router.get("/{project_id}/report/export.pdf")
def export_pdf(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> Response:
    project = scoped_project(db, project_id, user)
    report = build_report(db, project)
    pdf = render_report_pdf(report)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{_filename(project.name, "pdf")}"'
        },
    )


@router.get("/{project_id}/reports")
def list_reports(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> list[dict]:
    project = scoped_project(db, project_id, user)
    reports = (
        db.query(VerificationReport)
        .filter(VerificationReport.project_id == project.id)
        .order_by(VerificationReport.created_at.desc())
        .limit(20)
        .all()
    )
    return [
        {
            "id": report.id,
            "created_at": report.created_at.isoformat(),
            "summary": report.summary or {},
            "analysis_run_id": report.analysis_run_id,
            "execution_id": report.execution_id,
        }
        for report in reports
    ]
