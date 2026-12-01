"""Deploy logic tests (SPEC FR-30, FR-31, NFR-2, NFR-4; US9 AC4-AC9). Hermetic: no real gh/http."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from shipit import deploy
from shipit.errors import GitHubError
from shipit.runner import CmdResult, Runner

SHA = "abc1234def5678abc1234def5678abc1234def56"
TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"


class StrictRunner(Runner):
    """Exact-argv script; any unexpected command fails the test."""

    def __init__(self, script: dict[tuple[str, ...], object]) -> None:
        super().__init__(None)
        self.script = script
        self.calls: list[list[str]] = []

    def run(self, args, *, cwd=None, timeout=60, env_extra=None):  # type: ignore[override]
        argv = list(args)
        self.calls.append(argv)
        assert tuple(argv) in self.script, f"unexpected command: {argv}"
        out = self.script[tuple(argv)]
        if isinstance(out, list):
            out = out.pop(0) if len(out) > 1 else out[0]
        if not isinstance(out, str):
            out = json.dumps(out)
        return CmdResult(argv, 0, out, "", 0.0)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def _good_pr() -> dict:
    return {"mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "baseRefName": "main",
            "headRefName": "shipit/ci", "state": "OPEN"}


GREEN = [{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}]


def test_us9_ac5_each_failed_condition_blocks_merge():
    assert deploy.check_merge_conditions(_good_pr(), GREEN, True, False, "main") == []
    assert "no CI checks found" in deploy.check_merge_conditions(_good_pr(), [], True, False,
                                                                  "main")[0]
    assert "verified commit" in deploy.check_merge_conditions(
        {**_good_pr(), "headRefOid": "f" * 40}, GREEN, True, False, "main", SHA)[0]
    red = [{"name": "lint", "status": "COMPLETED", "conclusion": "FAILURE"}]
    pending = [{"name": "test", "status": "IN_PROGRESS", "conclusion": ""}]
    cases = [
        ((_good_pr(), red, True, False), "lint"),
        ((_good_pr(), pending, True, False), "test"),
        ((_good_pr(), GREEN, False, False), "guards"),
        ((_good_pr(), GREEN, True, True), "NEEDS_HUMAN"),
        (({**_good_pr(), "mergeable": "CONFLICTING"}, GREEN, True, False), "not mergeable"),
        (({**_good_pr(), "baseRefName": "dev"}, GREEN, True, False), "default branch"),
        (({**_good_pr(), "state": "MERGED"}, GREEN, True, False), "not open"),
    ]
    for args, word in cases:
        reasons = deploy.check_merge_conditions(*args, "main")
        assert len(reasons) == 1 and word in reasons[0], (word, reasons)


def test_us9_ac4_merge_squash_via_pr():
    runner = StrictRunner({
        ("gh", "pr", "merge", "7", "--squash", "--delete-branch", "--match-head-commit", "h1"): "",
        ("gh", "pr", "view", "7", "--json", "mergeCommit"): {"mergeCommit": {"oid": SHA}},
    })
    assert deploy.merge_pr(runner, Path("."), 7, "h1") == SHA
    assert runner.calls[0] == ["gh", "pr", "merge", "7", "--squash", "--delete-branch",
                               "--match-head-commit", "h1"]
    assert not any(c[:2] == ["git", "push"] for c in runner.calls)
    text = deploy.merged_comment_text("https://u.github.io/r/", SHA)
    assert "https://u.github.io/r/" in text and "abc1234" in text


def test_fetch_pr_info_repolls_unknown_mergeable():
    fields = ("mergeable,mergeStateStatus,baseRefName,headRefName,headRefOid,state,"
              "statusCheckRollup")
    runner = StrictRunner({("gh", "pr", "view", "7", "--json", fields): [
        {"mergeable": "UNKNOWN"}, {"mergeable": "UNKNOWN"}, {"mergeable": "MERGEABLE"}]})
    naps: list[float] = []
    assert deploy.fetch_pr_info(runner, Path("."), 7, sleep=naps.append)["mergeable"] == "MERGEABLE"
    assert naps == [3, 3]
    always = StrictRunner({("gh", "pr", "view", "7", "--json", fields): {"mergeable": "UNKNOWN"}})
    assert deploy.fetch_pr_info(always, Path("."), 7, sleep=naps.append)["mergeable"] == "UNKNOWN"
    assert len(always.calls) == 6


def _runs():
    return [
        {"databaseId": 1, "headSha": "other", "status": "completed", "conclusion": "success",
         "event": "push", "url": "u1", "createdAt": "2026-01-01T00:00:00Z"},
        {"databaseId": 2, "headSha": SHA, "status": "in_progress", "conclusion": "",
         "event": "push", "url": "u2", "createdAt": "2026-01-02T00:00:00Z"},
    ]


LIST = ("gh", "run", "list", "--branch", "main", "--event", "push", "--json",
        "databaseId,headSha,status,conclusion,event,url,workflowName,createdAt",
        "--limit", "20")


def test_us9_ac6_deploy_run_lookup():
    clock = Clock()
    runner = StrictRunner({
        LIST: [[], _runs()],
        ("gh", "run", "view", "2", "--json", "jobs"): {"jobs": [{"name": "build"},
                                                                 {"name": "deploy"}]},
    })
    run = deploy.find_deploy_run(runner, Path("."), SHA, sleep=clock.sleep, clock=clock)
    assert run.run_id == 2 and run.head_sha == SHA
    # no matching run: bounded by 120 s
    empty = StrictRunner({LIST: [[]]})
    clock = Clock()
    with pytest.raises(GitHubError):
        deploy.find_deploy_run(empty, Path("."), SHA, timeout_s=9999, sleep=clock.sleep,
                               clock=clock)
    assert clock.t <= 125


def test_us9_ac6_sha_verify_timeout():
    clock = Clock()
    urls: list[str] = []

    def stale(url, timeout):
        urls.append(url)
        return '<p id="commit-sha">0000000</p>'

    assert deploy.verify_live_sha("https://x.io/a/", SHA, fetch=stale, sleep=clock.sleep,
                                  clock=clock) is False
    assert clock.t <= 125 and all("?shipit=" in u for u in urls)

    clock = Clock()
    seen = iter(["<html>", "boom", '<span id="commit-sha">abc1234</span>'])

    def eventually(url, timeout):
        page = next(seen)
        if page == "boom":
            raise OSError("net")
        return page

    assert deploy.verify_live_sha("https://x.io/a/", SHA, fetch=eventually, sleep=clock.sleep,
                                  clock=clock) is True


def test_us9_ac6_live_block_format():
    out = deploy.format_live_block("https://harsh3330.github.io/demo-next-app/", "abc1234",
                                   42, 192)
    assert out == ("🚀 LIVE: https://harsh3330.github.io/demo-next-app/\n"
                   "   commit abc1234 · deploy 42s · total 3m 12s")


def test_us9_ac6_pages_url():
    base = {("gh", "repo", "view", "--json", "nameWithOwner"): {"nameWithOwner": "Harsh3330/Demo"}}
    ok = StrictRunner({**base, ("gh", "api", "repos/Harsh3330/Demo/pages"):
                       {"html_url": "https://custom.example/"}})
    assert deploy.get_pages_url(ok, Path(".")) == "https://custom.example/"
    miss = StrictRunner({**base, ("gh", "api", "repos/Harsh3330/Demo/pages"): ""})
    assert deploy.get_pages_url(miss, Path(".")) == "https://harsh3330.github.io/Demo/"


def test_us9_ac8_deploy_fail_exit3_excerpt():
    clock = Clock()
    view = ("gh", "run", "view", "2", "--json", "status,conclusion,jobs,url,headSha")
    runner = StrictRunner({
        view: [{"status": "in_progress", "jobs": []},
               {"status": "completed", "conclusion": "failure", "url": "u2", "jobs": []}],
        ("gh", "run", "view", "2", "--log-failed"):
            "\n".join(f"deploy\tDeploy to Pages\t2026-01-01T00:00:00Z line {i}"
                      for i in range(300))
            + f"\ndeploy\tDeploy to Pages\t2026-01-01T00:00:00Z token: {TOKEN}\n",
    })
    res = deploy.watch_deploy_run(runner, Path("."), 2, sleep=clock.sleep, clock=clock)
    assert res.conclusion == "failure" and res.duration_s == 5 and not res.timed_out
    excerpt = deploy.deploy_failure_excerpt(runner, Path("."), 2)
    assert TOKEN not in excerpt
    assert len(excerpt.splitlines()) <= deploy.EXCERPT_MAX_LINES + 1
    assert "line 299" in excerpt and "line 10\n" not in excerpt


def test_us9_ac8_watch_is_bounded():
    clock = Clock()
    runner = StrictRunner({("gh", "run", "view", "2", "--json",
                            "status,conclusion,jobs,url,headSha"):
                           {"status": "in_progress", "jobs": []}})
    res = deploy.watch_deploy_run(runner, Path("."), 2, timeout_s=10**6, sleep=clock.sleep,
                                  clock=clock)
    assert res.timed_out and res.conclusion is None and clock.t <= 15 * 60 + 5


def test_us9_ac9_latest_deploy_run():
    runner = StrictRunner({
        LIST: [_runs()],
        ("gh", "run", "view", "2", "--json", "jobs"): {"jobs": [{"name": "deploy"}]},
    })
    assert deploy.latest_deploy_run(runner, Path("."), "main").run_id == 2
    only_ci = StrictRunner({
        LIST: [_runs()],
        ("gh", "run", "view", "2", "--json", "jobs"): {"jobs": [{"name": "build"}]},
        ("gh", "run", "view", "1", "--json", "jobs"): {"jobs": [{"name": "build"}]},
    })
    with pytest.raises(GitHubError):
        deploy.latest_deploy_run(only_ci, Path("."), "main")
