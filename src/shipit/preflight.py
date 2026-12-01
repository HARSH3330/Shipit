"""Preflight (FR-1): verify the environment before any change; any failure exits 2 with
the cause and the fix command."""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from shipit import config
from shipit.errors import PreflightError
from shipit.runner import CmdResult, Runner

REQUIRED_SCOPES = ("repo", "workflow")
_AUTH_ERR_RE = re.compile(r"(?i)authentication failed|invalid username|could not read "
                          r"(username|password)|permission denied|terminal prompts disabled|"
                          r"returned error: 40[13]|repository not found")


@dataclass
class PreflightReport:
    ok: bool
    checks: list[tuple[str, bool, str]] = field(default_factory=list)  # (name, passed, detail/hint)
    ai_available: bool = False
    repo_root: Path = Path(".")
    default_branch: str = ""
    current_branch: str = ""
    gh_user: str | None = None
    warnings: list[str] = field(default_factory=list)


def _scopes(text: str) -> set[str]:
    m = re.search(r"(?i)token scopes:\s*(.+)", text)
    return set(re.findall(r"[A-Za-z_:-]+", m.group(1))) if m else set()


def run_preflight(repo: Path, runner: Runner, *, need_github: bool, need_ai: bool,
                  allow_dirty: bool = False) -> PreflightReport:
    """FR-1: clean work tree, gh auth with repo+workflow scopes (need_github False for
    --dry-run), actionlint on PATH, Copilot responds (need_ai False for --offline-agent).
    Runs every check, then raises PreflightError (exit 2) listing each failure with its fix."""
    repo = Path(repo)
    report = PreflightReport(ok=True, repo_root=repo)
    raw_runner = runner

    class _Guarded:
        def run(self, argv, **kw):
            try:
                return raw_runner.run(argv, **kw)
            except subprocess.TimeoutExpired as exc:  # NFR-9
                cmd = " ".join(str(a) for a in argv[:2])
                if argv[0] == "copilot":  # FR-5: liveness timeout means unavailable, not fatal
                    return CmdResult(list(argv), 124, "", "timed out", float(exc.timeout or 0))
                raise PreflightError(
                    f"preflight failed: `{cmd}` timed out after {exc.timeout}s",
                    hint=f"check network/auth, then run `{cmd}` manually to see why it hangs",
                ) from exc

    runner = _Guarded()  # type: ignore[assignment]

    def record(name: str, passed: bool, detail: str) -> None:
        report.checks.append((name, passed, detail))

    tree = runner.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=repo)
    if tree.returncode != 0 or tree.stdout.strip() != "true":
        record("git work tree", False, "not a git repository. Fix: run `git init` or cd into a repo")
    else:
        record("git work tree", True, "ok")
        status = runner.run(["git", "status", "--porcelain"], cwd=repo)
        dirty = [ln for ln in status.stdout.splitlines()
                 if ln.strip() and f"{config.SHIPIT_DIR}/" not in ln]
        if status.returncode != 0:
            record("clean tree", False, "git status failed. Fix: check the repository state")
        elif dirty and not allow_dirty:
            record("clean tree", False,
                   f"{len(dirty)} uncommitted change(s). Fix: `git stash -u` or commit them")
        else:
            record("clean tree", True, "ok")
        branch = runner.run(["git", "branch", "--show-current"], cwd=repo)
        report.current_branch = branch.stdout.strip()
        if need_github:  # DESIGN 3.2 remote check; --dry-run needs no network
            remote = runner.run(["git", "remote", "get-url", "origin"], cwd=repo)
            url = remote.stdout.strip()
            if remote.returncode != 0 or not url:
                record("remote", False, "no `origin` remote. "
                       "Fix: `git remote add origin https://github.com/<owner>/<repo>.git`")
            elif not re.match(r"^(https?://([^/@]+@)?|ssh://git@|git@)github\.com[:/]", url):
                record("remote", False, "origin is not on github.com. "
                       "Fix: `git remote set-url origin https://github.com/<owner>/<repo>.git`")
            else:
                record("remote", True, "ok")
                ls = runner.run(["git", "ls-remote", "--exit-code", "origin", "HEAD"], cwd=repo,
                                timeout=30, env_extra={"GIT_TERMINAL_PROMPT": "0"})
                err = ls.stderr + ls.stdout
                if ls.returncode != 0 and _AUTH_ERR_RE.search(err):
                    record("git credentials", False,
                           "git cannot authenticate to origin, so `git push` would fail. "
                           "Fix: `gh auth setup-git` (ShipIt does not change your git config)")
                elif ls.returncode != 0:
                    report.warnings.append("`git ls-remote origin` failed; check network and "
                                           "credentials (Fix: `gh auth setup-git`)")

    if need_github:
        auth = runner.run(["gh", "auth", "status"], cwd=repo)
        out = auth.stdout + "\n" + auth.stderr
        if auth.returncode != 0:
            record("gh auth", False,
                   "gh is missing or not logged in. Fix: `gh auth login --scopes repo,workflow`")
        else:
            m = re.search(r"account\s+(\S+)", out)
            report.gh_user = m.group(1) if m else None
            missing = [s for s in REQUIRED_SCOPES if s not in _scopes(out)]
            if missing:
                record("gh scopes", False,
                       f"token lacks scope(s): {', '.join(missing)}. Fix: `gh auth refresh -s repo,workflow`")
            else:
                record("gh auth", True, "ok")
        view = runner.run(["gh", "repo", "view", "--json", "defaultBranchRef",
                           "--jq", ".defaultBranchRef.name"], cwd=repo)
        if view.returncode == 0:
            report.default_branch = view.stdout.strip()

    lint = runner.run(["actionlint", "-version"], cwd=repo)
    if lint.returncode != 0:
        record("actionlint", False,
               "actionlint not found on PATH. Fix: `winget install rhysd.actionlint` "
               "or `go install github.com/rhysd/actionlint/cmd/actionlint@latest`")
    else:
        record("actionlint", True, "ok")

    if need_ai:
        live = runner.run(["copilot", "-p", "Reply with the single word ok", "-s", "--no-ask-user",
                           "--no-custom-instructions", "--available-tools", "skill"],
                          cwd=repo, timeout=config.COPILOT_TIMEOUT_S)
        report.ai_available = live.returncode == 0 and bool(live.stdout.strip())
        if report.ai_available:
            record("copilot", True, "ok")
        else:  # FR-5: not fatal; the planner falls back to rules
            report.warnings.append("Copilot unavailable, using rules planner "
                                   "(Fix: `copilot login`, or pass --offline-agent)")

    failed = [(n, d) for n, passed, d in report.checks if not passed]
    report.ok = not failed
    if failed:
        lines = "; ".join(f"{n}: {d}" for n, d in failed)
        raise PreflightError(f"preflight failed: {lines}", hint=failed[0][1].split("Fix:")[-1].strip())
    return report
