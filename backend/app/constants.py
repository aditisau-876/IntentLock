"""Domain constants shared by the API, services and tests."""

from __future__ import annotations

CRITERION_STATUSES = ("satisfied", "partial", "missing", "unverified")
STATUS_SATISFIED = "satisfied"
STATUS_PARTIAL = "partial"
STATUS_MISSING = "missing"
STATUS_UNVERIFIED = "unverified"

PRIORITIES = ("low", "medium", "high", "critical")
VERIFICATION_METHODS = ("static", "test", "static_and_test")

TEST_OUTCOMES = ("passed", "failed", "skipped", "error", "not_executed")

EVIDENCE_LAYERS = ("symbol", "logic", "test", "execution", "ai")
EVIDENCE_TYPES = (
    "function",
    "method",
    "class",
    "route",
    "module",
    "component",
    "operation",
    "condition",
    "call",
    "exception",
    "test_case",
    "test_result",
    "documentation",
    "negative",
    "ai_reasoning",
)

SYMBOL_KINDS = (
    "function",
    "method",
    "class",
    "route",
    "test",
    "module",
    "component",
    "import",
    "interface",
)

ANALYSIS_STATUSES = ("pending", "running", "completed", "failed")
EXECUTION_STATUSES = (
    "passed",
    "failed",
    "skipped",
    "error",
    "timeout",
    "disabled",
    "unavailable",
    "rejected",
    "image_missing",
)

SUPPORTED_LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}

CONFIG_EXTENSIONS = {".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".env"}
DOC_EXTENSIONS = {".md", ".rst", ".txt"}
MANIFEST_NAMES = {
    "requirements.txt",
    "package.json",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "pipfile",
    "poetry.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "go.mod",
    "cargo.toml",
    "pom.xml",
    "build.gradle",
    "composer.json",
    "gemfile",
}
