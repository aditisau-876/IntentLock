"""Repository code analysis.

Python is parsed with the standard library ``ast`` module: functions, methods,
classes, imports, calls, conditions, exceptions, decorators and HTTP routes,
with exact line numbers and source snippets.

JavaScript/TypeScript use tree-sitter when available, otherwise a structural
heuristic parser. Unsupported languages are reported explicitly - a file is
never marked as analysed when no parser ran on it.
"""

from __future__ import annotations

import ast
import os
import re
import time
from pathlib import Path, PurePosixPath

from ..config import settings
from .js_parser import parse_js_file
from .symbols import AnalysisInventory, DiscoveredTest, FileRecord, Symbol

IGNORE_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv", "env",
    "dist", "build", ".pytest_cache", ".mypy_cache", ".idea", ".vscode", ".tox",
    "site-packages", ".next", "coverage", ".coverage",
}

SOURCE_EXTENSIONS = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}

OTHER_SOURCE_EXTENSIONS = {
    ".go": "Go",
    ".java": "Java",
    ".rb": "Ruby",
    ".rs": "Rust",
    ".php": "PHP",
    ".cs": "C#",
    ".c": "C",
    ".h": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".kt": "Kotlin",
    ".swift": "Swift",
    ".scala": "Scala",
    ".dart": "Dart",
    ".ex": "Elixir",
    ".exs": "Elixir",
}

CONFIG_EXTENSIONS = {".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".xml"}
DOC_EXTENSIONS = {".md", ".rst", ".txt", ".adoc"}
MANIFEST_NAMES = {
    "requirements.txt", "package.json", "pyproject.toml", "setup.py", "setup.cfg",
    "pipfile", "poetry.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock",
    "go.mod", "cargo.toml", "pom.xml", "build.gradle", "composer.json", "gemfile",
    "dockerfile", "docker-compose.yml", ".env.example",
}

MAX_SNIPPET = 4000
MAX_LISTED = 60


def _attr_path(node: ast.AST) -> str:
    parts: list[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    return ".".join(reversed(parts))


def _call_name(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return _attr_path(func)
    return None


class PythonInventory(ast.NodeVisitor):
    """Collects symbols and pytest-style tests from a single Python module."""

    def __init__(self, rel_path: str, source: str):
        self.rel_path = rel_path
        self.source = source
        self.lines = source.splitlines()
        self.symbols: list[Symbol] = []
        self.tests: list[DiscoveredTest] = []
        self.class_stack: list[str] = []
        lowered = rel_path.lower()
        self.is_test_file = (
            "/tests/" in f"/{lowered}"
            or "/test/" in f"/{lowered}"
            or PurePosixPath(rel_path).name.startswith("test_")
            or PurePosixPath(rel_path).name.endswith("_test.py")
        )

    # ------------------------------------------------------------- utilities
    def _segment(self, node: ast.AST) -> str:
        try:
            return (ast.get_source_segment(self.source, node) or "")[:600]
        except Exception:  # pragma: no cover - defensive
            return ""

    def _snippet(self, node: ast.AST) -> str:
        start = getattr(node, "lineno", 1) - 1
        end = getattr(node, "end_lineno", start + 1)
        return "\n".join(self.lines[start:end])[:MAX_SNIPPET]

    def _signature(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
        args = node.args
        parts: list[str] = []
        positional = list(args.posonlyargs) + list(args.args)
        defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
        for arg, default in zip(positional, defaults):
            parts.append(arg.arg if default is None else f"{arg.arg}=...")
        if args.vararg:
            parts.append(f"*{args.vararg.arg}")
        elif args.kwonlyargs:
            parts.append("*")
        for arg, default in zip(args.kwonlyargs, args.kw_defaults):
            parts.append(arg.arg if default is None else f"{arg.arg}=...")
        if args.kwarg:
            parts.append(f"**{args.kwarg.arg}")
        prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        return f"{prefix} {node.name}({', '.join(parts)})"

    def _calls(self, node: ast.AST) -> list[str]:
        found: list[str] = []
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                name = _call_name(child)
                if name and name not in found:
                    found.append(name)
            if len(found) >= 60:
                break
        return found

    def _attributes(self, node: ast.AST) -> list[str]:
        found: list[str] = []
        for child in ast.walk(node):
            if isinstance(child, ast.Attribute) and child.attr not in found:
                found.append(child.attr)
            if len(found) >= 80:
                break
        return found

    def _conditions(self, node: ast.AST) -> list[str]:
        found: list[str] = []
        for child in ast.walk(node):
            test = None
            if isinstance(child, (ast.If, ast.While)):
                test = child.test
            elif isinstance(child, ast.IfExp):
                test = child.test
            elif isinstance(child, ast.Assert):
                test = child.test
            elif isinstance(child, ast.comprehension):
                test = child.target
            if test is None:
                continue
            text = self._segment(test)
            if text and text not in found:
                found.append(text)
            if len(found) >= 20:
                break
        return found

    def _raises(self, node: ast.AST) -> list[str]:
        found: list[str] = []
        for child in ast.walk(node):
            if isinstance(child, ast.Raise) and child.exc is not None:
                name = _attr_path(child.exc.func if isinstance(child.exc, ast.Call) else child.exc)
                if name and name not in found:
                    found.append(name)
        return found

    def _decorators(self, node: ast.AST) -> list[str]:
        return [self._segment(dec) for dec in getattr(node, "decorator_list", [])]

    def _route_meta(self, decorators: list[str]) -> dict | None:
        import re

        for text in decorators:
            match = re.search(r"\.\s*(get|post|put|patch|delete)\s*\(", text, re.IGNORECASE)
            if not match:
                continue
            path_match = re.search(r"\(\s*['\"]([^'\"]*)['\"]", text)
            return {
                "http_method": match.group(1).upper(),
                "path": path_match.group(1) if path_match else "",
            }
        return None

    # ---------------------------------------------------------------- visitors
    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.symbols.append(
                Symbol(
                    name=alias.name,
                    qualified_name=f"{self.rel_path}:{alias.name}",
                    kind="import",
                    file_path=self.rel_path,
                    line_start=node.lineno,
                    line_end=getattr(node, "end_lineno", node.lineno),
                    signature=f"import {alias.name}",
                )
            )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        for alias in node.names:
            name = f"{module}.{alias.name}" if module else alias.name
            self.symbols.append(
                Symbol(
                    name=name,
                    qualified_name=f"{self.rel_path}:{name}",
                    kind="import",
                    file_path=self.rel_path,
                    line_start=node.lineno,
                    line_end=getattr(node, "end_lineno", node.lineno),
                    signature=f"from {module} import {alias.name}",
                )
            )
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        decorators = self._decorators(node)
        self.symbols.append(
            Symbol(
                name=node.name,
                qualified_name=".".join(self.class_stack + [node.name]),
                kind="class",
                file_path=self.rel_path,
                line_start=node.lineno,
                line_end=getattr(node, "end_lineno", node.lineno),
                signature=f"class {node.name}",
                docstring=(ast.get_docstring(node) or "")[:800],
                snippet=self._snippet(node),
                decorators=decorators,
                calls=self._calls(node),
                attributes=self._attributes(node),
                conditions=self._conditions(node),
                meta={"bases": [_attr_path(base) for base in node.bases]},
            )
        )
        self.class_stack.append(node.name)
        self.generic_visit(node)
        self.class_stack.pop()

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        decorators = self._decorators(node)
        route = self._route_meta(decorators)
        class_name = self.class_stack[-1] if self.class_stack else ""
        in_test_class = bool(class_name) and class_name.startswith("Test")
        is_test = (
            node.name.startswith("test_")
            and (self.is_test_file or in_test_class)
        ) or (in_test_class and node.name.startswith("test"))

        if is_test:
            qualified = "::".join([part for part in [class_name, node.name] if part])
            self.tests.append(
                DiscoveredTest(
                    node_id=f"{self.rel_path}::{qualified}",
                    file_path=self.rel_path,
                    name=node.name,
                    class_name=class_name,
                    language="python",
                    framework="pytest",
                    line_start=node.lineno,
                    line_end=getattr(node, "end_lineno", node.lineno),
                    markers=[d for d in decorators if d],
                    calls=self._calls(node),
                    source_excerpt=self._snippet(node),
                )
            )
            kind = "test"
        elif class_name:
            kind = "method"
        elif route:
            kind = "route"
        else:
            kind = "function"

        self.symbols.append(
            Symbol(
                name=node.name,
                qualified_name=".".join(
                    part for part in [*self.class_stack, node.name] if part
                ),
                kind=kind,
                file_path=self.rel_path,
                line_start=node.lineno,
                line_end=getattr(node, "end_lineno", node.lineno),
                signature=self._signature(node),
                docstring=(ast.get_docstring(node) or "")[:800],
                snippet=self._snippet(node),
                decorators=[d for d in decorators if d],
                calls=self._calls(node),
                attributes=self._attributes(node),
                conditions=self._conditions(node),
                raises=self._raises(node),
                meta={
                    "class": class_name,
                    "is_async": isinstance(node, ast.AsyncFunctionDef),
                    "quality_flags": _function_quality_flags(node, is_test=is_test),
                    **(route or {}),
                },
            )
        )
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)



def _function_quality_flags(node: ast.FunctionDef | ast.AsyncFunctionDef, *, is_test: bool) -> list[str]:
    body = list(node.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        body = body[1:]
    flags: list[str] = []
    if len(body) == 1 and isinstance(body[0], ast.Pass):
        flags.append("empty_implementation")
    if len(body) == 1 and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and body[0].value.value is Ellipsis:
        flags.append("ellipsis_placeholder")
    if len(body) == 1 and isinstance(body[0], ast.Raise):
        exc = body[0].exc
        name = _attr_path(exc.func if isinstance(exc, ast.Call) else exc)
        if name and name.endswith("NotImplementedError"):
            flags.append("not_implemented")
    if is_test and len(body) == 1 and isinstance(body[0], ast.Assert):
        test = body[0].test
        if isinstance(test, ast.Constant) and test.value is True:
            flags.append("trivial_test_assertion")
    return flags


def _quality_warnings(rel_path: str, source: str, tree: ast.AST | None = None) -> list[str]:
    warnings: list[str] = []
    for line_number, line in enumerate(source.splitlines(), 1):
        if re.search(r"\b(TODO|FIXME|XXX)\b", line, re.IGNORECASE):
            warnings.append(f"{rel_path}:{line_number}: unresolved TODO/FIXME marker; review before treating the feature as complete.")
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                is_test = node.name.startswith("test_") or "/tests/" in f"/{rel_path.lower()}"
                flags = _function_quality_flags(node, is_test=is_test)
                if flags:
                    warnings.append(f"{rel_path}:{node.lineno}: {node.name} may be incomplete or superficial ({', '.join(flags)}); manual review required.")
    else:
        for match in re.finditer(r"(?:function\s+([\w$]+)|(?:const|let|var)\s+([\w$]+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[\w$]+)\s*=>)\s*\{\s*\}", source):
            name = match.group(1) or match.group(2) or "anonymous"
            warnings.append(f"{rel_path}:{_line_number(source, match.start())}: {name} has an empty function body; manual review required.")
        if "test" in rel_path.lower() or "spec" in rel_path.lower():
            if re.search(r"\b(?:it|test)\s*\([^,]+,\s*(?:async\s*)?\(?(?:\)\s*=>|function)\s*\{\s*expect\s*\(\s*true\s*\)\.toBe\(\s*true\s*\)\s*;?\s*\}", source):
                warnings.append(f"{rel_path}: a test appears to contain only a tautological assertion; manual review required.")
    return warnings


def _line_number(source: str, index: int) -> int:
    return source.count("\n", 0, index) + 1


def _classify(rel_path: str, suffix: str, name: str) -> str:
    lowered = rel_path.lower()
    if (
        "/tests/" in f"/{lowered}"
        or "/test/" in f"/{lowered}"
        or "/__tests__/" in f"/{lowered}"
        or name.startswith("test_")
        or name.endswith(("_test.py", ".test.js", ".test.ts", ".test.jsx", ".test.tsx"))
        or ".spec." in name
    ):
        return "test"
    if suffix in SOURCE_EXTENSIONS:
        return "source"
    if name.lower() in MANIFEST_NAMES:
        return "manifest"
    if suffix in CONFIG_EXTENSIONS:
        return "config"
    if suffix in DOC_EXTENSIONS or name.lower().startswith("readme"):
        return "documentation"
    return "other"


def analyze_repository(
    root: str | Path,
    *,
    max_files: int | None = None,
    max_file_bytes: int | None = None,
) -> AnalysisInventory:
    """Walk a repository and return a complete analysis inventory."""
    started = time.perf_counter()
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise FileNotFoundError(f"Repository root is not a directory: {root_path}")

    file_limit = max_files or settings.analysis_max_files
    size_limit = max_file_bytes or settings.analysis_max_file_bytes

    inventory = AnalysisInventory()
    language_counts: dict[str, int] = {}
    unsupported_counts: dict[str, int] = {}
    unparsed: list[str] = []
    total_files = 0

    for current, dirs, names in os.walk(root_path):
        dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS and not os.path.islink(os.path.join(current, d)))
        for name in sorted(names):
            path = Path(current) / name
            if path.is_symlink():
                inventory.warnings.append(f"Skipped symbolic link: {path.name}")
                continue
            rel = path.relative_to(root_path).as_posix()
            suffix = path.suffix.lower()
            kind = _classify(rel, suffix, name)
            try:
                size = path.stat().st_size
            except OSError:
                inventory.warnings.append(f"Could not read file metadata: {rel}")
                continue

            language = SOURCE_EXTENSIONS.get(suffix)
            if language is None:
                if suffix in OTHER_SOURCE_EXTENSIONS:
                    label = OTHER_SOURCE_EXTENSIONS[suffix]
                    unsupported_counts[label] = unsupported_counts.get(label, 0) + 1
                elif kind in {"source", "test"}:
                    unsupported_counts[suffix or "unknown"] = (
                        unsupported_counts.get(suffix or "unknown", 0) + 1
                    )

            total_files += 1
            if total_files > file_limit:
                inventory.warnings.append(
                    f"Repository exceeds the analysis limit of {file_limit} files; "
                    "remaining files were not analysed."
                )
                break

            record = FileRecord(
                path=rel,
                language=language or (suffix.lstrip(".") or "unknown"),
                lines=0,
                size=size,
                kind=kind,
                supported=bool(language),
            )

            if size > size_limit:
                inventory.warnings.append(
                    f"Skipped {rel}: {size} bytes exceeds the per-file analysis limit."
                )
                record.supported = False
                inventory.files.append(record)
                unparsed.append(rel)
                continue

            if language is None:
                inventory.files.append(record)
                continue

            try:
                source = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                inventory.warnings.append(f"Could not read {rel}")
                record.supported = False
                inventory.files.append(record)
                unparsed.append(rel)
                continue

            record.lines = len(source.splitlines())
            language_counts[language] = language_counts.get(language, 0) + 1

            if language == "python":
                try:
                    tree = ast.parse(source, filename=rel)
                except SyntaxError as exc:
                    inventory.errors.append(
                        f"{rel}: syntax error at line {exc.lineno}: {exc.msg}"
                    )
                    record.supported = False
                    inventory.files.append(record)
                    unparsed.append(rel)
                    continue
                visitor = PythonInventory(rel, source)
                visitor.visit(tree)
                inventory.warnings.extend(_quality_warnings(rel, source, tree))
                inventory.symbols.extend(visitor.symbols)
                inventory.tests.extend(visitor.tests)
                record.parser = "ast"
            else:
                symbols, tests, warnings = parse_js_file(rel, source, language)
                inventory.warnings.extend(_quality_warnings(rel, source))
                inventory.symbols.extend(symbols)
                inventory.tests.extend(tests)
                inventory.warnings.extend(warnings)
                record.parser = "tree-sitter" if any(s.parser == "tree-sitter" for s in symbols) else "heuristic"
                if not symbols:
                    inventory.warnings.append(
                        f"{rel}: no symbols were extracted (structural heuristic found none)."
                    )
            inventory.files.append(record)

        if total_files > file_limit:
            break

    inventory.languages = [
        {"language": lang, "files": count}
        for lang, count in sorted(language_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    inventory.unsupported_languages = [
        {"language": lang, "files": count}
        for lang, count in sorted(unsupported_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    if inventory.unsupported_languages:
        summary = ", ".join(f"{item['language']} ({item['files']})" for item in inventory.unsupported_languages[:8])
        inventory.warnings.append(
            f"Unsupported languages were indexed but not parsed: {summary}. "
            "No symbols or tests were extracted from those files."
        )
    if unparsed:
        inventory.warnings.append(
            f"{len(unparsed)} file(s) could not be parsed and are not represented in the symbol graph."
        )
    if not inventory.files:
        inventory.warnings.append("No files were found in the uploaded repository.")

    inventory.duration_ms = int((time.perf_counter() - started) * 1000)
    return inventory
