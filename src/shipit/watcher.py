"""Watcher and self-heal loop (SPEC FR-15, FR-16, FR-17, FR-18, FR-19, NFR-4; DESIGN 3.12, 7).

Every loop here is bounded: run discovery <= 120 s, run watch <= 15 min, heal <= 3 attempts.
`time.sleep`/`time.monotonic` are module-level hooks so tests can run instantly.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

from shipit import config
from shipit.copilot_client import CopilotClient, extract_files, fixer_call
from shipit.errors import (
    CopilotOutputError,
    CopilotUnavailableError,
    GitHubError,
    ShipItError,
)
from shipit.guards import APPLY, check_patch, decide_fix, redact
from shipit.models import (
    AppliedFix,
    Diagnosis,
    FixProposal,
    HealContext,
    HealOutcome,
    JobInfo,
    RunInfo,
)
from shipit.rules_fixer import rules_fix
from shipit.runner import Runner
from shipit.shipper import commit_and_push_fix, render
from shipit.tokens import UsageRecord, check_payload_budget, estimate_tokens
from shipit.validator import validate_workflow

_sleep = time.sleep
_now = time.monotonic

GH_TIMEOUT_S = 60
RERUN_START_TIMEOUT_S = 60
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:.]+Z\s?")
_UNFIXABLE_CONCLUSIONS = {"cancelled", "timed_out", "startup_failure", "stale", "skipped"}


def _gh_json(runner: Runner, args: list[str], repo: Path | None) -> object:
    try:
        res = runner.run(["gh", *args], cwd=repo, timeout=GH_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        raise GitHubError(f"gh {args[0]} timed out after {GH_TIMEOUT_S}s",
                          hint="check your network and retry") from exc
    if res.returncode != 0:
        raise GitHubError(f"gh {args[0]} {args[1]} failed: "
                          f"{redact((res.stderr or res.stdout).strip())[:300]}",
                          hint="run `gh auth status`")
    try:
        return json.loads(res.stdout or "null")
    except ValueError as exc:
        raise GitHubError(f"gh {args[0]} {args[1]} returned invalid JSON") from exc


def _run_info(data: dict, run_id: int | None = None) -> RunInfo:
    jobs = [JobInfo(name=j.get("name", ""), status=j.get("status", ""),
                    conclusion=j.get("conclusion") or None,
                    job_id=int(j.get("databaseId") or 0)) for j in data.get("jobs") or []]
    return RunInfo(run_id=int(run_id or data.get("databaseId", 0)),
                   head_sha=data.get("headSha", ""), status=data.get("status", ""),
                   conclusion=data.get("conclusion") or None, url=data.get("url", ""), jobs=jobs)


# --- FR-15: find and watch the run ----------------------------------------------------------

def find_run(branch: str, head_sha: str, runner: Runner, *,
             timeout_s: int = config.RUN_DISCOVERY_TIMEOUT_S, poll_s: int = 5,
             repo: Path | None = None) -> RunInfo:
    """Poll `gh run list` until a run for `head_sha` exists; GitHubError after `timeout_s` (NFR-4)."""
    deadline = _now() + min(timeout_s, config.RUN_DISCOVERY_TIMEOUT_S)
    while True:
        data = _gh_json(runner, ["run", "list", "--branch", branch, "--json",
                                 "databaseId,headSha,status,conclusion,event,url",
                                 "--limit", "10"], repo)
        for item in data or []:
            if item.get("headSha") == head_sha:
                return _run_info(item)
        if _now() >= deadline:
            raise GitHubError("no workflow run started for the pushed commit",
                              hint="are GitHub Actions enabled, and is the workflow file valid?")
        _sleep(poll_s)


def wait_for_run(run_id: int, runner: Runner, on_update: Callable[[RunInfo], None] | None = None,
                 *, timeout_s: int = config.RUN_WATCH_TIMEOUT_S, poll_s: int = 5,
                 repo: Path | None = None) -> RunInfo:
    """Poll `gh run view` until the run completes; returns the last state (status stays
    non-completed if the 15 min cap is hit)."""
    deadline = _now() + min(timeout_s, config.RUN_WATCH_TIMEOUT_S)
    last_key: tuple | None = None
    while True:
        data = _gh_json(runner, ["run", "view", str(run_id), "--json",
                                 "status,conclusion,jobs,url,headSha"], repo)
        info = _run_info(data or {}, run_id)
        key = (info.status, info.conclusion, tuple((j.name, j.status, j.conclusion)
                                                   for j in info.jobs))
        if on_update and key != last_key:
            on_update(info)
        last_key = key
        if info.status == "completed" or _now() >= deadline:
            return info
        _sleep(poll_s)


# --- FR-16: failure log ---------------------------------------------------------------------

def fetch_failure_log(run_id: int, runner: Runner, *, max_lines_per_job: int = 150,
                      max_chars: int = 12000, repo: Path | None = None) -> str:
    """`gh run view --log-failed`: strip ANSI/timestamps, keep the LAST lines per job,
    redact secrets, hard-cap the size (keeping the end)."""
    try:
        res = runner.run(["gh", "run", "view", str(run_id), "--log-failed"], cwd=repo,
                         timeout=120)
    except subprocess.TimeoutExpired as exc:
        raise GitHubError("gh run view --log-failed timed out") from exc
    if res.returncode != 0:
        raise GitHubError(f"could not fetch failure log: {redact(res.stderr.strip())[:200]}")
    jobs: OrderedDict[str, list[str]] = OrderedDict()
    for raw in res.stdout.splitlines():
        parts = raw.split("\t", 2)
        job, text = (parts[0], parts[2]) if len(parts) == 3 else ("log", raw)
        text = _TS_RE.sub("", _ANSI_RE.sub("", text)).rstrip()
        jobs.setdefault(job, []).append(text)
    blocks = [f"=== job: {name} ===\n" + "\n".join(lines[-max_lines_per_job:])
              for name, lines in jobs.items()]
    text = redact("\n".join(blocks))
    return text if len(text) <= max_chars else "...[truncated]\n" + text[-max_chars:]


def _is_no_log_error(exc: GitHubError) -> bool:
    msg = str(exc).lower()
    return "log not found" in msg or "no steps" in msg or "no step" in msg


def fetch_infra_cause(run: RunInfo, runner: Runner, repo: Path | None = None) -> str:
    """Used when no job log exists (e.g. hosted runners disabled: jobs fail with no steps).
    Reads the check-run annotations of the failed jobs and returns their masked messages,
    or "" when none can be found. Never raises."""
    try:
        jobs = run.jobs
        if not any(j.job_id for j in jobs):
            data = _gh_json(runner, ["run", "view", str(run.run_id), "--json", "jobs"], repo)
            jobs = _run_info(data or {}, run.run_id).jobs
        failed = [j for j in jobs if j.job_id and j.conclusion not in ("success", "skipped")]
        messages: list[str] = []
        for job in failed:
            path = f"repos/{{owner}}/{{repo}}/check-runs/{job.job_id}/annotations"
            items = _gh_json(runner, ["api", path], repo)
            for item in items if isinstance(items, list) else []:
                msg = " ".join(str(item.get("message") or "").split())
                if msg and msg not in messages:
                    messages.append(msg)
    except (ShipItError, subprocess.TimeoutExpired, AttributeError, TypeError, ValueError):
        return ""
    return redact(" | ".join(messages))[:600]


# --- FR-16: propose a fix -------------------------------------------------------------------

def build_fix_prompt(ctx: HealContext, log: str, attempt: int,
                     previous: list[AppliedFix]) -> str:
    skill = "python-ci" if ctx.profile.stack == "python" else "node-ci"
    prev = "\n".join(f"- attempt {f.n}: {', '.join(f.files) or 'no files'} -> {f.result}"
                     for f in previous) or "none"
    return (f"CI failed (attempt {attempt}/{ctx.max_attempts}). Stack skill: {skill}.\n"
            f"Profile: {ctx.profile.to_json()}\n"
            f"Allowed paths: {', '.join(config.FIX_ALLOWLIST)}\n"
            f"Previous fixes (do not repeat):\n{prev}\n"
            f"Failure log (truncated, redacted):\n{log}\n")


def parse_fix_response(text: str) -> FixProposal:
    """DIAGNOSIS JSON block plus 0-3 FILE blocks; CopilotOutputError if malformed."""
    from shipit.copilot_client import extract_block
    raw = extract_block(text, "DIAGNOSIS")
    if raw is None:
        raise CopilotOutputError("ci-fixer response has no DIAGNOSIS block")
    try:
        data = json.loads(raw)
        diag = Diagnosis(**{k: v for k, v in data.items() if k in Diagnosis.model_fields})
    except (ValueError, TypeError) as exc:
        raise CopilotOutputError(f"ci-fixer DIAGNOSIS is invalid: {exc}") from exc
    return FixProposal(diagnosis=diag, files=extract_files(text))


def propose_fix(ctx: HealContext, log: str, attempt: int, previous: list[AppliedFix],
                client: CopilotClient | None,
                usages: list[UsageRecord] | None = None) -> FixProposal:
    """Attempt 1 uses the cheap model, later attempts the stronger one. One retry on malformed
    output. `client=None` (offline) or Copilot unavailable falls back to rules_fixer (FR-22)."""
    if client is None:
        return rules_fix(log, ctx.repo, ctx.profile)
    prompt = build_fix_prompt(ctx, log, attempt, previous)
    if not check_payload_budget("fixer", estimate_tokens(prompt)):
        prompt = build_fix_prompt(ctx, log[-8000:], attempt, previous)
    first, retry = ctx.fix_models
    models = [(first or config.FIX_MODEL_FIRST) if attempt == 1 else
              (retry or config.FIX_MODEL_RETRY), retry or config.FIX_MODEL_RETRY]
    for model in models:
        try:
            res = client.run(fixer_call(prompt, attempt, model=model))
            if usages is not None:
                usages.append(res.usage)
            return parse_fix_response(res.text)
        except CopilotOutputError as exc:
            prompt += f"\nYour previous reply was malformed ({exc}). Follow the contract exactly.\n"
        except CopilotUnavailableError:
            break
    return rules_fix(log, ctx.repo, ctx.profile)


# --- heal -----------------------------------------------------------------------------------

def _apply(repo: Path, files: dict[str, str]) -> dict[str, bytes | None]:
    """Write files; returns the original bytes (None = did not exist) for an exact revert.

    A file that used CRLF keeps CRLF when the new content is LF-only.
    """
    originals: dict[str, bytes | None] = {}
    try:
        for rel, content in files.items():
            target = repo / rel
            old = target.read_bytes() if target.is_file() else None
            originals[rel] = old
            data = content.encode("utf-8")
            if old is not None and b"\r\n" in old and b"\r\n" not in data:
                data = data.replace(b"\n", b"\r\n")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    except Exception:
        _revert(repo, originals)
        raise
    return originals


def _revert(repo: Path, originals: dict[str, bytes | None]) -> None:
    for rel, old in originals.items():
        target = repo / rel
        if old is None:
            target.unlink(missing_ok=True)
        else:
            target.write_bytes(old)


def _wait_rerun_started(run_id: int, runner: Runner, repo: Path | None) -> bool:
    """After `gh run rerun`, wait until the run leaves `completed` (bounded). False = never did."""
    deadline = _now() + RERUN_START_TIMEOUT_S
    while _now() < deadline:
        data = _gh_json(runner, ["run", "view", str(run_id), "--json", "status"], repo)
        if (data or {}).get("status") != "completed":
            return True
        _sleep(3)
    return False


def heal(ctx: HealContext, runner: Runner, client: CopilotClient | None, ui=None,
         usages: list[UsageRecord] | None = None) -> HealOutcome:
    """Self-heal state machine (DESIGN 7.1). The caller passes a red run in `ctx.run`.

    Attempts are capped at min(ctx.max_attempts, 3). Guard rejection or an app-code fix ends
    the loop as NEEDS_HUMAN without touching the tree (FR-18). A push is never followed by
    another push without a run result in between. Returns the outcome; the caller posts the
    give-up comment (FR-19).
    """
    cap = max(0, min(ctx.max_attempts, config.MAX_HEAL))
    run = ctx.run
    fixes: list[AppliedFix] = []
    diagnosis: Diagnosis | None = None
    log = ""

    def say(msg: str) -> None:
        if ui is not None:
            ui.info(msg)

    def outcome(green: bool, reason: str = "", needs_human: bool = False,
                infra_cause: str = "", guard_rejected: bool = False) -> HealOutcome:
        return HealOutcome(green=green, attempts=len(fixes), fixes=fixes,
                           last_diagnosis=diagnosis, run_url=run.url, needs_human=needs_human,
                           guard_rejected=guard_rejected,
                           reason=reason, log_excerpt=log[-3000:], infra_cause=infra_cause)

    if run.conclusion == "success":
        return outcome(True)
    if run.conclusion in _UNFIXABLE_CONCLUSIONS or run.status != "completed":
        return outcome(False, f"run ended with {run.conclusion or run.status}; not fixable")

    while True:
        try:
            log = fetch_failure_log(run.run_id, runner, repo=ctx.repo)
        except GitHubError as exc:
            if not fixes and _is_no_log_error(exc):
                # no job log on the first run: the jobs never ran a step, so this is not
                # CI-fixable; no fixer call
                cause = fetch_infra_cause(run, runner, ctx.repo)
                if cause:
                    return outcome(False, "CI infrastructure failure, not fixable by changing "
                                   "the workflow; no heal attempted", needs_human=True,
                                   infra_cause=cause)
                return outcome(False, "no job log is available (jobs failed before running any "
                               "step); not fixable by ShipIt, no heal attempted",
                               needs_human=True)
            _sleep(5)  # one retry: after a fix the log may just not be published yet
            try:
                log = fetch_failure_log(run.run_id, runner, repo=ctx.repo)
            except GitHubError as exc2:
                done = (f"after {len(fixes)} fix attempt(s)" if fixes else "no heal attempted")
                return outcome(False, f"could not fetch the failure log ({redact(str(exc2))[:200]}"
                               f"); giving up, {done}", needs_human=True)
        if len(fixes) >= cap:
            return outcome(False, "heal disabled (--no-heal)" if cap == 0
                           else f"reached the cap of {cap} attempt(s)")
        k = len(fixes) + 1
        say(f"ci-fixer proposing patch (attempt {k}/{cap})")
        proposal = propose_fix(ctx, log, k, fixes, client, usages)
        diagnosis = proposal.diagnosis

        if diagnosis.category == "infra-flaky":
            try:
                runner_res = runner.run(["gh", "run", "rerun", str(run.run_id), "--failed"],
                                        cwd=ctx.repo, timeout=GH_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                return outcome(False, "gh run rerun timed out")
            if runner_res.returncode != 0:
                return outcome(False, "gh run rerun failed")
            if not _wait_rerun_started(run.run_id, runner, ctx.repo):
                fixes.append(AppliedFix(n=k, files=[], result="re-run did not start"))
                return outcome(False, "re-run did not start within 60 s")
            fixes.append(AppliedFix(n=k, files=[], result="re-ran failed jobs (infra flake)"))
        else:
            verdict = check_patch(ctx.repo, proposal.files)
            if decide_fix(verdict, diagnosis.touches_app_code or not diagnosis.fixable) != APPLY:
                why = "; ".join(f"{p}: {r}" for p, r in verdict.rejected) or "no allowed fix"
                if diagnosis.touches_app_code or verdict.touches_app_code:
                    why = "application code change needed. " + why
                return outcome(False, why, needs_human=True,
                               guard_rejected=bool(verdict.rejected))

            originals = _apply(ctx.repo, verdict.allowed)
            files = list(verdict.allowed)
            workflows = [f for f in files if f.startswith(".github/workflows/")]
            bad = [f for f in workflows
                   if not validate_workflow(ctx.repo / f, runner).ok]
            if bad:
                _revert(ctx.repo, originals)
                fixes.append(AppliedFix(n=k, files=files, result="reverted: actionlint failed"))
                continue
            try:
                sha = commit_and_push_fix(ctx.repo, ctx.branch, ctx.default_branch, files,
                                          diagnosis.commit_subject, diagnosis.summary, runner,
                                          attempt=k)
            except ShipItError:
                _revert(ctx.repo, originals)
                raise
            fixes.append(AppliedFix(n=k, files=files, result="pushed, awaiting CI", sha=sha))
            run = find_run(ctx.branch, sha, runner, repo=ctx.repo)

        run = wait_for_run(run.run_id, runner, repo=ctx.repo)
        if run.status != "completed":
            fixes[-1].result = "timed out waiting for CI"
            return outcome(False, "timed out waiting for CI (15 min cap)")
        if run.conclusion == "success":
            fixes[-1].result = "green"
            return outcome(True)
        fixes[-1].result = f"still red ({run.conclusion})"
        if run.conclusion in _UNFIXABLE_CONCLUSIONS:
            return outcome(False, f"run ended with {run.conclusion}; not fixable")


_MENTION_RE = re.compile(r"@(?=[A-Za-z0-9_])")


def _defang(text: str) -> str:
    """Stop `@user` / `@org/team` mentions in quoted log text from notifying anyone."""
    return _MENTION_RE.sub("@\u200b", text)


def _safe_excerpt(text: str) -> str:
    """For the fenced block: remove backtick runs so the content cannot close the fence."""
    return _defang(re.sub(r"`{3,}", "", text))


def _safe_quote(text: str) -> str:
    """For the one-line blockquote: no backticks, no line breaks that would leave the quote."""
    return _defang(" ".join(text.replace("`", "'").split()))


def post_giveup_comment(pr_number: int, outcome: HealOutcome, runner: Runner, artifacts: Path,
                        *, default_branch: str = "main", repo: Path | None = None) -> str:
    """FR-19: render the diagnosis once and `gh pr comment <n> --body-file`. Returns the text."""
    text = render("pr_comment_giveup.md.j2", attempts=outcome.attempts, run_url=outcome.run_url,
                  d=outcome.last_diagnosis, reason=outcome.reason,
                  needs_human=outcome.needs_human, fixes=outcome.fixes,
                  infra_cause=_safe_quote(redact(outcome.infra_cause)),
                  log_excerpt=_safe_excerpt(redact(outcome.log_excerpt)),
                  max_attempts=config.MAX_HEAL,
                  default_branch=default_branch)
    artifacts.mkdir(parents=True, exist_ok=True)
    body = artifacts / "pr-comment.md"
    body.write_text(text, encoding="utf-8")
    try:
        res = runner.run(["gh", "pr", "comment", str(pr_number), "--body-file", str(body)],
                         cwd=repo, timeout=GH_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        raise GitHubError("gh pr comment timed out") from exc
    if res.returncode != 0:
        raise GitHubError(f"could not post PR comment: {redact(res.stderr.strip())[:200]}")
    return text
