"""Plain data structures produced by the code analyzer."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class FileRecord:
    path: str
    language: str
    lines: int
    size: int
    kind: str
    parser: str | None = None
    supported: bool = True

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "language": self.language,
            "lines": self.lines,
            "size": self.size,
            "kind": self.kind,
            "parser": self.parser,
            "supported": self.supported,
        }


@dataclass
class Symbol:
    name: str
    kind: str
    file_path: str
    language: str = "python"
    qualified_name: str = ""
    line_start: int = 1
    line_end: int = 1
    signature: str = ""
    docstring: str = ""
    snippet: str = ""
    decorators: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    attributes: list[str] = field(default_factory=list)
    conditions: list[str] = field(default_factory=list)
    raises: list[str] = field(default_factory=list)
    parser: str = "ast"
    meta: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind,
            "file_path": self.file_path,
            "language": self.language,
            "qualified_name": self.qualified_name,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "signature": self.signature,
            "docstring": self.docstring,
            "snippet": self.snippet,
            "decorators": list(self.decorators),
            "calls": list(self.calls),
            "attributes": list(self.attributes),
            "conditions": list(self.conditions),
            "raises": list(self.raises),
            "parser": self.parser,
            "meta": dict(self.meta),
        }


@dataclass
class DiscoveredTest:
    node_id: str
    file_path: str
    name: str
    class_name: str = ""
    language: str = "python"
    framework: str = "pytest"
    line_start: int = 1
    line_end: int = 1
    markers: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    source_excerpt: str = ""

    def as_dict(self) -> dict:
        return {
            "node_id": self.node_id,
            "file_path": self.file_path,
            "name": self.name,
            "class_name": self.class_name,
            "language": self.language,
            "framework": self.framework,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "markers": list(self.markers),
            "calls": list(self.calls),
            "source_excerpt": self.source_excerpt,
        }


@dataclass
class AnalysisInventory:
    files: list[FileRecord] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    tests: list[DiscoveredTest] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    languages: list[dict] = field(default_factory=list)
    unsupported_languages: list[dict] = field(default_factory=list)
    duration_ms: int = 0

    @property
    def symbol_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for symbol in self.symbols:
            counts[symbol.kind] = counts.get(symbol.kind, 0) + 1
        return counts

    def symbol_names(self) -> list[str]:
        return [s.name for s in self.symbols]

    def file_paths(self) -> list[str]:
        return [f.path for f in self.files]
