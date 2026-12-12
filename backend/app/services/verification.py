"""The verification pipeline shared by the API and the test runner."""

from __future__ import annotations

from sqlalchemy.orm import Session
from pathlib import Path
import hashlib

from ..config import settings
from ..errors import AppError
from ..models import Criterion, Evidence, Project, TestCase, TestCriterionLink, VerificationReport, utcnow
from .ai_reasoning import explain_results
from .matching import build_profile, candidate_symbols, map_tests
from .queries import latest_analysis_run, latest_test_execution, load_inventory, outcome_map, project_criteria
from .traceability import CriterionResult, EvidenceItem, build_traceability


def refresh_test_links(db: Session, project: Project, inventory, criteria: list[Criterion]) -> int:
    """Recompute which tests exercise which criteria (criteria may have changed)."""
    criterion_ids = [criterion.id for criterion in criteria]
    if not criterion_ids:
        return 0
    db.query(TestCriterionLink).filter(
        TestCriterionLink.criterion_id.in_(criterion_ids)
    ).delete(synchronize_session=False)
    profiles = [build_profile(criterion) for criterion in criteria]
    evidence_symbols = {
        profile.criterion_id: {
            match.symbol.name for match in candidate_symbols(profile, inventory.symbols)
        }
        for profile in profiles
    }
    links = map_tests(profiles, inventory.tests, evidence_symbols)

    # Resolve node ids against the stored test cases of the latest analysis run.
    analysis = latest_analysis_run(db, project.id)
    if analysis is None:
        return 0
    cases = {
        case.node_id: case
        for case in db.query(TestCase).filter(TestCase.analysis_run_id == analysis.id).all()
    }
    created = 0
    for link in links:
        case = cases.get(link.node_id)
        if not case:
            continue
        db.add(
            TestCriterionLink(
                test_case_id=case.id,
                criterion_id=link.criterion_id,
                confidence=link.confidence,
                rationale=link.rationale,
                concepts=link.concepts,
            )
        )
        created += 1
    return created


def _source_hash(repository_root: str, relative_path: str) -> str:
    if not repository_root or not relative_path:
        return ""
    root = Path(repository_root).resolve()
    candidate = (root / relative_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return ""
    if not candidate.is_file():
        return ""
    try:
        return hashlib.sha256(candidate.read_bytes()).hexdigest()
    except OSError:
        return ""


def inventory_run_id(inventory, db, project) -> str:  # pragma: no cover - compatibility shim
    analysis = latest_analysis_run(db, project.id)
    return analysis.id if analysis else ""


async def verify_project(
    db: Session, project: Project, *, use_llm: bool = True
) -> tuple[list[CriterionResult], list[str]]:
    analysis = latest_analysis_run(db, project.id)
    if analysis is None:
        raise AppError(
            "Analyse a repository before running verification.", status_code=400, code="no_analysis"
        )
    criteria = project_criteria(db, project)
    if not criteria:
        raise AppError(
            "Compile a requirement into acceptance criteria first.",
            status_code=400,
            code="no_criteria",
        )

    inventory = load_inventory(db, analysis)
    execution = latest_test_execution(db, project.id)
    outcomes = outcome_map(execution)
    refresh_test_links(db, project, inventory, criteria)
    db.flush()

    results = build_traceability(criteria, inventory, outcomes)
    warnings: list[str] = []

    ai_explanations: dict[str, str] = {}
    if use_llm and settings.llm_configured:
        ai_explanations, error = await explain_results(results)
        if error:
            warnings.append(f"AI explanation unavailable: {error}")

    # Each verification is an immutable run. Evidence from earlier runs remains
    # queryable and is never overwritten by a later analysis.
    execution = latest_test_execution(db, project.id)
    verification_run = VerificationReport(
        project_id=project.id,
        analysis_run_id=analysis.id,
        execution_id=execution.id if execution else None,
        summary={},
        payload={},
    )
    db.add(verification_run)
    db.flush()

    by_id = {criterion.id: criterion for criterion in criteria}
    repository_root = analysis.repository_version.root_path if analysis.repository_version else ""
    for result in results:
        criterion = by_id[result.criterion_id]
        criterion.status = result.status
        criterion.confidence = result.confidence
        criterion.reason = result.reason
        explanation = ai_explanations.get(result.code)
        if explanation:
            # Narrative evidence only: it never influences the status above.
            result.evidence.append(
                EvidenceItem(
                    criterion_id=result.criterion_id,
                    layer="ai",
                    evidence_type="ai_reasoning",
                    file_path="",
                    symbol_name="",
                    line_start=1,
                    line_end=1,
                    explanation=explanation,
                    confidence=0.5,
                )
            )
        for item in result.evidence:
            db.add(
                Evidence(
                    criterion_id=item.criterion_id,
                    analysis_run_id=analysis.id,
                    verification_run_id=verification_run.id,
                    layer=item.layer,
                    evidence_type=item.evidence_type,
                    file_path=item.file_path,
                    source_hash=_source_hash(repository_root, item.file_path),
                    symbol_name=item.symbol_name,
                    line_start=item.line_start,
                    line_end=item.line_end,
                    explanation=item.explanation,
                    confidence=item.confidence,
                    concept=item.concept,
                    related_tests=item.related_tests,
                    test_outcome=item.test_outcome,
                )
            )


    project.updated_at = utcnow()
    db.commit()
    return results, warnings


def persist_report_snapshot(db: Session, project: Project, results: list[CriterionResult]) -> None:
    """Finalize the immutable verification-run snapshot created by verify_project."""
    from .queries import latest_test_execution

    analysis = latest_analysis_run(db, project.id)
    execution = latest_test_execution(db, project.id)
    run = (
        db.query(VerificationReport)
        .filter(VerificationReport.project_id == project.id)
        .order_by(VerificationReport.created_at.desc())
        .first()
    )
    if run is None:
        return
    total = len(results)
    counts = {
        status: sum(1 for result in results if result.status == status)
        for status in ("satisfied", "partial", "missing", "unverified")
    }
    run.analysis_run_id = analysis.id if analysis else None
    run.execution_id = execution.id if execution else None
    run.summary = {
        "total_criteria": total,
        **counts,
        "implementation_coverage": round(sum(1 for result in results if result.implementation_found) / total * 100, 1) if total else 0.0,
        "test_coverage": round(sum(1 for result in results if result.test_verified) / total * 100, 1) if total else 0.0,
        "verification_coverage": round(counts["satisfied"] / total * 100, 1) if total else 0.0,
    }
    run.payload = {"criteria": [{"code": result.code, "status": result.status} for result in results]}
    db.commit()
