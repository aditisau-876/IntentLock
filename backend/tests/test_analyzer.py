"""Code analysis: Python AST depth, JS heuristics, honest error reporting."""

from __future__ import annotations

from pathlib import Path

from app.services.analyzer import analyze_repository
from app.services.js_parser import parse_js_file

PY_SERVICE = '''
"""Module docstring."""
import hashlib
from datetime import datetime, timedelta


class TokenStore:
    """Holds reset tokens."""

    def __init__(self):
        self.tokens = {}

    def issue(self, email: str) -> str:
        token = "abc123"
        self.tokens[token] = {"email": email, "expires": datetime.now() + timedelta(minutes=5)}
        return token


def hash_password(password: str) -> str:
    if not password:
        raise ValueError("password required")
    return hashlib.pbkdf2_hmac("sha256", password.encode(), b"salt", 1000).hex()


async def send_email(to: str) -> bool:
    try:
        return True
    except Exception:
        return False
'''


def test_python_ast_extracts_symbols_and_line_numbers(tmp_path: Path):
    (tmp_path / "service.py").write_text(PY_SERVICE, encoding="utf-8")
    inventory = analyze_repository(tmp_path)

    names = {symbol.name: symbol for symbol in inventory.symbols}
    assert {"TokenStore", "issue", "hash_password", "send_email"} <= set(names)
    assert names["TokenStore"].kind == "class"
    assert names["issue"].kind == "method"
    assert names["hash_password"].kind == "function"
    expected_line = PY_SERVICE.splitlines().index("def hash_password(password: str) -> str:") + 1
    assert names["hash_password"].line_start == expected_line
    assert names["hash_password"].line_end == expected_line + 3
    assert names["send_email"].meta["is_async"] is True


def test_python_ast_captures_calls_conditions_and_raises(tmp_path: Path):
    (tmp_path / "service.py").write_text(PY_SERVICE, encoding="utf-8")
    inventory = analyze_repository(tmp_path)
    by_name = {symbol.name: symbol for symbol in inventory.symbols}

    hash_symbol = by_name["hash_password"]
    assert any("pbkdf2_hmac" in call for call in hash_symbol.calls)
    assert any("not password" in condition for condition in hash_symbol.conditions)
    assert "ValueError" in hash_symbol.raises

    issue = by_name["issue"]
    assert any("timedelta" in call for call in issue.calls)
    assert issue.docstring == ""


def test_python_routes_are_detected(tmp_path: Path):
    (tmp_path / "api.py").write_text(
        '''
from fastapi import APIRouter

router = APIRouter()


@router.post("/reset/{token}")
def reset(token: str):
    return {"ok": True}
''',
        encoding="utf-8",
    )
    inventory = analyze_repository(tmp_path)
    routes = [symbol for symbol in inventory.symbols if symbol.kind == "route"]
    assert len(routes) == 1
    assert routes[0].name == "reset"
    assert routes[0].meta["http_method"] == "POST"
    assert routes[0].meta["path"] == "/reset/{token}"


def test_pytest_tests_are_discovered_with_node_ids(tmp_path: Path):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_reset.py").write_text(
        '''
import pytest


class TestReset:
    def test_token_expires(self):
        assert True


def test_password_hashed():
    assert True
''',
        encoding="utf-8",
    )
    inventory = analyze_repository(tmp_path)
    node_ids = {test.node_id for test in inventory.tests}
    assert "tests/test_reset.py::test_password_hashed" in node_ids
    assert "tests/test_reset.py::TestReset::test_token_expires" in node_ids
    class_test = next(t for t in inventory.tests if t.name == "test_token_expires")
    assert class_test.class_name == "TestReset"
    assert class_test.framework == "pytest"


def test_syntax_error_is_reported_not_swallowed(tmp_path: Path):
    (tmp_path / "broken.py").write_text("def oops(:\n    pass\n", encoding="utf-8")
    inventory = analyze_repository(tmp_path)
    assert inventory.errors
    assert "broken.py" in inventory.errors[0]
    assert "syntax error" in inventory.errors[0].lower()
    record = next(item for item in inventory.files if item.path == "broken.py")
    assert record.supported is False
    assert record.parser is None
    assert not any(symbol.file_path == "broken.py" for symbol in inventory.symbols)


def test_unsupported_languages_are_reported(tmp_path: Path):
    (tmp_path / "main.go").write_text("package main\nfunc main() {}\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("def handler():\n    return 1\n", encoding="utf-8")
    inventory = analyze_repository(tmp_path)
    assert inventory.unsupported_languages
    assert inventory.unsupported_languages[0]["language"] == "Go"
    assert any("not parsed" in warning.lower() for warning in inventory.warnings)


def test_nested_directories_and_ignored_folders(tmp_path: Path):
    nested = tmp_path / "src" / "deep" / "pkg"
    nested.mkdir(parents=True)
    (nested / "mod.py").write_text("def deep_function():\n    return 2\n", encoding="utf-8")
    ignored = tmp_path / "node_modules" / "pkg"
    ignored.mkdir(parents=True)
    (ignored / "index.js").write_text("function ignoredFn() {}\n", encoding="utf-8")

    inventory = analyze_repository(tmp_path)
    assert any(symbol.name == "deep_function" for symbol in inventory.symbols)
    assert not any("node_modules" in record.path for record in inventory.files)


def test_javascript_symbols_routes_and_tests():
    source = '''
import express from "express";
const app = express();

class UserService {
  async resetPassword(email, token) {
    if (!token) {
      throw new Error("missing token");
    }
    return { email };
  }
}

export function hashPassword(password) {
  return password;
}

app.post("/api/reset", (req, res) => {
  res.json({ ok: true });
});
'''
    symbols, tests, warnings = parse_js_file("src/app.js", source, "javascript")
    names = {symbol.name for symbol in symbols}
    assert "UserService" in names
    assert "hashPassword" in names
    assert any(symbol.kind == "route" and symbol.meta["http_method"] == "POST" for symbol in symbols)
    assert all(symbol.parser == "heuristic" for symbol in symbols)
    assert warnings == []


def test_javascript_test_discovery_is_reported_as_not_executable():
    source = '''
describe("reset", () => {
  it("rejects a reused token", () => {
    expect(1).toBe(1);
  });
});
'''
    symbols, tests, warnings = parse_js_file("src/__tests__/reset.test.js", source, "javascript")
    assert tests
    assert tests[0].framework == "jest"
    assert any("only pytest is executed" in warning for warning in warnings)


def test_file_classification(tmp_path: Path):
    (tmp_path / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# docs\n", encoding="utf-8")
    (tmp_path / "config.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    inventory = analyze_repository(tmp_path)
    kinds = {record.path: record.kind for record in inventory.files}
    assert kinds["requirements.txt"] == "manifest"
    assert kinds["README.md"] == "documentation"
    assert kinds["config.json"] == "config"
    assert kinds["app.py"] == "source"


def test_analysis_of_real_benchmark_repository():
    root = Path(__file__).resolve().parents[2] / "benchmarks" / "corrected"
    inventory = analyze_repository(root)
    names = {symbol.name for symbol in inventory.symbols}
    assert {"create_reset_token", "reset_password", "hash_password"} <= names
    assert len(inventory.tests) == 6
    assert inventory.errors == []


def test_analyzer_warns_about_placeholder_and_trivial_test(tmp_path):
    from app.services.analyzer import analyze_repository
    (tmp_path / "service.py").write_text(
        "def unfinished():\n    raise NotImplementedError()\n\n"
        "def test_smoke():\n    assert True\n", encoding="utf-8"
    )
    inventory = analyze_repository(tmp_path)
    assert any("not_implemented" in warning for warning in inventory.warnings)
    assert any("trivial_test_assertion" in warning for warning in inventory.warnings)


def test_analyzer_reports_todo_markers(tmp_path):
    from app.services.analyzer import analyze_repository
    (tmp_path / "service.py").write_text("# TODO: finish auth checks\ndef ready():\n    return True\n", encoding="utf-8")
    inventory = analyze_repository(tmp_path)
    assert any("TODO/FIXME" in warning for warning in inventory.warnings)
