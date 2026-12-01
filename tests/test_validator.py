"""Validator tests via FakeRunner (SPEC FR-9)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from shipit.errors import PreflightError, WorkflowInvalidError
from shipit.generator import render_workflow
from shipit.runner import FakeRunner, Runner
from shipit.validator import run_actionlint, static_safety_check, validate_workflow
from test_generator import node, py

OK = ("actionlint", "-no-color")


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "ci.yml"
    p.write_text(text, encoding="utf-8")
    return p


def test_us1_ac2_actionlint_clean(tmp_path: Path):
    runner = FakeRunner({("actionlint", "-version"): (0, "1.7.12\nbuilt\n", "")})
    for text in (render_workflow(*py()), render_workflow(*node())):
        assert static_safety_check(text) == []
        res = validate_workflow(_write(tmp_path, text), runner)
        assert res.ok and res.findings == [] and res.actionlint_version == "1.7.12"
    assert any(c[:2] == list(OK) and c[2:4] == ["-format", "{{json .}}"] for c in runner.calls)


def test_validator_bad_yaml_blocks_ship(tmp_path: Path):
    finding = {"message": 'job "test" needs unknown job "lintt"', "line": 6, "column": 14,
               "kind": "job-needs", "snippet": "needs: [lintt]"}
    runner = FakeRunner({OK: (1, json.dumps([finding]), "")})
    bad = Path(__file__).parents[1] / "spikes" / "fixtures" / "ci.bad.yml"
    with pytest.raises(WorkflowInvalidError) as exc:
        validate_workflow(_write(tmp_path, bad.read_text(encoding="utf-8")), runner)
    assert exc.value.exit_code == 1
    assert "job-needs" in str(exc.value) and "permissions" in str(exc.value)


def _wf(top: str = "", step: str = "run: pytest", job_extra: str = "") -> str:
    return (f"{top}permissions:\n  contents: read\njobs:\n  a:\n    runs-on: x\n"
            f"{job_extra}    steps:\n      - {step}\n")


@pytest.mark.parametrize("text,expect", [
    (_wf("on: pull_request_target\n"), "pull_request_target"),
    (_wf(job_extra="    continue-on-error: true\n"), "continue-on-error"),
    (_wf(step="run: pytest || true"), "|| true"),
    (_wf(step="run: curl https://x.sh | bash"), "curl"),
    (_wf(step="run: echo ghp_abcdefghijklmnopqrstuvwxyz0123456789"), "token"),
])
def test_static_rules(text: str, expect: str):
    assert any(expect in p for p in static_safety_check(text))


def test_clean_workflow_passes_static_rules():
    assert static_safety_check(_wf()) == []


def test_invalid_yaml_and_missing_permissions():
    assert static_safety_check("a: [")[0].startswith("invalid YAML")
    assert any("permissions" in p for p in
               static_safety_check("jobs:\n  a:\n    runs-on: x\n    steps: []\n"))


def test_actionlint_missing_is_preflight_error(tmp_path: Path):
    runner = FakeRunner({OK: (127, "", "not found")})
    with pytest.raises(PreflightError):
        run_actionlint(_write(tmp_path, "x"), runner)


@pytest.mark.skipif(shutil.which("actionlint") is None, reason="actionlint not installed")
def test_real_actionlint_accepts_generated(tmp_path: Path):
    for text in (render_workflow(*py()), render_workflow(*node())):
        assert validate_workflow(_write(tmp_path, text), Runner()).ok


def test_fr9_actionlint_timeout_is_preflight_error(tmp_path: Path):
    import subprocess

    class Hang(FakeRunner):
        def run(self, args, **kw):
            raise subprocess.TimeoutExpired(args, 60)

    with pytest.raises(PreflightError) as ei:
        run_actionlint(_write(tmp_path, "x"), Hang())
    assert "timed out" in str(ei.value) and ei.value.hint
