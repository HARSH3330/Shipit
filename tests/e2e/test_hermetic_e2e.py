"""Hermetic end-to-end scenarios for the real CLI (SPEC US1, US3, US5, US6; FR-7, FR-11, FR-12,
FR-15..FR-19, NFR-1, NFR-4). No network, no GitHub, no Copilot (--offline-agent)."""
from __future__ import annotations

import pytest

GREEN = {"mode": "green"}
YAML_DEPS = {"mode": "needs_deps", "modules": ["yaml"], "pypi": {"yaml": "PyYAML"}}
FOUR_DEPS = {"mode": "needs_deps", "modules": ["yaml", "requests", "toml", "flask"],
             "pypi": {"yaml": "PyYAML", "toml": "toml"}}
APP_BUG = {"mode": "always_red",
           "log": "FAILED tests/test_main.py::test_health - assert 200 == 500\nAssertionError"}


def assert_single_shipit_pr(w) -> str:
    branch = w.shipit_branch()
    prs = w.state()["prs"]
    assert len(prs) == 1 and prs[0]["head"] == branch and prs[0]["base"] == "main"
    return branch


@pytest.mark.parametrize("demo,entry", [("demo-py-fastapi", "exe"), ("demo-next-app", "main")])
def test_us1_green_path_pr_created_main_untouched(world_factory, demo, entry):
    w = world_factory(demo, GREEN)
    code, out = (w.run_exe if entry == "exe" else w.run)()
    assert code == 0, out
    branch = assert_single_shipit_pr(w)
    assert branch.startswith("shipit/add-ci-")
    commits = w.branch_commits(branch)
    assert len(commits) == 1
    assert w.commit_files(commits[0]) == [".github/workflows/ci.yml"]
    w.assert_main_untouched()
    assert w.remote_branches() == sorted(["main", branch])
    assert "auto-fixes 0" in out and "PR #1" in out
    assert w.local_branch() == "main" and w.local_status() == ""
    assert w.gh_calls("pr", "comment") == []


def test_us5_ac1_broken_heals_on_attempt_1(world_factory):
    w = world_factory("demo-py-broken", YAML_DEPS)
    code, out = w.run()
    assert code == 0, out
    assert "auto-fixes 1" in out
    branch = assert_single_shipit_pr(w)
    commits = w.branch_commits(branch)
    assert len(commits) == 2
    assert w.commit_files(commits[1]) == ["requirements.txt"]
    assert "PyYAML" in w.bare_git("show", f"refs/heads/{branch}:requirements.txt")
    assert w.bare_rev(branch) == commits[1]  # fix pushed to the same shipit/ branch
    runs = w.state()["runs"]
    assert [r["conclusion"] for r in runs] == ["failure", "success"]
    assert w.gh_calls("pr", "comment") == []
    w.assert_main_untouched()
    assert w.local_branch() == "main" and w.local_status() == ""


def test_us5_ac2_stays_red_caps_at_three_no_fourth_push(world_factory):
    w = world_factory("demo-py-broken", FOUR_DEPS)
    code, out = w.run()
    assert code == 3, out
    branch = assert_single_shipit_pr(w)
    commits = w.branch_commits(branch)
    assert len(commits) == 1 + 3
    assert all(w.commit_files(c) == ["requirements.txt"] for c in commits[1:])
    assert len(w.state()["runs"]) == 4  # initial + one per fix, no run for a 4th push
    (comment,) = w.state()["comments"]
    assert "could not get CI green after 3 attempt(s)" in comment["body"]
    assert "reached the cap of 3" in comment["body"]
    assert "ModuleNotFoundError" in comment["body"]
    assert "auto-fixes 3" in out
    w.assert_main_untouched()


@pytest.mark.parametrize("flag", [["--no-heal"], ["--max-heal", "0"]])
def test_us5_ac3_no_heal(world_factory, flag):
    w = world_factory("demo-py-broken", YAML_DEPS)
    code, out = w.run(*flag)
    assert code == 3, out
    branch = assert_single_shipit_pr(w)
    assert len(w.branch_commits(branch)) == 1  # nothing pushed after the red run
    (comment,) = w.state()["comments"]
    assert "0 attempt(s)" in comment["body"] and "heal disabled" in comment["body"]
    w.assert_main_untouched()


def test_us6_app_code_needs_human_tree_untouched(world_factory):
    w = world_factory("demo-py-broken", APP_BUG)
    code, out = w.run()
    assert code == 3, out
    branch = assert_single_shipit_pr(w)
    assert len(w.branch_commits(branch)) == 1
    (comment,) = w.state()["comments"]
    assert "Needs a human" in comment["body"]
    assert w.local_status() == ""
    assert w.local_branch() == "main"
    assert len(w.state()["runs"]) == 1
    w.assert_main_untouched()


def test_us1_ac4_rerun_with_open_pr_creates_nothing(world_factory):
    w = world_factory("demo-py-fastapi", GREEN)
    assert w.run()[0] == 0
    branch = assert_single_shipit_pr(w)
    tip, calls = w.bare_rev(branch), len(w.gh_calls("pr", "create"))
    code, out = w.run()
    assert code == 0, out
    assert "https://github.com/e2e-user/demo/pull/1" in out
    assert len(w.gh_calls("pr", "create")) == calls == 1
    assert w.bare_rev(branch) == tip
    assert w.remote_branches() == sorted(["main", branch])
    assert w.local_branches() == sorted(["main", branch])
    assert w.local_status() == ""
    w.assert_main_untouched()


def test_us3_ac4_decline_exits_130_nothing_changed(world_factory):
    w = world_factory("demo-py-fastapi", GREEN)
    code, out = w.run(yes=False, answer="n")
    assert code == 130, out
    w.assert_nothing_changed()
    assert not (w.repo / ".github").exists()


def test_fr7_no_tty_without_yes_exits_2_nothing_changed(world_factory):
    w = world_factory("demo-py-fastapi", GREEN)
    code, out = w.run(yes=False)
    assert code == 2, out
    assert "--yes" in out
    w.assert_nothing_changed()


def test_fr7_no_tty_without_yes_via_shipit_exe(world_factory):
    w = world_factory("demo-py-fastapi", GREEN)
    code, out = w.run_exe(yes=False)
    assert code == 2, out
    w.assert_nothing_changed()


def test_infra_failure_needs_human_no_heal_attempts(world_factory):
    w = world_factory("demo-py-broken", {"mode": "infra"})
    code, out = w.run()
    assert code == 3, out
    branch = assert_single_shipit_pr(w)
    assert len(w.branch_commits(branch)) == 1
    (comment,) = w.state()["comments"]
    assert "hosted runners are disabled" in comment["body"]
    assert "0 attempt(s)" in comment["body"] and "no heal attempted" in comment["body"]
    assert "auto-fixes 0" in out
    assert len(w.state()["runs"]) == 1
    w.assert_main_untouched()
