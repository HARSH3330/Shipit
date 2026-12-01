"""CLI wiring for --deploy / --auto-merge / deploy-status (SPEC FR-29..31, NFR-1; US9 AC2-AC9)."""
import json

import pytest

from shipit import cli, deploy
from shipit.models import RunInfo, ShipResult
from shipit.runner import FakeRunner
from shipit.ui import UI

SHA = "abc1234def5678abc1234def5678abc1234def56"
PR_FIELDS = ("mergeable,mergeStateStatus,baseRefName,headRefName,headRefOid,state,"
             "statusCheckRollup")
GOOD_PR = {"mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "baseRefName": "main",
           "headRefName": "shipit/add-ci-x", "headRefOid": "c0ffee", "state": "OPEN",
           "statusCheckRollup": [{"name": "test", "status": "COMPLETED",
                                  "conclusion": "SUCCESS"}]}
ALLOWED_GH = [("gh", "auth", "status"), ("gh", "repo", "view"), ("gh", "pr", "list"),
              ("gh", "pr", "view"), ("gh", "pr", "merge"), ("gh", "pr", "comment"),
              ("gh", "run", "list"), ("gh", "run", "view")]


class StrictRunner(FakeRunner):
    """Scripted runner that fails on pushes and on any gh command outside the allow-list."""

    def run(self, args, **kw):  # type: ignore[override]
        argv = list(args)
        assert argv[:2] != ["git", "push"], f"unexpected push: {argv}"
        if argv[0] == "gh":
            assert any(argv[:len(a)] == list(a) for a in ALLOWED_GH), f"unexpected: {argv}"
        return super().run(args, **kw)

    def merges(self):
        return [c for c in self.calls if c[:3] == ["gh", "pr", "merge"]]


def make_runner(pr=GOOD_PR, deploy_conclusion="success", extra=None):
    resp = {
        ("git", "rev-parse", "--is-inside-work-tree"): (0, "true\n", ""),
        ("git", "remote", "get-url", "origin"): (0, "https://github.com/Me/site.git\n", ""),
        ("gh", "auth", "status"): (0, "Logged in\n- Token scopes: 'repo', 'workflow'\n", ""),
        ("gh", "repo", "view"): (0, "main\n", ""),
        ("gh", "pr", "list"): (0, "[]", ""),
        ("gh", "pr", "view", "7", "--json", PR_FIELDS): (0, json.dumps(pr), ""),
        ("gh", "pr", "view", "7", "--json", "mergeCommit"):
            (0, json.dumps({"mergeCommit": {"oid": SHA}}), ""),
        ("gh", "run", "list"): (0, json.dumps([{"databaseId": 77, "headSha": SHA,
                                                "createdAt": "2026-01-01T00:00:00Z"}]), ""),
        ("gh", "run", "view", "77", "--json", "jobs"): (0, json.dumps({"jobs": [{"name": "deploy"}]}), ""),
        ("gh", "run", "view", "77", "--json", "status,conclusion,jobs,url,headSha"):
            (0, json.dumps({"status": "completed", "conclusion": deploy_conclusion,
                            "headSha": SHA, "url": "https://x/runs/77"}), ""),
        ("gh", "run", "view", "77", "--log-failed"):
            (0, "deploy\tUpload\t2026-01-01T00:00:00.0Z boom happened\n", ""),
    }
    resp.update(extra or {})
    return StrictRunner(resp)


@pytest.fixture
def pyrepo(tmp_path):
    (tmp_path / ".git" / "info").mkdir(parents=True)
    (tmp_path / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def nextrepo(tmp_path):
    (tmp_path / ".git" / "info").mkdir(parents=True)
    pkg = {"name": "site", "scripts": {"build": "next build", "lint": "next lint",
                                       "test": "jest"},
           "dependencies": {"next": "15.0.0", "react": "19.0.0"}}
    (tmp_path / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
    (tmp_path / "package-lock.json").write_text("{}", encoding="utf-8")
    return tmp_path


def args_for(repo, *extra):
    return ["run", "--repo", str(repo), "--offline-agent", "--yes", *extra]


@pytest.fixture
def pipeline(monkeypatch):
    st = {"ship_kwargs": None, "heal_calls": 0, "comments": [], "live_ok": True}

    def fake_ship(repo, profile, spec, pr, wf, *a, **k):
        st["ship_kwargs"] = k
        return ShipResult(branch="shipit/add-ci-x", commit_sha="c0ffee", pr_url="https://x/pull/7",
                          pr_number=7, base="main", workflow_file=str(wf))

    def fake_heal(*a, **k):
        st["heal_calls"] += 1
        raise AssertionError("deploy failures must not be healed")

    monkeypatch.setattr(cli, "ship", fake_ship)
    monkeypatch.setattr(cli, "find_run", lambda *a, **k: RunInfo(run_id=1))
    monkeypatch.setattr(cli, "wait_for_run", lambda rid, *a, **k: RunInfo(
        run_id=rid, status="completed", conclusion="success"))
    monkeypatch.setattr(cli, "heal", fake_heal)
    monkeypatch.setattr(deploy, "verify_live_sha", lambda *a, **k: st["live_ok"])
    return st


def test_us9_ac3_auto_merge_requires_deploy(pyrepo, capsys):
    runner = make_runner()
    assert cli.main(args_for(pyrepo, "--auto-merge"), runner) == 2
    assert "--deploy" in capsys.readouterr().out
    assert runner.calls == []
    assert not (pyrepo / ".shipit").exists()


def test_us9_ac2_python_deploy_prints_message_and_ci_only(pyrepo, pipeline, capsys):
    assert cli.main(args_for(pyrepo, "--deploy", "--no-watch"), make_runner()) == 0
    out = capsys.readouterr().out
    assert "CD not supported for this stack yet, running CI only" in out
    assert pipeline["ship_kwargs"].get("deploy") is None
    assert "deploy:" not in (pyrepo / ".shipit" / "ci.generated.yml").read_text("utf-8")


def test_deploy_flag_reaches_plan_workflow_and_pr_body(nextrepo, pipeline):
    assert cli.main(args_for(nextrepo, "--deploy", "--no-watch"), make_runner()) == 0
    assert pipeline["ship_kwargs"]["deploy"] is True
    assert pipeline["ship_kwargs"]["pages_url"] == "https://me.github.io/site/"
    assert "deploy:" in (nextrepo / ".shipit" / "ci.generated.yml").read_text("utf-8")


def test_us9_ac4_merge_only_when_conditions_ok(nextrepo, pipeline):
    runner = make_runner()
    assert cli.main(args_for(nextrepo, "--deploy", "--auto-merge"), runner) == 0
    assert runner.merges() == [["gh", "pr", "merge", "7", "--squash", "--delete-branch",
                                "--match-head-commit", "c0ffee"]]


@pytest.mark.parametrize(("pr", "reason"), [
    ({**GOOD_PR, "statusCheckRollup": []}, "no CI checks found"),
    ({**GOOD_PR, "headRefOid": "deadbeef"}, "is not the verified commit c0ffee"),
])
def test_us9_ac5_no_checks_or_moved_head_blocks_merge(nextrepo, pipeline, capsys, pr, reason):
    runner = make_runner(pr=pr)
    assert cli.main(args_for(nextrepo, "--deploy", "--auto-merge"), runner) == 3
    assert reason in capsys.readouterr().out
    assert runner.merges() == []


def test_healed_head_is_the_verified_commit(nextrepo, pipeline, monkeypatch):
    from shipit.models import AppliedFix, HealOutcome
    monkeypatch.setattr(cli, "wait_for_run", lambda rid, *a, **k: RunInfo(
        run_id=rid, status="completed", conclusion="failure"))
    monkeypatch.setattr(cli, "heal", lambda *a, **k: HealOutcome(
        green=True, fixes=[AppliedFix(n=1, result="green", sha="beef01")]))
    runner = make_runner(pr={**GOOD_PR, "headRefOid": "beef01"})
    assert cli.main(args_for(nextrepo, "--deploy", "--auto-merge"), runner) == 0
    assert runner.merges()[0][-1] == "beef01"


def test_us9_ac5_guard_rejection_blocks_merge(nextrepo, pipeline, monkeypatch):
    from shipit.models import HealOutcome
    seen = {}
    real = deploy.check_merge_conditions

    def spy(*a):
        seen["guards_ok"] = a[2]
        return real(*a)

    monkeypatch.setattr(deploy, "check_merge_conditions", spy)
    out = HealOutcome(green=True, guard_rejected=True)
    monkeypatch.setattr(cli, "wait_for_run", lambda rid, *a, **k: RunInfo(
        run_id=rid, status="completed", conclusion="failure"))
    monkeypatch.setattr(cli, "heal", lambda *a, **k: out)
    runner = make_runner()
    cli.main(args_for(nextrepo, "--deploy", "--auto-merge"), runner)
    assert seen["guards_ok"] is False
    assert runner.merges() == []


def test_us9_auto_merge_without_build_stage_fails_before_shipping(tmp_path, pipeline):
    (tmp_path / ".git" / "info").mkdir(parents=True)
    pkg = {"name": "site", "scripts": {"test": "jest"},
           "dependencies": {"next": "15.0.0", "react": "19.0.0"}}
    (tmp_path / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
    (tmp_path / "package-lock.json").write_text("{}", encoding="utf-8")
    runner = make_runner()
    assert cli.main(args_for(tmp_path, "--deploy", "--auto-merge"), runner) == 1
    assert pipeline["ship_kwargs"] is None
    assert runner.merges() == []


def test_us9_ac5_failed_condition_prints_reason_exit3(nextrepo, pipeline, capsys):
    pr = {**GOOD_PR, "mergeable": "CONFLICTING", "mergeStateStatus": "DIRTY"}
    runner = make_runner(pr=pr)
    assert cli.main(args_for(nextrepo, "--deploy", "--auto-merge"), runner) == 3
    assert "PR is not mergeable (DIRTY)" in capsys.readouterr().out
    assert runner.merges() == []


def test_us9_ac5_decline_exit130_no_merge(nextrepo, pipeline, monkeypatch):
    class TtyUI(UI):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.tty = True

        def confirm(self, question, default=True):
            if question == "Merge and deploy?":
                assert default is False
                return False
            return True

    monkeypatch.setattr(cli, "UI", TtyUI)
    runner = make_runner()
    code = cli.main(["run", "--repo", str(nextrepo), "--offline-agent", "--deploy",
                     "--auto-merge"], runner)
    assert code == 130
    assert runner.merges() == []


def test_us9_ac6_live_block_and_summary(nextrepo, pipeline, capsys):
    assert cli.main(args_for(nextrepo, "--deploy", "--auto-merge"), make_runner()) == 0
    out = capsys.readouterr().out
    assert "LIVE: https://me.github.io/site/" in out
    assert "commit abc1234" in out and "deploy " in out and "total " in out
    summary = next(ln for ln in out.splitlines() if ln.startswith("Summary"))
    assert "LIVE https://me.github.io/site/" in summary
    st = json.loads((nextrepo / ".shipit" / "state.json").read_text("utf-8"))
    assert st["merge_sha"] == SHA and st["deploy_run_id"] == 77
    assert st["live_url"] == "https://me.github.io/site/"
    assert st["timings"]["deploy_s"] == 0


def test_us9_ac6_cdn_timeout_message(nextrepo, pipeline, capsys):
    pipeline["live_ok"] = False
    assert cli.main(args_for(nextrepo, "--deploy", "--auto-merge"), make_runner()) == 0
    out = capsys.readouterr().out
    assert "https://me.github.io/site/" in out
    assert "deploy finished, CDN still updating" in out


def test_us9_ac7_pr_comment_posted(nextrepo, pipeline):
    runner = make_runner()
    assert cli.main(args_for(nextrepo, "--deploy", "--auto-merge"), runner) == 0
    comments = [c for c in runner.calls if c[:3] == ["gh", "pr", "comment"]]
    assert len(comments) == 1 and comments[0][3] == "7"
    assert comments[0][-1] == deploy.merged_comment_text("https://me.github.io/site/", SHA)


def test_us9_ac8_deploy_failure_exit3_no_heal(nextrepo, pipeline, capsys):
    runner = make_runner(deploy_conclusion="failure")
    assert cli.main(args_for(nextrepo, "--deploy", "--auto-merge"), runner) == 3
    out = capsys.readouterr().out
    assert "boom happened" in out
    assert pipeline["heal_calls"] == 0
    assert not any(c[:3] == ["gh", "pr", "comment"] for c in runner.calls)


def test_us9_ac9_deploy_status_never_merges(nextrepo, pipeline, capsys):
    runner = make_runner()
    assert cli.main(["deploy-status", "--repo", str(nextrepo)], runner) == 0
    out = capsys.readouterr().out
    assert "LIVE: https://me.github.io/site/" in out and "commit abc1234" in out
    assert runner.merges() == []
    assert not any(c[:3] == ["gh", "pr", "comment"] for c in runner.calls)


def test_us9_ac9_deploy_status_failed_exit3(nextrepo, pipeline):
    assert cli.main(["deploy-status", "--repo", str(nextrepo)],
                    make_runner(deploy_conclusion="failure")) == 3


def test_workflow_permission_id_token_not_masked():
    from shipit.masking import mask
    assert mask("      id-token: write") == "      id-token: write"
    assert "hunter2" not in mask("api_token: hunter2")


def test_nfr1_no_push_to_main_in_auto_merge(nextrepo, pipeline):
    runner = make_runner()  # StrictRunner asserts on any `git push`
    assert cli.main(args_for(nextrepo, "--deploy", "--auto-merge"), runner) == 0
    assert not any(c[:2] == ["git", "push"] for c in runner.calls)
    assert len(runner.merges()) == 1
