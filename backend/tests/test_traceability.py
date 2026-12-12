"""Traceability rules: the heart of the product's honesty guarantees."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.services.analyzer import analyze_repository
from app.services.compiler import compile_local
from app.services.traceability import build_traceability, summarise
from tests.conftest import BENCHMARKS, DEMO_REQUIREMENT, upload_repository, zip_directory


class Criterion:
    def __init__(self, code: str, text: str, concepts: list[str]):
        self.id = f"criterion-{code}"
        self.code = code
        self.text = text
        self.priority = "high"
        self.concepts = concepts


def demo_criteria() -> list[Criterion]:
    outcome = compile_local(DEMO_REQUIREMENT)
    return [Criterion(item.code, item.text, item.concepts) for item in outcome.criteria]


def run(root: Path, outcomes: dict[str, str] | None = None):
    inventory = analyze_repository(root)
    return build_traceability(demo_criteria(), inventory, outcomes or {})


def by_code(results) -> dict[str, object]:
    return {result.code: result for result in results}


def test_corrected_repository_is_fully_satisfied_after_passing_tests():
    outcomes = {
        f"tests/test_password_reset.py::{name}": "passed"
        for name in [
            "test_reset_token_is_generated",
            "test_email_ownership_verification",
            "test_expired_token_rejected",
            "test_token_cannot_be_reused",
            "test_password_is_hashed",
            "test_unknown_token_rejected",
        ]
    }
    results = run(BENCHMARKS / "corrected", outcomes)
    assert all(result.status == "satisfied" for result in results), {
        result.code: result.status for result in results
    }
    summary = summarise(results)
    assert summary["verification_coverage"] == 100.0
    assert summary["test_coverage"] == 100.0


def test_incomplete_repository_reports_missing_single_use():
    results = by_code(run(BENCHMARKS / "incomplete"))
    assert results["R4"].status == "missing"
    assert "token" in results["R4"].reason.lower()
    # Absence of logic is only "missing" because the feature area exists.
    assert results["R4"].implementation_found is False


def test_incomplete_repository_detects_weak_password_hashing():
    results = by_code(run(BENCHMARKS / "incomplete"))
    hashing = results["R5"]
    assert hashing.status == "partial"
    assert any(item.evidence_type == "negative" for item in hashing.evidence)
    assert "sha-256" in hashing.reason.lower()


def test_failing_test_does_not_become_missing():
    outcomes = {"tests/test_password_reset.py::test_invalid_token_rejected": "failed"}
    results = by_code(run(BENCHMARKS / "incomplete", outcomes))
    invalid = results["R6"]
    assert invalid.status == "partial"
    assert invalid.status != "missing"
    assert "failed" in invalid.reason.lower()
    assert any("Failing tests" in detail for detail in invalid.missing_details)


def test_passing_tests_do_not_satisfy_every_criterion():
    """Only the criteria with mapped, executed tests may be satisfied."""
    outcomes = {"tests/test_password_reset.py::test_password_is_hashed": "passed"}
    results = by_code(run(BENCHMARKS / "corrected", outcomes))
    assert results["R5"].status == "satisfied"
    assert results["R4"].status != "satisfied"
    assert results["R1"].status != "satisfied"


def test_matching_function_name_alone_never_satisfies(tmp_path: Path):
    (tmp_path / "reset_service.py").write_text(
        '''
TOKENS = {}


def create_reset_token(email):
    return "static-token"


def verify_email_ownership(email, token):
    return True


def token_is_expired(token):
    return False


def hash_password(password):
    return password


def reset_password(email, token, new_password):
    # The token is invalidated after use.
    return {"email": email}
''',
        encoding="utf-8",
    )
    results = by_code(run(tmp_path))
    for code in ["R1", "R2", "R3", "R4", "R5", "R6"]:
        assert results[code].status != "satisfied", code
    # The comment mentions invalidation but no code implements it.
    assert results["R4"].status == "missing"


def test_unrelated_repository_reports_unverified_not_missing(tmp_path: Path):
    (tmp_path / "todo.py").write_text(
        '''
TASKS = []


def add_task(title):
    TASKS.append({"title": title, "done": False})
    return TASKS[-1]


def list_tasks():
    return TASKS


def complete_task(index):
    if index < len(TASKS):
        TASKS[index]["done"] = True
''',
        encoding="utf-8",
    )
    results = run(tmp_path)
    statuses = {result.status for result in results}
    assert "missing" not in statuses
    assert statuses == {"unverified"}
    for result in results:
        assert "insufficient evidence" in result.reason.lower()


def test_evidence_items_carry_every_required_field():
    results = run(BENCHMARKS / "corrected")
    for result in results:
        assert result.evidence
        for item in result.evidence:
            payload = item.as_dict()
            assert payload["criterion_id"] == result.criterion_id
            assert payload["file_path"] is not None
            assert payload["line_start"] >= 1
            assert payload["line_end"] >= payload["line_start"]
            assert payload["evidence_type"]
            assert payload["explanation"]
            assert 0.0 <= payload["confidence"] <= 1.0
            assert isinstance(payload["related_tests"], list)
            assert payload["layer"] in {"symbol", "logic", "test", "execution", "ai"}


def test_coverage_uses_counts_not_confidence_scores():
    results = run(BENCHMARKS / "incomplete")
    summary = summarise(results)
    total = len(results)
    assert summary["total_criteria"] == total
    assert summary["implementation_coverage"] == round(
        sum(1 for r in results if r.implementation_found) / total * 100, 1
    )
    assert summary["verification_coverage"] == round(
        sum(1 for r in results if r.status == "satisfied") / total * 100, 1
    )


def test_skipped_test_provides_no_verification():
    outcomes = {"tests/test_password_reset.py::test_token_cannot_be_reused": "skipped"}
    results = by_code(run(BENCHMARKS / "corrected", outcomes))
    assert results["R4"].status != "satisfied"


def test_ai_explanation_never_changes_status(auth_client, monkeypatch):
    from app.config import settings
    from app.services import verification as verification_module
    from tests.conftest import compile_requirement, create_project, create_requirement

    monkeypatch.setattr(settings, "llm_base_url", "https://example.invalid/v1")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "test-model")

    async def fake_explain(results):
        return ({result.code: "AI narrative for " + result.code for result in results}, "")

    monkeypatch.setattr(verification_module, "explain_results", fake_explain)

    project = create_project(auth_client, "AI narrative project")
    create_requirement(auth_client, project["id"])
    compile_requirement(auth_client, project["id"])
    upload_repository(
        auth_client, project["id"], zip_directory(BENCHMARKS / "incomplete"), "incomplete.zip"
    )
    auth_client.post(f"/api/projects/{project['id']}/analyze")

    first = auth_client.post(f"/api/projects/{project['id']}/verify", params={"use_llm": "false"})
    statuses_without_ai = {item["code"]: item["status"] for item in first.json()["criteria"]}

    second = auth_client.post(f"/api/projects/{project['id']}/verify", params={"use_llm": "true"})
    assert second.status_code == 200, second.text
    payload = second.json()
    statuses_with_ai = {item["code"]: item["status"] for item in payload["criteria"]}
    assert statuses_with_ai == statuses_without_ai

    ai_items = [
        item
        for criterion in payload["criteria"]
        for item in criterion["evidence"]
        if item["layer"] == "ai"
    ]
    assert ai_items, "expected AI narrative evidence to be stored"
    assert all(item["evidence_type"] == "ai_reasoning" for item in ai_items)


def test_verification_requires_analysis(auth_client):
    from tests.conftest import compile_requirement, create_project, create_requirement

    project = create_project(auth_client, "No analysis project")
    create_requirement(auth_client, project["id"])
    compile_requirement(auth_client, project["id"])
    response = auth_client.post(f"/api/projects/{project['id']}/verify")
    assert response.status_code == 400
    assert response.json()["code"] == "no_analysis"
