"""Traceability graph construction (requirements → criteria → code → tests)."""

from __future__ import annotations

import re
from collections import defaultdict

from sqlalchemy.orm import Session

from ..models import Criterion, Evidence, Project, Requirement, TestCase, TestCriterionLink, VerificationReport
from .matching import VERIFYING_TEST_THRESHOLD

MAX_NODES = 400


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.:-]+", "-", value)[:120]


def build_graph(db: Session, project: Project) -> dict:
    requirements = (
        db.query(Requirement)
        .filter(Requirement.project_id == project.id)
        .order_by(Requirement.created_at)
        .all()
    )
    criteria = (
        db.query(Criterion)
        .join(Requirement, Criterion.requirement_id == Requirement.id)
        .filter(Requirement.project_id == project.id)
        .order_by(Criterion.position, Criterion.code)
        .all()
    )
    criterion_ids = [criterion.id for criterion in criteria]

    nodes: dict[str, dict] = {}
    edges: dict[str, dict] = {}

    def add_node(node_id: str, node_type: str, label: str, layer: int, data: dict | None = None) -> None:
        if node_id in nodes or len(nodes) >= MAX_NODES:
            return
        nodes[node_id] = {
            "id": node_id,
            "type": node_type,
            "label": label,
            "layer": layer,
            "data": data or {},
        }

    def add_edge(source: str, target: str, kind: str, label: str = "", confidence: float | None = None) -> None:
        if source not in nodes or target not in nodes:
            return
        edge_id = f"{source}->{target}:{kind}"
        if edge_id in edges:
            return
        edges[edge_id] = {
            "id": edge_id,
            "source": source,
            "target": target,
            "kind": kind,
            "label": label,
            "confidence": confidence,
        }

    for requirement in requirements:
        add_node(
            f"req-{requirement.id}",
            "requirement",
            requirement.title or "Requirement",
            0,
            {
                "description": requirement.description,
                "resource": requirement.resource,
                "criteria_count": len(requirement.criteria),
                "compiler": requirement.compiler_mode,
            },
        )

    evidence_by_criterion: dict[str, list[Evidence]] = defaultdict(list)
    latest_verification = (db.query(VerificationReport)
        .filter(VerificationReport.project_id == project.id)
        .order_by(VerificationReport.created_at.desc()).first())
    if criterion_ids and latest_verification:
        for item in (
            db.query(Evidence)
            .filter(Evidence.criterion_id.in_(criterion_ids), Evidence.verification_run_id == latest_verification.id)
            .order_by(Evidence.confidence.desc())
            .all()
        ):
            evidence_by_criterion[item.criterion_id].append(item)

    links_by_criterion: dict[str, list[TestCriterionLink]] = defaultdict(list)
    test_cases: dict[str, TestCase] = {}
    if criterion_ids:
        links = db.query(TestCriterionLink).filter(TestCriterionLink.criterion_id.in_(criterion_ids)).all()
        case_ids = {link.test_case_id for link in links}
        if case_ids:
            for case in db.query(TestCase).filter(TestCase.id.in_(case_ids)).all():
                test_cases[case.id] = case
        for link in links:
            links_by_criterion[link.criterion_id].append(link)

    for criterion in criteria:
        criterion_node = f"crit-{criterion.id}"
        add_node(
            criterion_node,
            "criterion",
            f"{criterion.code} · {criterion.text}",
            1,
            {
                "code": criterion.code,
                "text": criterion.text,
                "status": criterion.status,
                "confidence": round(criterion.confidence, 2),
                "priority": criterion.priority,
                "verification_method": criterion.verification_method,
                "reason": criterion.reason,
                "concepts": criterion.concepts or [],
                "requirement_id": criterion.requirement_id,
            },
        )
        add_edge(f"req-{criterion.requirement_id}", criterion_node, "contains")

        symbols_seen: list[str] = []
        for item in evidence_by_criterion.get(criterion.id, []):
            if item.layer != "symbol":
                continue
            symbol_node = f"sym-{_slug(item.file_path)}-{_slug(item.symbol_name)}-{item.line_start}"
            if symbol_node not in nodes:
                kind = item.evidence_type if item.evidence_type in {"function", "class", "route", "method"} else "function"
                add_node(
                    symbol_node,
                    kind,
                    item.symbol_name.split(".")[-1] or item.symbol_name,
                    2,
                    {
                        "file_path": item.file_path,
                        "source_hash": item.source_hash,
                        "verification_run_id": item.verification_run_id,
                        "symbol_name": item.symbol_name,
                        "line_start": item.line_start,
                        "line_end": item.line_end,
                        "kind": kind,
                        "confidence": round(item.confidence, 2),
                        "explanation": item.explanation,
                    },
                )
                file_node = f"file-{_slug(item.file_path)}"
                add_node(
                    file_node,
                    "file",
                    item.file_path.split("/")[-1],
                    3,
                    {"path": item.file_path, "directory": item.file_path.rsplit("/", 1)[0] if "/" in item.file_path else "."},
                )
                add_edge(symbol_node, file_node, "defined_in")
            add_edge(
                criterion_node,
                symbol_node,
                "evidence",
                item.evidence_type,
                round(item.confidence, 2),
            )
            symbols_seen.append(symbol_node)

        for link in links_by_criterion.get(criterion.id, []):
            case = test_cases.get(link.test_case_id)
            if not case:
                continue
            test_node = f"test-{_slug(case.node_id)}"
            add_node(
                test_node,
                "test",
                case.name,
                4,
                {
                    "node_id": case.node_id,
                    "file_path": case.file_path,
                    "line_start": case.line_start,
                    "verifying": link.confidence >= VERIFYING_TEST_THRESHOLD,
                    "confidence": round(link.confidence, 2),
                    "rationale": link.rationale,
                    "outcome": "",
                },
            )
            add_edge(
                test_node,
                criterion_node,
                "verifies" if link.confidence >= VERIFYING_TEST_THRESHOLD else "relates_to",
                f"{link.confidence:.2f}",
                round(link.confidence, 2),
            )
            for symbol_node in symbols_seen[:3]:
                add_edge(test_node, symbol_node, "exercises")

    by_type: dict[str, int] = defaultdict(int)
    for node in nodes.values():
        by_type[node["type"]] += 1

    return {
        "nodes": list(nodes.values()),
        "edges": list(edges.values()),
        "stats": {"nodes": len(nodes), "edges": len(edges), "by_type": dict(by_type)},
    }
