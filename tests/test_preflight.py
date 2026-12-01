import subprocess

import pytest

from shipit.errors import PreflightError
from shipit.preflight import run_preflight
from shipit.runner import FakeRunner

GH_OK = "Logged in to github.com account octo\n  - Token scopes: 'repo', 'workflow'\n"


def _runner(over=None):
    base = {
        ("git", "rev-parse"): (0, "true\n", ""),
        ("git", "status"): (0, "", ""),
        ("git", "branch"): (0, "main\n", ""),
        ("git", "remote"): (0, "https://github.com/octo/repo.git\n", ""),
        ("gh", "auth"): (0, GH_OK, ""),
        ("gh", "repo"): (0, "main\n", ""),
        ("actionlint",): (0, "1.7\n", ""),
        ("copilot",): (0, "ok\n", ""),
    }
    base.update(over or {})
    return FakeRunner(base)


def test_us1_ac6_preflight_exit2(tmp_path):
    rep = run_preflight(tmp_path, _runner(), need_github=True, need_ai=True)
    assert rep.ok and rep.gh_user == "octo" and rep.default_branch == "main"

    cases = {
        "uncommitted": {("git", "status"): (0, " M a.py\n", "")},
        "workflow": {("gh", "auth"): (0, "Token scopes: 'repo'\n", "")},
        "actionlint": {("actionlint",): (127, "", "not found")},
    }
    for needle, over in cases.items():
        with pytest.raises(PreflightError) as ei:
            run_preflight(tmp_path, _runner(over), need_github=True, need_ai=True)
        assert ei.value.exit_code == 2 and needle in str(ei.value) and "Fix:" in str(ei.value)


def test_fr5_copilot_down_is_warning_not_failure(tmp_path):
    rep = run_preflight(tmp_path, _runner({("copilot",): (1, "", "err")}),
                        need_github=True, need_ai=True)
    assert rep.ok and rep.ai_available is False
    assert any("rules planner" in w for w in rep.warnings)


class _Hang(FakeRunner):
    def __init__(self, prefix, base):
        super().__init__(base)
        self.prefix = prefix

    def run(self, args, **kw):
        if list(args)[:len(self.prefix)] == self.prefix:
            raise subprocess.TimeoutExpired(args, 5)
        return super().run(args, **kw)


@pytest.mark.parametrize("prefix", [["git", "status"], ["gh", "auth"], ["actionlint"]])
def test_nfr9_timeout_becomes_preflight_error(tmp_path, prefix):
    r = _Hang(prefix, _runner().responses)
    with pytest.raises(PreflightError) as ei:
        run_preflight(tmp_path, r, need_github=True, need_ai=True)
    assert ei.value.exit_code == 2 and "timed out" in str(ei.value)


def test_nfr9_copilot_timeout_falls_back(tmp_path):
    rep = run_preflight(tmp_path, _Hang(["copilot"], _runner().responses),
                        need_github=True, need_ai=True)
    assert rep.ok and not rep.ai_available and rep.warnings


@pytest.mark.parametrize("over,needle", [
    ({("git", "remote"): (2, "", "no such remote")}, "no `origin`"),
    ({("git", "remote"): (0, "https://gitlab.com/a/b.git\n", "")}, "not on github.com"),
])
def test_fr1_remote_check(tmp_path, over, needle):
    with pytest.raises(PreflightError) as ei:
        run_preflight(tmp_path, _runner(over), need_github=True, need_ai=False)
    assert ei.value.exit_code == 2 and needle in str(ei.value) and "Fix:" in str(ei.value)


def test_fr1_remote_skipped_on_dry_run(tmp_path):
    r = _runner({("git", "remote"): (2, "", "")})
    run_preflight(tmp_path, r, need_github=False, need_ai=False)
    assert not any(c[:2] == ["git", "remote"] for c in r.calls)


def test_preflight_skips_gh_and_ai(tmp_path):
    r = _runner({("gh", "auth"): (1, "", "no"), ("copilot",): (1, "", "")})
    run_preflight(tmp_path, r, need_github=False, need_ai=False)
    assert not any(c[0] in ("gh", "copilot") for c in r.calls)


def test_push_credential_problem_detected_with_hint(tmp_path):
    err = "remote: Invalid username or token.\nfatal: Authentication failed for 'x'"
    r = _runner({("git", "ls-remote"): (128, "", err)})
    with pytest.raises(PreflightError) as ei:
        run_preflight(tmp_path, r, need_github=True, need_ai=False)
    assert ei.value.exit_code == 2 and "gh auth setup-git" in str(ei.value.hint)
    assert not any(c[:3] == ["git", "config", "--global"] or c[:2] == ["gh", "auth"]
                   and "setup-git" in c for c in r.calls)


def test_ls_remote_network_error_is_only_a_warning(tmp_path):
    r = _runner({("git", "ls-remote"): (128, "", "fatal: unable to access: timed out")})
    rep = run_preflight(tmp_path, r, need_github=True, need_ai=False)
    assert rep.ok and any("ls-remote" in w for w in rep.warnings)

