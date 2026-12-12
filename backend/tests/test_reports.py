"""Reports: coverage maths, evidence content and real PDF output."""

from __future__ import annotations

import json
import re

from app.services.pdf import PDFDocument
from tests.conftest import BENCHMARKS, upload_repository, zip_directory


def _verified_project(client, benchmark: str) -> dict:
    from tests.conftest import compile_requirement, create_project, create_requirement

    project = create_project(client, f"Report project {benchmark}")
    create_requirement(client, project["id"])
    compile_requirement(client, project["id"])
    upload_repository(client, project["id"], zip_directory(BENCHMARKS / benchmark), f"{benchmark}.zip")
    client.post(f"/api/projects/{project['id']}/analyze")
    client.post(f"/api/projects/{project['id']}/verify", params={"use_llm": "false"})
    return project


def test_coverage_is_a_plain_ratio_of_criteria(auth_client):
    project = _verified_project(auth_client, "incomplete")
    report = auth_client.get(f"/api/projects/{project['id']}/report").json()
    summary = report["summary"]
    total = summary["total_criteria"]

    assert total == 6
    assert summary["verification_coverage"] == round(summary["satisfied"] / total * 100, 1)
    assert summary["implementation_coverage"] == round(summary["implemented"] / total * 100, 1)
    # A partial criterion must never be weighted as half-satisfied.
    assert summary["verification_coverage"] == 0.0
    assert summary["partial"] > 0
    assert (
        summary["satisfied"] + summary["partial"] + summary["missing"] + summary["unverified"]
        == total
    )


def test_report_contains_every_required_section(auth_client):
    project = _verified_project(auth_client, "incomplete")
    report = auth_client.get(f"/api/projects/{project['id']}/report").json()

    assert report["project"]["name"]
    assert report["repository"]["name"].endswith(".zip")
    assert report["analysis"]["files"] > 0
    assert report["generated_at"]
    assert report["executive_summary"]
    assert report["recommendations"]
    assert report["limitations"]

    for criterion in report["criteria"]:
        for field in [
            "code",
            "text",
            "status",
            "confidence",
            "reason",
            "files",
            "symbols",
            "line_references",
            "evidence",
            "tests",
            "missing_details",
        ]:
            assert field in criterion, field
        if criterion["status"] == "missing":
            assert criterion["missing_details"]

    missing_codes = [item["code"] for item in report["criteria"] if item["status"] == "missing"]
    assert "R4" in missing_codes
    high_severity = [item for item in report["recommendations"] if item["severity"] == "high"]
    assert any(item["criterion"] == "R4" for item in high_severity)


def test_json_export_matches_report(auth_client):
    project = _verified_project(auth_client, "corrected")
    report = auth_client.get(f"/api/projects/{project['id']}/report").json()
    export = auth_client.get(f"/api/projects/{project['id']}/report/export.json")
    assert export.status_code == 200
    payload = json.loads(export.content)
    assert payload["summary"] == report["summary"]
    assert payload["project"]["id"] == project["id"]
    assert "intentlock" in export.headers["content-disposition"].lower() or ".json" in export.headers[
        "content-disposition"
    ]


def test_pdf_export_is_a_valid_pdf(auth_client):
    project = _verified_project(auth_client, "incomplete")
    response = auth_client.get(f"/api/projects/{project['id']}/report/export.pdf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    data = response.content
    assert data.startswith(b"%PDF-1.4")
    assert b"%%EOF" in data[-32:]

    # Validate the cross-reference table: every offset must point at "N 0 obj".
    xref_index = data.rfind(b"\nxref\n") + 1
    assert xref_index > 0
    startxref = int(data.rsplit(b"startxref", 1)[1].split()[0])
    assert startxref == xref_index
    block = data[xref_index:].split(b"trailer", 1)[0].split(b"\n")
    match = re.match(rb"0 (\d+)", block[1])
    assert match, block[:3]
    count = int(match.group(1))
    entries = [line for line in block[2:] if line.strip()]
    assert len(entries) >= count
    for index in range(1, count):
        offset = int(entries[index].split()[0])
        assert data[offset:].startswith(f"{index} 0 obj".encode()), index


def test_pdf_document_wraps_long_text():
    document = PDFDocument(title="wrap test")
    document.heading("Section")
    document.text("word " * 2000)
    payload = document.render()
    assert payload.startswith(b"%PDF-1.4")
    assert payload.count(b"/Type /Page ") >= 2


def test_report_history_is_recorded(auth_client):
    project = _verified_project(auth_client, "corrected")
    history = auth_client.get(f"/api/projects/{project['id']}/reports").json()
    assert history
    assert history[0]["summary"]["total_criteria"] == 6


def test_executive_summary_mentions_the_numbers(auth_client):
    project = _verified_project(auth_client, "incomplete")
    report = auth_client.get(f"/api/projects/{project['id']}/report").json()
    summary = report["summary"]
    text = report["executive_summary"]
    assert str(summary["total_criteria"]) in text
    assert "verification coverage" in text.lower()
    assert "missing" in text.lower()
