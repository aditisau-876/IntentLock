"""Requirement compiler: atomicity, meaning preservation, ambiguity, fallback."""

from __future__ import annotations

import asyncio

import pytest

from app.services import compiler as compiler_module
from app.services.compiler import (
    compile_local,
    compile_requirement,
    detect_ambiguities,
    normalise_for_comparison,
)
from app.services.concepts import detect_resource

DEMO = (
    "Implement secure password reset with email verification, expiring tokens, "
    "one-time token usage, hashed password storage, and rejection of invalid tokens."
)


def test_demo_requirement_produces_one_criterion_per_behaviour():
    outcome = compile_local(DEMO)
    keys = [criterion.concepts[0] for criterion in outcome.criteria]
    assert keys == [
        "token_generation",
        "email_verification",
        "token_expiry",
        "token_single_use",
        "password_hashing",
        "invalid_token_handling",
    ]
    assert [c.code for c in outcome.criteria] == ["R1", "R2", "R3", "R4", "R5", "R6"]
    assert outcome.resource == "password reset"


def test_criteria_are_individual_sentences():
    outcome = compile_local(DEMO)
    for criterion in outcome.criteria:
        assert criterion.text.endswith(".")
        assert criterion.text.count(".") == 1
        assert criterion.text[0].isupper()
        assert criterion.priority in {"low", "medium", "high", "critical"}
        assert criterion.verification_method in {"static", "test", "static_and_test"}


def test_security_sensitive_criteria_are_high_priority():
    outcome = compile_local(DEMO)
    by_key = {criterion.concepts[0]: criterion for criterion in outcome.criteria}
    assert by_key["password_hashing"].priority == "critical"
    assert by_key["email_verification"].priority == "critical"
    assert by_key["token_single_use"].priority == "high"


def test_vague_wording_is_reported_as_ambiguous():
    outcome = compile_local(DEMO)
    terms = {item["text"] for item in outcome.ambiguities}
    assert "secure" in terms
    for item in outcome.ambiguities:
        assert item["reason"]
        assert item["suggestion"]


def test_ambiguity_detection_flags_open_ended_lists():
    ambiguities = detect_ambiguities("Add login, logout, password reset, etc.")
    assert any("etc" in item["text"].lower() for item in ambiguities)


def test_feature_title_is_not_turned_into_a_criterion():
    outcome = compile_local("Implement secure password reset")
    assert outcome.criteria == []
    assert any(item["text"] == "secure" for item in outcome.ambiguities)


def test_unknown_behaviour_still_becomes_one_testable_criterion():
    outcome = compile_local("The endpoint returns 404 when the order is missing.")
    assert len(outcome.criteria) == 1
    text = outcome.criteria[0].text.lower()
    assert "returns 404" in text
    assert "order is missing" in text
    assert outcome.criteria[0].concepts == ["api_endpoint"]


def test_resource_detection():
    assert detect_resource("Implement secure password reset with email verification") == "password reset"
    assert detect_resource("Add rate limiting to the login form") == "login"
    assert detect_resource("something unrelated") == "feature"


def test_derived_token_generation_is_marked_and_explained():
    outcome = compile_local("Reset tokens expire after 15 minutes and cannot be reused.")
    derived = [criterion for criterion in outcome.criteria if criterion.derived]
    assert len(derived) == 1
    assert derived[0].concepts == ["token_generation"]
    assert "prerequisite" in derived[0].rationale.lower()
    assert derived[0].confidence < 0.9


def test_no_duplicate_concepts_across_clauses():
    outcome = compile_local(
        "Password reset tokens expire after 15 minutes. "
        "Reset tokens must expire and be invalid after the validity period."
    )
    keys = [key for criterion in outcome.criteria for key in criterion.concepts]
    assert len(keys) == len(set(keys))


def test_normalise_for_comparison_is_stable():
    assert normalise_for_comparison("The system  rejects tokens. ") == normalise_for_comparison(
        "the system rejects tokens"
    )


def test_llm_is_not_used_when_not_configured():
    outcome = asyncio.run(compile_requirement(DEMO))
    assert outcome.compiler == "local"
    assert all(criterion.text for criterion in outcome.criteria)


def test_invalid_llm_payload_falls_back_to_local(monkeypatch):
    class FakeResult:
        ok = True
        data = {"criteria": [{"text": ""}], "ambiguities": []}
        error = ""
        model = "fake"

    async def fake_chat(*_args, **_kwargs):
        return FakeResult()

    monkeypatch.setattr(compiler_module, "chat_json", fake_chat)
    from app.config import settings

    monkeypatch.setattr(settings, "llm_base_url", "https://example.invalid/v1")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "test-model")

    outcome = asyncio.run(compile_requirement(DEMO))
    assert outcome.compiler == "local_fallback"
    assert outcome.warnings
    assert len(outcome.criteria) >= 5


def test_valid_llm_payload_is_used_and_validated(monkeypatch):
    class FakeResult:
        ok = True
        data = {
            "criteria": [
                {
                    "text": "The system issues a reset token bound to the account email.",
                    "priority": "high",
                    "verification_method": "static_and_test",
                }
            ],
            "ambiguities": [],
        }
        error = ""
        model = "fake"

    async def fake_chat(*_args, **_kwargs):
        return FakeResult()

    monkeypatch.setattr(compiler_module, "chat_json", fake_chat)
    from app.config import settings

    monkeypatch.setattr(settings, "llm_base_url", "https://example.invalid/v1")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "test-model")

    outcome = asyncio.run(compile_requirement(DEMO))
    assert outcome.compiler == "llm"
    assert len(outcome.criteria) == 1
    # Concepts are always derived locally, never trusted from the model.
    assert outcome.criteria[0].concepts == ["token_generation"]


@pytest.mark.parametrize(
    "description,expected",
    [
        ("Implement user registration with email validation.", "account registration"),
        ("Add rate limiting to the login endpoint.", "login"),
        ("Support file upload with virus scanning.", "file upload"),
    ],
)
def test_resource_detection_variants(description, expected):
    assert detect_resource(description) == expected
