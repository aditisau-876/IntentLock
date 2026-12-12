"""Pydantic request/response schemas."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .constants import PRIORITIES, VERIFICATION_METHODS

Priority = Literal["low", "medium", "high", "critical"]
VerificationMethod = Literal["static", "test", "static_and_test"]
CriterionStatus = Literal["satisfied", "partial", "missing", "unverified"]

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------------------------------- auth


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    name: str = Field(default="", max_length=120)
    password: str = Field(min_length=8, max_length=200)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        value = value.strip().lower()
        if not EMAIL_RE.match(value):
            raise ValueError("Enter a valid email address")
        return value


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=200)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        return value.strip().lower()


class UserOut(ORMModel):
    id: str
    email: str
    name: str
    created_at: datetime


class AuthResponse(BaseModel):
    token: str | None = None
    refresh_token: str | None = None
    expires_at: datetime | None = None
    email_confirmation_required: bool = False
    user: UserOut


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=2000)


class PasswordRecoveryRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        value = value.strip().lower()
        if not EMAIL_RE.match(value):
            raise ValueError("Enter a valid email address")
        return value


class PasswordUpdateRequest(BaseModel):
    password: str = Field(min_length=8, max_length=200)


# ------------------------------------------------------------------------ projects


class ProjectCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Project name cannot be empty")
        return value


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class ProjectOut(ORMModel):
    id: str
    name: str
    description: str
    created_at: datetime
    updated_at: datetime


# -------------------------------------------------------------------- requirements


class RequirementCreate(BaseModel):
    description: str = Field(min_length=8, max_length=10000)
    title: str = Field(default="Feature requirement", max_length=200)

    @field_validator("description")
    @classmethod
    def _description(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 8:
            raise ValueError("Describe the requirement in at least 8 characters")
        return value


class RequirementOut(ORMModel):
    id: str
    project_id: str
    title: str
    description: str
    compiler_mode: str
    resource: str
    ambiguities: list
    created_at: datetime
    compiled_at: datetime | None


class CompileRequest(BaseModel):
    requirement_id: str | None = None
    use_llm: bool = True


class CriterionCreate(BaseModel):
    text: str = Field(min_length=5, max_length=2000)
    priority: Priority = "medium"
    verification_method: VerificationMethod = "static_and_test"
    code: str | None = Field(default=None, max_length=20)


class CriterionUpdate(BaseModel):
    text: str | None = Field(default=None, min_length=5, max_length=2000)
    priority: Priority | None = None
    verification_method: VerificationMethod | None = None
    notes: str | None = Field(default=None, max_length=2000)
    approved: bool | None = None


class CriterionOut(ORMModel):
    id: str
    requirement_id: str
    code: str
    text: str
    priority: str
    verification_method: str
    status: str
    confidence: float
    reason: str
    concepts: list
    ambiguous: bool
    notes: str
    position: int
    approved: bool
    edited: bool
    derived: bool
    evidence_count: int = 0
    test_count: int = 0


class CompileResult(BaseModel):
    compiler: str
    mode: str
    requirement: RequirementOut
    criteria: list[CriterionOut]
    ambiguities: list
    warnings: list[str] = []


# -------------------------------------------------------------------- repositories


class RepositoryVersionOut(ORMModel):
    id: str
    version_number: int
    filename: str
    archive_size: int
    extracted_size: int
    file_count: int
    languages: list
    uploaded_at: datetime


class RepositoryOut(BaseModel):
    uploaded: bool
    id: str | None = None
    name: str | None = None
    created_at: datetime | None = None
    latest_version: RepositoryVersionOut | None = None
    versions: list[RepositoryVersionOut] = []
    analysis_status: str = "not_analyzed"
    last_analysis_at: datetime | None = None
    last_verified_at: datetime | None = None
    file_count: int = 0
    languages: list = []


class UploadResult(BaseModel):
    message: str
    repository_id: str
    version_id: str
    version_number: int
    file_count: int
    languages: list
    warnings: list[str] = []


# ------------------------------------------------------------------------ analysis


class AnalysisFile(BaseModel):
    path: str
    language: str
    lines: int
    size: int
    kind: str
    parser: str | None = None
    supported: bool = True


class AnalysisRunOut(ORMModel):
    id: str
    project_id: str
    repository_version_id: str
    status: str
    file_count: int
    symbol_count: int
    test_count: int
    duration_ms: int
    languages: list
    unsupported_languages: list
    errors: list
    warnings: list
    created_at: datetime


class AnalysisResult(BaseModel):
    run: AnalysisRunOut
    files: list[AnalysisFile]
    languages: list
    unsupported_languages: list
    errors: list[str]
    warnings: list[str]
    symbol_counts: dict[str, int]


# ---------------------------------------------------------------------- tests


class TestCaseOut(ORMModel):
    id: str
    node_id: str
    file_path: str
    name: str
    class_name: str
    language: str
    framework: str
    line_start: int
    line_end: int
    markers: list
    criterion_ids: list[str] = []
    last_outcome: str = "not_executed"


class TestRunRequest(BaseModel):
    node_ids: list[str] = Field(min_length=1, max_length=100)

    @field_validator("node_ids")
    @classmethod
    def _nodes(cls, value: list[str]) -> list[str]:
        cleaned = [v.strip() for v in value if v and v.strip()]
        if not cleaned:
            raise ValueError("Select at least one test")
        if len(cleaned) > 100:
            raise ValueError("At most 100 tests can be executed in one run")
        return cleaned


class TestResultOut(ORMModel):
    id: str
    node_id: str
    outcome: str
    duration_ms: int
    message: str
    output: str


class TestExecutionOut(ORMModel):
    id: str
    project_id: str
    status: str
    runner: str
    image: str
    selected_tests: list
    summary: dict
    log: str
    error: str
    duration_ms: int
    started_at: datetime
    finished_at: datetime | None
    results: list[TestResultOut] = []


# ----------------------------------------------------------------------- reports


class CoverageOut(BaseModel):
    implementation_coverage: float
    test_coverage: float
    verification_coverage: float
    total_criteria: int
    satisfied: int
    partial: int
    missing: int
    unverified: int


class ReportOut(BaseModel):
    project: dict
    repository: dict | None
    analysis: dict | None
    execution: dict | None
    generated_at: datetime
    summary: CoverageOut
    executive_summary: str
    criteria: list[dict]
    recommendations: list[dict]
    limitations: list[str]


# ------------------------------------------------------------------- dashboard


class DashboardStats(BaseModel):
    projects: int
    verification_runs: int
    requirements: int
    criteria: int
    satisfied: int
    partial: int
    missing: int
    unverified: int
    implementation_coverage: float
    test_coverage: float
    verification_coverage: float
    recent_activity: list[dict]
    recent_repositories: list[dict]
    latest_reports: list[dict]
