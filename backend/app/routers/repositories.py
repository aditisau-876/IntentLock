"""Repository upload (hardened ZIP handling) and code analysis endpoints."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import require_user, scoped_project
from ..errors import AppError, NotFoundError
from ..models import (
    AnalysisRun,
    CodeSymbol,
    Project,
    Repository,
    RepositoryVersion,
    TestCase,
    TestCriterionLink,
    User,
    utcnow,
)
from ..schemas import AnalysisRunOut, RepositoryOut, UploadResult
from ..security.archive import ArchiveError, ArchiveLimits, safe_extract_zip
from ..services.analyzer import analyze_repository
from ..services.matching import build_profile, candidate_symbols, map_tests
from ..services import supabase_storage
from ..services.repository_files import ensure_repository_root
from ..services.queries import project_criteria

router = APIRouter(prefix="/api/projects", tags=["repositories"])

MAX_KEPT_VERSIONS = 3
MAX_KEPT_ANALYSIS_RUNS = 5
MAX_STORED_SYMBOLS = 8000


def _limits() -> ArchiveLimits:
    return ArchiveLimits(
        max_entries=settings.max_archive_entries,
        max_total_bytes=settings.max_extracted_bytes,
        max_file_bytes=settings.max_single_file_bytes,
        max_compression_ratio=settings.max_compression_ratio,
    )


def _get_repository(db: Session, project: Project) -> Repository:
    repository = db.query(Repository).filter(Repository.project_id == project.id).first()
    if not repository:
        raise AppError("Upload a repository first.", status_code=400, code="no_repository")
    return repository


def repository_payload(db: Session, project: Project) -> dict:
    repository = db.query(Repository).filter(Repository.project_id == project.id).first()
    if not repository:
        return {
            "uploaded": False,
            "id": None,
            "name": None,
            "created_at": None,
            "latest_version": None,
            "versions": [],
            "analysis_status": "not_analyzed",
            "last_analysis_at": None,
            "last_verified_at": None,
            "file_count": 0,
            "languages": [],
        }
    version = repository.latest_version
    analysis = (
        db.query(AnalysisRun)
        .filter(AnalysisRun.project_id == project.id)
        .order_by(AnalysisRun.created_at.desc())
        .first()
    )
    return {
        "uploaded": True,
        "id": repository.id,
        "name": repository.name,
        "created_at": repository.created_at.isoformat(),
        "latest_version": (
            {
                "id": version.id,
                "version_number": version.version_number,
                "filename": version.filename,
                "archive_size": version.archive_size,
                "extracted_size": version.extracted_size,
                "file_count": version.file_count,
                "languages": version.languages or [],
                "uploaded_at": version.uploaded_at.isoformat(),
            }
            if version
            else None
        ),
        "versions": [
            {
                "id": item.id,
                "version_number": item.version_number,
                "filename": item.filename,
                "archive_size": item.archive_size,
                "extracted_size": item.extracted_size,
                "file_count": item.file_count,
                "languages": item.languages or [],
                "uploaded_at": item.uploaded_at.isoformat(),
            }
            for item in repository.versions
        ],
        "analysis_status": analysis.status if analysis else "not_analyzed",
        "last_analysis_at": analysis.created_at.isoformat() if analysis else None,
        "last_verified_at": (
            analysis.created_at.isoformat() if analysis and analysis.status == "completed" else None
        ),
        "file_count": version.file_count if version else 0,
        "languages": version.languages if version else [],
    }


@router.get("/{project_id}/repository", response_model=RepositoryOut)
def get_repository(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    return repository_payload(db, project)


@router.get("/{project_id}/repository/versions")
def list_versions(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> list[dict]:
    project = scoped_project(db, project_id, user)
    repository = db.query(Repository).filter(Repository.project_id == project.id).first()
    if not repository:
        return []
    return [
        {
            "id": version.id,
            "version_number": version.version_number,
            "filename": version.filename,
            "file_count": version.file_count,
            "languages": version.languages or [],
            "uploaded_at": version.uploaded_at.isoformat(),
        }
        for version in repository.versions
    ]


@router.post(
    "/{project_id}/repository", response_model=UploadResult, status_code=status.HTTP_201_CREATED
)
async def upload_repository(
    project_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    raw_filename = (file.filename or "").replace("\\", "/").strip()
    filename = Path(raw_filename).name
    if len(filename) > 255:
        raise AppError("Repository filename must be 255 characters or fewer.", status_code=400)
    if not filename.lower().endswith(".zip"):
        raise AppError("Upload a .zip archive of the repository.", status_code=400)

    
    repository = db.query(Repository).filter(Repository.project_id == project.id).first()
    if repository is None:
        repository = Repository(project_id=project.id, name=filename)
        db.add(repository)
        db.flush()

    next_version = max((version.version_number for version in repository.versions), default=0) + 1
    project_dir = Path(settings.upload_dir) / project.id
    version_dir = project_dir / f"v{next_version}"
    shutil.rmtree(version_dir, ignore_errors=True)
    version_dir.mkdir(parents=True, exist_ok=True)
    zip_path = version_dir / "upload.zip"

    size = 0
    storage_path = None
    try:
        with open(zip_path, "wb") as sink:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise AppError(
                        f"Archive exceeds the {settings.max_upload_bytes // (1024 * 1024)} MB limit.",
                        status_code=413,
                        code="payload_too_large",
                    )
                sink.write(chunk)
        if size == 0:
            raise AppError("The uploaded archive is empty.", status_code=400)
        extracted = safe_extract_zip(zip_path, version_dir / "repo", _limits())

        # Check required storage only after the archive has passed validation.
        if settings.supabase_storage_required and not supabase_storage.enabled():
            raise AppError(
                "Repository archive storage is not configured. Set the Supabase Storage service key.",
            status_code=503,
            code="storage_not_configured",
        )

        if supabase_storage.enabled():
            storage_path = f"users/{user.id if user else 'anonymous'}/projects/{project.id}/v{next_version}/{filename}"
            supabase_storage.upload_archive(storage_path, zip_path.read_bytes())
    except ArchiveError as exc:
        shutil.rmtree(version_dir, ignore_errors=True)
        raise AppError(exc.message, status_code=exc.status_code, code="unsafe_archive") from exc
    except AppError:
        shutil.rmtree(version_dir, ignore_errors=True)
        raise
    except Exception as exc:  # pragma: no cover - unexpected I/O failure
        shutil.rmtree(version_dir, ignore_errors=True)
        raise AppError("The archive could not be processed.", status_code=400) from exc
    finally:
        zip_path.unlink(missing_ok=True)

    version = RepositoryVersion(
        repository_id=repository.id,
        version_number=next_version,
        filename=filename,
        root_path=str(extracted.root),
        archive_size=size,
        extracted_size=extracted.total_bytes,
        file_count=extracted.file_count,
        languages=extracted.languages,
        storage_path=storage_path,
    )
    repository.name = filename
    repository.updated_at = utcnow()

    # Commit metadata before deleting older archives. If any database operation
    # fails, the previous latest version and its files remain intact.
    old_versions = []
    try:
        db.add(version)
        db.flush()
        old_versions = [
            old for old in list(repository.versions)
            if old.version_number <= next_version - MAX_KEPT_VERSIONS
        ]
        for old in old_versions:
            db.delete(old)
        project.updated_at = utcnow()
        db.commit()
    except Exception as exc:
        db.rollback()
        shutil.rmtree(version_dir, ignore_errors=True)
        if storage_path:
            supabase_storage.delete_archive(storage_path)
        raise AppError(
            "The repository version could not be committed. The previous version was preserved.",
            status_code=500,
            code="repository_commit_failed",
        ) from exc

    # Physical cleanup happens only after the database transaction succeeds.
    for old in old_versions:
        shutil.rmtree(project_dir / f"v{old.version_number}", ignore_errors=True)
        if old.storage_path:
            supabase_storage.delete_archive(old.storage_path)

    return {
        "message": "Repository uploaded and extracted.",
        "repository_id": repository.id,
        "version_id": version.id,
        "version_number": version.version_number,
        "file_count": version.file_count,
        "languages": version.languages or [],
        "warnings": extracted.warnings,
    }


def _prune_runs(db: Session, project: Project) -> None:
    runs = (
        db.query(AnalysisRun)
        .filter(AnalysisRun.project_id == project.id)
        .order_by(AnalysisRun.created_at.desc())
        .all()
    )
    for stale in runs[MAX_KEPT_ANALYSIS_RUNS:]:
        db.delete(stale)


@router.post("/{project_id}/analyze")
def analyze(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    repository = _get_repository(db, project)
    version = repository.latest_version
    if version is None:
        raise AppError("Upload a repository first.", status_code=400, code="no_repository")
    root = ensure_repository_root(version, project.id)

    inventory = analyze_repository(root)

    run = AnalysisRun(
        project_id=project.id,
        repository_version_id=version.id,
        status="completed",
        file_count=len(inventory.files),
        symbol_count=len(inventory.symbols),
        test_count=len(inventory.tests),
        duration_ms=inventory.duration_ms,
        languages=inventory.languages,
        files=[record.as_dict() for record in inventory.files],
        unsupported_languages=inventory.unsupported_languages,
        errors=inventory.errors[:50],
        warnings=inventory.warnings[:50],
    )
    db.add(run)
    db.flush()

    for symbol in inventory.symbols[:MAX_STORED_SYMBOLS]:
        db.add(
            CodeSymbol(
                analysis_run_id=run.id,
                file_path=symbol.file_path,
                name=symbol.name[:255],
                qualified_name=symbol.qualified_name[:400],
                kind=symbol.kind,
                language=symbol.language,
                line_start=symbol.line_start,
                line_end=symbol.line_end,
                signature=symbol.signature[:2000],
                docstring=symbol.docstring,
                snippet=symbol.snippet,
                decorators=symbol.decorators,
                calls=symbol.calls,
                attributes=symbol.attributes,
                conditions=symbol.conditions,
                raises=symbol.raises,
                parser=symbol.parser,
                meta=symbol.meta,
            )
        )

    stored_tests: list[TestCase] = []
    for test in inventory.tests:
        case = TestCase(
            analysis_run_id=run.id,
            node_id=test.node_id[:500],
            file_path=test.file_path,
            name=test.name[:255],
            class_name=test.class_name[:255],
            language=test.language,
            framework=test.framework,
            line_start=test.line_start,
            line_end=test.line_end,
            markers=test.markers,
            calls=test.calls,
            source_excerpt=test.source_excerpt,
        )
        db.add(case)
        stored_tests.append(case)
    db.flush()

    criteria = project_criteria(db, project)
    link_count = 0
    if criteria:
        profiles = [build_profile(criterion) for criterion in criteria]
        evidence_symbols = {
            profile.criterion_id: {
                match.symbol.name for match in candidate_symbols(profile, inventory.symbols)
            }
            for profile in profiles
        }
        links = map_tests(profiles, inventory.tests, evidence_symbols)
        by_node = {case.node_id: case for case in stored_tests}
        for link in links:
            case = by_node.get(link.node_id)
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
            link_count += 1

    _prune_runs(db, project)
    project.updated_at = utcnow()
    db.commit()
    db.refresh(run)

    return {
        "run": AnalysisRunOut.model_validate(run),
        "files": [record.as_dict() for record in inventory.files],
        "languages": inventory.languages,
        "unsupported_languages": inventory.unsupported_languages,
        "errors": inventory.errors,
        "warnings": inventory.warnings,
        "symbol_counts": inventory.symbol_counts,
        "tests": len(stored_tests),
        "test_links": link_count,
    }


@router.get("/{project_id}/analysis")
def get_analysis(
    project_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> dict:
    project = scoped_project(db, project_id, user)
    run = (
        db.query(AnalysisRun)
        .filter(AnalysisRun.project_id == project.id)
        .order_by(AnalysisRun.created_at.desc())
        .first()
    )
    if not run:
        raise NotFoundError("No analysis has been run for this project yet.")
    return {
        "run": AnalysisRunOut.model_validate(run),
        "files": run.files or [],
        "symbols": {
            "total": run.symbol_count,
            "tests": run.test_count,
        },
        "errors": run.errors or [],
        "warnings": run.warnings or [],
        "languages": run.languages or [],
        "unsupported_languages": run.unsupported_languages or [],
    }


@router.get("/{project_id}/analysis/symbols")
def list_symbols(
    project_id: str,
    kind: str | None = Query(default=None, max_length=30),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
) -> list[dict]:
    project = scoped_project(db, project_id, user)
    run = (
        db.query(AnalysisRun)
        .filter(AnalysisRun.project_id == project.id)
        .order_by(AnalysisRun.created_at.desc())
        .first()
    )
    if not run:
        return []
    query = db.query(CodeSymbol).filter(CodeSymbol.analysis_run_id == run.id)
    if kind:
        query = query.filter(CodeSymbol.kind == kind)
    if q:
        query = query.filter(CodeSymbol.name.ilike(f"%{q}%"))
    symbols = query.order_by(CodeSymbol.file_path, CodeSymbol.line_start).limit(limit).all()
    return [
        {
            "id": symbol.id,
            "name": symbol.name,
            "qualified_name": symbol.qualified_name,
            "kind": symbol.kind,
            "file_path": symbol.file_path,
            "language": symbol.language,
            "line_start": symbol.line_start,
            "line_end": symbol.line_end,
            "signature": symbol.signature,
            "parser": symbol.parser,
        }
        for symbol in symbols
    ]
