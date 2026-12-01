"""Shipper tests (SPEC FR-11, FR-12, NFR-1; US1 AC3-4, US4 AC1)."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from shipit.errors import GitError, GitHubError, GuardError
from shipit.models import Profile, PRText, Spec
from shipit.runner import FakeRunner
from shipit.shipper import (
    COMMIT_SUBJECT_RE,
    branch_name,
    build_pr_body,
    commit_and_push_fix,
    commit_message,
    ship,
)
from test_generator import PY_PROFILE, PY_SPEC

PROFILE = Profile(**PY_PROFILE)
SPEC = Spec(**PY_SPEC)
PR = PRText(title="ci: add lint and test pipeline", summary="Adds CI.",
            commit_subject="ci: add lint and test pipeline")
URL = "https://github.com/me/demo/pull/7"
NOW = datetime(2026, 12, 1, 10, 30, 15, tzinfo=UTC)
BRANCH = "shipit/add-ci-20261201-103015"


def _repo(tmp_path: Path) -> tuple[Path, Path]:
    (tmp_path / ".git" / "info").mkdir(parents=True)
    wf = tmp_path / ".github" / "workflows" / "ci.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text("name: CI\n", encoding="utf-8")
    return tmp_path, wf


def _runner(repo: Path, *, prs: list | None = None, status: str = "?? .github/workflows/ci.yml\n",
            origin: str = "https://github.com/me/demo.git") -> FakeRunner:
    g = ("git", "-C", str(repo))
    return FakeRunner({
        (*g, "rev-parse", "--show-toplevel"): (0, str(repo), ""),
        (*g, "status"): (0, status, ""),
        (*g, "remote", "get-url"): (0, origin, ""),
        ("gh", "pr", "list"): (0, json.dumps(prs or []), ""),
        (*g, "rev-parse", "--verify"): (1, "", ""),
        (*g, "diff", "--cached", "--name-only"): (0, ".github/workflows/ci.yml\n", ""),
        (*g, "rev-parse", "HEAD"): (0, "abc123\n", ""),
        ("gh", "pr", "create"): (0, URL + "\n", ""),
    })


def test_branch_name_format():
    assert branch_name(NOW) == BRANCH


def test_commit_message_conventional_and_fallback():
    msg = commit_message(PR, PROFILE, SPEC)
    assert COMMIT_SUBJECT_RE.match(msg.splitlines()[0])
    assert "Co-authored-by: Copilot" in msg and "FR-11" in msg
    bad = commit_message(PRText(title="t", summary="s", commit_subject="Added CI!"), PROFILE, SPEC)
    assert bad.splitlines()[0] == "ci: add python CI pipeline"


def test_us3_ac3_graph_in_pr_body():
    body = build_pr_body(PROFILE, SPEC, PR, "flowchart LR\n  lint --> test", "tok line")
    assert "```mermaid" in body and "lint --> test" in body
    assert "| `lint` |" in body and "tok line" in body and "Review checklist" in body
    assert "None detected." in body


def test_nfr6_pr_body_has_time_to_pr_and_no_green_claim():
    body = build_pr_body(PROFILE, SPEC, PR, "flowchart LR\n  lint", "tok line", time_to_pr_s=12.4)
    assert "ShipIt time before push: 12s (preflight to PR body" in body
    assert "tok line" in body
    assert "time to green:" not in body.lower()


def test_us4_ac1_dry_run_no_git_writes(tmp_path):
    repo, wf = _repo(tmp_path)
    runner = FakeRunner()
    res = ship(repo, PROFILE, SPEC, PR, wf, "m", "t", runner, "main", dry_run=True, now=NOW)
    assert runner.calls == [] and res.pr_url == ""
    assert any("push -u origin HEAD:refs/heads/" + BRANCH in c for c in res.commands)


def test_us1_ac3_pr_created_not_main(tmp_path):
    repo, wf = _repo(tmp_path)
    runner = _runner(repo)
    res = ship(repo, PROFILE, SPEC, PR, wf, "m", "t", runner, "main", now=NOW)
    assert (res.pr_url, res.pr_number, res.branch, res.commit_sha) == (URL, 7, BRANCH, "abc123")
    push = next(c for c in runner.calls if "push" in c)
    assert push[-1] == f"HEAD:refs/heads/{BRANCH}" and "--force" not in push
    assert not any(c[-1] in ("main", "HEAD:refs/heads/main") for c in runner.calls if "push" in c)
    add = next(c for c in runner.calls if "add" in c)
    assert add[-2:] == ["--", ".github/workflows/ci.yml"]
    assert ".shipit/" in (repo / ".git" / "info" / "exclude").read_text()


def test_pr_body_time_counts_from_started_at(tmp_path, monkeypatch):
    repo, wf = _repo(tmp_path)
    monkeypatch.setattr("shipit.shipper.time.monotonic", lambda: 100.0)
    ship(repo, PROFILE, SPEC, PR, wf, "m", "t", _runner(repo), "main", now=NOW, started_at=58.0)
    body = (repo / ".shipit" / "pr-body.md").read_text(encoding="utf-8")
    assert "ShipIt time before push: 42s" in body


def test_us1_ac4_rerun_no_duplicate_pr(tmp_path):
    repo, wf = _repo(tmp_path)
    runner = _runner(repo, prs=[{"number": 5, "headRefName": "shipit/add-ci-old", "url": URL}])
    res = ship(repo, PROFILE, SPEC, PR, wf, "m", "t", runner, "main", now=NOW)
    assert res.existing and res.pr_number == 5
    assert not any(c[3:4] in (["switch"], ["commit"], ["push"]) or c[:3] == ["gh", "pr", "create"]
                   for c in runner.calls)


def test_dirty_tree_aborts(tmp_path):
    repo, wf = _repo(tmp_path)
    runner = _runner(repo, status="?? .github/workflows/ci.yml\n M app/main.py\n")
    with pytest.raises(GitError, match="other changes"):
        ship(repo, PROFILE, SPEC, PR, wf, "m", "t", runner, "main", now=NOW)


def test_non_github_origin_rejected(tmp_path):
    repo, wf = _repo(tmp_path)
    with pytest.raises(GitHubError):
        ship(repo, PROFILE, SPEC, PR, wf, "m", "t",
             _runner(repo, origin="https://gitlab.com/x/y.git"), "main", now=NOW)


def test_unexpected_staged_file_aborts_and_resets(tmp_path):
    repo, wf = _repo(tmp_path)
    runner = _runner(repo)
    runner.responses[("git", "-C", str(repo), "diff", "--cached", "--name-only")] = (
        0, ".github/workflows/ci.yml\nsecrets.txt\n", "")
    with pytest.raises(GuardError):
        ship(repo, PROFILE, SPEC, PR, wf, "m", "t", runner, "main", now=NOW)
    assert any("reset" in c for c in runner.calls)
    assert not any("push" in c for c in runner.calls)


def test_fix_push_refuses_default_branch(tmp_path):
    runner = FakeRunner()
    with pytest.raises(GuardError):
        commit_and_push_fix(tmp_path, "main", "main", ["requirements.txt"], "fix(ci): x y",
                            "b", runner)
    assert runner.calls == []


def test_fix_commit_requires_allowlisted_paths_and_branch(tmp_path):
    runner = FakeRunner()
    with pytest.raises(GuardError, match="allow-list"):
        commit_and_push_fix(tmp_path, BRANCH, "main", ["requirements.txt", "src/app.py"],
                            "fix(ci): x y", "b", runner)
    assert runner.calls == []
    runner = FakeRunner({("git", "-C", str(tmp_path), "branch", "--show-current"):
                         (0, "main\n", "")})
    with pytest.raises(GuardError, match="current branch"):
        commit_and_push_fix(tmp_path, BRANCH, "main", ["requirements.txt"], "fix(ci): x y",
                            "b", runner)
    assert not any(c[3] in ("add", "commit", "push") for c in runner.calls)
