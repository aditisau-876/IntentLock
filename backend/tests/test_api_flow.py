"""End-to-end API flow: requirement -> compile -> upload -> analyse -> verify -> export."""

from __future__ import annotations

import json

from tests.conftest import (
    BENCHMARKS,
    compile_requirement,
    create_project,
    create_requirement,
    upload_repository,
    zip_directory,
)


def test_full_verification_workflow(auth_client):
    # 1. project
    project = create_project(auth_client, "Password reset verification")
    assert project["criteria"] == 0

    # 2. requirement
    requirement = create_requirement(auth_client, project["id"])
    assert requirement["description"]

    # 3. compile
    compiled = compile_requirement(auth_client, project["id"])
    criteria = compiled["criteria"]
    assert compiled["compiler"] == "local"
    assert len(criteria) == 6
    assert {criterion["code"] for criterion in criteria} == {"R1", "R2", "R3", "R4", "R5", "R6"}
    assert all(criterion["approved"] is False for criterion in criteria)

    # 4. review and edit one criterion
    target = criteria[1]
    edited = auth_client.patch(
        f"/api/projects/{project['id']}/criteria/{target['id']}",
        json={"text": "The system verifies email ownership before allowing a password change."},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["edited"] is True
    assert edited.json()["status"] == "unverified"

    # 5. approve everything
    approved = auth_client.post(f"/api/projects/{project['id']}/criteria/approve-all")
    assert approved.status_code == 200
    listed = auth_client.get(f"/api/projects/{project['id']}/criteria").json()
    assert all(item["approved"] for item in listed)

    # 6. upload the corrected benchmark repository
    upload = upload_repository(
        auth_client, project["id"], zip_directory(BENCHMARKS / "corrected"), "corrected.zip"
    )
    assert upload.status_code == 201, upload.text
    assert upload.json()["file_count"] >= 4
    languages = {item["language"] for item in upload.json()["languages"]}
    assert "python" in languages

    # 7. analyse
    analysis = auth_client.post(f"/api/projects/{project['id']}/analyze")
    assert analysis.status_code == 200, analysis.text
    analysis_body = analysis.json()
    assert analysis_body["run"]["status"] == "completed"
    assert analysis_body["run"]["symbol_count"] > 0
    assert analysis_body["tests"] == 6
    assert analysis_body["errors"] == []

    symbols = auth_client.get(
        f"/api/projects/{project['id']}/analysis/symbols", params={"kind": "function"}
    ).json()
    assert any(symbol["name"] == "reset_password" for symbol in symbols)

    # 8. verify (static evidence only, no execution yet)
    verification = auth_client.post(
        f"/api/projects/{project['id']}/verify", params={"use_llm": "false"}
    )
    assert verification.status_code == 200, verification.text
    body = verification.json()
    statuses = {item["code"]: item["status"] for item in body["criteria"]}
    assert statuses["R4"] == "satisfied" or statuses["R4"] == "partial"
    assert body["summary"]["total_criteria"] == 6
    assert body["summary"]["verification_coverage"] == 0.0

    # A second verification creates a new immutable run; earlier evidence remains stored.
    second = auth_client.post(f"/api/projects/{project['id']}/verify", params={"use_llm": "false"})
    assert second.status_code == 200, second.text
    from app.db import SessionLocal
    from app.models import Evidence, VerificationReport
    with SessionLocal() as session:
        runs = session.query(VerificationReport).filter_by(project_id=project["id"]).order_by(VerificationReport.created_at).all()
        evidence_rows = session.query(Evidence).join(VerificationReport, Evidence.verification_run_id == VerificationReport.id).filter(VerificationReport.project_id == project["id"]).all()
        assert len(runs) == 3  # one invalidation snapshot plus two verification runs
        assert len({row.verification_run_id for row in evidence_rows}) == 2
        assert any(row.source_hash for row in evidence_rows)

    # traceability + graph
    traceability = auth_client.get(f"/api/projects/{project['id']}/traceability").json()
    assert len(traceability["criteria"]) == 6
    graph = auth_client.get(f"/api/projects/{project['id']}/graph").json()
    node_types = {node["type"] for node in graph["nodes"]}
    assert {"requirement", "criterion", "file", "test"} <= node_types
    assert any(node["type"] in {"function", "class", "route", "method"} for node in graph["nodes"])
    edge_kinds = {edge["kind"] for edge in graph["edges"]}
    assert {"contains", "evidence", "defined_by"} - edge_kinds == set() or "evidence" in edge_kinds
    assert any(edge["kind"] in {"verifies", "relates_to"} for edge in graph["edges"])

    # 9. discovered tests and mapping
    tests = auth_client.get(f"/api/projects/{project['id']}/tests").json()
    assert tests["summary"]["discovered"] == 6
    assert tests["runner"]["available"] is False  # docker tests disabled in tests
    assert all(test["last_outcome"] == "not_executed" for test in tests["tests"])
    assert any(test["criterion_links"] for test in tests["tests"])

    # selecting an unsafe test path is rejected without running anything
    rejected = auth_client.post(
        f"/api/projects/{project['id']}/tests/run",
        json={"node_ids": ["../../etc/passwd::test_x"]},
    )
    assert rejected.status_code == 200
    assert rejected.json()["execution"]["status"] == "rejected"

    # 10. report + exports
    report = auth_client.get(f"/api/projects/{project['id']}/report").json()
    assert report["summary"]["total_criteria"] == 6
    assert report["executive_summary"]
    assert report["limitations"]
    assert len(report["criteria"]) == 6
    assert any(item.get("source_hash") for criterion in report["criteria"] for item in criterion["evidence"])
    assert auth_client.get(f"/api/projects/{project['id']}/verification-runs").status_code == 200
    for criterion in report["criteria"]:
        assert "evidence" in criterion
        assert "missing_details" in criterion

    export_json = auth_client.get(f"/api/projects/{project['id']}/report/export.json")
    assert export_json.status_code == 200
    assert "attachment" in export_json.headers["content-disposition"]
    payload = json.loads(export_json.content)
    assert payload["project"]["id"] == project["id"]

    export_pdf = auth_client.get(f"/api/projects/{project['id']}/report/export.pdf")
    assert export_pdf.status_code == 200
    assert export_pdf.headers["content-type"] == "application/pdf"
    assert export_pdf.content.startswith(b"%PDF-1.4")
    assert export_pdf.content.rstrip().endswith(b"%%EOF")


def test_dashboard_uses_real_data(auth_client):
    project = create_project(auth_client, "Dashboard project")
    create_requirement(auth_client, project["id"])
    compile_requirement(auth_client, project["id"])

    dashboard = auth_client.get("/api/dashboard").json()
    assert dashboard["projects"] >= 1
    assert dashboard["criteria"] >= 6
    assert dashboard["requirements"] >= 1
    assert isinstance(dashboard["recent_activity"], list)
    assert isinstance(dashboard["recent_repositories"], list)
    assert dashboard["satisfied"] + dashboard["partial"] + dashboard["missing"] + dashboard[
        "unverified"
    ] == dashboard["criteria"]


def test_repository_endpoint_reports_versions(auth_client):
    project = create_project(auth_client, "Repository page")
    assert auth_client.get(f"/api/projects/{project['id']}/repository").json()["uploaded"] is False
    upload_repository(auth_client, project["id"], zip_directory(BENCHMARKS / "incomplete"))
    payload = auth_client.get(f"/api/projects/{project['id']}/repository").json()
    assert payload["uploaded"] is True
    assert payload["latest_version"]["version_number"] == 1
    assert payload["analysis_status"] == "not_analyzed"
    assert payload["file_count"] >= 4


def test_criteria_can_be_created_edited_and_deleted(auth_client):
    project = create_project(auth_client, "Criteria CRUD")
    create_requirement(auth_client, project["id"])
    created = auth_client.post(
        f"/api/projects/{project['id']}/criteria",
        json={"text": "The system rejects a reset token that was already used.", "priority": "high"},
    )
    assert created.status_code == 201, created.text
    criterion = created.json()
    assert criterion["code"] == "R1"
    assert criterion["approved"] is True

    updated = auth_client.patch(
        f"/api/projects/{project['id']}/criteria/{criterion['id']}",
        json={"priority": "critical", "verification_method": "test"},
    )
    assert updated.json()["priority"] == "critical"
    assert updated.json()["verification_method"] == "test"

    deleted = auth_client.delete(
        f"/api/projects/{project['id']}/criteria/{criterion['id']}"
    )
    assert deleted.status_code == 204
    assert auth_client.get(f"/api/projects/{project['id']}/criteria").json() == []


def test_compile_preserves_approval_for_unchanged_criteria(auth_client):
    project = create_project(auth_client, "Stable ids")
    create_requirement(auth_client, project["id"])
    first = compile_requirement(auth_client, project["id"])["criteria"]
    auth_client.post(f"/api/projects/{project['id']}/criteria/approve-all")
    second = compile_requirement(auth_client, project["id"])["criteria"]
    assert [c["id"] for c in first] == [c["id"] for c in second]
    assert all(c["approved"] for c in second)


def test_compile_without_requirement_returns_clear_error(auth_client):
    project = create_project(auth_client, "No requirement")
    response = auth_client.post(f"/api/projects/{project['id']}/compile")
    assert response.status_code == 400
    assert "requirement" in response.json()["detail"].lower()


def test_unknown_project_returns_404(auth_client):
    response = auth_client.get("/api/projects/does-not-exist/report")
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_validation_errors_are_structured(auth_client):
    response = auth_client.post("/api/projects", json={"name": "x"})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["details"]


def test_meta_endpoint_exposes_capabilities(auth_client):
    meta = auth_client.get("/api/meta").json()
    assert meta["product"]["name"] == "IntentLock"
    assert "satisfied" in meta["statuses"]
    assert meta["features"]["auth_enabled"] is True
    assert meta["test_runner"]["available"] is False


def test_readiness_probe_checks_database(client):
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["checks"]["database"] == "ok"
