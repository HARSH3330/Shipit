"""Watcher and heal tests (SPEC FR-15..FR-19, FR-22, NFR-4; US5, US6)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from shipit import watcher
from shipit.errors import GitHubError
from shipit.models import HealContext, Profile, RunInfo
from shipit.runner import FakeRunner
from shipit.tokens import UsageRecord
from test_generator import PY_PROFILE

PROFILE = Profile(**PY_PROFILE)
BRANCH = "shipit/add-ci-20261201-103015"
LOG = "build\tTest\t2026-12-01T10:00:00.0000000Z ModuleNotFoundError: No module named 'yaml'\n"


@pytest.fixture(autouse=True)
def fast_clock(monkeypatch):
    t = {"now": 0.0}
    monkeypatch.setattr(watcher, "_sleep", lambda s: t.__setitem__("now", t["now"] + s))
    monkeypatch.setattr(watcher, "_now", lambda: t["now"])


def _run_json(run_id, sha="abc", status="completed", conclusion="success"):
    return json.dumps({"databaseId": run_id, "headSha": sha, "status": status,
                       "conclusion": conclusion, "url": f"https://x/runs/{run_id}",
                       "jobs": [{"name": "test", "status": status, "conclusion": conclusion}]})


def _runner(repo, *, final="success", log=LOG):
    g = ("git", "-C", str(repo))
    return FakeRunner({
        ("gh", "run", "view", "1", "--log-failed"): (0, log, ""),
        ("gh", "run", "list"): (0, "[" + _run_json(2) + "]", ""),
        ("gh", "run", "view", "2", "--json"): (0, _run_json(2, conclusion=final), ""),
        ("gh", "pr", "comment"): (0, "", ""),
        (*g, "diff", "--cached", "--name-only"): (0, "requirements.txt\n", ""),
        (*g, "rev-parse", "HEAD"): (0, "abc\n", ""),
        (*g, "branch", "--show-current"): (0, BRANCH + "\n", ""),
    })


def _ctx(repo, max_attempts=3):
    red = RunInfo(run_id=1, head_sha="old", status="completed", conclusion="failure",
                  url="https://x/runs/1")
    return HealContext(repo=repo, branch=BRANCH, default_branch="main", pr_number=7,
                       profile=PROFILE, run=red, max_attempts=max_attempts,
                       artifacts=repo / ".shipit")


def _pushes(runner):
    return [c for c in runner.calls if c[:4] == ["git", "-C", c[2], "push"]
            or (len(c) > 4 and c[3] == "push")]


class FakeClient:
    def __init__(self, texts):
        self.texts, self.calls = list(texts), []

    def run(self, call):
        self.calls.append(call)
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        return SimpleNamespace(text=text, usage=UsageRecord(label=call.label, model="m"))


def _reply(path="requirements.txt", content="pkg\n", **diag):
    d = {"category": "missing-dependency", "summary": "s", "root_cause": "r", "fixable": True,
         "touches_app_code": False, "suggested_app_change": None, "confidence": "high",
         "commit_subject": "fix(ci): add a dependency"} | diag
    return (f"=====BEGIN DIAGNOSIS=====\n{json.dumps(d)}\n=====END DIAGNOSIS=====\n"
            f"=====BEGIN FILE path={path}=====\n{content}\n=====END FILE=====")


def test_watcher_find_run_timeout():
    runner = FakeRunner({("gh", "run", "list"): (0, "[]", "")})
    with pytest.raises(GitHubError, match="no workflow run"):
        watcher.find_run(BRANCH, "abc", runner)


def test_watcher_find_run_and_green():
    runner = FakeRunner({("gh", "run", "list"): (0, "[" + _run_json(9, "abc") + "]", ""),
                         ("gh", "run", "view", "9"): [
                             (0, _run_json(9, status="in_progress", conclusion=None), ""),
                             (0, _run_json(9), "")]})
    run = watcher.find_run(BRANCH, "abc", runner)
    seen = []
    final = watcher.wait_for_run(run.run_id, runner, seen.append)
    assert final.conclusion == "success" and len(seen) == 2


def test_watcher_run_watch_is_bounded():
    runner = FakeRunner({("gh", "run", "view", "9"): (0, _run_json(9, status="queued",
                                                                    conclusion=None), "")})
    assert watcher.wait_for_run(9, runner, timeout_s=30).status == "queued"


def test_fetch_failure_log_truncates_and_redacts():
    lines = "".join(f"job\tstep\t2026-12-01T10:00:00.0Z line {i}\n" for i in range(400))
    token = "ghp_" + "a" * 36
    runner = FakeRunner({("gh", "run", "view", "1", "--log-failed"): (
        0, lines + f"job\tstep\t2026-12-01T10:00:00.0Z token {token}\n", "")})
    out = watcher.fetch_failure_log(1, runner, max_lines_per_job=150)
    assert "line 399" in out and "line 100" not in out and token not in out


def test_us5_ac1_heal_in_one_attempt(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    runner = _runner(tmp_path)
    out = watcher.heal(_ctx(tmp_path), runner, None)
    assert out.green and out.attempts == 1 and out.fixes[0].files == ["requirements.txt"]
    assert (tmp_path / "requirements.txt").read_text() == "fastapi\nPyYAML\n"
    push = _pushes(runner)
    assert len(push) == 1 and push[0][-1] == f"HEAD:refs/heads/{BRANCH}"


def test_us5_ac2_cap_three_then_comment(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    runner = _runner(tmp_path, final="failure")
    client = FakeClient([_reply(content=f"pkg{i}\n") for i in range(1, 4)])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert not out.green and out.attempts == 3 and len(_pushes(runner)) == 3
    assert "cap of 3" in out.reason
    text = watcher.post_giveup_comment(7, out, runner, tmp_path / ".shipit")
    assert "3 attempt(s)" in text and "Nothing was pushed to `main`" in text
    comments = [c for c in runner.calls if c[:3] == ["gh", "pr", "comment"]]
    assert len(comments) == 1


def test_nfr4_loops_bounded(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    runner = _runner(tmp_path, final="failure")
    client = FakeClient([_reply(content="pkg\n")])
    out = watcher.heal(_ctx(tmp_path, max_attempts=99), runner, client)
    assert out.attempts == 3 and len(_pushes(runner)) == 3


def test_us5_ac3_no_heal(tmp_path):
    runner = _runner(tmp_path)
    out = watcher.heal(_ctx(tmp_path, max_attempts=0), runner, None)
    assert not out.green and out.attempts == 0 and _pushes(runner) == []
    assert "no-heal" in out.reason


def test_us6_ac1_no_changes_applied(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text("x = 1\n", encoding="utf-8")
    runner = _runner(tmp_path)
    client = FakeClient([_reply(path="app/main.py", content="x = 2\n", touches_app_code=True,
                                suggested_app_change="fix the import in app/main.py")])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert out.needs_human and not out.green and _pushes(runner) == []
    assert (tmp_path / "app" / "main.py").read_text() == "x = 1\n"


def test_us6_ac2_needs_human_comment(tmp_path):
    runner = _runner(tmp_path)
    client = FakeClient([_reply(path="app/main.py", touches_app_code=True,
                                suggested_app_change="fix the import")])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    text = watcher.post_giveup_comment(7, out, runner, tmp_path / ".shipit")
    assert "application code change suggested" in text and "fix the import" in text


def test_malformed_ai_output_falls_back_to_rules(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    client = FakeClient(["no contract here"])
    out = watcher.heal(_ctx(tmp_path), _runner(tmp_path), client)
    assert out.green and len(client.calls) == 2  # one retry, then rules (FR-22)


def test_infra_flaky_rerun_that_never_starts_gives_up(tmp_path):
    runner = _runner(tmp_path)
    runner.responses[("gh", "run", "view", "1", "--json")] = (0, _run_json(1), "")
    client = FakeClient(["=====BEGIN DIAGNOSIS=====\n" + json.dumps(
        {"category": "infra-flaky", "summary": "net", "fixable": False})
        + "\n=====END DIAGNOSIS====="])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert not out.green and "did not start" in out.reason


def test_infra_flaky_reruns_without_push(tmp_path):
    runner = _runner(tmp_path)
    runner.responses[("gh", "run", "view", "1", "--json")] = [
        (0, _run_json(1, status="in_progress", conclusion=None), ""),
        (0, _run_json(1), "")]
    client = FakeClient(["=====BEGIN DIAGNOSIS=====\n" + json.dumps(
        {"category": "infra-flaky", "summary": "net", "fixable": False})
        + "\n=====END DIAGNOSIS====="])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert out.green and out.fixes[0].result == "green" and _pushes(runner) == []
    assert any(c[:3] == ["gh", "run", "rerun"] for c in runner.calls)


def test_apply_reverts_on_partial_write_failure(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text("old\n", encoding="utf-8")
    real = Path.write_bytes

    def flaky(self, data):
        if self.name == "tox.ini":
            raise OSError("disk full")
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", flaky)
    with pytest.raises(OSError):
        watcher._apply(tmp_path, {"requirements.txt": "new\n", "tox.ini": "[x]\n"})
    monkeypatch.undo()
    assert (tmp_path / "requirements.txt").read_text() == "old\n"
    assert not (tmp_path / "tox.ini").exists()


def test_apply_revert_preserves_crlf_and_non_utf8_bytes(tmp_path):
    crlf = b"a\r\nb\r\n"
    latin = b"caf\xe9\r\n"
    (tmp_path / "requirements.txt").write_bytes(crlf)
    (tmp_path / "tox.ini").write_bytes(latin)
    originals = watcher._apply(tmp_path, {"requirements.txt": "x\ny\n", "tox.ini": "[x]\n"})
    assert (tmp_path / "requirements.txt").read_bytes() == b"x\r\ny\r\n"
    watcher._revert(tmp_path, originals)
    assert (tmp_path / "requirements.txt").read_bytes() == crlf
    assert (tmp_path / "tox.ini").read_bytes() == latin


def test_apply_reverts_on_non_oserror(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_bytes(b"old\r\n")
    real = Path.mkdir

    def boom(self, *a, **k):
        if self.name == "sub":
            raise ValueError("bad")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "mkdir", boom)
    with pytest.raises(ValueError):
        watcher._apply(tmp_path, {"requirements.txt": "new\n", "sub/x.txt": "z\n"})
    monkeypatch.undo()
    assert (tmp_path / "requirements.txt").read_bytes() == b"old\r\n"


def test_heal_rejects_symlink_target(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text("keep\n", encoding="utf-8")
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "requirements.txt" or real(self))
    out = watcher.heal(_ctx(tmp_path), _runner(tmp_path), None)
    assert not out.green and (tmp_path / "requirements.txt").read_text() == "keep\n"


def _infra_runner(tmp_path, annotations):
    runner = _runner(tmp_path)
    jobs = {"jobs": [{"name": "test", "status": "completed", "conclusion": "failure",
                      "databaseId": 55}]}
    runner.responses[("gh", "run", "view", "1", "--log-failed")] = (1, "", "log not found: 55")
    runner.responses[("gh", "run", "view", "1", "--json")] = (0, json.dumps(jobs), "")
    runner.responses[("gh", "api")] = (0, json.dumps(annotations), "")
    return runner


def test_infra_failure_without_log_uses_annotations_no_heal(tmp_path):
    token = "ghp_" + "b" * 36
    msg = f"GitHub Actions hosted runners are disabled for this repository. {token}"
    runner = _infra_runner(tmp_path, [{"message": msg, "annotation_level": "failure"}])
    client = FakeClient([_reply()])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert not out.green and out.needs_human and out.attempts == 0
    assert client.calls == [] and _pushes(runner) == []
    assert "hosted runners are disabled" in out.infra_cause and token not in out.infra_cause
    api = [c for c in runner.calls if c[:2] == ["gh", "api"]]
    assert api == [["gh", "api", "repos/{owner}/{repo}/check-runs/55/annotations"]]
    text = watcher.post_giveup_comment(7, out, runner, tmp_path / ".shipit")
    assert "hosted runners are disabled" in text and "infrastructure" in text
    assert "https://x/runs/1" in text and "n/a" not in text and token not in text


def test_log_fetch_failure_after_fix_is_not_called_infra(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    runner = _runner(tmp_path, final="failure")
    runner.responses[("gh", "run", "view", "2", "--log-failed")] = (1, "", "log not found: 9")
    out = watcher.heal(_ctx(tmp_path), runner, FakeClient([_reply()]))
    assert out.attempts == 1 and out.needs_human and not out.infra_cause
    assert "no heal attempted" not in out.reason and "after 1 fix attempt" in out.reason
    assert not [c for c in runner.calls if c[:2] == ["gh", "api"]]
    fetches = [c for c in runner.calls if c[:5] == ["gh", "run", "view", "2", "--log-failed"]]
    assert len(fetches) == 2


def test_transient_log_error_first_run_retries_then_gives_up(tmp_path):
    runner = _runner(tmp_path)
    runner.responses[("gh", "run", "view", "1", "--log-failed")] = (1, "", "HTTP 502")
    client = FakeClient([_reply()])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert out.needs_human and not out.infra_cause and client.calls == []
    assert "could not fetch the failure log" in out.reason
    assert len([c for c in runner.calls if c[:5] == ["gh", "run", "view", "1", "--log-failed"]]) == 2


def test_giveup_comment_neutralises_backticks_and_mentions(tmp_path):
    out = watcher.HealOutcome(green=False, attempts=0, fixes=[], last_diagnosis=None,
                              run_url="https://x/runs/1", needs_human=True, reason="r",
                              log_excerpt="a\n```\n@octocat hi\n```` x", infra_cause="`c` @team/x\n> y")
    text = watcher.post_giveup_comment(7, out, FakeRunner(), tmp_path / ".shipit")
    body = text.split("````\n", 1)[1].split("\n````", 1)[0]
    assert "```" not in body and "@octocat" not in text and "@team" not in text
    assert "> " in text and "`c`" not in text


def test_no_log_and_no_annotations_still_needs_human_without_fixer(tmp_path):
    runner = _infra_runner(tmp_path, [])
    client = FakeClient([_reply()])
    out = watcher.heal(_ctx(tmp_path), runner, client)
    assert out.needs_human and not out.infra_cause and client.calls == []
    assert "no job log" in out.reason
