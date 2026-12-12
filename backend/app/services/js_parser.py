"""JavaScript / TypeScript analysis.

Tree-sitter is used when it happens to be installed; otherwise a structural
heuristic parser extracts symbol boundaries. Either way the parser that
actually ran is reported per symbol, so the UI never claims a file was parsed
by a tool that was not available.
"""

from __future__ import annotations

import re
from typing import Any

from .symbols import DiscoveredTest, Symbol

MAX_SNIPPET = 4000

_CLASS_RE = re.compile(
    r"^[ \t]*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)",
    re.MULTILINE,
)
_FUNC_RE = re.compile(
    r"^[ \t]*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(",
    re.MULTILINE,
)
_ARROW_RE = re.compile(
    r"^[ \t]*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?=\s*"
    r"(?:async\s*)?(?:\([^)\n]*\)|[A-Za-z_$][\w$]*)\s*=>",
    re.MULTILINE,
)
_METHOD_RE = re.compile(
    r"^[ \t]{2,}(?:async\s+)?(?:static\s+)?(?:get\s+|set\s+)?"
    r"([A-Za-z_$][\w$]*)\s*\([^;{}\n]*\)\s*(?::[^{}\n]+)?\{",
    re.MULTILINE,
)
_ROUTE_RE = re.compile(
    r"\b(?:app|router|server|api|route|r)\s*\.\s*(get|post|put|patch|delete|all)\s*\(\s*"
    r"['\"`]([^'\"`]+)['\"`]",
    re.IGNORECASE,
)
_DECORATOR_ROUTE_RE = re.compile(r"@(Get|Post|Put|Patch|Delete)\s*\(\s*['\"]([^'\"]*)['\"]")
_TEST_RE = re.compile(
    r"\b(?:it|test|specify)(?:\.(?:only|skip|concurrent))?\s*\(\s*(['\"`])(.+?)\1",
    re.IGNORECASE,
)
_DESCRIBE_RE = re.compile(r"\bdescribe(?:\.(?:only|skip))?\s*\(\s*(['\"`])(.+?)\1", re.IGNORECASE)
_CALL_RE = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\(")
_CONDITION_RE = re.compile(r"\b(?:if|else|switch|case|while|\?\?|\|\||&&|===|!==)\b")

_METHOD_KEYWORDS = {
    "if", "for", "while", "switch", "catch", "return", "function", "else", "do", "try",
    "constructor", "super", "typeof", "await", "new",
}


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _match_brace(text: str, start: int) -> int:
    """Return the index of the brace closing the one at ``start`` (-1 if none)."""
    depth = 0
    index = start
    quote: str | None = None
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in "'\"`":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


def _block_end_line(text: str, from_index: int) -> int:
    brace = text.find("{", from_index)
    if brace == -1:
        newline = text.find("\n", from_index)
        return _line_of(text, newline if newline != -1 else len(text) - 1)
    closing = _match_brace(text, brace)
    if closing == -1:
        return _line_of(text, len(text) - 1)
    return _line_of(text, closing)


def _snippet_for(text: str, start_line: int, end_line: int) -> str:
    lines = text.splitlines()
    chunk = "\n".join(lines[start_line - 1 : end_line])
    return chunk[:MAX_SNIPPET]


def _calls_in(snippet: str) -> list[str]:
    found: list[str] = []
    for match in _CALL_RE.finditer(snippet):
        name = match.group(1)
        if name in _METHOD_KEYWORDS or name in found:
            continue
        found.append(name)
        if len(found) >= 40:
            break
    return found


def _conditions_in(snippet: str) -> list[str]:
    lines = []
    for raw in snippet.splitlines():
        line = raw.strip()
        if _CONDITION_RE.search(line) and len(line) < 220:
            lines.append(line)
        if len(lines) >= 20:
            break
    return lines


def _tree_sitter_symbols(source: str, language: str) -> list[dict[str, Any]] | None:
    """Optional tree-sitter path. Returns None when the package is unavailable."""
    try:  # pragma: no cover - depends on optional native wheels
        from tree_sitter_languages import get_parser  # type: ignore
    except Exception:
        return None
    try:  # pragma: no cover
        parser = get_parser(language)
        tree = parser.parse(source.encode("utf-8"))
    except Exception:
        return None

    wanted = {
        "function_declaration": "function",
        "function_expression": "function",
        "method_definition": "method",
        "class_declaration": "class",
        "lexical_declaration": "function",
        "arrow_function": "function",
        "export_statement": "function",
    }
    results: list[dict[str, Any]] = []

    def walk(node, depth: int = 0) -> None:  # pragma: no cover
        if depth > 12:
            return
        kind = wanted.get(node.type)
        if kind and node.child_by_field_name("name") is not None:
            name_node = node.child_by_field_name("name")
            results.append(
                {
                    "name": source.encode("utf-8")[name_node.start_byte : name_node.end_byte].decode(
                        "utf-8", "replace"
                    ),
                    "kind": kind,
                    "line_start": node.start_point[0] + 1,
                    "line_end": node.end_point[0] + 1,
                }
            )
        for child in node.children:
            walk(child, depth + 1)

    walk(tree.root_node)
    return results or None


def parse_js_file(
    rel_path: str, source: str, language: str
) -> tuple[list[Symbol], list[DiscoveredTest], list[str]]:
    """Extract symbols, routes and tests from a JS/TS source file."""
    symbols: list[Symbol] = []
    tests: list[DiscoveredTest] = []
    warnings: list[str] = []
    seen: set[tuple[str, int]] = set()

    ts_symbols = _tree_sitter_symbols(source, "typescript" if language == "typescript" else "javascript")
    parser_label = "tree-sitter" if ts_symbols else "heuristic"

    def add_symbol(name: str, kind: str, start: int, end: int, **meta: Any) -> None:
        key = (name, start)
        if key in seen or not name:
            return
        seen.add(key)
        snippet = _snippet_for(source, start, end)
        symbols.append(
            Symbol(
                name=name,
                qualified_name=f"{rel_path}:{name}",
                kind=kind,
                file_path=rel_path,
                language=language,
                line_start=start,
                line_end=end,
                signature=snippet.splitlines()[0][:200] if snippet else name,
                snippet=snippet,
                calls=_calls_in(snippet),
                conditions=_conditions_in(snippet),
                parser=parser_label,
                meta=meta,
            )
        )

    if ts_symbols:
        for entry in ts_symbols:
            add_symbol(
                entry["name"],
                entry["kind"],
                int(entry["line_start"]),
                int(entry["line_end"]),
                extractor="tree-sitter",
            )
    else:
        for match in _CLASS_RE.finditer(source):
            add_symbol(
                match.group(1),
                "class",
                _line_of(source, match.start()),
                _block_end_line(source, match.end()),
            )
        for match in _FUNC_RE.finditer(source):
            add_symbol(
                match.group(1),
                "function",
                _line_of(source, match.start()),
                _block_end_line(source, match.end()),
            )
        for match in _ARROW_RE.finditer(source):
            add_symbol(
                match.group(1),
                "function",
                _line_of(source, match.start()),
                _block_end_line(source, match.end()),
            )
        class_ranges: list[tuple[int, int]] = []
        for match in _CLASS_RE.finditer(source):
            end_index = _match_brace(source, source.find("{", match.end()))
            if end_index != -1:
                class_ranges.append((match.start(), end_index))
        for match in _METHOD_RE.finditer(source):
            name = match.group(1)
            if name in _METHOD_KEYWORDS:
                continue
            inside = any(start <= match.start() <= end for start, end in class_ranges)
            if not inside:
                continue
            add_symbol(
                name,
                "method",
                _line_of(source, match.start()),
                _block_end_line(source, match.end()),
            )

    for match in _ROUTE_RE.finditer(source):
        method = match.group(1).upper()
        path = match.group(2)
        start = _line_of(source, match.start())
        name = f"{method} {path}"
        if (name, start) in seen:
            continue
        seen.add((name, start))
        end = _block_end_line(source, match.end())
        symbols.append(
            Symbol(
                name=name,
                qualified_name=f"{rel_path}:{name}",
                kind="route",
                file_path=rel_path,
                language=language,
                line_start=start,
                line_end=end,
                signature=match.group(0)[:200],
                snippet=_snippet_for(source, start, end),
                parser=parser_label,
                meta={"http_method": method, "path": path},
            )
        )

    for match in _DECORATOR_ROUTE_RE.finditer(source):
        method = match.group(1).upper()
        path = match.group(2) or "/"
        start = _line_of(source, match.start())
        symbols.append(
            Symbol(
                name=f"{method} {path}",
                qualified_name=f"{rel_path}:{method} {path}",
                kind="route",
                file_path=rel_path,
                language=language,
                line_start=start,
                line_end=_block_end_line(source, match.end()),
                signature=match.group(0)[:200],
                snippet=_snippet_for(source, start, _block_end_line(source, match.end())),
                parser=parser_label,
                meta={"http_method": method, "path": path},
            )
        )

    test_file = "test" in rel_path.lower() or "spec" in rel_path.lower()
    if test_file:
        describe_names = [m.group(2) for m in _DESCRIBE_RE.finditer(source)]
        for match in _TEST_RE.finditer(source):
            title = match.group(2).strip()
            start = _line_of(source, match.start())
            end = _block_end_line(source, match.end())
            node = f"{rel_path}::{title}"
            if any(t.node_id == node for t in tests):
                continue
            tests.append(
                DiscoveredTest(
                    node_id=node,
                    file_path=rel_path,
                    name=title[:200],
                    class_name=describe_names[0][:120] if describe_names else "",
                    language=language,
                    framework="jest",
                    line_start=start,
                    line_end=end,
                    markers=[],
                    calls=_calls_in(_snippet_for(source, start, end)),
                    source_excerpt=_snippet_for(source, start, end),
                )
            )
        if tests:
            warnings.append(
                f"{rel_path}: {len(tests)} JavaScript/TypeScript test(s) were discovered but "
                "only pytest is executed by the isolated runner."
            )

    return symbols, tests, warnings
