"""Layered, evidence-driven traceability engine.

Layers, in order of strength:
  1. symbol  - which functions/classes/routes plausibly implement the behaviour
  2. logic   - what those symbols actually do (operations, conditions, errors)
  3. test    - which tests exercise those symbols and this behaviour
  4. execution - whether those tests passed, failed, were skipped or never ran
  5. ai      - optional narrative explanation, never a status change

Status rules are explicit and deliberately conservative:
  * a matching symbol name alone can never satisfy a criterion;
  * satisfying a criterion needs concept-specific logic *and* a passing test
    that was mapped to that criterion;
  * a failing test does not prove the implementation is missing;
  * absence of evidence is reported as ``unverified``, not as ``missing``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..constants import (
    STATUS_MISSING,
    STATUS_PARTIAL,
    STATUS_SATISFIED,
    STATUS_UNVERIFIED,
)
from .concepts import LogicPattern, concept_tokens, domain_presence
from .matching import (
    IMPLEMENTATION_SYMBOL_THRESHOLD,
    CriterionProfile,
    SymbolMatch,
    TestMatch,
    build_profile,
    candidate_symbols,
    map_tests,
)
from .symbols import AnalysisInventory
from .textutil import strip_comments

MAX_SYMBOL_EVIDENCE = 6
MAX_LOGIC_EVIDENCE = 12

GENERIC_LOGIC: tuple[LogicPattern, ...] = (
    LogicPattern(r"\breturn\b|\byield\b", "returns a result", "operation", 0.5),
    LogicPattern(r"\bif\b|\belse\b|\bswitch\b|\bcase\b", "branches on a condition", "condition", 0.5),
    LogicPattern(r"\braise\b|\bthrow\b|\bexcept\b|\bcatch\b", "handles an error path", "exception", 0.5),
)


@dataclass
class EvidenceItem:
    criterion_id: str
    layer: str
    evidence_type: str
    file_path: str
    symbol_name: str
    line_start: int
    line_end: int
    explanation: str
    confidence: float
    concept: str = ""
    related_tests: list[str] = field(default_factory=list)
    test_outcome: str = ""

    def as_dict(self) -> dict:
        return {
            "criterion_id": self.criterion_id,
            "layer": self.layer,
            "evidence_type": self.evidence_type,
            "file_path": self.file_path,
            "symbol_name": self.symbol_name,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "explanation": self.explanation,
            "confidence": round(self.confidence, 2),
            "concept": self.concept,
            "related_tests": list(self.related_tests),
            "test_outcome": self.test_outcome,
        }


@dataclass
class CriterionResult:
    criterion_id: str
    code: str
    text: str
    status: str
    confidence: float
    reason: str
    evidence: list[EvidenceItem] = field(default_factory=list)
    tests: list[TestMatch] = field(default_factory=list)
    missing_details: list[str] = field(default_factory=list)
    implementation_found: bool = False
    test_verified: bool = False
    layer_counts: dict[str, int] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)
    concepts: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "criterion_id": self.criterion_id,
            "code": self.code,
            "text": self.text,
            "status": self.status,
            "confidence": round(self.confidence, 2),
            "reason": self.reason,
            "implementation_found": self.implementation_found,
            "test_verified": self.test_verified,
            "missing_details": list(self.missing_details),
            "layer_counts": dict(self.layer_counts),
            "files": list(self.files),
            "concepts": list(self.concepts),
            "evidence": [item.as_dict() for item in self.evidence],
            "tests": [
                {
                    "node_id": match.node_id,
                    "confidence": match.confidence,
                    "rationale": match.rationale,
                    "verifying": match.verifying,
                    "outcome": "",
                }
                for match in self.tests
            ],
        }


def _scan_logic(
    profile: CriterionProfile,
    match: SymbolMatch,
    related_tests: list[str],
) -> list[EvidenceItem]:
    """Find concept-specific operations inside a relevant symbol."""
    symbol = match.symbol
    if not symbol.snippet:
        return []
    stripped = strip_comments(symbol.snippet, symbol.language).splitlines()
    items: list[EvidenceItem] = []
    seen: set[tuple[int, str]] = set()

    patterns = profile.logic or list(GENERIC_LOGIC)
    for pattern in patterns:
        regex = re.compile(pattern.pattern, re.IGNORECASE)
        hits = 0
        for offset, line in enumerate(stripped):
            if not line.strip():
                continue
            if not regex.search(line):
                continue
            line_no = symbol.line_start + offset
            key = (line_no, pattern.label)
            if key in seen:
                continue
            seen.add(key)
            confidence = min(0.95, pattern.weight * 0.75 + match.score * 0.35)
            items.append(
                EvidenceItem(
                    criterion_id=profile.criterion_id,
                    layer="logic",
                    evidence_type=pattern.evidence_type,
                    file_path=symbol.file_path,
                    symbol_name=symbol.qualified_name or symbol.name,
                    line_start=line_no,
                    line_end=line_no,
                    explanation=f"{pattern.label} ({symbol.name}, line {line_no})",
                    confidence=confidence,
                    concept=profile.concept_keys[0] if profile.concept_keys else "",
                    related_tests=related_tests,
                )
            )
            hits += 1
            if hits >= 2:
                break
        if len(items) >= MAX_LOGIC_EVIDENCE:
            break
    return items


def _scan_negative(profile: CriterionProfile, match: SymbolMatch) -> list[EvidenceItem]:
    import re as _re

    symbol = match.symbol
    stripped = strip_comments(symbol.snippet, symbol.language).splitlines()
    items: list[EvidenceItem] = []
    for pattern in profile.negative:
        regex = re.compile(pattern.pattern, re.IGNORECASE)
        for offset, line in enumerate(stripped):
            if not regex.search(line):
                continue
            items.append(
                EvidenceItem(
                    criterion_id=profile.criterion_id,
                    layer="logic",
                    evidence_type="negative",
                    file_path=symbol.file_path,
                    symbol_name=symbol.qualified_name or symbol.name,
                    line_start=symbol.line_start + offset,
                    line_end=symbol.line_start + offset,
                    explanation=f"Contradicting pattern: {pattern.label}",
                    confidence=min(0.9, 0.5 + pattern.weight * 0.4),
                    concept=profile.concept_keys[0] if profile.concept_keys else "",
                )
            )
            break
    return items


def _domain_signal(
    profiles: CriterionProfile, inventory: AnalysisInventory
) -> tuple[bool, list[str]]:
    presence = domain_presence(
        profiles.concepts,
        [symbol.name for symbol in inventory.symbols if symbol.kind not in {"import"}],
        [file.path for file in inventory.files],
    )
    return presence.present, presence.matched_hints


def _decide(
    profile: CriterionProfile,
    symbol_items: list[EvidenceItem],
    logic_items: list[EvidenceItem],
    negative_items: list[EvidenceItem],
    test_links: list[TestMatch],
    outcomes: dict[str, str],
    domain_present: bool,
    domain_hints: list[str],
) -> tuple[str, str, list[float], bool, bool, list[str]]:
    """Return (status, reason, confidence_inputs, implementation_found, test_verified, missing)."""
    verifying = [link for link in test_links if link.verifying]
    passed_verifying = [link for link in verifying if outcomes.get(link.node_id) == "passed"]
    failed_verifying = [
        link for link in verifying if outcomes.get(link.node_id) in {"failed", "error"}
    ]
    skipped_verifying = [
        link for link in verifying if outcomes.get(link.node_id) == "skipped"
    ]
    unexecuted = [link for link in test_links if link.node_id not in outcomes]
    strong_impl = bool(logic_items) and bool(symbol_items)
    files = sorted({item.file_path for item in symbol_items + logic_items})

    if negative_items:
        labels = "; ".join(dict.fromkeys(item.explanation for item in negative_items))
        return (
            STATUS_PARTIAL,
            "Relevant code exists, but contradicting evidence was detected: "
            f"{labels}. The criterion is therefore not satisfied as written.",
            [max(item.confidence for item in negative_items)],
            True,
            False,
            [item.explanation for item in negative_items],
        )

    if strong_impl and passed_verifying and not failed_verifying:
        names = ", ".join(sorted({link.node_id.split("::")[-1] for link in passed_verifying})[:4])
        return (
            STATUS_SATISFIED,
            f"Implementation evidence was found in {', '.join(files[:3])} and "
            f"{len(passed_verifying)} criterion-specific test(s) passed in the isolated runner: {names}.",
            [max(item.confidence for item in logic_items)]
            + [link.confidence for link in passed_verifying],
            True,
            True,
            [],
        )

    if strong_impl and failed_verifying:
        names = ", ".join(sorted({link.node_id for link in failed_verifying})[:3])
        return (
            STATUS_PARTIAL,
            "Implementation evidence exists, but criterion-specific tests failed: "
            f"{names}. A failing test shows the behaviour is broken, not that the code is absent.",
            [max(item.confidence for item in logic_items)]
            + [link.confidence for link in failed_verifying],
            True,
            False,
            [f"Failing tests: {names}"],
        )

    if strong_impl and verifying:
        names = ", ".join(sorted({link.node_id for link in verifying})[:3])
        return (
            STATUS_PARTIAL,
            "Implementation evidence exists and tests that verify this criterion were found, "
            f"but they have not been executed yet ({names}). Run them to reach a verified status.",
            [max(item.confidence for item in logic_items)]
            + [max(link.confidence for link in verifying) * 0.5],
            True,
            False,
            [f"Tests not executed: {names}"],
        )

    if strong_impl:
        detail = "No test was mapped to this criterion."
        if unexecuted:
            detail = f"{len(unexecuted)} related test(s) exist but do not specifically verify this behaviour."
        return (
            STATUS_PARTIAL,
            "Implementation evidence was found, but no executed test verifies this behaviour.",
            [max(item.confidence for item in logic_items)],
            True,
            False,
            [detail, "Add a test that asserts this behaviour and execute it in the isolated runner."],
        )

    if symbol_items:
        if domain_present:
            return (
                STATUS_MISSING,
                "The feature area exists in this repository "
                f"(matched: {', '.join(domain_hints[:5])}), but none of the expected "
                f"operations for this behaviour were found (searched {', '.join(files[:3]) or 'related symbols'}).",
                [max(item.confidence for item in symbol_items)],
                False,
                False,
                [
                    "Expected at least one of: "
                    + ", ".join(dict.fromkeys(pattern.label for pattern in profile.logic)),
                ],
            )
        return (
            STATUS_UNVERIFIED,
            "Related code was found, but it does not implement this behaviour and the "
            "feature area could not be confirmed. Insufficient evidence to decide.",
            [max(item.confidence for item in symbol_items) * 0.5],
            False,
            False,
            ["Insufficient evidence: no concept-specific implementation logic was located."],
        )

    if domain_present:
        return (
            STATUS_MISSING,
            "No symbol matching this behaviour was found, while the related feature area "
            f"is present in the repository (matched: {', '.join(domain_hints[:5])}).",
            [0.2],
            False,
            False,
            ["No implementation symbol matched this criterion."],
        )

    return (
        STATUS_UNVERIFIED,
        "No related code was located. This is insufficient evidence, not proof that the "
        "behaviour is absent: the repository may not contain this feature or the analysis "
        "may not recognise it.",
        [0.1],
        False,
        False,
        ["No matching implementation was located."],
    )


def build_traceability(
    criteria: Iterable[Any],
    inventory: AnalysisInventory,
    outcomes: dict[str, str] | None = None,
) -> list[CriterionResult]:
    """Evaluate every criterion against the analysed repository."""
    outcomes = outcomes or {}
    profiles = [build_profile(criterion) for criterion in criteria]
    candidates: dict[str, list[SymbolMatch]] = {
        profile.criterion_id: candidate_symbols(profile, inventory.symbols)
        for profile in profiles
    }

    evidence_symbols: dict[str, set[str]] = {}
    for profile in profiles:
        names: set[str] = set()
        for match in candidates[profile.criterion_id]:
            names.add(match.symbol.name)
            names.add(match.symbol.qualified_name.split(".")[-1])
        evidence_symbols[profile.criterion_id] = names

    test_links = map_tests(profiles, inventory.tests, evidence_symbols)
    links_by_criterion: dict[str, list[TestMatch]] = {}
    for link in test_links:
        links_by_criterion.setdefault(link.criterion_id, []).append(link)

    results: list[CriterionResult] = []
    for profile in profiles:
        matches = candidates[profile.criterion_id]
        links = links_by_criterion.get(profile.criterion_id, [])
        verifying_ids = [link.node_id for link in links if link.verifying]

        symbol_items: list[EvidenceItem] = []
        logic_items: list[EvidenceItem] = []
        negative_items: list[EvidenceItem] = []

        for match in matches[:MAX_SYMBOL_EVIDENCE]:
            symbol_items.append(
                EvidenceItem(
                    criterion_id=profile.criterion_id,
                    layer="symbol",
                    evidence_type=match.symbol.kind,
                    file_path=match.symbol.file_path,
                    symbol_name=match.symbol.qualified_name or match.symbol.name,
                    line_start=match.symbol.line_start,
                    line_end=match.symbol.line_end,
                    explanation=(
                        f"Relevant {match.symbol.kind} '{match.symbol.name}' "
                        f"({'; '.join(match.reasons) or 'related to this criterion'})."
                    ),
                    confidence=match.score,
                    concept=profile.concept_keys[0] if profile.concept_keys else "",
                    related_tests=verifying_ids,
                )
            )
            logic_items.extend(_scan_logic(profile, match, verifying_ids))
            negative_items.extend(_scan_negative(profile, match))

        if not profile.logic and matches:
            # Generic criterion: record concrete operations as weak logic evidence.
            for match in matches[:3]:
                for call in match.symbol.calls[:2]:
                    logic_items.append(
                        EvidenceItem(
                            criterion_id=profile.criterion_id,
                            layer="logic",
                            evidence_type="call",
                            file_path=match.symbol.file_path,
                            symbol_name=match.symbol.qualified_name or match.symbol.name,
                            line_start=match.symbol.line_start,
                            line_end=match.symbol.line_end,
                            explanation=f"Calls '{call}' inside '{match.symbol.name}'.",
                            confidence=min(0.6, 0.3 + match.score * 0.3),
                            related_tests=verifying_ids,
                        )
                    )
                if match.symbol.conditions:
                    logic_items.append(
                        EvidenceItem(
                            criterion_id=profile.criterion_id,
                            layer="logic",
                            evidence_type="condition",
                            file_path=match.symbol.file_path,
                            symbol_name=match.symbol.qualified_name or match.symbol.name,
                            line_start=match.symbol.line_start,
                            line_end=match.symbol.line_end,
                            explanation=(
                                f"Branches on '{match.symbol.conditions[0][:120]}' "
                                f"inside '{match.symbol.name}'."
                            ),
                            confidence=min(0.6, 0.3 + match.score * 0.3),
                            related_tests=verifying_ids,
                        )
                    )

        test_items: list[EvidenceItem] = []
        execution_items: list[EvidenceItem] = []
        for link in links:
            outcome = outcomes.get(link.node_id, "")
            test_items.append(
                EvidenceItem(
                    criterion_id=profile.criterion_id,
                    layer="test",
                    evidence_type="test_case",
                    file_path=link.test.file_path if link.test else "",
                    symbol_name=link.test.name if link.test else link.node_id,
                    line_start=link.test.line_start if link.test else 1,
                    line_end=link.test.line_end if link.test else 1,
                    explanation=(
                        f"{'Verifying' if link.verifying else 'Related'} test "
                        f"'{link.node_id}' ({link.rationale})."
                    ),
                    confidence=link.confidence,
                    related_tests=[link.node_id],
                )
            )
            if outcome:
                explanation = {
                    "passed": "Executed in the isolated runner and passed.",
                    "failed": "Executed in the isolated runner and failed.",
                    "error": "Executed in the isolated runner and errored.",
                    "skipped": "Skipped during execution; it provides no verification.",
                }.get(outcome, f"Execution outcome: {outcome}.")
                execution_items.append(
                    EvidenceItem(
                        criterion_id=profile.criterion_id,
                        layer="execution",
                        evidence_type="test_result",
                        file_path=link.test.file_path if link.test else "",
                        symbol_name=link.test.name if link.test else link.node_id,
                        line_start=link.test.line_start if link.test else 1,
                        line_end=link.test.line_end if link.test else 1,
                        explanation=f"{explanation} ({link.node_id})",
                        confidence=0.9 if outcome == "passed" else 0.8,
                        related_tests=[link.node_id],
                        test_outcome=outcome,
                    )
                )

        domain_present, domain_hints = _domain_signal(profile, inventory)
        status, reason, confidence_inputs, implementation_found, test_verified, missing = _decide(
            profile,
            symbol_items,
            logic_items,
            negative_items,
            links,
            outcomes,
            domain_present,
            domain_hints,
        )

        confidence = 0.0
        if confidence_inputs:
            confidence = min(0.99, sum(confidence_inputs) / len(confidence_inputs))
        if status == STATUS_SATISFIED:
            confidence = max(confidence, 0.85)

        evidence = symbol_items + logic_items + negative_items + test_items + execution_items
        results.append(
            CriterionResult(
                criterion_id=profile.criterion_id,
                code=profile.code,
                text=profile.text,
                status=status,
                confidence=round(confidence, 2),
                reason=reason,
                evidence=evidence,
                tests=links,
                missing_details=missing,
                implementation_found=implementation_found,
                test_verified=test_verified,
                layer_counts={
                    "symbol": len(symbol_items),
                    "logic": len(logic_items),
                    "test": len(test_items),
                    "execution": len(execution_items),
                },
                files=sorted({item.file_path for item in evidence if item.file_path}),
                concepts=profile.concept_keys,
            )
        )

    return results


def summarise(results: list[CriterionResult]) -> dict:
    """Counts plus the three distinct coverage measures.

    Coverage is a plain ratio of criteria, never a weighted confidence score.
    """
    total = len(results)
    counts = {
        "satisfied": sum(1 for r in results if r.status == STATUS_SATISFIED),
        "partial": sum(1 for r in results if r.status == STATUS_PARTIAL),
        "missing": sum(1 for r in results if r.status == STATUS_MISSING),
        "unverified": sum(1 for r in results if r.status == STATUS_UNVERIFIED),
    }
    implemented = sum(1 for r in results if r.implementation_found)
    tested = sum(1 for r in results if r.test_verified)
    verified = counts["satisfied"]

    def pct(value: int) -> float:
        return round(value / total * 100, 1) if total else 0.0

    return {
        "total_criteria": total,
        **counts,
        "implementation_coverage": pct(implemented),
        "test_coverage": pct(tested),
        "verification_coverage": pct(verified),
        "implemented": implemented,
        "tested": tested,
    }


def concept_keywords(profile: CriterionProfile) -> set[str]:
    return concept_tokens(profile.concepts)
