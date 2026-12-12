"""Test discovery, isolated execution and execution history."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import require_user, scoped_project
from ..errors import AppError, NotFoundError
from ..models import (
    Project,
    Repository,
    TestCase,
    TestCriterionLink,
    TestExecution,
    TestResult,
    User,
    utcnow,
)
from ..schemas import TestExecutionOut, TestRunRequest
from ..services.matching import VERIFYING_TEST_THRESHOLD
from ..services.queries import latest_analysis_run, latest_test_execution, project_criteria
from ..services.runner import docker_status, run_pytest_in_docker
from ..services.traceability import summarise
from ..services.verification import verify_project

router = APIRouter(prefix="/api/projects", tags=["tests"])


def _repository_root(db: Session, project: Project) -> Path:
    repository = db.query(Repository).filter(Repository.project_id == project.id).first()
    version = repository.latest_version if repository else None
    if version is None:
        raise AppError("Upload a repository first.", status_code=400, code="no_repository")
    root = Path(version.root_path)
    if not root.is_dir():
        raise AppError(
            "The uploaded repository is no longer available on disk. Upload it again.",
            status_code=409,
            code="repository_missing",
        )
    return root


@router.get("/{project_id}/tests")
def list_tests(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    analysis = latest_analysis_run(db, project.id)
    if analysis is None:
        return {"tests": [], "summary": {}, "runner": docker_status()}

    cases = (
        db.query(TestCase)
        .filter(TestCase.analysis_run_id == analysis.id)
        .order_by(TestCase.file_path, TestCase.line_start)
        .all()
    )
    links = db.query(TestCriterionLink).filter(
        TestCriterionLink.test_case_id.in_([case.id for case in cases])
    ).all() if cases else []
    links_by_case: dict[str, list[TestCriterionLink]] = {}
    for link in links:
        links_by_case.setdefault(link.test_case_id, []).append(link)

    execution = latest_test_execution(db, project.id)
    outcomes = {result.node_id: result for result in execution.results} if execution else {}

    payload = []
    for case in cases:
        case_links = links_by_case.get(case.id, [])
        result = outcomes.get(case.node_id)
        payload.append(
            {
                "id": case.id,
                "node_id": case.node_id,
                "file_path": case.file_path,
                "name": case.name,
                "class_name": case.class_name,
                "language": case.language,
                "framework": case.framework,
                "line_start": case.line_start,
                "line_end": case.line_end,
                "markers": case.markers or [],
                "criterion_ids": [link.criterion_id for link in case_links],
                "criterion_links": [
                    {
                        "criterion_id": link.criterion_id,
                        "confidence": round(link.confidence, 2),
                        "verifying": link.confidence >= VERIFYING_TEST_THRESHOLD,
                        "rationale": link.rationale,
                    }
                    for link in case_links
                ],
                "last_outcome": result.outcome if result else "not_executed",
                "last_message": result.message if result else "",
            }
        )

    counts = {"passed": 0, "failed": 0, "skipped": 0, "error": 0, "not_executed": 0}
    for item in payload:
        counts[item["last_outcome"]] = counts.get(item["last_outcome"], 0) + 1

    return {
        "tests": payload,
        "summary": {
            "discovered": len(payload),
            "executable": sum(1 for item in payload if item["language"] == "python"),
            **counts,
            "last_execution": execution.status if execution else None,
            "last_execution_at": execution.started_at.isoformat() if execution else None,
        },
        "runner": docker_status(),
    }


@router.get("/{project_id}/tests/runner")
def runner_status(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    scoped_project(db, project_id, user)
    return docker_status()


@router.post("/{project_id}/tests/run")
async def run_tests(
    project_id: str,
    payload: TestRunRequest,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    root = _repository_root(db, project)
    analysis = latest_analysis_run(db, project.id)

    started = utcnow()
    outcome = run_pytest_in_docker(root, payload.node_ids)

    cases = {}
    if analysis:
        cases = {
            case.node_id: case
            for case in db.query(TestCase).filter(TestCase.analysis_run_id == analysis.id).all()
        }

    execution = TestExecution(
        project_id=project.id,
        analysis_run_id=analysis.id if analysis else None,
        status=outcome.status,
        runner=outcome.runner,
        image=outcome.image or settings.docker_image,
        selected_tests=payload.node_ids,
        summary=outcome.summary(),
        log=(outcome.stdout or "")[-20000:],
        error=(outcome.message or outcome.stderr or "")[:4000],
        duration_ms=outcome.duration_ms,
        started_at=started,
        finished_at=utcnow(),
    )
    db.add(execution)
    db.flush()

    recorded = set()
    for record in outcome.results:
        case = cases.get(record.node_id)
        db.add(
            TestResult(
                execution_id=execution.id,
                test_case_id=case.id if case else None,
                node_id=record.node_id[:500],
                outcome=record.outcome,
                duration_ms=record.duration_ms,
                message=record.message[:4000],
                output=record.output[:8000],
            )
        )
        recorded.add(record.node_id)
    for node_id in payload.node_ids:
        if node_id in recorded:
            continue
        case = cases.get(node_id)
        db.add(
            TestResult(
                execution_id=execution.id,
                test_case_id=case.id if case else None,
                node_id=node_id[:500],
                outcome="not_executed",
                message=outcome.message or "The test was not executed.",
            )
        )
    db.commit()
    db.refresh(execution)

    verification = None
    warnings: list[str] = []
    if outcome.results and project_criteria(db, project):
        results, warnings = await verify_project(db, project, use_llm=False)
        verification = summarise(results)

    return {
        "execution": TestExecutionOut.model_validate(execution),
        "message": outcome.message,
        "verification": verification,
        "warnings": warnings,
    }


@router.get("/{project_id}/tests/executions")
def list_executions(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> list[dict]:
    project = scoped_project(db, project_id, user)
    executions = (
        db.query(TestExecution)
        .filter(TestExecution.project_id == project.id)
        .order_by(TestExecution.started_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": execution.id,
            "status": execution.status,
            "runner": execution.runner,
            "image": execution.image,
            "selected": execution.selected_tests or [],
            "summary": execution.summary or {},
            "duration_ms": execution.duration_ms,
            "started_at": execution.started_at.isoformat(),
            "finished_at": execution.finished_at.isoformat() if execution.finished_at else None,
            "error": execution.error,
        }
        for execution in executions
    ]


@router.get("/{project_id}/tests/executions/{execution_id}")
def get_execution(
    project_id: str,
    execution_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    execution = (
        db.query(TestExecution)
        .filter(TestExecution.id == execution_id, TestExecution.project_id == project.id)
        .first()
    )
    if not execution:
        raise NotFoundError("Test execution not found.")
    return {
        "id": execution.id,
        "status": execution.status,
        "runner": execution.runner,
        "image": execution.image,
        "selected": execution.selected_tests or [],
        "summary": execution.summary or {},
        "log": execution.log,
        "error": execution.error,
        "duration_ms": execution.duration_ms,
        "started_at": execution.started_at.isoformat(),
        "finished_at": execution.finished_at.isoformat() if execution.finished_at else None,
        "results": [
            {
                "node_id": result.node_id,
                "outcome": result.outcome,
                "duration_ms": result.duration_ms,
                "message": result.message,
                "output": result.output,
            }
            for result in execution.results
        ],
    }
