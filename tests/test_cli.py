import json

import pytest

from shipit import cli
from shipit.errors import GitError, GitHubError
from shipit.models import HealOutcome, RunInfo, ShipResult
from shipit.runner import FakeRunner
from shipit.ui import UI

TREE = (0, "true\n", "")
REMOTE = (0, "https://github.com/me/r.git\n", "")
GH_OK = (0, "Logged in to github.com account me\n- Token scopes: 'repo', 'workflow'\n", "")
BRANCH_OUT = (0, "main\n", "")
TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
GIT_WRITES = {"add", "commit", "push", "switch", "checkout", "reset", "branch -c"}


def make_runner(extra=None):
    resp = {
        ("git", "rev-parse", "--is-inside-work-tree"): TREE,
        ("git", "remote", "get-url", "origin"): REMOTE,
        ("gh", "auth", "status"): GH_OK,
        ("gh", "repo", "view"): BRANCH_OUT,
        ("gh", "pr", "list"): (0, "[]", ""),
    }
    resp.update(extra or {})
    return FakeRunner(resp)


@pytest.fixture
def pyrepo(tmp_path):
    (tmp_path / ".git" / "info").mkdir(parents=True)
    (tmp_path / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    return tmp_path


def run_args(repo, *extra):
    return ["run", "--repo", str(repo), "--offline-agent", "--yes", *extra]


def outside_shipit(repo):
    return [p for p in repo.rglob("*") if p.is_file() and ".shipit" not in p.parts
            and ".git" not in p.parts and p.name not in ("requirements.txt", "test_a.py")]


@pytest.fixture
def pipeline(monkeypatch):
    """Replace ship/watch/heal with spies; each test tweaks the returned state."""
    st = {"heal_ctx": None, "giveup": [], "ship_calls": 0, "find_calls": 0,
          "conclusion": "failure", "outcome": HealOutcome(green=False, attempts=3)}

    def fake_ship(repo, profile, spec, pr, wf, *a, **k):
        st["ship_calls"] += 1
        return ShipResult(branch="shipit/add-ci-x", commit_sha="abc", pr_url="https://x/pull/7",
                          pr_number=7, base="main", workflow_file=str(wf))

    def fake_find(*a, **k):
        st["find_calls"] += 1
        return RunInfo(run_id=1)

    def fake_wait(run_id, *a, **k):
        return RunInfo(run_id=run_id, status="completed", conclusion=st["conclusion"])

    def fake_heal(ctx, *a, **k):
        st["heal_ctx"] = ctx
        return st["outcome"]

    monkeypatch.setattr(cli, "ship", fake_ship)
    monkeypatch.setattr(cli, "find_run", fake_find)
    monkeypatch.setattr(cli, "wait_for_run", fake_wait)
    monkeypatch.setattr(cli, "heal", fake_heal)
    monkeypatch.setattr(cli, "post_giveup_comment",
                        lambda n, outcome, *a, **k: st["giveup"].append((n, outcome)))
    return st


def test_detect_prints_profile(pyrepo, capsys):
    assert cli.main(["detect", "--repo", str(pyrepo)]) == 0
    assert json.loads(capsys.readouterr().out)["stack"] == "python"


def test_detect_unsupported_exit4(tmp_path):
    assert cli.main(["detect", "--repo", str(tmp_path)]) == 4


def test_dry_run_only_readonly_git_and_no_gh(pyrepo):
    runner = make_runner()
    assert cli.main(["run", "--repo", str(pyrepo), "--dry-run", "--offline-agent"], runner) == 0
    for name in ("ci.generated.yml", "pipeline.md", "logs/shipit.log"):
        assert (pyrepo / ".shipit" / name).exists()
    assert outside_shipit(pyrepo) == []
    assert not any(c[0] == "gh" for c in runner.calls)
    assert not any(c[0] == "git" and c[1] in GIT_WRITES for c in runner.calls)


def test_bare_invocation_defaults_to_run(pyrepo, monkeypatch):
    monkeypatch.setattr("sys.argv", ["shipit", "--repo", str(pyrepo), "--dry-run",
                                     "--offline-agent"])
    assert cli.main(None, make_runner()) == 0
    assert (pyrepo / ".shipit" / "ci.generated.yml").exists()


def test_no_tty_without_yes_exit2_nothing_changed(pyrepo):
    code = cli.main(["run", "--repo", str(pyrepo), "--offline-agent"], make_runner())
    assert code == 2
    assert not (pyrepo / ".github").exists()
    assert not (pyrepo / ".shipit" / "ci.generated.yml").exists()


def test_decline_exit130(pyrepo, monkeypatch):
    class TtyUI(UI):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.tty = True

        def confirm(self, question, default=True):
            return False

    monkeypatch.setattr(cli, "UI", TtyUI)
    runner = make_runner()
    assert cli.main(["run", "--repo", str(pyrepo), "--offline-agent"], runner) == 130
    assert not (pyrepo / ".github").exists()
    assert not any(c[0] == "git" and c[1] in GIT_WRITES for c in runner.calls)


def test_preflight_failure_exit2(pyrepo):
    runner = make_runner({("actionlint",): (127, "", "missing")})
    assert cli.main(run_args(pyrepo), runner) == 2
    assert not (pyrepo / ".shipit" / "ci.generated.yml").exists()


def test_doctor_reports_failure_exit2(tmp_path):
    runner = make_runner({("actionlint",): (127, "", "missing")})
    assert cli.main(["doctor", "--repo", str(tmp_path)], runner) == 2


def test_existing_pr_early_return_writes_nothing(pyrepo, pipeline, capsys):
    pr = [{"number": 5, "headRefName": "shipit/add-ci-old", "url": "https://x/pull/5"}]
    runner = make_runner({("gh", "pr", "list"): (0, json.dumps(pr), "")})
    assert cli.main(run_args(pyrepo), runner) == 0
    assert pipeline["ship_calls"] == 0
    assert not (pyrepo / ".github").exists()
    assert "https://x/pull/5" in capsys.readouterr().out
    assert not any(c[0] == "git" and c[1] in GIT_WRITES for c in runner.calls)


def test_ship_error_removes_stray_workflow(pyrepo, monkeypatch, capsys):
    def boom(*a, **k):
        raise GitError(f"push failed token={TOKEN}")

    monkeypatch.setattr(cli, "ship", boom)
    runner = make_runner({("git", "status", "--porcelain", "--"):
                          (0, "?? .github/workflows/ci.yml\n", "")})
    assert cli.main(run_args(pyrepo), runner) == 1
    assert not (pyrepo / ".github" / "workflows" / "ci.yml").exists()
    assert TOKEN not in capsys.readouterr().out


def test_no_watch_returns_0_without_watching(pyrepo, pipeline, capsys):
    assert cli.main(run_args(pyrepo, "--no-watch"), make_runner()) == 0
    assert pipeline["find_calls"] == 0
    assert "PR #7" in capsys.readouterr().out


def test_green_run_exit0_summary_line(pyrepo, pipeline, capsys):
    pipeline["conclusion"] = "success"
    assert cli.main(run_args(pyrepo), make_runner()) == 0
    out = capsys.readouterr().out
    assert pipeline["heal_ctx"] is None
    assert "time to green" in out and "main untouched" in out and "auto-fixes 0" in out


@pytest.mark.parametrize(("flags", "cap"), [([], 3), (["--max-heal", "9"], 3),
                                            (["--max-heal", "2"], 2), (["--no-heal"], 0)])
def test_red_run_heal_cap_and_giveup_exit3(pyrepo, pipeline, flags, cap):
    assert cli.main(run_args(pyrepo, *flags), make_runner()) == 3
    assert pipeline["heal_ctx"].max_attempts == cap
    assert len(pipeline["giveup"]) == 1 and pipeline["giveup"][0][0] == 7


def test_watch_error_posts_giveup_exit3(pyrepo, pipeline, monkeypatch):
    def raise_gh(*a, **k):
        raise GitHubError("gh run list failed")

    monkeypatch.setattr(cli, "find_run", raise_gh)
    assert cli.main(run_args(pyrepo), make_runner()) == 3
    assert len(pipeline["giveup"]) == 1
    assert "gh run list failed" in pipeline["giveup"][0][1].reason


def test_unexpected_exception_masked_exit1(pyrepo, monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError(f"oops token={TOKEN}")

    monkeypatch.setattr(cli, "detect", boom)
    assert cli.main(run_args(pyrepo), make_runner()) == 1
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err
    assert "Traceback" not in captured.out
    log = (pyrepo / ".shipit" / "logs" / "shipit.log").read_text(encoding="utf-8")
    assert TOKEN not in log


def test_verbose_prints_traceback(pyrepo, monkeypatch, capsys):
    monkeypatch.setattr(cli, "detect", lambda *a, **k: 1 / 0)
    assert cli.main(run_args(pyrepo, "--verbose"), make_runner()) == 1
    assert "ZeroDivisionError" in capsys.readouterr().out


def test_dry_run_prints_real_workflow_path_and_not_measured(pyrepo, capsys):
    assert cli.main(["run", "--repo", str(pyrepo), "--dry-run", "--offline-agent"],
                    make_runner()) == 0
    out = capsys.readouterr().out
    assert "git add -- .github/workflows/ci.yml" in out
    assert "ci.generated.yml" not in out.split("commands that would run")[1]
    assert "time to green not measured" in out and "elapsed" in out
    assert not (pyrepo / ".github").exists()
    assert json.loads((pyrepo / ".shipit" / "state.json").read_text("utf-8"))["status"] == "dry-run"


def test_no_watch_does_not_claim_time_to_green(pyrepo, pipeline, capsys):
    assert cli.main(run_args(pyrepo, "--no-watch"), make_runner()) == 0
    out = capsys.readouterr().out
    assert "time to green not measured" in out
    assert "time to green 0" not in out


def test_green_run_state_has_timings_and_pr(pyrepo, pipeline):
    pipeline["conclusion"] = "success"
    assert cli.main(run_args(pyrepo), make_runner()) == 0
    st = json.loads((pyrepo / ".shipit" / "state.json").read_text("utf-8"))
    assert st["status"] == "green" and st["stage"] == "done"
    assert st["pr_url"] == "https://x/pull/7" and st["run_id"] == 1
    assert st["timings"]["time_to_green_s"] is not None
    assert st["tokens"]


def test_failed_run_state_records_give_up(pyrepo, pipeline):
    assert cli.main(run_args(pyrepo), make_runner()) == 3
    st = json.loads((pyrepo / ".shipit" / "state.json").read_text("utf-8"))
    assert st["status"] == "failed" and st["heal_attempts"] == 3
    assert st["timings"]["give_up_s"] is not None


def _branch_runner(extra=None):
    return make_runner({("git", "branch", "--show-current"): [(0, "develop\n", ""),
                                                              (0, "shipit/add-ci-x\n", "")],
                        **(extra or {})})


def test_original_branch_restored_after_run(pyrepo, pipeline):
    runner = _branch_runner()
    assert cli.main(run_args(pyrepo, "--no-watch"), runner) == 0
    assert ["git", "switch", "develop"] in runner.calls


def test_original_branch_restored_after_push_failure(pyrepo, monkeypatch):
    def boom(*a, **k):
        raise GitError("push failed")

    monkeypatch.setattr(cli, "ship", boom)
    runner = _branch_runner()
    assert cli.main(run_args(pyrepo), runner) == 1
    assert ["git", "switch", "develop"] in runner.calls
    assert not any(c[:2] == ["git", "checkout"] or "-f" in c or "--discard-changes" in c
                   for c in runner.calls)


def test_detached_head_restored_by_sha(pyrepo, pipeline):
    runner = make_runner({("git", "branch", "--show-current"): [(0, "\n", ""),
                                                                (0, "shipit/add-ci-x\n", "")],
                          ("git", "rev-parse", "HEAD"): (0, "deadbeef\n", "")})
    assert cli.main(run_args(pyrepo, "--no-watch"), runner) == 0
    assert ["git", "switch", "--detach", "deadbeef"] in runner.calls


def test_restore_branch_survives_timeout(tmp_path):
    import subprocess

    class Boom:
        def run(self, *a, **k):
            raise subprocess.TimeoutExpired("git", 30)

    ui = UI(no_color=True)
    cli._restore_branch(tmp_path, "develop", Boom(), ui)  # must not raise UnboundLocalError


def test_ship_gets_run_start_time(pyrepo, pipeline, monkeypatch):
    seen = {}
    real = cli.ship

    def spy(*a, **k):
        seen.update(k)
        return real(*a, **k)

    monkeypatch.setattr(cli, "ship", spy)
    assert cli.main(run_args(pyrepo, "--no-watch"), make_runner()) == 0
    assert isinstance(seen.get("started_at"), float)


def test_no_restore_when_already_on_original(pyrepo, pipeline):
    runner = make_runner({("git", "branch", "--show-current"): (0, "main\n", "")})
    assert cli.main(run_args(pyrepo, "--no-watch"), runner) == 0
    assert not any(c[:2] == ["git", "switch"] for c in runner.calls)


def test_existing_pr_spends_no_tokens(pyrepo, pipeline, monkeypatch):
    def fail(*a, **k):
        raise AssertionError("detect/plan must not run")

    monkeypatch.setattr(cli, "detect", fail)
    monkeypatch.setattr(cli, "plan", fail)
    pr = [{"number": 5, "headRefName": "shipit/add-ci-old", "url": "https://x/pull/5"}]
    runner = make_runner({("gh", "pr", "list"): (0, json.dumps(pr), "")})
    assert cli.main(run_args(pyrepo), runner) == 0
    assert not (pyrepo / ".shipit" / "project-profile.json").exists()


def test_watch_error_comment_carries_run_url(pyrepo, pipeline, monkeypatch):
    monkeypatch.setattr(cli, "find_run", lambda *a, **k: RunInfo(run_id=1, url="https://x/runs/1"))

    def raise_gh(*a, **k):
        raise GitHubError("poll failed")

    monkeypatch.setattr(cli, "wait_for_run", raise_gh)
    assert cli.main(run_args(pyrepo), make_runner()) == 3
    assert pipeline["giveup"][0][1].run_url == "https://x/runs/1"
