"""Verification reports, coverage measures and dashboard aggregation.

Coverage is always a plain ratio of criteria. No confidence score is ever
weighted into a percentage, so the numbers can be explained in one sentence.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..config import settings
from ..constants import STATUS_MISSING, STATUS_PARTIAL, STATUS_SATISFIED, STATUS_UNVERIFIED
from ..models import (
    AnalysisRun,
    Criterion,
    Evidence,
    Project,
    Repository,
    Requirement,
    TestCase,
    TestCriterionLink,
    TestExecution,
    VerificationReport,
    utcnow,
)
from .matching import VERIFYING_TEST_THRESHOLD
from .pdf import ACCENT, DANGER, INK, MUTED, SUCCESS, WARNING, PDFDocument

LIMITATIONS = [
    "Static analysis proves that code exists and what it does, not that it behaves correctly at runtime.",
    "A missing test is not proof that a behaviour is absent, and a failing test is not proof that the code is missing.",
    "Only pytest is executed; JavaScript/TypeScript tests are discovered but not run.",
    "Evidence matching uses capability concepts and semantic similarity, so unusual naming can reduce recall.",
]


def _pct(value: int, total: int) -> float:
    return round(value / total * 100, 1) if total else 0.0


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value else None


def latest_analysis(db: Session, project_id: str) -> AnalysisRun | None:
    return (
        db.query(AnalysisRun)
        .filter(AnalysisRun.project_id == project_id)
        .order_by(AnalysisRun.created_at.desc())
        .first()
    )


def latest_execution(db: Session, project_id: str) -> TestExecution | None:
    return (
        db.query(TestExecution)
        .filter(TestExecution.project_id == project_id)
        .order_by(TestExecution.started_at.desc())
        .first()
    )


def _outcome_map(execution: TestExecution | None) -> dict[str, dict]:
    if not execution:
        return {}
    return {
        result.node_id: {
            "outcome": result.outcome,
            "message": result.message,
            "duration_ms": result.duration_ms,
        }
        for result in execution.results
    }


def build_report(db: Session, project: Project) -> dict:
    repository = db.query(Repository).filter(Repository.project_id == project.id).first()
    version = repository.latest_version if repository else None
    analysis = latest_analysis(db, project.id)
    execution = latest_execution(db, project.id)
    outcomes = _outcome_map(execution)

    criteria = (
        db.query(Criterion)
        .join(Requirement, Criterion.requirement_id == Requirement.id)
        .filter(Requirement.project_id == project.id)
        .order_by(Criterion.position, Criterion.code)
        .all()
    )
    criterion_ids = [criterion.id for criterion in criteria]

    links_by_criterion: dict[str, list[TestCriterionLink]] = defaultdict(list)
    test_cases: dict[str, TestCase] = {}
    if criterion_ids:
        links = (
            db.query(TestCriterionLink)
            .filter(TestCriterionLink.criterion_id.in_(criterion_ids))
            .order_by(TestCriterionLink.confidence.desc())
            .all()
        )
        test_ids = {link.test_case_id for link in links}
        if test_ids:
            for case in db.query(TestCase).filter(TestCase.id.in_(test_ids)).all():
                test_cases[case.id] = case
        for link in links:
            links_by_criterion[link.criterion_id].append(link)

    criteria_payload: list[dict] = []
    implemented = tested = satisfied = 0
    counts = {STATUS_SATISFIED: 0, STATUS_PARTIAL: 0, STATUS_MISSING: 0, STATUS_UNVERIFIED: 0}

    latest_verification = (
        db.query(VerificationReport)
        .filter(VerificationReport.project_id == project.id)
        .order_by(VerificationReport.created_at.desc())
        .first()
    )
    for criterion in criteria:
        evidence = [item for item in criterion.evidence
                    if latest_verification and item.verification_run_id == latest_verification.id]
        has_implementation = any(
            item.layer == "logic" and item.evidence_type != "negative" for item in evidence
        )
        negatives = [item for item in evidence if item.evidence_type == "negative"]

        test_rows: list[dict] = []
        verified = False
        for link in links_by_criterion.get(criterion.id, []):
            case = test_cases.get(link.test_case_id)
            node_id = case.node_id if case else ""
            outcome = outcomes.get(node_id, {})
            verifying = link.confidence >= VERIFYING_TEST_THRESHOLD
            if verifying and outcome.get("outcome") == "passed":
                verified = True
            test_rows.append(
                {
                    "node_id": node_id,
                    "name": case.name if case else node_id,
                    "file_path": case.file_path if case else "",
                    "line_start": case.line_start if case else 1,
                    "confidence": round(link.confidence, 2),
                    "rationale": link.rationale,
                    "verifying": verifying,
                    "outcome": outcome.get("outcome", "not_executed"),
                    "message": outcome.get("message", ""),
                }
            )

        if has_implementation:
            implemented += 1
        if verified:
            tested += 1
        if criterion.status == STATUS_SATISFIED:
            satisfied += 1
        counts[criterion.status] = counts.get(criterion.status, 0) + 1

        missing_details: list[str] = []
        if criterion.status == STATUS_MISSING:
            missing_details.append(
                "No implementation logic matching this behaviour was found in the analysed code."
            )
        if negatives:
            missing_details.extend(item.explanation for item in negatives)
        if criterion.status == STATUS_PARTIAL and not any(t["verifying"] for t in test_rows):
            missing_details.append("No test verifies this behaviour.")
        failing = [t["node_id"] for t in test_rows if t["verifying"] and t["outcome"] in {"failed", "error"}]
        if failing:
            missing_details.append("Failing tests: " + ", ".join(failing[:5]))
        unexecuted = [
            t["node_id"] for t in test_rows if t["verifying"] and t["outcome"] == "not_executed"
        ]
        if unexecuted and not failing:
            missing_details.append("Tests not executed yet: " + ", ".join(unexecuted[:5]))

        files = sorted({item.file_path for item in evidence if item.file_path})
        criteria_payload.append(
            {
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
                "approved": criterion.approved,
                "implementation_found": has_implementation,
                "test_verified": verified,
                "files": files,
                "symbols": sorted(
                    {item.symbol_name for item in evidence if item.layer == "symbol" and item.symbol_name}
                ),
                "line_references": [
                    {
                        "file_path": item.file_path,
                        "source_hash": item.source_hash,
                        "analysis_run_id": item.analysis_run_id,
                        "verification_run_id": item.verification_run_id,
                        "symbol_name": item.symbol_name,
                        "line_start": item.line_start,
                        "line_end": item.line_end,
                    }
                    for item in evidence
                    if item.layer in {"symbol", "logic"}
                ][:12],
                "evidence": [
                    {
                        "layer": item.layer,
                        "type": item.evidence_type,
                        "file_path": item.file_path,
                        "source_hash": item.source_hash,
                        "analysis_run_id": item.analysis_run_id,
                        "verification_run_id": item.verification_run_id,
                        "symbol_name": item.symbol_name,
                        "line_start": item.line_start,
                        "line_end": item.line_end,
                        "explanation": item.explanation,
                        "confidence": round(item.confidence, 2),
                        "concept": item.concept,
                        "related_tests": item.related_tests or [],
                        "test_outcome": item.test_outcome,
                    }
                    for item in evidence
                ],
                "tests": test_rows,
                "missing_details": missing_details,
                "layers": {
                    "symbol": sum(1 for item in evidence if item.layer == "symbol"),
                    "logic": sum(1 for item in evidence if item.layer == "logic"),
                    "test": sum(1 for item in evidence if item.layer == "test"),
                    "execution": sum(1 for item in evidence if item.layer == "execution"),
                },
            }
        )

    total = len(criteria)
    summary = {
        "total_criteria": total,
        **counts,
        "implemented": implemented,
        "tested": tested,
        "implementation_coverage": _pct(implemented, total),
        "test_coverage": _pct(tested, total),
        "verification_coverage": _pct(satisfied, total),
    }

    report = {
        "project": {
            "id": project.id,
            "name": project.name,
            "description": project.description,
            "created_at": _iso(project.created_at),
        },
        "repository": (
            {
                "name": repository.name,
                "version": version.version_number if version else None,
                "uploaded_at": _iso(version.uploaded_at) if version else None,
                "file_count": version.file_count if version else 0,
                "languages": version.languages if version else [],
            }
            if repository
            else None
        ),
        "analysis": (
            {
                "id": analysis.id,
                "created_at": _iso(analysis.created_at),
                "status": analysis.status,
                "files": analysis.file_count,
                "symbols": analysis.symbol_count,
                "tests": analysis.test_count,
                "languages": analysis.languages or [],
                "unsupported_languages": analysis.unsupported_languages or [],
                "errors": analysis.errors or [],
                "warnings": analysis.warnings or [],
                "duration_ms": analysis.duration_ms,
            }
            if analysis
            else None
        ),
        "execution": (
            {
                "id": execution.id,
                "status": execution.status,
                "started_at": _iso(execution.started_at),
                "finished_at": _iso(execution.finished_at),
                "duration_ms": execution.duration_ms,
                "summary": execution.summary or {},
                "image": execution.image,
                "selected": execution.selected_tests or [],
                "error": execution.error,
            }
            if execution
            else None
        ),
        "generated_at": _iso(utcnow()),
        "summary": summary,
        "criteria": criteria_payload,
    }

    report["executive_summary"] = _executive_summary(report)
    report["recommendations"] = _recommendations(report)
    report["limitations"] = _limitations(report)
    return report


def _executive_summary(report: dict) -> str:
    summary = report["summary"]
    repository = report.get("repository") or {}
    analysis = report.get("analysis") or {}
    execution = report.get("execution") or {}
    total = summary["total_criteria"]

    if not total:
        return (
            "No acceptance criteria have been compiled for this project yet, so there is "
            "nothing to verify. Compile a requirement, upload a repository and run the "
            "verification to produce evidence."
        )

    parts = [
        f"IntentLock analysed {repository.get('name') or 'the uploaded repository'} "
        f"({analysis.get('files', 0)} files, {analysis.get('symbols', 0)} symbols, "
        f"{analysis.get('tests', 0)} tests) against {total} acceptance criteria."
    ]
    parts.append(
        f"{summary['satisfied']} satisfied, {summary['partial']} partial, "
        f"{summary['missing']} missing and {summary['unverified']} unverified."
    )
    parts.append(
        f"Implementation coverage is {summary['implementation_coverage']}%, "
        f"test coverage is {summary['test_coverage']}% and verification coverage "
        f"(satisfied) is {summary['verification_coverage']}%."
    )
    if execution:
        parts.append(
            f"The last isolated test run finished with status '{execution.get('status')}' "
            f"over {len(execution.get('selected') or [])} selected test(s)."
        )
    else:
        parts.append(
            "No isolated test run has been recorded, so no criterion can be reported as "
            "verified beyond static implementation evidence."
        )
    missing = [c["code"] for c in report["criteria"] if c["status"] == STATUS_MISSING]
    if missing:
        parts.append(
            "Criteria with no implementation evidence: " + ", ".join(missing) + "."
        )
    return " ".join(parts)


def _recommendations(report: dict) -> list[dict]:
    recommendations: list[dict] = []
    for criterion in report["criteria"]:
        status = criterion["status"]
        code = criterion["code"]
        if status == STATUS_MISSING:
            recommendations.append(
                {
                    "severity": "high",
                    "criterion": code,
                    "title": f"Implement {code}",
                    "detail": criterion["text"],
                    "action": (
                        "Add the missing behaviour and a test that asserts it. "
                        "IntentLock found the surrounding feature but not this logic."
                    ),
                }
            )
        elif status == STATUS_PARTIAL:
            failing = [t for t in criterion["tests"] if t["verifying"] and t["outcome"] in {"failed", "error"}]
            if failing:
                recommendations.append(
                    {
                        "severity": "high",
                        "criterion": code,
                        "title": f"Fix failing tests for {code}",
                        "detail": ", ".join(t["node_id"] for t in failing[:3]),
                        "action": "Investigate the failure output and repair the implementation or the test.",
                    }
                )
            elif criterion["missing_details"]:
                recommendations.append(
                    {
                        "severity": "medium",
                        "criterion": code,
                        "title": f"Verify {code} with a test",
                        "detail": criterion["missing_details"][0],
                        "action": "Add a focused test and execute it in the isolated runner.",
                    }
                )
        elif status == STATUS_UNVERIFIED:
            recommendations.append(
                {
                    "severity": "low",
                    "criterion": code,
                    "title": f"Confirm scope of {code}",
                    "detail": criterion["reason"],
                    "action": "Either the feature is out of scope or the analysis could not recognise it.",
                }
            )
        for item in criterion["evidence"]:
            if item["type"] == "negative":
                recommendations.append(
                    {
                        "severity": "high",
                        "criterion": code,
                        "title": f"Replace weak implementation in {code}",
                        "detail": item["explanation"],
                        "action": f"{item['file_path']}:{item['line_start']}",
                    }
                )
    execution = report.get("execution")
    if not execution or execution.get("status") in {"disabled", "unavailable", "image_missing"}:
        recommendations.append(
            {
                "severity": "info",
                "criterion": None,
                "title": "Record execution evidence",
                "detail": "No isolated test run is available, so criteria stay at partial at best.",
                "action": "Enable ENABLE_DOCKER_TESTS and build the runner image, then execute the selected tests.",
            }
        )
    return recommendations


def _limitations(report: dict) -> list[str]:
    limitations = list(LIMITATIONS)
    analysis = report.get("analysis") or {}
    if analysis.get("unsupported_languages"):
        languages = ", ".join(
            f"{item.get('language')} ({item.get('files')})"
            for item in analysis["unsupported_languages"][:6]
        )
        limitations.append(f"These languages were indexed but not parsed: {languages}.")
    if analysis.get("errors"):
        limitations.append(
            f"{len(analysis['errors'])} file(s) could not be parsed and are not represented in the evidence."
        )
    if not settings.llm_configured:
        limitations.append(
            "No LLM is configured, so requirement compilation and explanations used the deterministic engine."
        )
    return limitations


def render_report_pdf(report: dict) -> bytes:
    document = PDFDocument(title=f"IntentLock verification report — {report['project']['name']}")
    summary = report["summary"]

    document.text("INTENTLOCK", size=9, bold=True, color=ACCENT, gap=2)
    document.text("Verification report", size=22, bold=True, gap=2)
    document.text(report["project"]["name"], size=13, bold=True, color=INK, gap=2)
    document.text(
        f"Generated {report['generated_at']}",
        size=9,
        color=MUTED,
        gap=10,
    )

    document.heading("Executive summary", 2)
    document.text(report["executive_summary"], size=9.5, gap=8)

    document.heading("Coverage", 2)
    document.key_values(
        [
            ("Acceptance criteria", str(summary["total_criteria"])),
            ("Satisfied", str(summary["satisfied"])),
            ("Partial", str(summary["partial"])),
            ("Missing", str(summary["missing"])),
            ("Unverified", str(summary["unverified"])),
            ("Implementation coverage", f"{summary['implementation_coverage']}%"),
            ("Test coverage", f"{summary['test_coverage']}%"),
            ("Verification coverage", f"{summary['verification_coverage']}%"),
        ]
    )
    document.y -= 6

    repository = report.get("repository") or {}
    analysis = report.get("analysis") or {}
    document.heading("Project information", 2)
    document.key_values(
        [
            ("Repository", str(repository.get("name") or "not uploaded")),
            ("Version", str(repository.get("version") or "-")),
            ("Files", str(analysis.get("files", 0))),
            ("Symbols", str(analysis.get("symbols", 0))),
            ("Tests discovered", str(analysis.get("tests", 0))),
            (
                "Languages",
                ", ".join(item.get("language", "?") for item in (analysis.get("languages") or []))
                or "-",
            ),
        ]
    )
    document.y -= 6

    document.heading("Criterion results", 2)
    for criterion in report["criteria"]:
        document.status_line(
            f"{criterion['code']} · {criterion['text']}",
            criterion["status"],
            f"Confidence {criterion['confidence']:.2f} · priority {criterion['priority']} · "
            f"method {criterion['verification_method']}",
        )
        document.text(criterion["reason"], size=9, color=INK, indent=10, gap=2)
        for reference in criterion["line_references"][:6]:
            document.text(
                f"{reference['file_path']}:{reference['line_start']}-{reference['line_end']} "
                f"({reference['symbol_name']})",
                size=8.5,
                color=MUTED,
                indent=10,
                gap=0,
            )
        for test in criterion["tests"][:6]:
            label = "verifying" if test["verifying"] else "related"
            document.text(
                f"{test['outcome'].upper():12} {test['node_id']} ({label}, {test['confidence']:.2f})",
                size=8.5,
                color=SUCCESS if test["outcome"] == "passed" else MUTED,
                indent=10,
                gap=0,
            )
        for detail in criterion["missing_details"]:
            document.text(f"Gap: {detail}", size=8.5, color=DANGER, indent=10, gap=0)
        document.y -= 4

    document.heading("Recommendations", 2)
    if report["recommendations"]:
        for item in report["recommendations"][:40]:
            document.text(
                f"[{item['severity'].upper()}] {item['title']}",
                size=9,
                bold=True,
                color=WARNING if item["severity"] in {"high", "medium"} else MUTED,
                gap=1,
            )
            document.text(f"{item['detail']} — {item['action']}", size=8.5, indent=10, gap=3)
    else:
        document.text("No recommendations: every criterion has verified evidence.", size=9)

    document.heading("Limitations", 2)
    for limitation in report["limitations"]:
        document.text(f"• {limitation}", size=8.5, color=MUTED, gap=1)

    return document.render()


def store_report(
    db: Session, project: Project, payload: dict, *, analysis_id: str | None, execution_id: str | None
) -> VerificationReport:
    record = VerificationReport(
        project_id=project.id,
        analysis_run_id=analysis_id,
        execution_id=execution_id,
        summary=payload.get("summary", {}),
        payload={"generated_at": payload.get("generated_at"), "summary": payload.get("summary")},
    )
    db.add(record)
    db.flush()
    return record


def build_dashboard(db: Session, project_ids: list[str]) -> dict:
    """Aggregate real statistics across the caller's projects."""
    if not project_ids:
        return {
            "projects": 0,
            "verification_runs": 0,
            "requirements": 0,
            "criteria": 0,
            "satisfied": 0,
            "partial": 0,
            "missing": 0,
            "unverified": 0,
            "implementation_coverage": 0.0,
            "test_coverage": 0.0,
            "verification_coverage": 0.0,
            "recent_activity": [],
            "recent_repositories": [],
            "latest_reports": [],
        }

    criteria = (
        db.query(Criterion)
        .join(Requirement, Criterion.requirement_id == Requirement.id)
        .filter(Requirement.project_id.in_(project_ids))
        .all()
    )
    criterion_ids = [criterion.id for criterion in criteria]
    counts = {STATUS_SATISFIED: 0, STATUS_PARTIAL: 0, STATUS_MISSING: 0, STATUS_UNVERIFIED: 0}
    for criterion in criteria:
        counts[criterion.status] = counts.get(criterion.status, 0) + 1

    implemented = 0
    if criterion_ids:
        implemented = (
            db.query(Evidence.criterion_id)
            .filter(
                Evidence.criterion_id.in_(criterion_ids),
                Evidence.layer == "logic",
                Evidence.evidence_type != "negative",
            )
            .distinct()
            .count()
        )

    total = len(criteria)
    runs = db.query(AnalysisRun).filter(AnalysisRun.project_id.in_(project_ids)).count()
    requirements = (
        db.query(Requirement).filter(Requirement.project_id.in_(project_ids)).count()
    )

    recent_activity = []
    for run in (
        db.query(AnalysisRun)
        .filter(AnalysisRun.project_id.in_(project_ids))
        .order_by(AnalysisRun.created_at.desc())
        .limit(8)
        .all()
    ):
        recent_activity.append(
            {
                "type": "analysis",
                "id": run.id,
                "project_id": run.project_id,
                "created_at": _iso(run.created_at),
                "detail": f"{run.file_count} files · {run.symbol_count} symbols",
            }
        )
    for execution in (
        db.query(TestExecution)
        .filter(TestExecution.project_id.in_(project_ids))
        .order_by(TestExecution.started_at.desc())
        .limit(8)
        .all()
    ):
        recent_activity.append(
            {
                "type": "test_execution",
                "id": execution.id,
                "project_id": execution.project_id,
                "created_at": _iso(execution.started_at),
                "detail": f"{execution.status} · {len(execution.selected_tests or [])} selected",
            }
        )
    recent_activity.sort(key=lambda item: item["created_at"] or "", reverse=True)

    repositories = []
    for repository in (
        db.query(Repository)
        .filter(Repository.project_id.in_(project_ids))
        .order_by(Repository.updated_at.desc())
        .limit(6)
        .all()
    ):
        version = repository.latest_version
        repositories.append(
            {
                "id": repository.id,
                "project_id": repository.project_id,
                "name": repository.name,
                "uploaded_at": _iso(version.uploaded_at) if version else None,
                "file_count": version.file_count if version else 0,
                "languages": version.languages if version else [],
            }
        )

    latest_reports = []
    for report in (
        db.query(VerificationReport)
        .filter(VerificationReport.project_id.in_(project_ids))
        .order_by(VerificationReport.created_at.desc())
        .limit(6)
        .all()
    ):
        latest_reports.append(
            {
                "id": report.id,
                "project_id": report.project_id,
                "created_at": _iso(report.created_at),
                "summary": report.summary or {},
            }
        )

    return {
        "projects": len(project_ids),
        "verification_runs": runs,
        "requirements": requirements,
        "criteria": total,
        "satisfied": counts[STATUS_SATISFIED],
        "partial": counts[STATUS_PARTIAL],
        "missing": counts[STATUS_MISSING],
        "unverified": counts[STATUS_UNVERIFIED],
        "implementation_coverage": _pct(implemented, total),
        "test_coverage": _pct(counts[STATUS_SATISFIED], total),
        "verification_coverage": _pct(counts[STATUS_SATISFIED], total),
        "recent_activity": recent_activity[:8],
        "recent_repositories": repositories,
        "latest_reports": latest_reports,
    }
