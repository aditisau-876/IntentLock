"""Isolated test runner: selection validation, sandbox flags, output parsing."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services import runner


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_reset.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    return tmp_path


@pytest.mark.parametrize(
    "node_id",
    [
        "../../etc/passwd::test_x",
        "/etc/passwd::test_x",
        "tests/test_reset.py",
        "-k something",
        "tests/test_reset.py::bad-name",
        "tests/test_reset.py::test_ok\nrm -rf /",
        "",
    ],
)
def test_unsafe_selections_are_rejected(repo: Path, node_id: str):
    safe, rejected = runner.validate_node_ids(repo, [node_id])
    assert safe == []
    assert rejected == [node_id]


def test_missing_file_is_rejected(repo: Path):
    safe, rejected = runner.validate_node_ids(repo, ["tests/test_missing.py::test_x"])
    assert safe == []
    assert rejected


def test_valid_selection_is_accepted(repo: Path):
    safe, rejected = runner.validate_node_ids(repo, ["tests/test_reset.py::test_ok"])
    assert safe == ["tests/test_reset.py::test_ok"]
    assert rejected == []


def test_runner_reports_disabled_without_running(repo: Path):
    outcome = runner.run_pytest_in_docker(repo, ["tests/test_reset.py::test_ok"])
    assert outcome.status == "disabled"
    assert "ENABLE_DOCKER_TESTS" in outcome.message


def test_unsafe_selection_is_rejected_even_when_disabled(repo: Path):
    outcome = runner.run_pytest_in_docker(repo, ["../outside.py::test_x"])
    assert outcome.status == "rejected"


def test_docker_command_is_locked_down(repo: Path, monkeypatch):
    captured: dict[str, object] = {}

    class Completed:
        returncode = 0
        stdout = "1 passed in 0.10s\n"
        stderr = ""

    def fake_docker(*args, timeout=15):
        captured.setdefault("docker", []).append(args)
        return Completed()

    def fake_run(command, **kwargs):
        captured["run"] = command
        return Completed()

    monkeypatch.setattr(runner, "_docker", fake_docker)
    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    monkeypatch.setattr(
        runner, "docker_status", lambda: {"available": True, "image_ready": True, "reason": ""}
    )
    monkeypatch.setattr(runner.settings, "enable_docker_tests", True)

    outcome = runner.run_pytest_in_docker(repo, ["tests/test_reset.py::test_ok"])
    assert outcome.status in {"passed", "failed"}

    create_args = captured["docker"][0]
    assert "--network=none" in create_args
    assert "--read-only" in create_args
    assert "--cap-drop=ALL" in create_args
    assert "--security-opt=no-new-privileges" in create_args
    assert "--user=65534:65534" in create_args
    assert any(str(arg).startswith("--memory=") for arg in create_args)
    assert any(str(arg).startswith("--cpus=") for arg in create_args)
    assert "--pids-limit=64" in create_args
    assert "--ipc=none" in create_args
    assert "--init" in create_args
    assert "--ulimit=nofile=64:64" in create_args
    assert "--ulimit=core=0" in create_args
    assert "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1" in create_args
    assert f"{repo.resolve()}:/workspace:ro" in create_args
    assert any(str(arg).startswith("--tmpfs=/tmp:") for arg in create_args)

    # The selection is passed as discrete argv entries, never as a shell string.
    assert create_args[-1] == "tests/test_reset.py::test_ok"
    assert all(";" not in str(arg) and "&&" not in str(arg) for arg in create_args)
    # The container is always cleaned up.
    assert any(args[0] == "rm" for args in captured["docker"])


def test_junit_xml_is_parsed(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="4" failures="1" errors="0" skipped="1">
    <testcase classname="tests.test_reset" name="test_ok" file="tests/test_reset.py" line="3" time="0.01" />
    <testcase classname="tests.test_reset" name="test_fail" file="tests/test_reset.py" line="6" time="0.02">
      <failure message="AssertionError: nope">traceback</failure>
    </testcase>
    <testcase classname="tests.test_reset" name="test_skip" file="tests/test_reset.py" line="9" time="0">
      <skipped message="no reason" type="pytest.skip" />
    </testcase>
    <testcase classname="tests.test_reset" name="test_error" file="tests/test_reset.py" line="12" time="0">
      <error message="boom" />
    </testcase>
  </testsuite>
</testsuites>
"""
    path = tmp_path / "junit.xml"
    path.write_text(xml, encoding="utf-8")
    records = runner._parse_junit(path)
    by_name = {record.name: record for record in records}
    assert by_name["test_ok"].outcome == "passed"
    assert by_name["test_fail"].outcome == "failed"
    assert "AssertionError" in by_name["test_fail"].message
    assert by_name["test_skip"].outcome == "skipped"
    assert by_name["test_error"].outcome == "error"
    assert by_name["test_ok"].node_id == "tests/test_reset.py::test_ok"
    assert by_name["test_ok"].duration_ms == 10


def test_summary_line_parsing_fallback():
    stdout = (
        "=========================== short test summary info ===========================\n"
        "PASSED tests/test_reset.py::test_ok\n"
        "FAILED tests/test_reset.py::test_fail - AssertionError: nope\n"
        "SKIPPED [1] tests/test_reset.py:9: no reason\n"
    )
    records = runner._parse_summary_lines(stdout)
    outcomes = {record.name: record.outcome for record in records}
    assert outcomes["test_ok"] == "passed"
    assert outcomes["test_fail"] == "failed"


def test_docker_status_when_disabled():
    status = runner.docker_status()
    assert status["available"] is False
    assert "ENABLE_DOCKER_TESTS" in status["reason"]


def test_parameterized_pytest_node_id_is_allowed(repo: Path):
    safe, rejected = runner.validate_node_ids(repo, ["tests/test_reset.py::test_ok[case-1]"])
    assert safe == ["tests/test_reset.py::test_ok[case-1]"]
    assert rejected == []
