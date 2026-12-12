"""Central configuration for IntentLock.

Every setting comes from the environment (optionally via `backend/.env`).
No secrets are ever stored in the database or shipped to the frontend.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _path(name: str, default: Path) -> Path:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = BACKEND_DIR / candidate
    return candidate.resolve()


@dataclass
class Settings:
    app_name: str = "IntentLock API"
    version: str = "3.0.0"
    environment: str = "development"

    database_url: str = ""
    auto_create_schema: bool = True

    # Supabase Auth + PostgreSQL. Keep all secrets in backend environment only.
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    supabase_storage_bucket: str = "intentlock-repositories"
    supabase_storage_required: bool = False

    upload_dir: Path = field(default_factory=lambda: BACKEND_DIR / "uploads")

    # Upload hardening
    max_upload_bytes: int = 30 * 1024 * 1024
    max_extracted_bytes: int = 120 * 1024 * 1024
    max_archive_entries: int = 2000
    max_single_file_bytes: int = 5 * 1024 * 1024
    max_compression_ratio: int = 250

    # Analysis limits
    analysis_max_files: int = 1500
    analysis_max_file_bytes: int = 1024 * 1024

    # Auth
    auth_enabled: bool = True
    auth_login_max_failures: int = 10
    auth_login_window_seconds: int = 300
    auth_login_lockout_seconds: int = 600
    auth_recovery_max_requests: int = 3
    auth_recovery_window_seconds: int = 3600

    # LLM (optional; deterministic local fallback is always available)
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_seconds: int = 30

    # Isolated test execution
    enable_docker_tests: bool = False
    docker_image: str = "intentlock-test-runner:local"
    test_timeout_seconds: int = 120
    test_memory_limit: str = "512m"
    test_cpu_limit: str = "1"

    cors_origins: list[str] = field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_api_key and self.llm_model)

    def reload(self) -> "Settings":
        """Re-read the environment into this same object (used by tests)."""
        self.app_name = _str("APP_NAME", "IntentLock API")
        self.version = _str("APP_VERSION", "3.0.0")
        self.environment = _str("ENVIRONMENT", "development")
        self.database_url = _str("DATABASE_URL")
        self.auto_create_schema = _bool("AUTO_CREATE_SCHEMA", True)
        self.supabase_url = _str("SUPABASE_URL").rstrip("/")
        self.supabase_anon_key = _str("SUPABASE_ANON_KEY")
        self.supabase_service_role_key = _str("SUPABASE_SERVICE_ROLE_KEY")
        self.supabase_storage_bucket = _str("SUPABASE_STORAGE_BUCKET", "intentlock-repositories")
        self.supabase_storage_required = _bool("SUPABASE_STORAGE_REQUIRED", False)
        self.upload_dir = _path("UPLOAD_DIR", BACKEND_DIR / "uploads")

        self.max_upload_bytes = _int("MAX_UPLOAD_MB", 30) * 1024 * 1024
        self.max_extracted_bytes = _int("MAX_EXTRACTED_MB", 120) * 1024 * 1024
        self.max_archive_entries = _int("MAX_ARCHIVE_ENTRIES", 2000)
        self.max_single_file_bytes = _int("MAX_SINGLE_FILE_MB", 5) * 1024 * 1024
        self.max_compression_ratio = _int("MAX_COMPRESSION_RATIO", 250)

        self.analysis_max_files = _int("ANALYSIS_MAX_FILES", 1500)
        self.analysis_max_file_bytes = _int("ANALYSIS_MAX_FILE_MB", 1) * 1024 * 1024

        self.auth_enabled = _bool("AUTH_ENABLED", True)
        self.auth_login_max_failures = max(3, min(_int("AUTH_LOGIN_MAX_FAILURES", 10), 50))
        self.auth_login_window_seconds = max(60, min(_int("AUTH_LOGIN_WINDOW_SECONDS", 300), 3600))
        self.auth_login_lockout_seconds = max(60, min(_int("AUTH_LOGIN_LOCKOUT_SECONDS", 600), 86400))
        self.auth_recovery_max_requests = max(1, min(_int("AUTH_RECOVERY_MAX_REQUESTS", 3), 20))
        self.auth_recovery_window_seconds = max(300, min(_int("AUTH_RECOVERY_WINDOW_SECONDS", 3600), 86400))

        self.llm_base_url = _str("LLM_BASE_URL").rstrip("/")
        self.llm_api_key = _str("LLM_API_KEY")
        self.llm_model = _str("LLM_MODEL")
        self.llm_timeout_seconds = _int("LLM_TIMEOUT_SECONDS", 30)

        self.enable_docker_tests = _bool("ENABLE_DOCKER_TESTS", False)
        self.docker_image = _str("DOCKER_IMAGE", "intentlock-test-runner:local")
        self.test_timeout_seconds = _int("TEST_TIMEOUT_SECONDS", 120)
        self.test_memory_limit = _str("TEST_MEMORY_LIMIT", "512m")
        self.test_cpu_limit = _str("TEST_CPU_LIMIT", "1")

        origins = _str("CORS_ORIGINS")
        self.cors_origins = (
            [o.strip() for o in origins.split(",") if o.strip()]
            if origins
            else ["http://localhost:5173", "http://127.0.0.1:5173"]
        )
        return self


settings = Settings().reload()
