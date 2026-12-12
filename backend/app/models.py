"""SQLAlchemy models for IntentLock.

The schema models the verification pipeline explicitly:
project -> repository -> repository version -> analysis run -> code symbols / test cases,
requirements -> criteria -> evidence, plus test executions and verification reports.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def uid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    """Naive UTC timestamp (portable across SQLite and PostgreSQL)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    projects: Mapped[list["Project"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan", passive_deletes=True
    )
    sessions: Mapped[list["UserSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    last_used_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    user: Mapped[User] = relationship(back_populates="sessions")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=True
    )
    name: Mapped[str] = mapped_column(String(200), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    owner: Mapped[User | None] = relationship(back_populates="projects")
    repository: Mapped["Repository | None"] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )
    requirements: Mapped[list["Requirement"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    analysis_runs: Mapped[list["AnalysisRun"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    executions: Mapped[list["TestExecution"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    reports: Mapped[list["VerificationReport"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )


class Repository(Base):
    __tablename__ = "repositories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), unique=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    project: Mapped[Project] = relationship(back_populates="repository")
    versions: Mapped[list["RepositoryVersion"]] = relationship(
        back_populates="repository",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="RepositoryVersion.version_number",
    )

    @property
    def latest_version(self) -> "RepositoryVersion | None":
        return self.versions[-1] if self.versions else None


class RepositoryVersion(Base):
    __tablename__ = "repository_versions"
    __table_args__ = (UniqueConstraint("repository_id", "version_number", name="uq_repo_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    repository_id: Mapped[str] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    filename: Mapped[str] = mapped_column(String(255))
    root_path: Mapped[str] = mapped_column(Text)
    archive_size: Mapped[int] = mapped_column(Integer, default=0)
    extracted_size: Mapped[int] = mapped_column(Integer, default=0)
    file_count: Mapped[int] = mapped_column(Integer, default=0)
    languages: Mapped[list] = mapped_column(JSON, default=list)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    repository: Mapped[Repository] = relationship(back_populates="versions")
    analysis_runs: Mapped[list["AnalysisRun"]] = relationship(
        back_populates="repository_version", cascade="all, delete-orphan", passive_deletes=True
    )


class Requirement(Base):
    __tablename__ = "requirements"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200), default="Feature requirement")
    description: Mapped[str] = mapped_column(Text)
    compiler_mode: Mapped[str] = mapped_column(String(30), default="local")
    resource: Mapped[str] = mapped_column(String(120), default="")
    ambiguities: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    compiled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    project: Mapped[Project] = relationship(back_populates="requirements")
    criteria: Mapped[list["Criterion"]] = relationship(
        back_populates="requirement",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Criterion.position",
    )


class Criterion(Base):
    __tablename__ = "criteria"
    __table_args__ = (Index("ix_criteria_requirement_position", "requirement_id", "position"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    requirement_id: Mapped[str] = mapped_column(
        ForeignKey("requirements.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(20), default="medium")
    verification_method: Mapped[str] = mapped_column(String(30), default="static_and_test")
    status: Mapped[str] = mapped_column(String(20), default="unverified", index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    reason: Mapped[str] = mapped_column(Text, default="")
    concepts: Mapped[list] = mapped_column(JSON, default=list)
    ambiguous: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    derived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    requirement: Mapped[Requirement] = relationship(back_populates="criteria")
    evidence: Mapped[list["Evidence"]] = relationship(
        back_populates="criterion",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Evidence.confidence.desc()",
    )
    test_links: Mapped[list["TestCriterionLink"]] = relationship(
        back_populates="criterion", cascade="all, delete-orphan", passive_deletes=True
    )


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    repository_version_id: Mapped[str] = mapped_column(
        ForeignKey("repository_versions.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="completed", index=True)
    file_count: Mapped[int] = mapped_column(Integer, default=0)
    symbol_count: Mapped[int] = mapped_column(Integer, default=0)
    test_count: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    languages: Mapped[list] = mapped_column(JSON, default=list)
    files: Mapped[list] = mapped_column(JSON, default=list)
    unsupported_languages: Mapped[list] = mapped_column(JSON, default=list)
    errors: Mapped[list] = mapped_column(JSON, default=list)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    project: Mapped[Project] = relationship(back_populates="analysis_runs")
    repository_version: Mapped[RepositoryVersion] = relationship(back_populates="analysis_runs")
    symbols: Mapped[list["CodeSymbol"]] = relationship(
        back_populates="analysis_run", cascade="all, delete-orphan", passive_deletes=True
    )
    test_cases: Mapped[list["TestCase"]] = relationship(
        back_populates="analysis_run", cascade="all, delete-orphan", passive_deletes=True
    )


class CodeSymbol(Base):
    __tablename__ = "code_symbols"
    __table_args__ = (Index("ix_code_symbols_run_kind", "analysis_run_id", "kind"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    analysis_run_id: Mapped[str] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE"), index=True
    )
    file_path: Mapped[str] = mapped_column(Text, index=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    qualified_name: Mapped[str] = mapped_column(String(400), default="")
    kind: Mapped[str] = mapped_column(String(30), default="function", index=True)
    language: Mapped[str] = mapped_column(String(30), default="python")
    line_start: Mapped[int] = mapped_column(Integer, default=1)
    line_end: Mapped[int] = mapped_column(Integer, default=1)
    signature: Mapped[str] = mapped_column(Text, default="")
    docstring: Mapped[str] = mapped_column(Text, default="")
    snippet: Mapped[str] = mapped_column(Text, default="")
    decorators: Mapped[list] = mapped_column(JSON, default=list)
    calls: Mapped[list] = mapped_column(JSON, default=list)
    attributes: Mapped[list] = mapped_column(JSON, default=list)
    conditions: Mapped[list] = mapped_column(JSON, default=list)
    raises: Mapped[list] = mapped_column(JSON, default=list)
    parser: Mapped[str] = mapped_column(String(20), default="ast")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="symbols")


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (Index("ix_evidence_criterion_layer", "criterion_id", "layer"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    criterion_id: Mapped[str] = mapped_column(
        ForeignKey("criteria.id", ondelete="CASCADE"), index=True
    )
    analysis_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    layer: Mapped[str] = mapped_column(String(20), default="symbol")
    evidence_type: Mapped[str] = mapped_column(String(40), default="function")
    file_path: Mapped[str] = mapped_column(Text, default="")
    symbol_name: Mapped[str] = mapped_column(String(255), default="")
    line_start: Mapped[int] = mapped_column(Integer, default=1)
    line_end: Mapped[int] = mapped_column(Integer, default=1)
    explanation: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    concept: Mapped[str] = mapped_column(String(60), default="")
    related_tests: Mapped[list] = mapped_column(JSON, default=list)
    test_outcome: Mapped[str] = mapped_column(String(20), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    criterion: Mapped[Criterion] = relationship(back_populates="evidence")


class TestCase(Base):
    __tablename__ = "test_cases"
    __table_args__ = (Index("ix_test_cases_run_file", "analysis_run_id", "file_path"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    analysis_run_id: Mapped[str] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE"), index=True
    )
    node_id: Mapped[str] = mapped_column(String(500), index=True)
    file_path: Mapped[str] = mapped_column(Text, index=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    class_name: Mapped[str] = mapped_column(String(255), default="")
    language: Mapped[str] = mapped_column(String(30), default="python")
    framework: Mapped[str] = mapped_column(String(30), default="pytest")
    line_start: Mapped[int] = mapped_column(Integer, default=1)
    line_end: Mapped[int] = mapped_column(Integer, default=1)
    markers: Mapped[list] = mapped_column(JSON, default=list)
    calls: Mapped[list] = mapped_column(JSON, default=list)
    source_excerpt: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="test_cases")
    criterion_links: Mapped[list["TestCriterionLink"]] = relationship(
        back_populates="test_case", cascade="all, delete-orphan", passive_deletes=True
    )


class TestCriterionLink(Base):
    __tablename__ = "test_criterion_links"
    __table_args__ = (
        UniqueConstraint("test_case_id", "criterion_id", name="uq_test_criterion"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    test_case_id: Mapped[str] = mapped_column(
        ForeignKey("test_cases.id", ondelete="CASCADE"), index=True
    )
    criterion_id: Mapped[str] = mapped_column(
        ForeignKey("criteria.id", ondelete="CASCADE"), index=True
    )
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    rationale: Mapped[str] = mapped_column(Text, default="")
    concepts: Mapped[list] = mapped_column(JSON, default=list)

    test_case: Mapped[TestCase] = relationship(back_populates="criterion_links")
    criterion: Mapped[Criterion] = relationship(back_populates="test_links")


class TestExecution(Base):
    __tablename__ = "test_executions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    analysis_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    runner: Mapped[str] = mapped_column(String(40), default="docker-pytest")
    image: Mapped[str] = mapped_column(String(120), default="")
    selected_tests: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    log: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    project: Mapped[Project] = relationship(back_populates="executions")
    results: Mapped[list["TestResult"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="TestResult.node_id",
    )


class TestResult(Base):
    __tablename__ = "test_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    execution_id: Mapped[str] = mapped_column(
        ForeignKey("test_executions.id", ondelete="CASCADE"), index=True
    )
    test_case_id: Mapped[str | None] = mapped_column(
        ForeignKey("test_cases.id", ondelete="SET NULL"), nullable=True, index=True
    )
    node_id: Mapped[str] = mapped_column(String(500), index=True)
    outcome: Mapped[str] = mapped_column(String(20), default="not_executed", index=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    output: Mapped[str] = mapped_column(Text, default="")

    execution: Mapped[TestExecution] = relationship(back_populates="results")


class VerificationReport(Base):
    __tablename__ = "verification_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    analysis_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    execution_id: Mapped[str | None] = mapped_column(
        ForeignKey("test_executions.id", ondelete="SET NULL"), nullable=True
    )
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    project: Mapped[Project] = relationship(back_populates="reports")
