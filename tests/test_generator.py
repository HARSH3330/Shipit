"""Generator tests (SPEC FR-8, NFR-8)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import yaml

from shipit import visualiser
from shipit.generator import render_workflow, workflow_path, write_workflow
from shipit.models import (
    HEALTH_CMD,
    Profile,
    PRText,
    Spec,
    Stage,
    cd_supported,
    pages_url,
    semantic_errors,
)
from shipit.rules_planner import add_deploy_stage, rules_plan
from shipit.shipper import build_pr_body

GOLDEN = Path(__file__).parent / "golden"

PY_PROFILE = {
    "repo_name": "demo", "stack": "python", "language": {"name": "python", "version": "3.11"},
    "package_manager": "pip", "dependency_files": ["requirements.txt", "requirements-dev.txt"],
    "install_cmd": "python -m pip install -r requirements.txt -r requirements-dev.txt",
    "commands": {"lint": "ruff check .", "test": "python -m pytest -q"}, "has_dockerfile": True,
}
PY_SPEC = {
    "triggers": {"push_branches": ["main"], "pull_request_branches": ["main"]},
    "runtime": {"stack": "python", "language_versions": ["3.11", "3.12"], "package_manager": "pip",
                "cache": "pip",
                "install_cmd": PY_PROFILE["install_cmd"]},
    "stages": [
        {"id": "lint", "name": "Lint", "kind": "lint", "commands": ["ruff check ."]},
        {"id": "test", "name": "Test", "kind": "test", "matrix": True, "commands": ["python -m pytest -q"]},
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


def node_deploy() -> tuple[Spec, Profile]:
    spec, profile = node()
    add_deploy_stage(spec.stages, profile, True)
    return spec, profile


def test_us9_ac1_node_deploy_golden():
    text = render_workflow(*node_deploy())
    assert text == (GOLDEN / "ci.node.deploy.yml").read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    job = doc["jobs"]["deploy"]
    assert job["needs"] == ["lint", "test", "build"]
    assert job["permissions"] == {"contents": "read", "pages": "write", "id-token": "write"}
    assert job["concurrency"] == {"group": "pages", "cancel-in-progress": False}
    assert doc[True]["push"]["branches"] == ["main"] and "pull_request" in doc[True]
    actionlint = shutil.which("actionlint")
    assert actionlint, "actionlint must be installed"
    res = subprocess.run([actionlint, str(GOLDEN / "ci.node.deploy.yml")],
                         check=False, capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr


def test_us9_ac1_no_deploy_equals_current_golden():
    spec, profile = node_deploy()
    assert render_workflow(spec, profile, deploy=False) == (GOLDEN / "ci.node.yml").read_text(
        encoding="utf-8")
    assert rules_plan(Profile.model_validate(NODE_PROFILE)) == rules_plan(
        Profile.model_validate(NODE_PROFILE), deploy=False)


def test_us9_ac1_deploy_stage_in_graph():
    spec, profile = node_deploy()
    assert [s.id for s in spec.stages][-1] == "deploy" and spec.stages[-1].cd
    assert semantic_errors(spec, profile) == []
    assert visualiser.stage_levels(spec)[-1] == ["deploy"]
    mermaid = visualiser.to_mermaid(spec)
    assert "CD: deploy" in mermaid and "classDef cd" in mermaid and "class n_deploy cd" in mermaid
    assert "CD: deploy" in visualiser.render_text(spec)
    assert "CD: deploy" in visualiser.render_html(spec, profile)
    pr = PRText(title="t", summary="s", commit_subject="c")
    body = build_pr_body(profile, spec, pr, mermaid, deploy=True,
                         pages_url=pages_url("Octo", "web"))
    assert "After merge, this deploys to https://octo.github.io/web/" in body
    assert "After merge" not in build_pr_body(profile, spec, pr, mermaid,
                                              pages_url="https://x/")


def test_us9_ac2_python_deploy_ci_only():
    spec, profile = py()
    assert not cd_supported("python")
    assert rules_plan(profile, deploy=True) == rules_plan(profile)
    assert render_workflow(spec, profile, deploy=True) == render_workflow(spec, profile)
