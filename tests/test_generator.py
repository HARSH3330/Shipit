"""Generator tests (SPEC FR-8, NFR-8)."""
from __future__ import annotations

from pathlib import Path

import yaml

from shipit.generator import render_workflow, workflow_path, write_workflow
from shipit.models import HEALTH_CMD, Profile, Spec, Stage

GOLDEN = Path(__file__).parent / "golden"

PY_PROFILE = {
    "repo_name": "demo", "stack": "python", "language": {"name": "python", "version": "3.11"},
    "package_manager": "pip", "dependency_files": ["requirements.txt", "requirements-dev.txt"],
    "install_cmd": "python -m pip install -r requirements.txt -r requirements-dev.txt",
    "commands": {"lint": "ruff check .", "test": "pytest -q"}, "has_dockerfile": True,
}
PY_SPEC = {
    "triggers": {"push_branches": ["main"], "pull_request_branches": ["main"]},
    "runtime": {"stack": "python", "language_versions": ["3.11", "3.12"], "package_manager": "pip",
                "cache": "pip",
                "install_cmd": PY_PROFILE["install_cmd"]},
    "stages": [
        {"id": "lint", "name": "Lint", "kind": "lint", "commands": ["ruff check ."]},
        {"id": "test", "name": "Test", "kind": "test", "matrix": True, "commands": ["pytest -q"]},
        {"id": "docker", "name": "Docker", "kind": "docker", "needs": ["lint", "test"],
         "commands": ["docker build -t shipit-ci:test ."]},
    ],
}
NODE_PROFILE = {
    "repo_name": "web", "stack": "node", "framework": "nextjs",
    "language": {"name": "node", "version": "20"}, "package_manager": "npm",
    "lockfile": "package-lock.json", "install_cmd": "npm ci",
    "commands": {"lint": "npm run lint", "test": "npm test", "build": "npm run build"},
}
NODE_SPEC = {
    "triggers": {"push_branches": ["main"], "pull_request_branches": ["main"]},
    "runtime": {"stack": "node", "language_versions": ["20"], "package_manager": "npm",
                "cache": "npm", "install_cmd": "npm ci"},
    "stages": [
        {"id": "lint", "name": "Lint", "kind": "lint", "commands": ["npm run lint"]},
        {"id": "test", "name": "Test", "kind": "test", "commands": ["npm test"]},
        {"id": "build", "name": "Build", "kind": "build", "needs": ["lint", "test"],
         "commands": ["npm run build"]},
    ],
}


def py() -> tuple[Spec, Profile]:
    return Spec.model_validate(PY_SPEC), Profile.model_validate(PY_PROFILE)


def node() -> tuple[Spec, Profile]:
    return Spec.model_validate(NODE_SPEC), Profile.model_validate(NODE_PROFILE)


def test_us2_ac2_node_ci_yml_golden():
    text = render_workflow(*node())
    assert text == (GOLDEN / "ci.node.yml").read_text(encoding="utf-8")
    assert "node-version: \"20\"" in text and "cache: npm" in text and ".next/cache" in text
    assert "needs: [lint, test]" in text


def test_python_ci_yml_golden():
    assert render_workflow(*py()) == (GOLDEN / "ci.python.yml").read_text(encoding="utf-8")


def test_generator_deterministic():
    assert render_workflow(*py()) == render_workflow(*py())
    assert render_workflow(*node()) == render_workflow(*node())


def node_docker() -> tuple[Spec, Profile]:
    spec = {**NODE_SPEC, "stages": [*NODE_SPEC["stages"], {
        "id": "docker", "name": "Docker build", "kind": "docker",
        "needs": ["lint", "test", "build"], "commands": ["docker build -t shipit-ci:test ."]}]}
    return Spec.model_validate(spec), Profile.model_validate({**NODE_PROFILE, "has_dockerfile": True})


def test_fr24_node_docker_golden_build_only():
    text = render_workflow(*node_docker())
    assert text == (GOLDEN / "ci.node.docker.yml").read_text(encoding="utf-8")
    assert "push" not in text.split("  docker:")[1] and "secrets" not in text.lower()


def test_fr24_python_docker_stage_build_only():
    text = render_workflow(*py()).split("  docker:")[1]
    assert "docker build -t shipit-ci:test ." in text and "setup-python" not in text
    assert "docker push" not in text and "login" not in text


def test_fr27_healthcheck_stub_is_commented_out():
    spec, profile = py()
    spec.stages.append(Stage(id="healthcheck", name="Health check (stub)", kind="healthcheck",
                             needs=["docker"], commands=[HEALTH_CMD]))
    text = render_workflow(spec, profile)
    assert text == (GOLDEN / "ci.python.health.yml").read_text(encoding="utf-8")
    assert "  # healthcheck:" in text and "\n  healthcheck:" not in text
    assert yaml.safe_load(text)["jobs"].keys() == {"lint", "test", "docker"}


def test_node_version_from_profile_nvmrc():
    spec, profile = node()
    profile.language.version = "v22.1.0"
    assert 'node-version: "22"' in render_workflow(spec, profile)


def test_us1_ac5_no_overwrite(tmp_path: Path):
    spec, profile = py()
    ci = tmp_path / ".github" / "workflows" / "ci.yml"
    ci.parent.mkdir(parents=True)
    ci.write_bytes(b"name: mine\r\n")
    out = write_workflow(tmp_path, render_workflow(spec, profile), profile)
    assert out.name == "shipit-ci.yml" == workflow_path(tmp_path, profile).name
    assert ci.read_bytes() == b"name: mine\r\n"
    assert out.read_text(encoding="utf-8").startswith("name: CI")


def test_writes_ci_yml_when_absent(tmp_path: Path):
    spec, profile = py()
    assert write_workflow(tmp_path, render_workflow(spec, profile), profile).name == "ci.yml"


def test_fr8_node_without_lockfile_omits_cache():
    spec, profile = node()
    profile.lockfile = None
    text = render_workflow(spec, profile)
    assert "cache: npm" not in text and "node-version: " in text
    assert "cache: npm" in render_workflow(*node())
