"""Shared database queries used by routers and services."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import AnalysisRun, Criterion, Project, Requirement, TestCase, TestExecution
from .symbols import AnalysisInventory, DiscoveredTest, FileRecord, Symbol


def project_criteria(db: Session, project: Project) -> list[Criterion]:
    return (
        db.query(Criterion)
        .join(Requirement, Criterion.requirement_id == Requirement.id)
        .filter(Requirement.project_id == project.id)
        .order_by(Criterion.position, Criterion.code)
        .all()
    )


def latest_analysis_run(db: Session, project_id: str) -> AnalysisRun | None:
    return (
        db.query(AnalysisRun)
        .filter(AnalysisRun.project_id == project_id)
        .order_by(AnalysisRun.created_at.desc())
        .first()
    )


def latest_test_execution(db: Session, project_id: str) -> TestExecution | None:
    return (
        db.query(TestExecution)
        .filter(TestExecution.project_id == project_id)
        .order_by(TestExecution.started_at.desc())
        .first()
    )


def outcome_map(execution: TestExecution | None) -> dict[str, str]:
    if not execution:
        return {}
    return {result.node_id: result.outcome for result in execution.results}


def load_inventory(db: Session, analysis: AnalysisRun) -> AnalysisInventory:
    """Rehydrate an analysis run into the structures the engine consumes."""
    from ..models import CodeSymbol

    inventory = AnalysisInventory()
    inventory.errors = list(analysis.errors or [])
    inventory.warnings = list(analysis.warnings or [])
    inventory.languages = list(analysis.languages or [])
    inventory.unsupported_languages = list(analysis.unsupported_languages or [])

    for record in analysis.files or []:
        inventory.files.append(
            FileRecord(
                path=record.get("path", ""),
                language=record.get("language", "unknown"),
                lines=record.get("lines", 0),
                size=record.get("size", 0),
                kind=record.get("kind", "other"),
                parser=record.get("parser"),
                supported=record.get("supported", True),
            )
        )

    for symbol in (
        db.query(CodeSymbol).filter(CodeSymbol.analysis_run_id == analysis.id).all()
    ):
        inventory.symbols.append(
            Symbol(
                name=symbol.name,
                kind=symbol.kind,
                file_path=symbol.file_path,
                language=symbol.language,
                qualified_name=symbol.qualified_name,
                line_start=symbol.line_start,
                line_end=symbol.line_end,
                signature=symbol.signature,
                docstring=symbol.docstring,
                snippet=symbol.snippet,
                decorators=list(symbol.decorators or []),
                calls=list(symbol.calls or []),
                attributes=list(symbol.attributes or []),
                conditions=list(symbol.conditions or []),
                raises=list(symbol.raises or []),
                parser=symbol.parser,
                meta=dict(symbol.meta or {}),
            )
        )

    for case in db.query(TestCase).filter(TestCase.analysis_run_id == analysis.id).all():
        inventory.tests.append(
            DiscoveredTest(
                node_id=case.node_id,
                file_path=case.file_path,
                name=case.name,
                class_name=case.class_name,
                language=case.language,
                framework=case.framework,
                line_start=case.line_start,
                line_end=case.line_end,
                markers=list(case.markers or []),
                calls=list(case.calls or []),
                source_excerpt=case.source_excerpt,
            )
        )

    return inventory
