import json
from pathlib import Path

import pytest

from shipit.errors import GuardError
from shipit.guards import (
    APPLY,
    NEEDS_HUMAN,
    check_patch,
    decide_fix,
    is_path_allowed,
    push_refspec,
    redact,
)

WF = ".github/workflows/ci.yml"
GOOD_WF = "name: CI\non: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n"


@pytest.mark.parametrize("branch", ["main", "master", "develop", "", "shipit/", "feature/x"])
def test_nfr1_push_guard_refuses_main(branch):
    with pytest.raises(GuardError):
        push_refspec(branch, "develop")


def test_nfr1_push_guard_allows_shipit_branch():
    assert push_refspec("shipit/add-ci-20261130-120000", "main") == \
        "HEAD:refs/heads/shipit/add-ci-20261130-120000"


def test_guards_patch_checks(tmp_path):
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / WF).write_text(GOOD_WF)
    (tmp_path / "requirements.txt").write_text("pytest\n")
    ok = check_patch(tmp_path, {"requirements.txt": "pytest\nPyYAML\n"})
    assert ok.ok and "requirements.txt" in ok.allowed
    assert is_path_allowed(WF) and not is_path_allowed("package-lock.json")
    assert not is_path_allowed(".env.local") and not is_path_allowed("../x.txt")

    bad_cases = {
        "continue": {WF: GOOD_WF + "      - run: x || true\n"},
        "target": {WF: GOOD_WF.replace("push", "pull_request_target")},
        "secret": {WF: GOOD_WF + "      - run: echo ${{ secrets.NEW_ONE }}\n"},
        "yaml": {WF: "a: [unclosed\n" + GOOD_WF},
        "files": {f"requirements{i}.txt": "x\n" for i in range(4)},
        "lines": {"requirements.txt": "".join(f"pkg{i}\n" for i in range(250))},
        "pkgjson": {"package.json": json.dumps({"name": "x", "version": "9"})},
    }
    (tmp_path / "package.json").write_text(json.dumps({"name": "x", "version": "1"}))
    for name, files in bad_cases.items():
        v = check_patch(tmp_path, files)
        assert v.rejected and v.allowed == {}, name


def test_us6_ac1_guard_rejects_app_code(tmp_path):
    v = check_patch(tmp_path, {"requirements.txt": "x\n", "src/app/main.py": "print(1)\n"})
    assert v.touches_app_code and v.allowed == {}
    assert decide_fix(v) == NEEDS_HUMAN
    assert decide_fix(check_patch(tmp_path, {"requirements.txt": "x\n"})) == APPLY
    assert decide_fix(check_patch(tmp_path, {"requirements.txt": "x\n"}), True) == NEEDS_HUMAN


def test_nfr2_redaction_planted_token():
    token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2"
    text = f"push https://x:{token}@github.com Authorization: Bearer abcdefgh12345 password=hunter2"
    out = redact(text)
    assert token not in out and "hunter2" not in out and "abcdefgh12345" not in out
    assert "***" in out


@pytest.mark.parametrize("branch", ["shipit/a b", "shipit/x;rm", "shipit/a..b", "shipit/x$(id)",
                                    "shipit/x\n", "shipit/x/"])
def test_nfr1_branch_whitelist_regex(branch):
    with pytest.raises(GuardError):
        push_refspec(branch, "main")


@pytest.mark.parametrize("path", [".github/workflows/sub/ci.yml", ".github/workflows/ci.txt",
                                  "Dockerfile", ".dockerignore", "eslint.config.ts"])
def test_fr17_allowlist_exact(path):
    assert not is_path_allowed(path)


@pytest.mark.parametrize("path", [".github/workflows/ci.yaml", "constraints-dev.txt", "setup.cfg",
                                  "tox.ini", ".ruff.toml", ".flake8", "mypy.ini", ".eslintrc.cjs",
                                  "eslint.config.mjs", "tsconfig.json", "jest.config.cjs",
                                  "next.config.mjs", ".node-version"])
def test_fr17_allowlist_design_entries(path):
    assert is_path_allowed(path)


def test_fr17_workflow_moved_or_swapped_risk_rejected(tmp_path):
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    old = ("name: CI\non: push\njobs:\n  a:\n    runs-on: x\n    steps:\n      - run: t || true\n"
           "  b:\n    runs-on: x\n    steps:\n      - run: u\n")
    (tmp_path / WF).write_text(old)
    swapped = old.replace("t || true", "t").replace("run: u", "run: u || true")
    assert check_patch(tmp_path, {WF: swapped}).rejected
    same = old.replace("run: u", "run: u2")
    assert check_patch(tmp_path, {WF: same}).ok


@pytest.mark.parametrize("snippet", [
    "  c:\n    uses: o/r/.github/workflows/x.yml@v1\n    secrets: inherit\n",
    "  c:\n    runs-on: x\n    env:\n      A: ${{ toJSON(secrets) }}\n    steps:\n      - run: x\n",
    "permissions: write-all\n", "permissions: read-all\n",
    "  c:\n    runs-on: x\n    continue-on-error: true\n    steps:\n      - run: x\n",
    "  c:\n    runs-on: x\n    permissions:\n      contents: write\n    steps:\n      - run: x\n",
])
def test_fr17_workflow_risky_constructs(tmp_path, snippet):
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / WF).write_text(GOOD_WF)
    new = snippet + GOOD_WF if snippet.startswith("permissions") else GOOD_WF + snippet
    assert check_patch(tmp_path, {WF: new}).rejected


def test_fr17_symlink_target_rejected(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text("x\n")
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "requirements.txt" or real(self))
    v = check_patch(tmp_path, {"requirements.txt": "y\n"})
    assert v.rejected and "symlink" in v.rejected[0][1]
