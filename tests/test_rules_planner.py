"""Rules planner tests (FR-5, NFR-8): valid spec offline for every supported profile."""
from __future__ import annotations

import pytest

from shipit.errors import SpecError
from shipit.models import DOCKER_CMD, Commands, Language, Profile, semantic_errors
from shipit.rules_planner import rules_plan


def py_profile(**kw) -> Profile:
    base = {
        "repo_name": "r", "stack": "python", "framework": "fastapi",
        "language": Language(name="python", version="3.11", version_source=".python-version"),
        "package_manager": "pip", "dependency_files": ["requirements.txt"],
        "install_cmd": "python -m pip install -r requirements.txt",
        "commands": Commands(lint="ruff check .", test="python -m pytest -q")}
    return Profile(**{**base, **kw})


def next_profile(**kw) -> Profile:
    base = {
        "repo_name": "n", "stack": "node", "framework": "nextjs",
        "language": Language(name="node", version="20", version_source=".nvmrc"),
        "package_manager": "npm", "lockfile": "package-lock.json", "install_cmd": "npm ci",
        "commands": Commands(lint="npm run lint", test="npm test", build="npm run build")}
    return Profile(**{**base, **kw})


def test_python_spec_valid_and_parallel():
    p = py_profile()
    spec, pr = rules_plan(p)
    assert semantic_errors(spec, p) == []
    assert spec.runtime.language_versions == ["3.11", "3.12"]
    assert [(s.id, s.needs, s.matrix) for s in spec.stages] == [
        ("lint", [], False), ("test", [], True)]
    assert "rules planner" in pr.summary and pr.title


def test_node_build_needs_lint_and_test():
    p = next_profile()
    spec, _ = rules_plan(p)
    assert semantic_errors(spec, p) == []
    assert spec.runtime.language_versions == ["20"]
    build = spec.stages[-1]
    assert build.id == "build" and build.needs == ["lint", "test"]
    assert not any(s.matrix for s in spec.stages)


def test_docker_last_and_secrets_by_name():
    p = py_profile(has_dockerfile=True, required_secrets=[{"name": "API_KEY", "source": "a.py"}],
                   commands=Commands(lint="ruff check .", test="python -m pytest -q", typecheck="mypy ."))
    spec, pr = rules_plan(p)
    assert semantic_errors(spec, p) == []
    docker = spec.stages[-1]
    assert docker.commands == [DOCKER_CMD] and docker.needs == ["lint", "typecheck", "test"]
    assert spec.secrets_required == ["API_KEY"] and "`API_KEY`" in pr.summary


@pytest.mark.parametrize("version,expected", [
    (None, ["3.11", "3.12"]), ("3.13", ["3.12", "3.13"]), ("3.8", ["3.9", "3.10"])])
def test_python_versions_clamped(version, expected):
    p = py_profile(language=Language(name="python", version=version))
    spec, _ = rules_plan(p)
    assert spec.runtime.language_versions == expected
    assert semantic_errors(spec, p) == []


def test_node_version_mapped_and_deterministic():
    p = next_profile(language=Language(name="node", version="24"))
    a, b = rules_plan(p), rules_plan(p)
    assert a[0].runtime.language_versions == ["22"]
    assert a[0].model_dump_json() == b[0].model_dump_json() and a[1] == b[1]


def test_no_commands_raises_spec_error():
    with pytest.raises(SpecError):
        rules_plan(py_profile(commands=Commands()))


def test_fr24_node_docker_needs_all_and_valid():
    p = next_profile(has_dockerfile=True)
    spec, _ = rules_plan(p)
    assert semantic_errors(spec, p) == []
    assert spec.stages[-1].id == "docker" and spec.stages[-1].needs == ["lint", "test", "build"]


def test_fr24_no_dockerfile_no_docker_stage():
    assert "docker" not in [s.id for s in rules_plan(py_profile())[0].stages]


def test_fr27_healthcheck_opt_in_only():
    p = py_profile(has_dockerfile=True)
    assert "healthcheck" not in [s.id for s in rules_plan(p)[0].stages]
    spec, _ = rules_plan(p, healthcheck=True)
    last = spec.stages[-1]
    assert last.id == "healthcheck" and last.needs == ["lint", "test", "docker"]
    assert semantic_errors(spec, p) != []  # AI-planned specs may not smuggle it in
    assert semantic_errors(spec, p, allow_healthcheck=True) == []
    assert rules_plan(p, healthcheck=True)[0] == spec
