"""Requirements, acceptance criteria and the compiler endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_user, scoped_project
from ..errors import AppError, NotFoundError
from ..models import (
    Criterion,
    Evidence,
    Project,
    Requirement,
    TestCriterionLink,
    VerificationReport,
    User,
    utcnow,
)
from ..schemas import (
    CompileRequest,
    CompileResult,
    CriterionCreate,
    CriterionUpdate,
    RequirementCreate,
    RequirementOut,
)
from ..services.compiler import compile_requirement, normalise_for_comparison
from ..services.queries import project_criteria

router = APIRouter(prefix="/api/projects", tags=["requirements"])


def serialize_criterion(db: Session, criterion: Criterion) -> dict:
    evidence_count = (
        db.query(Evidence).filter(Evidence.criterion_id == criterion.id).count()
    )
    test_count = (
        db.query(TestCriterionLink)
        .filter(TestCriterionLink.criterion_id == criterion.id)
        .count()
    )
    return {
        "id": criterion.id,
        "requirement_id": criterion.requirement_id,
        "code": criterion.code,
        "text": criterion.text,
        "priority": criterion.priority,
        "verification_method": criterion.verification_method,
        "status": criterion.status,
        "confidence": round(criterion.confidence, 2),
        "reason": criterion.reason,
        "concepts": criterion.concepts or [],
        "ambiguous": criterion.ambiguous,
        "notes": criterion.notes,
        "position": criterion.position,
        "approved": criterion.approved,
        "edited": criterion.edited,
        "derived": criterion.derived,
        "evidence_count": evidence_count,
        "test_count": test_count,
    }


def _get_requirement(db: Session, project: Project, requirement_id: str) -> Requirement:
    requirement = (
        db.query(Requirement)
        .filter(Requirement.id == requirement_id, Requirement.project_id == project.id)
        .first()
    )
    if not requirement:
        raise NotFoundError("Requirement not found.")
    return requirement


def _get_criterion(db: Session, project: Project, criterion_id: str) -> Criterion:
    criterion = (
        db.query(Criterion)
        .join(Requirement, Criterion.requirement_id == Requirement.id)
        .filter(Criterion.id == criterion_id, Requirement.project_id == project.id)
        .first()
    )
    if not criterion:
        raise NotFoundError("Acceptance criterion not found.")
    return criterion


def _invalidate(db: Session, criterion: Criterion) -> None:
    """Discard evidence that no longer applies after a criterion is edited."""
    # Keep previous evidence attached to its historical verification run. A new
    # empty snapshot becomes current until the edited criterion is re-verified.
    db.add(VerificationReport(
        project_id=criterion.requirement.project_id,
        summary={},
        payload={"state": "invalidated", "reason": "criterion_edited", "criterion_id": criterion.id},
    ))
    criterion.status = "unverified"
    criterion.confidence = 0.0
    criterion.reason = "The criterion was edited, so previous evidence no longer applies."


# ------------------------------------------------------------------ requirements


@router.get("/{project_id}/requirements", response_model=list[RequirementOut])
def list_requirements(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> list[Requirement]:
    project = scoped_project(db, project_id, user)
    return (
        db.query(Requirement)
        .filter(Requirement.project_id == project.id)
        .order_by(Requirement.created_at)
        .all()
    )


@router.post(
    "/{project_id}/requirements",
    response_model=RequirementOut,
    status_code=status.HTTP_201_CREATED,
)
def create_requirement(
    project_id: str,
    payload: RequirementCreate,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> Requirement:
    project = scoped_project(db, project_id, user)
    requirement = Requirement(
        project_id=project.id,
        title=payload.title,
        description=payload.description,
    )
    db.add(requirement)
    project.updated_at = utcnow()
    db.commit()
    db.refresh(requirement)
    return requirement


@router.patch("/{project_id}/requirements/{requirement_id}", response_model=RequirementOut)
def update_requirement(
    project_id: str,
    requirement_id: str,
    payload: RequirementCreate,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> Requirement:
    project = scoped_project(db, project_id, user)
    requirement = _get_requirement(db, project, requirement_id)
    requirement.description = payload.description
    requirement.title = payload.title
    db.commit()
    db.refresh(requirement)
    return requirement


@router.delete(
    "/{project_id}/requirements/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_requirement(
    project_id: str,
    requirement_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> None:
    project = scoped_project(db, project_id, user)
    requirement = _get_requirement(db, project, requirement_id)
    db.delete(requirement)
    db.commit()


# ---------------------------------------------------------------------- compile


@router.post("/{project_id}/compile", response_model=CompileResult)
async def compile_requirements(
    project_id: str,
    payload: CompileRequest | None = None,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    payload = payload or CompileRequest()

    requirement: Requirement | None = None
    if payload.requirement_id:
        requirement = _get_requirement(db, project, payload.requirement_id)
    else:
        requirement = (
            db.query(Requirement)
            .filter(Requirement.project_id == project.id)
            .order_by(Requirement.created_at.desc())
            .first()
        )
    if requirement is None:
        raise AppError("Add a requirement before compiling.", status_code=400)

    outcome = await compile_requirement(requirement.description, use_llm=payload.use_llm)
    if not outcome.criteria:
        raise AppError(
            "The requirement could not be decomposed into acceptance criteria. "
            "Describe observable behaviour and try again.",
            status_code=422,
        )

    existing = {
        normalise_for_comparison(criterion.text): criterion
        for criterion in requirement.criteria
    }
    ordered: list[Criterion] = []
    for index, item in enumerate(outcome.criteria, start=1):
        key = normalise_for_comparison(item.text)
        criterion = existing.get(key)
        if criterion is None:
            criterion = Criterion(requirement_id=requirement.id, text=item.text)
            db.add(criterion)
        criterion.code = f"R{index}"
        criterion.position = index
        criterion.priority = item.priority
        criterion.verification_method = item.verification_method
        criterion.concepts = item.concepts
        criterion.ambiguous = item.ambiguous
        criterion.notes = item.notes
        criterion.derived = item.derived
        criterion.confidence = item.confidence
        ordered.append(criterion)
    db.flush()

    keep_ids = {criterion.id for criterion in ordered}
    for criterion in db.query(Criterion).filter(Criterion.requirement_id == requirement.id).all():
        if criterion.id not in keep_ids:
            db.delete(criterion)

    requirement.compiler_mode = outcome.compiler
    requirement.resource = outcome.resource
    requirement.ambiguities = outcome.ambiguities
    requirement.compiled_at = utcnow()
    project.updated_at = utcnow()
    db.commit()
    for criterion in ordered:
        db.refresh(criterion)

    return {
        "compiler": outcome.compiler,
        "mode": outcome.compiler,
        "requirement": RequirementOut.model_validate(requirement),
        "criteria": [serialize_criterion(db, criterion) for criterion in ordered],
        "ambiguities": outcome.ambiguities,
        "warnings": outcome.warnings,
    }


# --------------------------------------------------------------------- criteria


@router.get("/{project_id}/criteria")
def list_criteria(
    project_id: str,
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=200),
    requirement_id: str | None = None,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> list[dict]:
    project = scoped_project(db, project_id, user)
    criteria = project_criteria(db, project)
    if requirement_id:
        criteria = [c for c in criteria if c.requirement_id == requirement_id]
    if status_filter:
        criteria = [c for c in criteria if c.status == status_filter]
    if q:
        needle = q.lower()
        criteria = [
            c for c in criteria if needle in c.text.lower() or needle in c.code.lower()
        ]
    return [serialize_criterion(db, criterion) for criterion in criteria]


@router.post("/{project_id}/criteria", status_code=status.HTTP_201_CREATED)
def create_criterion(
    project_id: str,
    payload: CriterionCreate,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    requirement = (
        db.query(Requirement)
        .filter(Requirement.project_id == project.id)
        .order_by(Requirement.created_at.desc())
        .first()
    )
    if requirement is None:
        raise AppError("Create a requirement before adding criteria.", status_code=400)
    position = len(requirement.criteria) + 1
    criterion = Criterion(
        requirement_id=requirement.id,
        code=payload.code or f"R{position}",
        text=payload.text.strip(),
        priority=payload.priority,
        verification_method=payload.verification_method,
        position=position,
        approved=True,
        edited=True,
    )
    db.add(criterion)
    db.commit()
    db.refresh(criterion)
    return serialize_criterion(db, criterion)


@router.patch("/{project_id}/criteria/{criterion_id}")
def update_criterion(
    project_id: str,
    criterion_id: str,
    payload: CriterionUpdate,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    criterion = _get_criterion(db, project, criterion_id)
    text_changed = payload.text is not None and payload.text.strip() != criterion.text
    if payload.text is not None:
        criterion.text = payload.text.strip()
    if payload.priority is not None:
        criterion.priority = payload.priority
    if payload.verification_method is not None:
        criterion.verification_method = payload.verification_method
    if payload.notes is not None:
        criterion.notes = payload.notes
    if payload.approved is not None:
        criterion.approved = payload.approved
    if text_changed:
        criterion.edited = True
        criterion.approved = False
        criterion.concepts = []
        _invalidate(db, criterion)
    db.commit()
    db.refresh(criterion)
    return serialize_criterion(db, criterion)


@router.delete("/{project_id}/criteria/{criterion_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_criterion(
    project_id: str,
    criterion_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> None:
    project = scoped_project(db, project_id, user)
    criterion = _get_criterion(db, project, criterion_id)
    db.delete(criterion)
    db.commit()


@router.post("/{project_id}/criteria/{criterion_id}/approve")
def approve_criterion(
    project_id: str,
    criterion_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    criterion = _get_criterion(db, project, criterion_id)
    criterion.approved = True
    db.commit()
    db.refresh(criterion)
    return serialize_criterion(db, criterion)


@router.post("/{project_id}/criteria/approve-all")
def approve_all(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    criteria = project_criteria(db, project)
    for criterion in criteria:
        criterion.approved = True
    db.commit()
    return {"approved": len(criteria)}
