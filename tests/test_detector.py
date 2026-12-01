"""Detector tests (FR-2, FR-3, FR-13, NFR-8, NFR-10): offline, fixtures built in tmp_path."""
from __future__ import annotations

import json
import socket
import subprocess
from pathlib import Path

import pytest

from shipit.detector import detect, main, write_profile
from shipit.errors import UnsupportedRepoError


def make(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


PY = {
    "requirements.txt": "fastapi==0.115.0\nuvicorn\n",
    "requirements-dev.txt": "pytest==8.3.3\nruff==0.6.9\n",
    ".python-version": "3.11\n",
    "app/main.py": "from fastapi import FastAPI\n",
    "tests/test_main.py": "def test_x():\n    pass\n",
}
NEXT = {
    "package.json": json.dumps({
        "name": "n", "engines": {"node": ">=20"},
        "scripts": {"build": "next build", "lint": "next lint", "test": "jest"},
        "dependencies": {"next": "14", "react": "18"},
        "devDependencies": {"eslint": "8", "jest": "29"}}),
    "package-lock.json": "{}",
    ".nvmrc": "20\n",
    "lib/greet.js": "x",
    "lib/greet.test.js": "x",
}


@pytest.fixture(autouse=True)
def no_io(monkeypatch, fake_runner):
    def boom(*a, **k):
        raise AssertionError("detector must not use subprocess/network")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(socket, "socket", boom)
    yield
    assert fake_runner.calls == []


def test_us1_ac1_python_profile(tmp_path):
    p = detect(make(tmp_path / "demo-py-fastapi", PY))
    assert p.stack == "python" and p.framework == "fastapi" and p.package_manager == "pip"
    assert (p.language.version, p.language.version_source) == ("3.11", ".python-version")
    assert p.dependency_files == ["requirements.txt", "requirements-dev.txt"]
    assert p.install_cmd == "python -m pip install -r requirements.txt -r requirements-dev.txt"
    assert p.commands.model_dump() == {"lint": "ruff check .", "test": "python -m pytest -q",
                                       "typecheck": None, "build": None}
    assert p.tools_detected == ["fastapi", "pytest", "ruff"]
    assert p.test_dirs == ["tests"] and p.default_branch == "main" and p.required_secrets == []


def test_requires_python_lower_bound(tmp_path):
    files = {k: v for k, v in PY.items() if k != ".python-version"}
    files["pyproject.toml"] = '[project]\nname="x"\nrequires-python = ">=3.10"\n'
    p = detect(make(tmp_path / "r", files))
    assert (p.language.version, p.language.version_source) == ("3.10", "pyproject.toml")


def test_us2_ac1_next_profile(tmp_path):
    p = detect(make(tmp_path / "demo-next-app", NEXT))
    assert (p.stack, p.framework, p.package_manager) == ("node", "nextjs", "npm")
    assert (p.language.version, p.language.version_source) == ("20", ".nvmrc")
    assert p.lockfile == "package-lock.json" and p.install_cmd == "npm ci"
    assert p.dependency_files == ["package.json", "package-lock.json"]
    assert p.commands.model_dump() == {"lint": "npm run lint", "test": "npm test",
                                       "typecheck": None, "build": "npm run build"}
    assert p.tools_detected == ["eslint", "jest", "next"] and p.test_dirs == ["lib"]


def test_node_without_lockfile_warns(tmp_path):
    files = {k: v for k, v in NEXT.items() if k != "package-lock.json"}
    p = detect(make(tmp_path / "r", files))
    assert p.install_cmd == "npm install" and p.lockfile is None and p.warnings


@pytest.mark.parametrize("files", [
    {**PY, "package.json": "{}"},                                   # polyglot
    {**NEXT, "pnpm-lock.yaml": ""},                                 # pnpm
    {**NEXT, "yarn.lock": ""},                                      # yarn
    {**PY, "poetry.lock": ""},                                      # poetry
    {**PY, "uv.lock": ""},                                          # uv
    {"package.json": '{"workspaces": ["a"]}'},                      # workspaces
    {**NEXT, "web/package.json": "{}"},                             # nested package.json
    {"README.md": "hi"},                                            # nothing
    {"svc/package.json": "{}", "svc2/package.json": "{}"},          # monorepo, no root stack
])
def test_us7_ac1_unsupported_exit4(tmp_path, files, capsys):
    repo = make(tmp_path / "r", files)
    with pytest.raises(UnsupportedRepoError) as ei:
        detect(repo)
    assert ei.value.exit_code == 4 and str(ei.value) and ei.value.hint
    assert main([str(repo)]) == 4
    assert "Next:" in capsys.readouterr().err


def test_stack_override_resolves_polyglot(tmp_path):
    repo = make(tmp_path / "r", {**PY, "package.json": '{"scripts": {"test": "jest"}}'})
    assert detect(repo, stack_override="python").stack == "python"
    assert detect(repo, stack_override="node").stack == "node"


def test_fr2_default_branch_argument(tmp_path, capsys):
    repo = make(tmp_path / "r", PY)
    assert detect(repo).default_branch == "main"
    assert detect(repo, default_branch="develop").default_branch == "develop"
    assert main([str(repo), "--base", "master"]) == 0
    assert json.loads(capsys.readouterr().out)["default_branch"] == "master"
    assert main([str(repo), "--base", "bad branch;"]) == 4
    assert main([str(repo), "--base"]) == 4


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_us7_ac2_nothing_changed(tmp_path):
    repo = make(tmp_path / "r", {**PY, "uv.lock": ""})
    before = snapshot(repo)
    with pytest.raises(UnsupportedRepoError):
        detect(repo)
    assert snapshot(repo) == before and not (repo / ".shipit").exists()


def test_secrets_names_only_and_env_never_read(tmp_path):
    repo = make(tmp_path / "r", {
        **PY,
        "app/cfg.py": 'import os\nA = os.environ["DATABASE_URL"]\nB = os.getenv("PORT")\n'
                      'C = os.environ.get("API_KEY", "hunter2")\n',
        ".env": "SUPER_SECRET=abc123\n",
        ".env.example": "EXAMPLE_ONLY=1\n",
        ".github/workflows/ci.yml": "x: ${{ secrets.DEPLOY_TOKEN }} ${{ secrets.GITHUB_TOKEN }}\n",
    })
    p = detect(repo)
    assert {s.name: s.source for s in p.required_secrets} == {
        "API_KEY": "app/cfg.py", "DATABASE_URL": "app/cfg.py",
        "DEPLOY_TOKEN": ".github/workflows/ci.yml"}
    blob = p.to_json()
    assert "hunter2" not in blob and "abc123" not in blob and "EXAMPLE_ONLY" not in blob
    assert p.existing_workflows == [".github/workflows/ci.yml"]


def test_profile_size(tmp_path):
    secrets = "".join(f'os.environ["SECRET_NUMBER_{i:03d}_NAME"]\n' for i in range(60))
    repo = make(tmp_path / "r", {**PY, "app/cfg.py": "import os\n" + secrets})
    p = detect(repo)
    assert p.size_ok() and len(p.to_json().encode()) <= 1500
    assert len(detect(make(tmp_path / "n", NEXT)).to_json().encode()) <= 1500


def test_detector_deterministic(tmp_path):
    repo = make(tmp_path / "r", {**PY, "app/cfg.py": 'import os\nos.environ["B_KEY"]\nos.environ["A_KEY"]\n'})
    a, b = detect(repo).to_json(), detect(repo).to_json()
    assert a == b
    out = write_profile(detect(repo), repo)
    assert out.read_text(encoding="utf-8").strip() == a


def test_real_demo_repos():
    base = Path(r"C:\Users\670336314\projects\demo-repos")
    if not base.is_dir():
        pytest.skip("demo repos not present")
    assert detect(base / "demo-py-fastapi").stack == "python"
    assert detect(base / "demo-next-app").framework == "nextjs"


def test_fr24_dockerfile_flag_deterministic_and_small(tmp_path):
    make(tmp_path, {**PY, "Dockerfile": "FROM python:3.11\nENV TOKEN=abc\n", ".env": "SECRET=1\n"})
    a, b = detect(tmp_path), detect(tmp_path)
    assert a.has_dockerfile and a.to_json() == b.to_json() and a.size_ok()
    assert "abc" not in a.to_json() and "SECRET" not in a.to_json()
    assert not detect(make(tmp_path / "x", PY)).has_dockerfile
