"""Requirement compiler: natural language -> atomic acceptance criteria.

Two modes:
* ``llm``      - structured JSON from a configured OpenAI-compatible endpoint,
                 strictly validated with Pydantic before use.
* ``local``    - deterministic concept-driven decomposition that always works
                 offline. The LLM is an optional enhancement, never a hard
                 dependency.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from ..constants import PRIORITIES, VERIFICATION_METHODS
from .concepts import Concept, detect_concepts, detect_resource
from .llm import chat_json
from .textutil import normalise_ws, split_clauses

VAGUE_TERMS: dict[str, tuple[str, str]] = {
    "secure": (
        "'secure' is not directly measurable.",
        "Name the concrete control, for example 'tokens are hashed and expire after 15 minutes'.",
    ),
    "fast": ("'fast' has no threshold.", "State a latency budget, for example 'responds within 300 ms'."),
    "efficient": ("'efficient' has no threshold.", "State the measurable limit that must be met."),
    "scalable": ("'scalable' has no threshold.", "State the load the feature must support."),
    "user-friendly": ("'user-friendly' is subjective.", "Describe the observable interaction instead."),
    "appropriate": (
        "'appropriate' leaves the choice open.",
        "Name the algorithm or policy that must be used.",
    ),
    "proper": ("'proper' leaves the requirement open.", "Describe the exact behaviour that must hold."),
    "robust": ("'robust' is not testable as written.", "List the failure modes that must be handled."),
    "optimized": ("'optimized' has no target.", "State the target metric."),
    "reasonable": ("'reasonable' is subjective.", "Replace it with a concrete value."),
    "modern": ("'modern' is subjective.", "Describe the observable outcome instead."),
    "clean": ("'clean' is subjective.", "Describe the observable outcome instead."),
}

_FEATURE_VERBS = {
    "implement", "add", "build", "create", "support", "provide", "introduce",
    "develop", "enable", "make", "improve", "design",
}

_THIRD_PERSON_VERBS = {
    "returns", "rejects", "sends", "stores", "validates", "creates", "updates",
    "deletes", "accepts", "prevents", "ensures", "supports", "allows", "requires",
    "expires", "raises", "handles", "logs", "checks", "verifies", "enforces",
    "exposes", "records", "invalidates", "revokes", "limits", "encrypts",
    "persists", "saves", "uses", "includes", "contains", "matches", "compares",
    "renders", "displays", "redirects", "notifies", "issues", "generates",
    "hashes", "binds", "reuses", "rotates", "sanitises", "sanitizes",
}

_MAX_CRITERIA = 15


@dataclass
class CompiledCriterion:
    code: str
    text: str
    priority: str = "medium"
    verification_method: str = "static_and_test"
    concepts: list[str] = field(default_factory=list)
    rationale: str = ""
    confidence: float = 0.8
    ambiguous: bool = False
    notes: str = ""
    derived: bool = False

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "text": self.text,
            "priority": self.priority,
            "verification_method": self.verification_method,
            "concepts": list(self.concepts),
            "rationale": self.rationale,
            "confidence": round(self.confidence, 2),
            "ambiguous": self.ambiguous,
            "notes": self.notes,
            "derived": self.derived,
        }


@dataclass
class CompileOutcome:
    criteria: list[CompiledCriterion]
    ambiguities: list[dict]
    resource: str
    compiler: str
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "criteria": [c.as_dict() for c in self.criteria],
            "ambiguities": self.ambiguities,
            "resource": self.resource,
            "compiler": self.compiler,
            "warnings": self.warnings,
        }


def _priority_rank(priority: str) -> int:
    try:
        return PRIORITIES.index(priority)
    except ValueError:
        return 1


def _vague_hits(text: str) -> list[str]:
    lowered = (text or "").lower()
    return [term for term in VAGUE_TERMS if re.search(rf"\b{re.escape(term)}\w*\b", lowered)]


def detect_ambiguities(description: str) -> list[dict]:
    """Flag wording that cannot be verified as written."""
    found: list[dict] = []
    lowered = (description or "").lower()
    for term in _vague_hits(description):
        reason, suggestion = VAGUE_TERMS[term]
        found.append({"text": term, "reason": reason, "suggestion": suggestion})
    if re.search(r"\betc\.?\b|\band so on\b|\bamong others\b", lowered):
        found.append(
            {
                "text": "etc.",
                "reason": "An open-ended list cannot be verified completely.",
                "suggestion": "Enumerate every behaviour that must be implemented.",
            }
        )
    if not detect_concepts(description) and not any(
        verb in lowered for verb in _THIRD_PERSON_VERBS
    ):
        found.append(
            {
                "text": normalise_ws(description)[:120],
                "reason": "No independently testable behaviour could be identified.",
                "suggestion": "Describe observable behaviour, for example 'the system rejects expired tokens'.",
            }
        )
    return found


def _capitalise(text: str) -> str:
    text = text.strip()
    if not text:
        return text
    return text[0].upper() + text[1:]


def _generic_text(clause: str) -> str:
    text = normalise_ws(clause).rstrip(".")
    if not text:
        return ""
    first = text.split()[0].lower()
    if re.match(r"^(the|a|an|it|this|that|system|each|every|when|if)\b", text, re.IGNORECASE):
        return _capitalise(text) + "."
    if first in _THIRD_PERSON_VERBS:
        return f"The system {text[0].lower()}{text[1:]}."
    return _capitalise(text) + "."


def _is_feature_statement(clause: str) -> bool:
    words = clause.split()
    return bool(words) and words[0].lower() in _FEATURE_VERBS and len(words) <= 6


def _build_from_concept(
    concept: Concept, resource: str, clause: str, position: int
) -> CompiledCriterion:
    text = concept.canonical.format(resource=resource)
    ambiguous_terms = _vague_hits(clause)
    notes = ""
    if concept.security_sensitive:
        notes = "Security-sensitive behaviour: a passing test is required before this can be satisfied."
    return CompiledCriterion(
        code="",
        text=text,
        priority=concept.priority,
        verification_method=concept.method,
        concepts=[concept.key],
        rationale=(
            f"Derived from the phrase '{normalise_ws(clause)}' which describes "
            f"{concept.label}."
        ),
        confidence=0.9 if position == 0 else 0.85,
        ambiguous=bool(ambiguous_terms),
        notes=notes,
    )


def compile_local(description: str) -> CompileOutcome:
    """Deterministic decomposition that requires no external service."""
    description = normalise_ws(description)
    resource = detect_resource(description)
    ambiguities = detect_ambiguities(description)
    clauses = split_clauses(description)

    criteria: list[CompiledCriterion] = []
    seen: set[str] = set()

    for clause in clauses:
        if not clause or len(clause) < 4:
            continue
        matches = detect_concepts(clause)
        if not matches:
            if _is_feature_statement(clause):
                continue
            text = _generic_text(clause)
            if not text:
                continue
            key = f"generic:{text.lower()}"
            if key in seen:
                continue
            seen.add(key)
            criteria.append(
                CompiledCriterion(
                    code="",
                    text=text,
                    priority="medium",
                    verification_method="static_and_test",
                    concepts=[],
                    rationale=f"Normalised directly from the phrase '{clause}'.",
                    confidence=0.7,
                    ambiguous=bool(_vague_hits(clause)),
                )
            )
            continue

        for match in matches[:2]:
            concept = match.concept
            if concept.key in seen:
                continue
            seen.add(concept.key)
            words = len(clause.split())
            coverage = match.specificity / max(1, len(clause))
            if words > 8 and coverage < 0.35:
                # The clause carries more meaning than the canonical template.
                text = _generic_text(clause)
                if not text or any(
                    normalise_for_comparison(text) == normalise_for_comparison(c.text)
                    for c in criteria
                ):
                    continue
                criteria.append(
                    CompiledCriterion(
                        code="",
                        text=text,
                        priority=concept.priority,
                        verification_method=concept.method,
                        concepts=[concept.key],
                        rationale=(
                            f"The clause is longer than the canonical '{concept.label}' "
                            "template, so its own wording was preserved."
                        ),
                        confidence=0.75,
                        ambiguous=bool(_vague_hits(clause)),
                    )
                )
                continue
            criteria.append(_build_from_concept(concept, resource, clause, match.position))

    token_concepts = {"token_generation", "token_expiry", "token_single_use"}
    mentions_token = bool(re.search(r"\btokens?\b", description, re.IGNORECASE))
    if "token_generation" not in seen and mentions_token and (seen & token_concepts):
        criteria.insert(
            0,
            CompiledCriterion(
                code="",
                text=(
                    f"The system generates a {resource} token for an eligible account."
                    if resource != "feature"
                    else "The system generates a single-use token for the requested operation."
                ),
                priority="high",
                verification_method="static_and_test",
                concepts=["token_generation"],
                rationale=(
                    "The requirement depends on tokens but does not describe how they are "
                    "issued, so issuance is derived as a prerequisite behaviour."
                ),
                confidence=0.65,
                ambiguous=False,
                notes="Derived prerequisite: confirm or delete this criterion.",
                derived=True,
            ),
        )

    if not criteria and not _is_feature_statement(description):
        text = _generic_text(description)
        if text:
            criteria.append(
                CompiledCriterion(
                    code="",
                    text=text,
                    priority="medium",
                    verification_method="static_and_test",
                    concepts=[c.concept.key for c in detect_concepts(description)],
                    rationale="The whole requirement was treated as one behaviour.",
                    confidence=0.5,
                    ambiguous=True,
                    notes="Only one behaviour was identified; consider splitting the requirement.",
                )
            )

    criteria = criteria[:_MAX_CRITERIA]
    for index, criterion in enumerate(criteria, start=1):
        criterion.code = f"R{index}"

    return CompileOutcome(
        criteria=criteria,
        ambiguities=ambiguities,
        resource=resource,
        compiler="local",
    )


# --------------------------------------------------------------------- LLM mode


class LLMCriterionModel(BaseModel):
    text: str = Field(min_length=5, max_length=600)
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    verification_method: Literal["static", "test", "static_and_test"] = "static_and_test"

    @field_validator("text")
    @classmethod
    def _clean(cls, value: str) -> str:
        value = normalise_ws(value)
        if not value.endswith((".", "!", "?")):
            value += "."
        return value


class LLMAmbiguityModel(BaseModel):
    text: str = Field(default="", max_length=400)
    reason: str = Field(default="", max_length=600)
    suggestion: str = Field(default="", max_length=600)


class LLMPayloadModel(BaseModel):
    criteria: list[LLMCriterionModel] = Field(min_length=1, max_length=_MAX_CRITERIA)
    ambiguities: list[LLMAmbiguityModel] = Field(default_factory=list, max_length=20)


SYSTEM_PROMPT = (
    "You decompose a developer's feature request into atomic acceptance criteria "
    "for independent verification. Follow these rules exactly:\n"
    "1. One independently testable behaviour per criterion.\n"
    "2. Preserve the original meaning. Never invent functionality the request does not imply.\n"
    "3. Never state or assume that any implementation, code or test already exists.\n"
    "4. Each criterion describes observable behaviour and starts with 'The system', "
    "'The <noun>' or 'A <noun>'.\n"
    "5. Report wording that cannot be verified as written in 'ambiguities'.\n"
    "6. Return JSON only, with this exact shape:\n"
    '{"criteria":[{"text":"...","priority":"low|medium|high|critical",'
    '"verification_method":"static|test|static_and_test"}],'
    '"ambiguities":[{"text":"...","reason":"...","suggestion":"..."}]}'
)


async def compile_requirement(description: str, *, use_llm: bool = True) -> CompileOutcome:
    """Compile a requirement, preferring a configured LLM but never depending on it."""
    description = normalise_ws(description)
    if not description:
        return CompileOutcome([], [], "feature", "local", ["The requirement is empty."])

    if not use_llm:
        outcome = compile_local(description)
        outcome.warnings.append("LLM compilation was disabled for this request.")
        return outcome

    from ..config import settings

    if not settings.llm_configured:
        return compile_local(description)

    result = await chat_json(SYSTEM_PROMPT, f"Requirement:\n{description}")
    if not result.ok or result.data is None:
        outcome = compile_local(description)
        outcome.compiler = "local_fallback"
        outcome.warnings.append(
            f"LLM compilation was unavailable ({result.error}); the deterministic compiler was used."
        )
        return outcome

    try:
        payload = LLMPayloadModel.model_validate(result.data)
    except ValidationError as exc:
        outcome = compile_local(description)
        outcome.compiler = "local_fallback"
        outcome.warnings.append(
            "The LLM response did not match the required schema "
            f"({exc.error_count()} validation errors); the deterministic compiler was used."
        )
        return outcome

    resource = detect_resource(description)
    criteria: list[CompiledCriterion] = []
    for index, item in enumerate(payload.criteria, start=1):
        concepts = [match.concept.key for match in detect_concepts(item.text)]
        criteria.append(
            CompiledCriterion(
                code=f"R{index}",
                text=item.text,
                priority=item.priority,
                verification_method=item.verification_method,
                concepts=concepts,
                rationale="Decomposed by the configured LLM and validated against the schema.",
                confidence=0.85,
                ambiguous=bool(_vague_hits(item.text)),
            )
        )

    local_ambiguities = detect_ambiguities(description)
    seen_text = {a["text"].lower() for a in local_ambiguities}
    ambiguities = list(local_ambiguities)
    for item in payload.ambiguities:
        if item.text and item.text.lower() not in seen_text:
            ambiguities.append(item.model_dump())
            seen_text.add(item.text.lower())

    warnings: list[str] = []
    if not any(c.concepts for c in criteria):
        warnings.append(
            "The compiled criteria did not map onto known behaviour concepts; "
            "evidence matching will rely on semantic similarity only."
        )

    return CompileOutcome(
        criteria=criteria,
        ambiguities=ambiguities,
        resource=resource,
        compiler="llm",
        warnings=warnings,
    )


def normalise_for_comparison(text: str) -> str:
    """Key used to keep criterion IDs stable across recompiles."""
    return re.sub(r"\s+", " ", (text or "").strip().lower()).rstrip(".")
