"""Hermetic e2e harness: real git + bare `origin`, fake `gh` on PATH, real actionlint.

No network and no GitHub: the demo repos are copied (git archive of `main`) into tmp dirs, the
fetch URL of `origin` looks like github.com (preflight requires it) while the push URL is a local
bare repo, and `gh` is a scripted fake (tests/e2e/fake_gh.py) packed into a gh.exe launcher
(subprocess without a shell cannot run a .cmd shim, so a .cmd is written next to it as well).
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from shipit import cli, watcher

HERE = Path(__file__).parent
DEMO_ROOT = Path(os.environ.get("SHIPIT_DEMO_REPOS", r"C:\Users\670336314\projects\demo-repos"))
VENV_LAUNCHER = Path(sys.executable).with_name("shipit.exe")
SHIPIT_EXE = VENV_LAUNCHER if VENV_LAUNCHER.is_file() else None
IDENT = ["-c", "user.name=E2E", "-c", "user.email=e2e@example.invalid"]


def pytest_collection_modifyitems(items):
    for item in items:
        if HERE in Path(str(item.fspath)).parents:
            item.add_marker(pytest.mark.e2e)


def _git(*args: str, cwd: Path | None = None) -> str:
    res = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"git {args} failed: {res.stderr}")
    return res.stdout.strip()


def _build_gh_exe(dest: Path) -> None:
    """Re-use the console-script launcher of shipit.exe with the fake gh as its zipped __main__."""
    if SHIPIT_EXE is None:
        pytest.skip("shipit.exe launcher not found; cannot build fake gh.exe")
    data = SHIPIT_EXE.read_bytes()
    zip_at = data.find(b"PK\x03\x04")
    stub = data[:zip_at]  # launcher + shebang line
    venv_py = sys.executable.encode()
    base_py = getattr(sys, "_base_executable", sys.executable).encode()
    stub = stub.replace(venv_py, base_py + b" -S -E")  # skip the venv redirector: faster starts
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("__main__.py", (HERE / "fake_gh.py").read_text(encoding="utf-8"))
    (dest / "gh.exe").write_bytes(stub + buf.getvalue())
    py = sys.executable
    (dest / "gh.cmd").write_text(f'@"{py}" "{HERE / "fake_gh.py"}" %*\r\n', encoding="ascii")


@pytest.fixture(scope="session")
def fake_gh_dir(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("fakebin")
    _build_gh_exe(d)
    return d


@pytest.fixture(scope="session", autouse=True)
def _need_tools():
    if shutil.which("git") is None or shutil.which("actionlint") is None:
        pytest.skip("git and actionlint are required for the hermetic e2e suite")


def _build_template(demo: str, dest: Path) -> None:
    """Copy `main` of a demo repo (git archive; the original is only read) into a fresh repo
    plus a bare origin holding the same main."""
    src = DEMO_ROOT / demo
    if not (src / ".git").is_dir():
        pytest.skip(f"demo repo {src} not available")
    work, bare = dest / "work", dest / "origin.git"
    work.mkdir(parents=True)
    raw = subprocess.run(["git", "-C", str(src), "archive", "--format=tar", "main"],
                         capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
        tf.extractall(work, filter="data")
    _git("init", "-q", "-b", "main", cwd=work)
    _git("config", "user.name", "E2E", cwd=work)
    _git("config", "user.email", "e2e@example.invalid", cwd=work)
    _git("config", "core.autocrlf", "false", cwd=work)
    _git("add", "-A", cwd=work)
    _git("commit", "-q", "-m", "chore: initial demo repo (no CI)", cwd=work)
    _git("init", "-q", "--bare", "-b", "main", str(bare))
    _git("push", "-q", str(bare), "main:main", cwd=work)
    # fetch URL passes ShipIt's github.com check; the proxy in the test gitconfig keeps it offline
    _git("remote", "add", "origin", "https://github.com/e2e-user/demo.git", cwd=work)
    _git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=work)


@pytest.fixture(scope="session")
def demo_template(tmp_path_factory):
    cache: dict[str, Path] = {}

    def get(demo: str) -> Path:
        if demo not in cache:
            cache[demo] = tmp_path_factory.mktemp(demo)
            _build_template(demo, cache[demo])
        return cache[demo]

    return get


class TtyBuffer(io.StringIO):
    def isatty(self) -> bool:
        return True


class World:
    """One demo repo + bare origin + scripted fake gh, all under tmp_path."""

    def __init__(self, root: Path, template: Path, ci: dict, monkeypatch) -> None:
        self.root, self.mp = root, monkeypatch
        self.repo = root / "work"
        self.bare = root / "origin.git"
        self.state_file = root / "gh-state.json"
        shutil.copytree(template / "work", self.repo)
        shutil.copytree(template / "origin.git", self.bare)
        gitcfg = root / "gitconfig"
        gitcfg.write_text("[http]\n\tproxy = http://127.0.0.1:9\n[core]\n\tautocrlf = false\n",
                          encoding="utf-8")
        for k, v in {"GIT_CONFIG_GLOBAL": str(gitcfg), "GIT_CONFIG_NOSYSTEM": "1",
                     "GIT_TERMINAL_PROMPT": "0", "FAKE_GH_STATE": str(self.state_file),
                     "GH_PROMPT_DISABLED": "1"}.items():
            monkeypatch.setenv(k, v)
        _git("config", "remote.origin.pushurl", str(self.bare), cwd=self.repo)
        self.state_file.write_text(json.dumps({
            "bare": str(self.bare), "ci": ci, "prs": [], "comments": [], "calls": [],
            "runs": []}), encoding="utf-8")
        self.main_before = self.bare_rev("main")
        self.main_log_before = self.bare_log("main")

    # -- inspection ---------------------------------------------------------------------
    def state(self) -> dict:
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def gh_calls(self, *prefix: str) -> list[list[str]]:
        return [c for c in self.state()["calls"] if c[: len(prefix)] == list(prefix)]

    def bare_git(self, *args: str) -> str:
        return _git("--git-dir", str(self.bare), *args)

    def bare_rev(self, ref: str) -> str:
        return self.bare_git("rev-parse", f"refs/heads/{ref}")

    def bare_log(self, ref: str) -> str:
        return self.bare_git("log", "--format=%H %s", f"refs/heads/{ref}")

    def remote_branches(self) -> list[str]:
        return self.bare_git("for-each-ref", "--format=%(refname:short)",
                             "refs/heads").splitlines()

    def shipit_branch(self) -> str:
        found = [b for b in self.remote_branches() if b.startswith("shipit/add-ci-")]
        assert len(found) == 1, found
        return found[0]

    def branch_commits(self, branch: str) -> list[str]:
        """Commit shas on `branch` that are not on main, oldest first."""
        out = self.bare_git("rev-list", "--reverse", f"refs/heads/main..refs/heads/{branch}")
        return out.splitlines()

    def commit_files(self, sha: str) -> list[str]:
        return self.bare_git("diff-tree", "--no-commit-id", "--name-only", "-r", sha).splitlines()

    def local_status(self) -> str:
        return _git("status", "--porcelain", cwd=self.repo)

    def local_branch(self) -> str:
        return _git("branch", "--show-current", cwd=self.repo)

    def local_branches(self) -> list[str]:
        return _git("branch", "--format=%(refname:short)", cwd=self.repo).splitlines()

    def local_head(self) -> str:
        return _git("rev-parse", "HEAD", cwd=self.repo)

    def assert_main_untouched(self) -> None:
        assert self.bare_rev("main") == self.main_before
        assert self.bare_log("main") == self.main_log_before

    def assert_nothing_changed(self) -> None:
        assert self.local_status() == ""
        assert self.local_branches() == ["main"]
        assert self.remote_branches() == ["main"]
        assert self.gh_calls("pr", "create") == []
        self.assert_main_untouched()

    # -- running the real CLI -------------------------------------------------------------
    def args(self, *extra: str, yes: bool = True) -> list[str]:
        return ["run", "--repo", str(self.repo), "--offline-agent", *(["--yes"] if yes else []),
                *extra]

    def run(self, *extra: str, yes: bool = True, answer: str | None = None) -> tuple[int, str]:
        """In-process shipit.cli.main (real Runner, real git/actionlint, fake gh on PATH).
        `answer` simulates a TTY and types that reply at the Proceed? prompt."""
        out = TtyBuffer() if answer is not None else io.StringIO()
        self.mp.setattr(sys, "stdout", out)
        self.mp.setattr(sys, "stderr", io.StringIO())
        if answer is not None:
            self.mp.setattr("builtins.input", lambda *_a: answer)
        code = cli.main(self.args(*extra, yes=yes) + (["--no-color"] if answer else []))
        return code, out.getvalue()

    def run_exe(self, *extra: str, yes: bool = True) -> tuple[int, str]:
        """The installed `shipit.exe` entry point in a subprocess (stdin closed, no TTY)."""
        assert SHIPIT_EXE is not None
        res = subprocess.run([str(SHIPIT_EXE), *self.args(*extra, yes=yes)], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                             timeout=120, check=False, env=os.environ.copy())
        return res.returncode, res.stdout + res.stderr


@pytest.fixture
def world_factory(tmp_path, monkeypatch, fake_gh_dir, demo_template):
    monkeypatch.setenv("PATH", str(fake_gh_dir) + os.pathsep + os.environ["PATH"])
    assert Path(shutil.which("gh")).parent == fake_gh_dir, "real gh would be used"
    monkeypatch.setattr(watcher, "_sleep", lambda _s: None)

    def make(demo: str, ci: dict) -> World:
        return World(tmp_path, demo_template(demo), ci, monkeypatch)

    return make
