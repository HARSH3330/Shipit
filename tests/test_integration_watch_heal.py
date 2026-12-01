"""Watcher + heal end to end with fakes (FR-15..FR-19, NFR-4; US5, US6)."""
from __future__ import annotations

import contextlib
import json

import pytest

from shipit import watcher
from shipit.errors import GitHubError, ShipItError
from shipit.runner import FakeRunner
from test_watcher import (
    BRANCH,
    FakeClient,
    _ctx,
    _pushes,
    _reply,
    _run_json,
    _runner,
    fast_clock,  # noqa: F401  (autouse fixture)
)


def test_find_run_race_retries_until_run_appears():
    runner = FakeRunner({("gh", "run", "list"): [
        (0, "[]", ""),
        (0, "[" + _run_json(5, sha="other") + "]", ""),
        (0, "[" + _run_json(6, sha="abc", status="queued", conclusion=None) + "]", "")]})
    run = watcher.find_run(BRANCH, "abc", runner)
    assert run.run_id == 6 and len([c for c in runner.calls if c[:3] == ["gh", "run", "list"]]) == 3


def test_find_run_gh_error_raises_github_error():
    runner = FakeRunner({("gh", "run", "list"): (1, "", "HTTP 401 " + "ghp_" + "c" * 36)})
    with pytest.raises(GitHubError) as ei:
        watcher.find_run(BRANCH, "abc", runner)
    assert "ghp_" not in str(ei.value)


def test_wait_for_run_failure_reports_conclusion_and_jobs():
    runner = FakeRunner({("gh", "run", "view", "9"): [
        (0, _run_json(9, status="in_progress", conclusion=None), ""),
        (0, _run_json(9, conclusion="failure"), "")]})
    seen = []
    info = watcher.wait_for_run(9, runner, seen.append)
    assert info.conclusion == "failure" and info.jobs[0].conclusion == "failure"
    assert [s.status for s in seen] == ["in_progress", "completed"]


def test_wait_for_run_timeout_is_capped_at_15_minutes():
    runner = FakeRunner({("gh", "run", "view", "9"): (
        0, _run_json(9, status="in_progress", conclusion=None), "")})
    info = watcher.wait_for_run(9, runner, timeout_s=10**6)
    assert info.status == "in_progress"
    assert len(runner.calls) <= 15 * 60 // 5 + 2


def test_heal_green_on_attempt_one_pushes_only_to_branch(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    runner = _runner(tmp_path)
    client = FakeClient([_reply(content="fastapi\nPyYAML\n")])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert out.green and out.attempts == 1 and out.fixes[0].result == "green"
    pushes = _pushes(runner)
    assert len(pushes) == 1
    for p in pushes:
        assert p[-1] == f"HEAD:refs/heads/{BRANCH}" and "main" not in p[-1].split("/")[-1:]
    assert not [c for c in runner.calls if "--force" in c or "-f" in c]


def test_heal_red_three_times_gives_up_at_cap_with_comment(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    runner = _runner(tmp_path, final="failure")
    client = FakeClient([_reply(content=f"pkg{i}\n") for i in (1, 2, 3, 4)])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert not out.green and out.attempts == 3 and len(_pushes(runner)) == 3
    assert len(client.calls) == 3 and not out.needs_human
    assert [f.n for f in out.fixes] == [1, 2, 3]
    watcher.post_giveup_comment(7, out, runner, tmp_path / ".shipit")
    comment = [c for c in runner.calls if c[:3] == ["gh", "pr", "comment"]]
    assert len(comment) == 1 and comment[0][3] == "7"


def test_heal_uses_cheap_model_first_then_stronger(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    client = FakeClient([_reply(content=f"pkg{i}\n") for i in (1, 2)])
    watcher.heal(_ctx(tmp_path, max_attempts=2), _runner(tmp_path, final="failure"), client)
    from shipit import config
    assert [c.model for c in client.calls] == [config.FIX_MODEL_FIRST, config.FIX_MODEL_RETRY]
    assert client.calls[0].deny_tools and "shell" in client.calls[0].deny_tools


def test_heal_app_code_proposal_needs_human_no_push_no_write(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    runner = _runner(tmp_path)
    client = FakeClient([_reply(path="src/a.py", content="x = 2\n", category="test-failure",
                                touches_app_code=True, fixable=False,
                                suggested_app_change="change x")])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert out.needs_human and not out.green and out.attempts == 0
    assert _pushes(runner) == []
    assert not [c for c in runner.calls if "commit" in c]
    assert (tmp_path / "src" / "a.py").read_text() == "x = 1\n"


@pytest.mark.parametrize("path", [".env", "package-lock.json", "src/app.py"])
def test_heal_guard_rejects_disallowed_paths(tmp_path, path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    runner = _runner(tmp_path)
    client = FakeClient([_reply(path=path, content="x\n")])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert out.needs_human and _pushes(runner) == []
    assert not (tmp_path / path).exists()


def test_heal_never_pushes_when_branch_is_default(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    runner = _runner(tmp_path)
    runner.responses[("git", "-C", str(tmp_path), "branch", "--show-current")] = (
        0, "main\n", "")
    ctx = _ctx(tmp_path)
    ctx.branch = "main"
    client = FakeClient([_reply(content="fastapi\nPyYAML\n")])
    with contextlib.suppress(ShipItError):
        watcher.heal(ctx, runner, client)
    assert not [p for p in _pushes(runner) if p[-1].endswith("refs/heads/main")]
    assert (tmp_path / "requirements.txt").read_text() == "fastapi\n"


def test_heal_infra_flaky_reruns_then_gives_up_at_cap(tmp_path):
    runner = _runner(tmp_path)
    runner.responses[("gh", "run", "view", "1", "--json")] = [
        (0, _run_json(1, status="in_progress", conclusion=None), ""),
        (0, _run_json(1, conclusion="failure"), "")]
    flaky = ("=====BEGIN DIAGNOSIS=====\n" + json.dumps(
        {"category": "infra-flaky", "summary": "net", "fixable": False})
        + "\n=====END DIAGNOSIS=====")
    out = watcher.heal(_ctx(tmp_path), runner, FakeClient([flaky]))
    reruns = [c for c in runner.calls if c[:3] == ["gh", "run", "rerun"]]
    assert not out.green and out.attempts == len(reruns) <= 3 and _pushes(runner) == []


def test_heal_cancelled_run_is_not_fixable(tmp_path):
    runner = _runner(tmp_path)
    ctx = _ctx(tmp_path)
    ctx.run.conclusion = "cancelled"
    out = watcher.heal(ctx, runner, FakeClient([_reply()]))
    assert not out.green and out.attempts == 0 and _pushes(runner) == []


def test_heal_timeout_waiting_for_ci(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    runner = _runner(tmp_path)
    runner.responses[("gh", "run", "view", "2", "--json")] = (
        0, _run_json(2, status="in_progress", conclusion=None), "")
    out = watcher.heal(_ctx(tmp_path), runner,     FakeClient([_reply(content="fastapi\nPyYAML\n")]))
    assert not out.green and "timed out" in out.reason and len(_pushes(runner)) == 1
