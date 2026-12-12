"""Symbol relevance scoring and test-to-criterion mapping.

This module answers two questions for every acceptance criterion:
1. Which code symbols could plausibly implement this behaviour?
2. Which tests actually exercise those symbols and this behaviour?

Keyword overlap is only the starting point for (1); a symbol must also match a
capability concept before it can carry implementation evidence, and the
traceability engine inspects the symbol's operations and conditions before any
status is assigned.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from .concepts import Concept, concepts_for_text, compile_pattern
from .symbols import DiscoveredTest, Symbol
from .textutil import strip_comments, tokenize

RELATED_TEST_THRESHOLD = 0.50
VERIFYING_TEST_THRESHOLD = 0.70
SYMBOL_THRESHOLD = 0.25
IMPLEMENTATION_SYMBOL_THRESHOLD = 0.35
MAX_CANDIDATES = 12

IGNORED_SYMBOL_KINDS = {"import", "test"}


def attr(obj: Any, name: str, default: Any = None) -> Any:
    """Read a field from an ORM object or a plain dict."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


@dataclass
class CriterionProfile:
    criterion_id: str
    code: str
    text: str
    priority: str
    concepts: list[Concept]
    tokens: set[str]
    concept_tokens: set[str]
    logic: list[Any] = field(default_factory=list)
    negative: list[Any] = field(default_factory=list)
    test_hints: list[re.Pattern] = field(default_factory=list)
    symbol_hints: list[re.Pattern] = field(default_factory=list)
    domain: list[re.Pattern] = field(default_factory=list)

    @property
    def concept_keys(self) -> list[str]:
        return [c.key for c in self.concepts]


def _as_patterns(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    return list(value or [])


def build_profile(criterion: Any) -> CriterionProfile:
    text = attr(criterion, "text", "") or ""
    stored = attr(criterion, "concepts", []) or []
    if isinstance(stored, str):
        stored = [stored]
    concepts = concepts_for_text(text, list(stored))
    concept_tokens: set[str] = set()
    for concept in concepts:
        concept_tokens |= concept.all_tokens()
    return CriterionProfile(
        criterion_id=attr(criterion, "id", ""),
        code=attr(criterion, "code", ""),
        text=text,
        priority=attr(criterion, "priority", "medium"),
        concepts=concepts,
        tokens=tokenize(text),
        concept_tokens=concept_tokens,
        logic=[pattern for concept in concepts for pattern in concept.logic],
        negative=[pattern for concept in concepts for pattern in concept.negative],
        test_hints=[
            compile_pattern(hint)
            for concept in concepts
            for hint in _as_patterns(concept.test_hints)
        ],
        symbol_hints=[
            compile_pattern(hint)
            for concept in concepts
            for hint in _as_patterns(concept.symbol_hints)
        ],
        domain=[
            compile_pattern(hint)
            for concept in concepts
            for hint in _as_patterns(concept.domain_hints)
        ],

    )


@dataclass
class SymbolMatch:
    symbol: Symbol
    score: float
    reasons: list[str]
    matched_tokens: list[str] = field(default_factory=list)
    via_domain: bool = False


def _name_text(symbol: Symbol) -> str:
    qualified = symbol.qualified_name.split(":")[-1]
    return f"{symbol.name} {qualified}"


def score_symbol(profile: CriterionProfile, symbol: Symbol) -> SymbolMatch | None:
    if symbol.kind in IGNORED_SYMBOL_KINDS:
        return None

    name_text = _name_text(symbol)
    name_tokens = tokenize(name_text)
    file_tokens = tokenize(symbol.file_path)
    doc_tokens = tokenize(f"{symbol.docstring} {symbol.signature}")
    call_tokens = tokenize(" ".join(list(symbol.calls) + list(symbol.attributes)))

    overlap = profile.tokens & name_tokens
    name_ratio = len(overlap) / max(1, len(profile.tokens))
    hint_hit = any(pattern.search(name_text) for pattern in profile.symbol_hints)
    concept_overlap = profile.concept_tokens & name_tokens
    file_overlap = profile.tokens & file_tokens
    doc_overlap = profile.tokens & doc_tokens
    call_overlap = profile.tokens & call_tokens

    if not overlap and not hint_hit:
        return None

    score = 0.0
    reasons: list[str] = []
    if overlap:
        score += min(0.50, name_ratio * 0.9)
        reasons.append(f"name matches {', '.join(sorted(overlap)[:4])}")
    if hint_hit:
        score += 0.30
        reasons.append("symbol name matches a capability pattern")
    if concept_overlap:
        score += 0.10
    if file_overlap:
        score += 0.08
        reasons.append(f"file path relates to {', '.join(sorted(file_overlap)[:3])}")
    if doc_overlap:
        score += min(0.10, len(doc_overlap) / max(1, len(profile.tokens)) * 0.3)
        reasons.append("docstring/signature mentions the behaviour")
    if call_overlap:
        score += min(0.08, len(call_overlap) / max(1, len(profile.tokens)) * 0.25)

    score = min(1.0, score)
    if score < SYMBOL_THRESHOLD:
        return None
    return SymbolMatch(
        symbol=symbol,
        score=round(score, 3),
        reasons=reasons,
        matched_tokens=sorted(overlap)[:8],
    )


def domain_symbols(
    profile: CriterionProfile, symbols: Iterable[Symbol], exclude: set[str]
) -> list[SymbolMatch]:
    """Symbols inside the feature area even when the name does not match the text."""
    matches: list[SymbolMatch] = []
    for symbol in symbols:
        if symbol.kind in IGNORED_SYMBOL_KINDS or symbol.name in exclude:
            continue
        haystack = f"{_name_text(symbol)} {symbol.file_path}"
        hits = [pattern.pattern for pattern in profile.domain if pattern.search(haystack)]
        if not hits:
            continue
        score = min(0.5, 0.26 + 0.05 * len(hits))
        matches.append(
            SymbolMatch(
                symbol=symbol,
                score=round(score, 3),
                reasons=["located inside the feature area of this criterion"],
                via_domain=True,
            )
        )
    matches.sort(key=lambda match: (-match.score, match.symbol.line_start))
    return matches


def candidate_symbols(
    profile: CriterionProfile, symbols: Iterable[Symbol], limit: int = MAX_CANDIDATES
) -> list[SymbolMatch]:
    symbol_list = list(symbols)
    direct: list[SymbolMatch] = []
    for symbol in symbol_list:
        match = score_symbol(profile, symbol)
        if match:
            direct.append(match)
    direct.sort(key=lambda match: (-match.score, match.symbol.file_path, match.symbol.line_start))

    if len(direct) < limit:
        seen = {match.symbol.name for match in direct}
        # Domain context only matters when the concept has a domain definition.
        domain = domain_symbols(profile, symbol_list, seen)
        direct.extend(domain[: max(0, limit - len(direct))])
    return direct[:limit]


@dataclass
class TestMatch:
    criterion_id: str
    node_id: str
    confidence: float
    rationale: str
    concepts: list[str] = field(default_factory=list)
    test: DiscoveredTest | None = None

    @property
    def verifying(self) -> bool:
        return self.confidence >= VERIFYING_TEST_THRESHOLD


_ASSERTION_RE = re.compile(
    r"\bassert\b|\bexpect\s*\(|\.should\b|\bpytest\.raises\b|\bassertRaises\b|"
    r"\bto\.(?:be|equal|throw|have)\b|\bself\.assert\w+",
    re.IGNORECASE,
)
ASSERTION_LOOKAHEAD = 3


def _assertion_windows(body: str) -> list[tuple[int, int]]:
    """Line ranges that begin at an assertion and cover the following statements."""
    windows: list[tuple[int, int]] = []
    for index, line in enumerate(body.splitlines()):
        if _ASSERTION_RE.search(line):
            windows.append((index, index + ASSERTION_LOOKAHEAD))
    return windows


def concept_assertions(profile: CriterionProfile, body: str) -> list[str]:
    """Concept-specific logic that appears inside an assertion, not in setup code."""
    windows = _assertion_windows(body)
    if not windows:
        return []
    lines = body.splitlines()
    labels: list[str] = []
    for pattern in profile.logic:
        regex = compile_pattern(pattern.pattern)
        for start, end in windows:
            if any(regex.search(lines[i]) for i in range(start, min(end + 1, len(lines)))):
                labels.append(pattern.label)
                break
    return labels


def _call_references(test: DiscoveredTest) -> set[str]:
    references: set[str] = set()
    for call in test.calls:
        references.add(call)
        references.add(call.split(".")[-1])
    return references


def map_tests(
    profiles: list[CriterionProfile],
    tests: Iterable[DiscoveredTest],
    evidence_symbols: dict[str, set[str]],
) -> list[TestMatch]:
    """Link tests to the criteria they actually exercise."""
    links: list[TestMatch] = []
    for test in tests:
        references = _call_references(test)
        body = strip_comments(test.source_excerpt, test.language)
        body_tokens = tokenize(body)
        for profile in profiles:
            score = 0.0
            reasons: list[str] = []
            symbol_names = evidence_symbols.get(profile.criterion_id, set())
            overlap = references & symbol_names
            if overlap:
                score += 0.55
                reasons.append(f"exercises {', '.join(sorted(overlap)[:3])}")
            concept_logic = concept_assertions(profile, body)
            if concept_logic:
                score += 0.25
                reasons.append(f"asserts {concept_logic[0]}")
            name_hits = [
                concept.key
                for concept in profile.concepts
                if any(
                    compile_pattern(hint).search(test.name)
                    for hint in _as_patterns(concept.test_hints)
                )
            ]
            if name_hits:
                score += 0.25
                reasons.append(f"named for {', '.join(name_hits)}")
            if profile.concept_tokens & body_tokens:
                score += 0.05
            if score < RELATED_TEST_THRESHOLD:
                continue
            links.append(
                TestMatch(
                    criterion_id=profile.criterion_id,
                    node_id=test.node_id,
                    confidence=round(min(0.95, score), 3),
                    rationale="; ".join(reasons) or "related to this criterion",
                    concepts=[concept.key for concept in profile.concepts],
                    test=test,
                )
            )
    return links
