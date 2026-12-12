"""Isolated pytest execution.

Uploaded repositories are untrusted. Tests only ever run inside a Docker
container with no network, a read-only root filesystem, a read-only bind mount
of the repository, a non-root user and hard resource limits. When Docker is not
available the runner reports that honestly instead of executing code on the
host.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from ..config import settings

MAX_LOG_CHARS = 20_000
MAX_XML_BYTES = 4 * 1024 * 1024
DOCKER_PROBE_TIMEOUT = 15


@dataclass
class TestResultRecord:
    node_id: str
    file_path: str
    name: str
    outcome: str
    duration_ms: int = 0
    message: str = ""
    output: str = ""


@dataclass
class TestRunOutcome:
    status: str
    message: str = ""
    return_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    duration_ms: int = 0
    results: list[TestResultRecord] = field(default_factory=list)
    image: str = ""
    runner: str = "docker-pytest"

    def summary(self) -> dict:
        counts = {"passed": 0, "failed": 0, "skipped": 0, "error": 0, "not_executed": 0}
        for record in self.results:
            counts[record.outcome] = counts.get(record.outcome, 0) + 1
        return {
            "status": self.status,
            "total": len(self.results),
            **counts,
            "duration_ms": self.duration_ms,
        }


def _docker(*args: str, timeout: int = DOCKER_PROBE_TIMEOUT) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            ["docker", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None


def docker_status() -> dict:
    """Report whether Docker and the runner image are usable."""
    if not settings.enable_docker_tests:
        return {
            "available": False,
            "image_ready": False,
            "reason": "Docker test execution is disabled. Set ENABLE_DOCKER_TESTS=true to enable it.",
        }
    if shutil.which("docker") is None:
        return {
            "available": False,
            "image_ready": False,
            "reason": "The docker executable was not found on this machine.",
        }
    probe = _docker("version", "--format", "{{.Server.Version}}")
    if probe is None or probe.returncode != 0:
        return {
            "available": False,
            "image_ready": False,
            "reason": "The Docker daemon is not reachable.",
        }
    inspect = _docker("image", "inspect", settings.docker_image)
    if inspect is None or inspect.returncode != 0:
        return {
            "available": True,
            "image_ready": False,
            "reason": (
                f"The runner image '{settings.docker_image}' is not built. Run: "
                f"docker build -t {settings.docker_image} -f backend/sandbox/Dockerfile backend/sandbox"
            ),
        }
    return {"available": True, "image_ready": True, "reason": ""}


def validate_node_ids(repo_root: Path, node_ids: list[str]) -> tuple[list[str], list[str]]:
    """Return (safe_node_ids, rejected) after checking every selection."""
    root = repo_root.resolve()
    safe: list[str] = []
    rejected: list[str] = []
    for raw in node_ids:
        candidate = (raw or "").strip()
        if not candidate or candidate.startswith("-") or "\n" in candidate or "\r" in candidate:
            rejected.append(raw)
            continue
        parts = candidate.split("::")
        file_part = parts[0].strip()
        if not file_part.lower().endswith(".py"):
            rejected.append(raw)
            continue
        if len(parts) < 2:
            # A whole file is not a selectable test: results must map to node ids.
            rejected.append(raw)
            continue
        pure = PurePosixPath(file_part)
        if pure.is_absolute() or ".." in pure.parts:
            rejected.append(raw)
            continue
        target = (root / file_part).resolve()
        if root not in target.parents and target != root:
            rejected.append(raw)
            continue
        if not target.is_file():
            rejected.append(raw)
            continue
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part) for part in parts[1:]):
            rejected.append(raw)
            continue
        safe.append("::".join([file_part, *parts[1:]]))
    return safe, rejected


def _parse_junit(xml_path: Path) -> list[TestResultRecord]:
    records: list[TestResultRecord] = []
    try:
        if xml_path.stat().st_size > MAX_XML_BYTES:
            return records
        tree = ET.parse(xml_path)
    except (ET.ParseError, OSError):
        return records

    for case in tree.iter("testcase"):
        file_path = case.get("file") or ""
        classname = case.get("classname") or ""
        name = case.get("name") or ""
        if not file_path:
            file_path = classname.replace(".", "/") + ".py" if classname else ""
        node = f"{file_path}::{name}" if file_path else name
        outcome = "passed"
        message = ""
        output = ""
        for child in case:
            tag = child.tag.lower()
            if tag == "failure":
                outcome = "failed"
            elif tag == "error":
                outcome = "error"
            elif tag == "skipped":
                outcome = "skipped"
            else:
                continue
            message = (child.get("message") or "").strip()[:2000]
            output = (child.text or "").strip()[:4000]
            break
        try:
            duration_ms = int(float(case.get("time") or 0) * 1000)
        except ValueError:
            duration_ms = 0
        records.append(
            TestResultRecord(
                node_id=node,
                file_path=file_path,
                name=name,
                outcome=outcome,
                duration_ms=duration_ms,
                message=message,
                output=output,
            )
        )
    return records


_SUMMARY_RE = re.compile(
    r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\s+(\S+::\S+)(?:\s+-\s+(.*))?$",
    re.MULTILINE,
)
_COUNT_RE = re.compile(
    r"(?:(?P<passed>\d+) passed)?[,\s]*(?:(?P<failed>\d+) failed)?[,\s]*"
    r"(?:(?P<error>\d+) error)?[,\s]*(?:(?P<skipped>\d+) skipped)?"
)


def _parse_summary_lines(stdout: str) -> list[TestResultRecord]:
    records: list[TestResultRecord] = []
    for match in _SUMMARY_RE.finditer(stdout or ""):
        label, node, message = match.group(1), match.group(2), match.group(3) or ""
        outcome = {
            "PASSED": "passed",
            "FAILED": "failed",
            "ERROR": "error",
            "SKIPPED": "skipped",
            "XFAIL": "skipped",
            "XPASS": "passed",
        }[label]
        records.append(
            TestResultRecord(
                node_id=node,
                file_path=node.split("::")[0],
                name=node.split("::")[-1],
                outcome=outcome,
                message=message[:2000],
            )
        )
    return records


def run_pytest_in_docker(repo_root: str | Path, node_ids: list[str]) -> TestRunOutcome:
    """Execute the selected pytest node ids inside a locked-down container."""
    root = Path(repo_root).resolve()
    image = settings.docker_image

    if not root.is_dir():
        return TestRunOutcome(status="rejected", message="Repository is not available.", image=image)

    safe, rejected = validate_node_ids(root, node_ids)
    if rejected:
        return TestRunOutcome(
            status="rejected",
            message="Invalid or unsafe test selection: " + ", ".join(rejected[:5]),
            image=image,
        )
    if not safe:
        return TestRunOutcome(status="rejected", message="No valid test files selected.", image=image)

    if not settings.enable_docker_tests:
        return TestRunOutcome(
            status="disabled",
            message="Docker test execution is disabled. Set ENABLE_DOCKER_TESTS=true to enable it.",
            image=image,
        )

    if rejected:
        return TestRunOutcome(
            status="rejected",
            message="Invalid or unsafe test selection: " + ", ".join(rejected[:5]),
            image=image,
        )
    if not safe:
        return TestRunOutcome(status="rejected", message="No valid test files selected.", image=image)
    status = docker_status()
    if not status["available"]:
        return TestRunOutcome(status="unavailable", message=status["reason"], image=image)
    if not status["image_ready"]:
        return TestRunOutcome(status="image_missing", message=status["reason"], image=image)

    container = f"intentlock-test-{uuid.uuid4().hex[:12]}"
    command = [
        "create",
        "--name",
        container,
        "--network=none",
        "--read-only",
        f"--memory={settings.test_memory_limit}",
        f"--memory-swap={settings.test_memory_limit}",
        f"--cpus={settings.test_cpu_limit}",
        "--pids-limit=128",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--tmpfs=/tmp:rw,noexec,nosuid,size=128m",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        "-e",
        "PYTHONPATH=/workspace",
        "-e",
        "PYTHONHASHSEED=0",
        "-v",
        f"{root}:/workspace:ro",
        "-w",
        "/workspace",
        image,
        "python",
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "--tb=short",
        "--junit-xml=/tmp/junit.xml",
        *safe,
    ]

    created = _docker(*command)
    if created is None or created.returncode != 0:
        detail = (created.stderr if created else "") or "Docker could not create the test container."
        return TestRunOutcome(status="unavailable", message=detail.strip()[:1000], image=image)

    stdout = ""
    stderr = ""
    return_code: int | None = None
    records: list[TestResultRecord] = []
    try:
        try:
            started = subprocess.run(
                ["docker", "start", "-a", container],
                capture_output=True,
                text=True,
                timeout=settings.test_timeout_seconds,
                check=False,
            )
            stdout = started.stdout or ""
            stderr = started.stderr or ""
            return_code = started.returncode
        except subprocess.TimeoutExpired as exc:
            stdout = (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = (exc.stderr or b"").decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return TestRunOutcome(
                status="timeout",
                message=f"Test execution exceeded {settings.test_timeout_seconds} seconds and was stopped.",
                stdout=stdout[-MAX_LOG_CHARS:],
                stderr=stderr[-MAX_LOG_CHARS:],
                duration_ms=settings.test_timeout_seconds * 1000,
                image=image,
            )

        with tempfile.TemporaryDirectory(prefix="intentlock-junit-") as tmp:
            host_xml = Path(tmp) / "junit.xml"
            copied = _docker("cp", f"{container}:/tmp/junit.xml", str(host_xml))
            if copied is not None and copied.returncode == 0 and host_xml.exists():
                records = _parse_junit(host_xml)
    finally:
        _docker("rm", "-f", container)

    if not records:
        records = _parse_summary_lines(stdout)

    for record in records:
        if record.node_id not in safe and f"{record.file_path}::{record.name}" not in safe:
            # Only report tests that were actually selected.
            matching = [n for n in safe if n.split("::")[-1] == record.name]
            if matching:
                record.node_id = matching[0]

    selected_records = [r for r in records if r.node_id in safe]
    if not selected_records:
        selected_records = records

    if return_code is None:
        status_label = "error"
    elif return_code == 0:
        status_label = "passed"
    elif return_code == 5:
        status_label = "error"  # no tests collected
    else:
        status_label = "failed"

    message = ""
    if status_label == "error" and not selected_records:
        message = "pytest did not run any selected test. Check the log for collection errors."
    return TestRunOutcome(
        status=status_label,
        message=message,
        return_code=return_code,
        stdout=stdout[-MAX_LOG_CHARS:],
        stderr=stderr[-MAX_LOG_CHARS:],
        duration_ms=sum(record.duration_ms for record in selected_records),
        results=selected_records,
        image=image,
    )
