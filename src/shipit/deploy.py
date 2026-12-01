"""Deploy (CD) logic for `--deploy --auto-merge` and `deploy-status` (SPEC FR-30, FR-31, NFR-1,
NFR-2, NFR-4; US9 AC3-AC9).

Pure logic: every external command goes through the Runner; the clock, sleep and HTTP fetch are
injectable so tests are hermetic (NFR-10). Every loop is bounded (discovery <= 120 s, watch <=
15 min, live-page poll <= 120 s). Nothing here pushes: the only GitHub-changing command is
`gh pr merge <n> --squash --delete-branch`.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from shipit import config
from shipit.errors import GitHubError
from shipit.masking import mask
from shipit.models import RunInfo
from shipit.runner import Runner
from shipit.watcher import _gh_json, _run_info

DEPLOY_JOB = "deploy"
LIVE_POLL_TIMEOUT_S = 120
EXCERPT_MAX_LINES = 150
GH_TIMEOUT_S = 60
_GREEN = {"SUCCESS", "NEUTRAL", "SKIPPED"}
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:.]+Z\s?")
_SHA_RE = re.compile(r"<(?P<tag>\w+)[^>]*\bid=[\"']commit-sha[\"'][^>]*>(?P<body>.*?)</(?P=tag)>",
                     re.DOTALL | re.IGNORECASE)

Fetch = Callable[[str, float], str]


@dataclass
class DeployResult:
    run: RunInfo
    conclusion: str | None
    duration_s: int
    timed_out: bool = False


def short_sha(sha: str) -> str:
    return sha[:7]


# --- merge conditions (FR-30) ---------------------------------------------------------------

def _check_green(check: dict) -> bool:
    if check.get("status") and str(check["status"]).upper() != "COMPLETED":
        return False
    result = check.get("conclusion") or check.get("state") or ""
    return str(result).upper() in _GREEN


def check_merge_conditions(pr_info: dict, checks: list[dict], guards_ok: bool,
                           needs_human: bool, default_branch: str,
                           head_sha: str | None = None) -> list[str]:
    """Human-readable reasons the PR must NOT be merged; an empty list means all conditions hold.

    `pr_info` is `gh pr view --json mergeable,mergeStateStatus,baseRefName,headRefName,
    headRefOid,state,statusCheckRollup`; `checks` is its statusCheckRollup list. With
    `head_sha`, the PR head must be exactly the commit that went green.
    """
    reasons: list[str] = []
    if not checks:
        reasons.append("no CI checks found")
    bad = [c.get("name") or c.get("context") or "unnamed check"
           for c in checks if not _check_green(c)]
    if bad:
        reasons.append(f"checks not green: {', '.join(bad)}")
    if head_sha is not None and pr_info.get("headRefOid") != head_sha:
        reasons.append(f"PR head {short_sha(str(pr_info.get('headRefOid') or 'unknown'))} is not "
                       f"the verified commit {short_sha(head_sha)}")
    if not guards_ok:
        reasons.append("guards did not pass")
    if needs_human:
        reasons.append("a NEEDS_HUMAN condition is open")
    state = str(pr_info.get("state") or "").upper()
    if state != "OPEN":
        reasons.append(f"PR is not open (state: {state or 'unknown'})")
    mergeable = str(pr_info.get("mergeable") or "").upper()
    if mergeable != "MERGEABLE":
        detail = pr_info.get("mergeStateStatus") or mergeable or "unknown"
        reasons.append(f"PR is not mergeable ({detail})")
    base = pr_info.get("baseRefName")
    if base != default_branch:
        reasons.append(f"PR base is '{base}', not the default branch '{default_branch}'")
    return reasons


def fetch_pr_info(runner: Runner, repo_dir: Path, number: int, *,
                  sleep: Callable[[float], None] = time.sleep) -> dict:
    """Read-only `gh pr view` with the fields `check_merge_conditions` needs. GitHub computes
    `mergeable` lazily, so UNKNOWN is re-polled up to 5 times (3 s apart)."""
    fields = "mergeable,mergeStateStatus,baseRefName,headRefName,headRefOid,state,statusCheckRollup"
    info: dict = {}
    for attempt in range(6):
        data = _gh_json(runner, ["pr", "view", str(number), "--json", fields], repo_dir)
        info = data if isinstance(data, dict) else {}
        if str(info.get("mergeable") or "").upper() != "UNKNOWN" or attempt == 5:
            break
        sleep(3)
    return info


def merge_pr(runner: Runner, repo_dir: Path, number: int, head_sha: str, *,
             sleep: Callable[[float], None] = time.sleep) -> str:
    """Squash-merge exactly this PR at exactly `head_sha` and return the merge commit SHA.
    Never pushes."""
    try:
        res = runner.run(["gh", "pr", "merge", str(number), "--squash", "--delete-branch",
                          "--match-head-commit", head_sha], cwd=repo_dir, timeout=GH_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        raise GitHubError("gh pr merge timed out", hint="check the PR on GitHub") from exc
    if res.returncode != 0:
        raise GitHubError(f"gh pr merge failed: {mask((res.stderr or res.stdout).strip())[:300]}",
                          hint="check the PR on GitHub")
    for attempt in range(5):
        data = _gh_json(runner, ["pr", "view", str(number), "--json", "mergeCommit"], repo_dir)
        oid = ((data or {}).get("mergeCommit") or {}).get("oid") if isinstance(data, dict) else None
        if oid:
            return str(oid)
        if attempt < 4:
            sleep(2)
    raise GitHubError("merged, but the merge commit SHA is not available yet")


def merged_comment_text(url: str, sha: str) -> str:
    """Text for the PR comment posted after a merge (contains the LIVE URL and short SHA)."""
    return f"Merged and deployed.\n\n🚀 LIVE: {url}\n\nCommit `{short_sha(sha)}`\n"


# --- deploy run lookup (FR-30, FR-31) -------------------------------------------------------

_RUN_FIELDS = "databaseId,headSha,status,conclusion,event,url,workflowName,createdAt"


def _has_deploy_job(runner: Runner, repo_dir: Path, run_id: int) -> bool:
    data = _gh_json(runner, ["run", "view", str(run_id), "--json", "jobs"], repo_dir)
    jobs = (data.get("jobs") or []) if isinstance(data, dict) else []
    return any(str(j.get("name", "")).lower() == DEPLOY_JOB for j in jobs)


def _list_push_runs(runner: Runner, repo_dir: Path, default_branch: str) -> list[dict]:
    data = _gh_json(runner, ["run", "list", "--branch", default_branch, "--event", "push",
                             "--json", _RUN_FIELDS, "--limit", "20"], repo_dir)
    return [r for r in data or [] if isinstance(r, dict)]


def find_deploy_run(runner: Runner, repo_dir: Path, sha: str, *, default_branch: str = "main",
                    timeout_s: int = config.RUN_DISCOVERY_TIMEOUT_S, poll_s: int = 5,
                    sleep: Callable[[float], None] = time.sleep,
                    clock: Callable[[], float] = time.monotonic) -> RunInfo:
    """Poll for the push run on the default branch whose head SHA is `sha` and whose workflow has
    the deploy job. GitHubError after `timeout_s` (capped at 120 s, NFR-4)."""
    deadline = clock() + min(timeout_s, config.RUN_DISCOVERY_TIMEOUT_S)
    while True:
        for item in _list_push_runs(runner, repo_dir, default_branch):
            if item.get("headSha") == sha and _has_deploy_job(
                    runner, repo_dir, int(item.get("databaseId", 0))):
                return _run_info(item)
        if clock() >= deadline:
            raise GitHubError("no deploy run started for the merge commit",
                              hint="does ci.yml have the deploy job, and are Actions enabled?")
        sleep(poll_s)


def latest_deploy_run(runner: Runner, repo_dir: Path, default_branch: str) -> RunInfo:
    """Most recent push run on the default branch that has the deploy job (deploy-status)."""
    runs = sorted(_list_push_runs(runner, repo_dir, default_branch),
                  key=lambda r: str(r.get("createdAt", "")), reverse=True)
    for item in runs:
        if _has_deploy_job(runner, repo_dir, int(item.get("databaseId", 0))):
            return _run_info(item)
    raise GitHubError(f"no deploy run found on '{default_branch}'",
                      hint="run `shipit run --deploy` and merge first")


def watch_deploy_run(runner: Runner, repo_dir: Path, run_id: int, *,
                     on_update: Callable[[RunInfo, int], None] | None = None,
                     timeout_s: int = config.RUN_WATCH_TIMEOUT_S, poll_s: int = 5,
                     sleep: Callable[[float], None] = time.sleep,
                     clock: Callable[[], float] = time.monotonic) -> DeployResult:
    """Poll the run until it completes or 15 min pass (NFR-4). Reports elapsed seconds."""
    start = clock()
    deadline = start + min(timeout_s, config.RUN_WATCH_TIMEOUT_S)
    while True:
        data = _gh_json(runner, ["run", "view", str(run_id), "--json",
                                 "status,conclusion,jobs,url,headSha"], repo_dir)
        info = _run_info(data if isinstance(data, dict) else {}, run_id)
        elapsed = int(clock() - start)
        if on_update:
            on_update(info, elapsed)
        if info.status == "completed":
            return DeployResult(info, info.conclusion, elapsed)
        if clock() >= deadline:
            return DeployResult(info, None, elapsed, timed_out=True)
        sleep(poll_s)


def deploy_failure_excerpt(runner: Runner, repo_dir: Path, run_id: int, *,
                           max_lines: int = EXCERPT_MAX_LINES) -> str:
    """Last <= 150 lines of the first failing step's log (`gh run view --log-failed`), with
    ANSI/timestamps stripped and secrets masked (NFR-2)."""
    try:
        res = runner.run(["gh", "run", "view", str(run_id), "--log-failed"], cwd=repo_dir,
                         timeout=120)
    except subprocess.TimeoutExpired as exc:
        raise GitHubError("gh run view --log-failed timed out") from exc
    if res.returncode != 0:
        raise GitHubError(f"could not fetch deploy log: {mask(res.stderr.strip())[:200]}")
    steps: dict[tuple[str, str], list[str]] = {}
    for raw in res.stdout.splitlines():
        parts = raw.split("\t", 2)
        key, text = ((parts[0], parts[1]), parts[2]) if len(parts) == 3 else (("log", ""), raw)
        steps.setdefault(key, []).append(_TS_RE.sub("", _ANSI_RE.sub("", text)).rstrip())
    if not steps:
        return ""
    (job, step), lines = next(iter(steps.items()))
    head = f"=== {job}: {step} ===\n" if step else ""
    return mask(head + "\n".join(lines[-max_lines:]))


# --- Pages URL and live verification (FR-30, AC6) -------------------------------------------

def get_pages_url(runner: Runner, repo_dir: Path) -> str:
    """The Pages html_url via `gh api repos/<owner>/<repo>/pages`; falls back to
    https://<owner lower>.github.io/<repo>/."""
    data = _gh_json(runner, ["repo", "view", "--json", "nameWithOwner"], repo_dir)
    name = data.get("nameWithOwner", "") if isinstance(data, dict) else ""
    owner, _, repo = name.partition("/")
    if not owner or not repo:
        raise GitHubError("could not determine the GitHub repository", hint="run `gh auth status`")
    try:
        res = runner.run(["gh", "api", f"repos/{owner}/{repo}/pages"], cwd=repo_dir,
                         timeout=GH_TIMEOUT_S)
        if res.returncode == 0:
            url = json.loads(res.stdout or "{}").get("html_url")
            if url:
                return str(url)
    except (subprocess.TimeoutExpired, ValueError, AttributeError):
        pass
    return f"https://{owner.lower()}.github.io/{repo}/"


def _http_fetch(url: str, timeout: float) -> str:
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(1_000_000).decode("utf-8", errors="replace")


def _page_has_sha(html: str, short: str) -> bool:
    return any(short in re.sub(r"<[^>]+>", "", m.group("body")) for m in _SHA_RE.finditer(html))


def verify_live_sha(url: str, sha: str, timeout: int = LIVE_POLL_TIMEOUT_S, *,
                    fetch: Fetch = _http_fetch, sleep: Callable[[float], None] = time.sleep,
                    clock: Callable[[], float] = time.monotonic, poll_s: int = 5) -> bool:
    """Poll `url` (cache-busting query param) until the `id="commit-sha"` element contains the
    short SHA. False on timeout (<= 120 s): the caller prints "deploy finished, CDN still
    updating"."""
    short = short_sha(sha)
    deadline = clock() + min(timeout, LIVE_POLL_TIMEOUT_S)
    while True:
        sep = "&" if "?" in url else "?"
        try:
            if _page_has_sha(fetch(f"{url}{sep}shipit={quote(str(int(clock() * 1000)))}", 15),
                             short):
                return True
        except (OSError, ValueError):
            pass
        if clock() >= deadline:
            return False
        sleep(poll_s)


def format_duration(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s}s" if s < 60 else f"{s // 60}m {s % 60}s"


def format_live_block(url: str, short_sha: str, deploy_s: float, total_s: float) -> str:
    """The two-line LIVE block (US9 AC6)."""
    return (f"🚀 LIVE: {url}\n"
            f"   commit {short_sha} · deploy {format_duration(deploy_s)} · "
            f"total {format_duration(total_s)}")
