"""Gate G3 acceptance tests across modules (US1-US6, NFR-1/2/8; FR-2,4,5,6,8,9,17,18): detect ->
plan -> graph -> generate -> validate on tmp_path repos, offline, with no Copilot and no network."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from shipit.detector import detect
from shipit.errors import GuardError
from shipit.generator import render_workflow, write_workflow
from shipit.guards import (
    APPLY,
    NEEDS_HUMAN,
    PatchVerdict,
    check_patch,
    decide_fix,
    push_refspec,
    redact,
)
from shipit.models import Profile, Spec
from shipit.planner import plan
from shipit.runner import Runner
from shipit.validator import validate_workflow
from shipit.visualiser import render_markdown, render_text, to_mermaid, write_preview

PY_FILES = {
    "requirements.txt": "pytest==8.3.3\n",
    "tests/test_x.py": "def test_x():\n    pass\n",
}
NEXT_FILES = {
    "package.json": json.dumps({
        "name": "n", "scripts": {"build": "next build", "lint": "next lint", "test": "jest"},
        "dependencies": {"next": "14", "react": "18"}, "devDependencies": {"jest": "29"}}),
    "package-lock.json": "{}",
}
HAS_ACTIONLINT = shutil.which("actionlint") is not None


def _repo(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


def _pipeline(root: Path) -> tuple[Profile, Spec, str]:
    profile = detect(root)
    spec = plan(profile, None, offline=True).spec
    return profile, spec, render_workflow(spec, profile)


class ExplodingClient:
    artifacts = Path(".")

    def run(self, *a, **k):
        raise AssertionError("Copilot must not be called")


def test_us1_ac1_python_profile_and_test_stage(tmp_path):
    profile, spec, _ = _pipeline(_repo(tmp_path / "py", PY_FILES))
    assert (profile.stack, profile.package_manager) == ("python", "pip")
    assert any(s.kind == "test" for s in spec.stages)


@pytest.mark.skipif(not HAS_ACTIONLINT, reason="actionlint not installed")
def test_us1_ac2_real_actionlint_python_and_node(tmp_path):
    for name, files in (("py", PY_FILES), ("web", NEXT_FILES)):
        _, _, text = _pipeline(_repo(tmp_path / name, files))
        target = tmp_path / f"{name}.yml"
        target.write_text(text, encoding="utf-8")
        assert validate_workflow(target, Runner()).ok


def test_us2_ac1_node_profile_lists_existing_commands(tmp_path):
    profile = detect(_repo(tmp_path / "web", NEXT_FILES))
    assert (profile.stack, profile.package_manager) == ("node", "npm")
    assert profile.commands.lint and profile.commands.test and profile.commands.build


def test_us2_ac2_npm_cache_and_node_version_default_and_nvmrc(tmp_path):
    _, _, default = _pipeline(_repo(tmp_path / "a", NEXT_FILES))
    assert "cache: npm" in default and 'node-version: "20"' in default
    _, _, pinned = _pipeline(_repo(tmp_path / "b", {**NEXT_FILES, ".nvmrc": "22\n"}))
    assert "cache: npm" in pinned and 'node-version: "22"' in pinned


def test_us3_ac1_ac2_every_stage_and_dependency_shown(tmp_path):
    _, spec, _ = _pipeline(_repo(tmp_path / "web", NEXT_FILES))
    text, mermaid = render_text(spec), to_mermaid(spec)
    edges = [(n, s.id) for s in spec.stages for n in s.needs]
    assert edges
    for s in spec.stages:
        assert f"[{s.id}]" in text
    for n, s in edges:
        assert f"{n} -> {s}" in text
    assert len(re.findall(r"^\s+n_\w+\[", mermaid, re.MULTILINE)) == len(spec.stages)
    assert mermaid.count("-->") == len(edges)


def test_us4_ac2_preview_artifacts_and_generated_workflow(tmp_path):
    repo = _repo(tmp_path / "py", PY_FILES)
    profile, spec, text = _pipeline(repo)
    md, html = write_preview(spec, profile, repo / ".shipit")
    assert to_mermaid(spec) in md.read_text(encoding="utf-8") and html.exists()
    assert render_markdown(spec, profile) == md.read_text(encoding="utf-8")
    generated = repo / ".shipit" / "ci.generated.yml"
    generated.write_text(text, encoding="utf-8")
    if HAS_ACTIONLINT:
        assert validate_workflow(generated, Runner()).ok


def test_us4_ac3_offline_no_copilot(tmp_path):
    profile = detect(_repo(tmp_path / "py", PY_FILES))
    res = plan(profile, ExplodingClient(), offline=True)  # type: ignore[arg-type]
    assert res.source == "rules" and res.usage is None


def test_us1_ac5_existing_ci_yml_untouched_end_to_end(tmp_path):
    repo = _repo(tmp_path / "py", PY_FILES)
    profile, _, text = _pipeline(repo)
    ci = repo / ".github" / "workflows" / "ci.yml"
    ci.parent.mkdir(parents=True)
    ci.write_bytes(b"name: mine\r\n")
    out = write_workflow(repo, text, profile)
    assert out.name == "shipit-ci.yml" and ci.read_bytes() == b"name: mine\r\n"


def test_nfr8_whole_pipeline_deterministic(tmp_path):
    first = _pipeline(_repo(tmp_path / "a" / "web", NEXT_FILES))
    second = _pipeline(_repo(tmp_path / "b" / "web", NEXT_FILES))
    assert first[0].model_dump() == second[0].model_dump()
    assert first[2] == second[2] and to_mermaid(first[1]) == to_mermaid(second[1])


@pytest.mark.parametrize("branch", ["main", "master", "shipit/", "feature/x", ""])
def test_nfr1_refspec_refuses_unsafe_branches(branch):
    with pytest.raises(GuardError):
        push_refspec(branch, "main")


def test_nfr1_refspec_for_shipit_branch():
    assert push_refspec("shipit/add-ci-20260101T000000Z", "main") == \
        "HEAD:refs/heads/shipit/add-ci-20260101T000000Z"


def test_us6_ac1_app_code_or_outside_allowlist_means_needs_human(tmp_path):
    repo = _repo(tmp_path / "py", PY_FILES)
    before = {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    verdict = check_patch(repo, {"src/app.py": "print(1)\n", "requirements.txt": "pytest\nPyYAML\n"})
    assert not verdict.ok and decide_fix(verdict) == NEEDS_HUMAN
    assert decide_fix(PatchVerdict(), touches_app_code=True) == NEEDS_HUMAN
    assert decide_fix(check_patch(repo, {"requirements.txt": "pytest==8.3.3\nPyYAML\n"})) == APPLY
    assert before == {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}


def test_us5_ac2_diagnosis_excerpt_is_redacted():
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    log = f"Run pytest\nAuthorization: Bearer {token}\nGITHUB_TOKEN={token}\nE ModuleNotFoundError: yaml\n"
    out = redact(log)
    assert token not in out and "ModuleNotFoundError: yaml" in out
