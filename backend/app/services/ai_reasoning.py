"""Optional AI narrative layer.

The LLM explains the evidence that the deterministic engine already collected.
It is never allowed to change a status: the result is stored as an ``ai``
evidence item for human reading only.
"""

from __future__ import annotations

import json

from pydantic import BaseModel, Field, ValidationError

from .llm import chat_json
from .traceability import CriterionResult

SYSTEM_PROMPT = (
    "You explain software verification evidence to a developer. "
    "For each acceptance criterion you receive its status, the code evidence found "
    "and the test outcomes. Write one or two sentences explaining what the evidence "
    "shows and what remains unproven. Never contradict or change the given status. "
    "Never claim something was verified unless a passing test is listed. "
    'Return JSON only: {"explanations":[{"code":"R1","explanation":"..."}]}'
)


class Explanation(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    explanation: str = Field(min_length=10, max_length=800)


class ExplanationPayload(BaseModel):
    explanations: list[Explanation] = Field(default_factory=list, max_length=30)


def _payload(results: list[CriterionResult]) -> list[dict]:
    return [
        {
            "code": result.code,
            "criterion": result.text,
            "status": result.status,
            "evidence": [
                {
                    "layer": item.layer,
                    "type": item.evidence_type,
                    "location": f"{item.file_path}:{item.line_start}-{item.line_end}",
                    "symbol": item.symbol_name,
                    "explanation": item.explanation,
                }
                for item in result.evidence
                if item.layer in {"symbol", "logic"}
            ][:8],
            "tests": [
                {
                    "node_id": match.node_id,
                    "verifying": match.verifying,
                    "confidence": match.confidence,
                    "rationale": match.rationale,
                }
                for match in result.tests
            ][:6],
        }
        for result in results
    ]


async def explain_results(results: list[CriterionResult]) -> tuple[dict[str, str], str]:
    """Return ``({criterion_code: explanation}, error)``."""
    if not results:
        return {}, ""
    payload = _payload(results)
    response = await chat_json(SYSTEM_PROMPT, json.dumps(payload, indent=2), max_tokens=1600)
    if not response.ok or response.data is None:
        return {}, response.error or "AI explanation unavailable"
    try:
        parsed = ExplanationPayload.model_validate(response.data)
    except ValidationError:
        return {}, "The AI explanation did not match the expected schema"
    codes = {result.code for result in results}
    return (
        {item.code: item.explanation for item in parsed.explanations if item.code in codes},
        "",
    )
