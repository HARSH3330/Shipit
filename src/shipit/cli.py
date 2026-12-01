"""CLI entrypoint: wires run/detect/doctor over the pipeline modules (FR-7, FR-10, FR-14)."""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from shipit import __version__, config, deploy, masking
from shipit.copilot_client import CopilotClient
from shipit.detector import detect, write_profile
from shipit.errors import AbortedError, PreflightError, ShipItError
from shipit.generator import render_workflow, workflow_path, write_workflow
from shipit.models import HealContext, HealOutcome, cd_supported, pages_url
from shipit.planner import plan
from shipit.preflight import run_preflight
from shipit.runner import Runner
from shipit.shipper import find_open_shipit_pr, ship
from shipit.state import RunState
from shipit.tokens import (
    build_report,
    format_report,
    pr_body_line,
    whole_repo_baseline,
    write_summary,
)
from shipit.ui import UI, format_duration
from shipit.validator import validate_workflow
from shipit.visualiser import show, to_mermaid, write_preview
from shipit.watcher import find_run, heal, post_giveup_comment, wait_for_run

ASSETS_ROOT = Path(__file__).resolve().parents[2]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="shipit", description="One command from repo to green CI.")
    p.add_argument("--version", action="version", version=f"shipit {__version__}")
    sub = p.add_subparsers(dest="command")
    for name in ("run", "detect", "doctor", "deploy-status"):
        sp = sub.add_parser(name)
        sp.add_argument("--repo", default=".")
    run = sub.choices["run"]
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--offline-agent", action="store_true")
    run.add_argument("--no-heal", action="store_true")
    run.add_argument("--max-heal", type=int, default=3)
    run.add_argument("--no-watch", action="store_true")
    run.add_argument("--yes", action="store_true")
    run.add_argument("--stack", choices=["python", "node"])
    run.add_argument("--base")
    run.add_argument("--plan-model")
    run.add_argument("--fix-model")
    run.add_argument("--verbose", action="store_true")
    run.add_argument("--no-color", action="store_true")
    run.add_argument("--deploy", action="store_true")
    run.add_argument("--auto-merge", action="store_true")
    return p


def _log(repo: Path, step: str, **fields: object) -> None:
    try:
        masking.log_event(repo, step, **fields)
        masking.exclude_shipit_dir(repo)
    except OSError:
        pass


def cmd_detect(args: argparse.Namespace, ui: UI) -> int:
    repo = Path(args.repo).resolve()
    profile = detect(repo)
    _log(repo, "detect", stack=profile.stack)
    print(masking.mask(profile.to_json()))
    return 0


def cmd_doctor(args: argparse.Namespace, ui: UI, runner: Runner) -> int:
    repo = Path(args.repo).resolve()
    report = run_preflight(repo, runner, need_github=True, need_ai=True, allow_dirty=True)
    for name, passed, detail in report.checks:
        ui.line("ok" if passed else "fail", f"{name}: {detail}")
    for w in report.warnings:
        ui.line("warn", w)
    _log(repo, "doctor", ok=report.ok)
    return 0


def cmd_run(args: argparse.Namespace, ui: UI, runner: Runner) -> int:
    if args.auto_merge and not args.deploy:  # FR-30: before any change or side effect
        raise PreflightError("--auto-merge requires --deploy", hint="re-run with --deploy")
    repo = Path(args.repo).resolve()
    state = RunState(repo)
    state.update(dry_run=bool(args.dry_run))
    original: list[tuple[str, bool]] = []  # (branch or commit sha, detached)
    try:
        return _cmd_run(args, ui, runner, state, original)
    except BaseException as exc:
        aborted = isinstance(exc, (AbortedError, KeyboardInterrupt))
        state.update(status="aborted" if aborted else "error", error=str(exc)[:300])
        raise
    finally:
        if original and not args.dry_run:
            _restore_branch(repo, original[0][0], runner, ui, detached=original[0][1])


def _restore_branch(repo: Path, original: str, runner: Runner, ui: UI,
                    detached: bool = False) -> None:
    """Switch back to the user's branch, or to the recorded commit when HEAD was detached
    (plain `git switch`, never forced: local changes or commits on the shipit/* branch are
    kept, never discarded)."""
    argv = ["git", "switch", "--detach", original] if detached else ["git", "switch", original]
    try:
        cur = runner.run(["git", "branch", "--show-current"], cwd=repo, timeout=30).stdout.strip()
        if not cur or cur == original:
            return
        res = runner.run(argv, cwd=repo, timeout=30)
        if res.returncode != 0:
            ui.line("warn", f"could not switch back to `{original}` (still on `{cur}`): "
                            f"{masking.mask(res.stderr.strip())[:200]}")
    except (subprocess.TimeoutExpired, OSError):
        ui.line("warn", f"could not switch back to `{original}`; run `{' '.join(argv)}`")


def _elapsed_summary(ui: UI, elapsed: float, pr_number: int | None, reason: str) -> None:
    """Summary for runs that never waited on CI: elapsed only, time to green not measured."""
    pr = f"PR #{pr_number}" if pr_number is not None else "no PR"
    sep = ui.glyphs["dot"]
    ui.info(f"Summary   elapsed {format_duration(elapsed)} {sep} time to green not measured "
            f"({reason}) {sep} {pr} {sep} main untouched")


def _cmd_run(args: argparse.Namespace, ui: UI, runner: Runner, state: RunState,
             original: list[tuple[str, bool]]) -> int:
    start = time.monotonic()
    repo = Path(args.repo).resolve()
    shipit_dir = repo / config.SHIPIT_DIR
    dry = args.dry_run
    total = 6 if dry else 8
    if args.auto_merge and not dry:
        total += 3

    state.update(stage="preflight")
    with ui.step(1, total, "Preflight") as s:
        report = run_preflight(repo, runner, need_github=not dry, need_ai=not args.offline_agent)
        for w in report.warnings:
            s.warn(w)
        s.ok("checks passed")
    _log(repo, "preflight", dry_run=dry)

    if not (args.yes or dry or ui.tty):  # FR-7: fail before any change
        raise PreflightError("confirmation required without a TTY", hint="re-run with --yes")

    base = args.base or report.default_branch or "main"
    if report.current_branch:
        original.append((report.current_branch, False))
    elif not dry:  # detached HEAD: remember the commit so it can be restored
        head = runner.run(["git", "rev-parse", "HEAD"], cwd=repo, timeout=30).stdout.strip()
        if head:
            original.append((head, True))

    if not dry:  # FR-12: an open shipit/* PR ends the run before detect/Copilot spend tokens
        existing = find_open_shipit_pr(repo, runner)
        if existing:
            elapsed = time.monotonic() - start
            ui.line("ok", f"open ShipIt PR already exists: {existing[0]}")
            ui.info(existing[0])
            state.update(stage="done", status="shipped", base=base, branch=existing[2],
                         pr_url=existing[0], pr_number=existing[1],
                         timings={"elapsed_s": round(elapsed, 2), "time_to_green_s": None})
            _log(repo, "ship", pr=existing[1], branch=existing[2], existing=True)
            _elapsed_summary(ui, elapsed, existing[1], "existing PR")
            return 0

    state.update(stage="detect", base=base)
    with ui.step(2, total, "Detect stack") as s:
        profile = detect(repo, stack_override=args.stack, default_branch=base)
        write_profile(profile, repo)
        masking.exclude_shipit_dir(repo)
        s.ok(f"{profile.stack} / {profile.package_manager}")
    _log(repo, "detect", stack=profile.stack)
    deploy_on = bool(args.deploy)
    if deploy_on and not cd_supported(profile.stack, profile.framework):
        ui.info("CD not supported for this stack yet, running CI only")
        deploy_on = False
    site_url = _pages_url_from_origin(repo, runner) if deploy_on else None
    auto_merge = bool(args.auto_merge) and deploy_on

    state.update(stage="plan", stack=profile.stack)
    use_ai = report.ai_available and not args.offline_agent
    client = CopilotClient(runner, repo, ASSETS_ROOT, shipit_dir) if use_ai else None
    with ui.step(3, total, "Plan pipeline") as s:
        result = plan(profile, client, offline=not use_ai, model=args.plan_model,
                      **({"deploy": True} if deploy_on else {}))
        spec, pr = result.spec, result.pr
        masking.write_artifact(repo, "pipeline.spec.json", spec.model_dump_json(indent=2))
        s.ok(f"planned by {result.source}")
        if result.fallback_reason:
            s.warn(result.fallback_reason)
    _log(repo, "plan", source=result.source)
    if deploy_on and not any(s.cd or s.kind == "deploy" for s in spec.stages):
        if auto_merge:  # nothing has changed yet: fail before shipping
            raise ShipItError("CD not possible: no build stage",
                              hint="add a build script, or re-run without --auto-merge")
        ui.info("CD not possible: no build stage, running CI only")
        deploy_on = False

    state.update(stage="visualise", planner=result.source)
    with ui.step(4, total, "Visualise") as s:
        show(spec, ui.console)
        write_preview(spec, profile, shipit_dir)
        s.ok(".shipit/pipeline.md")

    state.update(stage="validate")
    with ui.step(5, total, "Generate and validate") as s:
        rendered = render_workflow(spec, profile, **({"deploy": True} if deploy_on else {}))
        generated = masking.write_artifact(repo, "ci.generated.yml", rendered)
        lint = validate_workflow(generated, runner)
        s.ok(f"actionlint clean {lint.actionlint_version}".strip())
    _log(repo, "validate", ok=True)

    tokens = build_report(whole_repo_baseline(repo, runner), result.payload_tokens,
                          [result.usage] if result.usage else [], offline=result.source == "rules")
    for line in format_report(tokens):
        ui.info(line)
    tokens_line = pr_body_line(tokens)
    state.update(tokens=tokens.to_summary())
    mermaid = to_mermaid(spec)

    if dry:
        # real workflow path so the printed `git add` matches a real run; nothing is written
        sres = ship(repo, profile, spec, pr, workflow_path(repo, profile), mermaid, tokens_line,
                    runner, base, dry_run=True, **_deploy_kwargs(deploy_on, site_url))
        ui.line("ok", "dry-run: commands that would run")
        for cmd in sres.commands:
            ui.info(cmd)
        write_summary(repo, tokens, {"dry_run": True})
        elapsed = time.monotonic() - start
        state.update(stage="done", status="dry-run",
                     timings={"elapsed_s": round(elapsed, 2), "time_to_green_s": None})
        _elapsed_summary(ui, elapsed, None, "dry-run")
        return 0

    with ui.step(6, total, "Confirm") as s:
        prompt_start = time.monotonic()
        if not ui.confirm("Proceed?"):
            raise AbortedError("declined at Proceed?")
        prompt_wait = time.monotonic() - prompt_start
        s.ok("confirmed")

    state.update(stage="ship")
    with ui.step(7, total, "Ship") as s:
        wf_target = workflow_path(repo, profile)
        workflow = write_workflow(repo, generated.read_text(encoding="utf-8"), profile)
        try:
            sres = ship(repo, profile, spec, pr, workflow, mermaid, tokens_line, runner,
                        base, actionlint_version=lint.actionlint_version,
                        started_at=start + prompt_wait,  # run start minus the prompt wait
                        **_deploy_kwargs(deploy_on, site_url))
        except BaseException:
            _remove_if_untracked(repo, wf_target, runner)
            raise
        s.ok(sres.pr_url)
    _log(repo, "ship", pr=sres.pr_number, branch=sres.branch)
    state.update(stage="watch", branch=sres.branch, pr_url=sres.pr_url, pr_number=sres.pr_number,
                 timings={"ship_done_s": round(time.monotonic() - start, 2)})
    if sres.existing or args.no_watch:
        write_summary(repo, tokens, {"pr": sres.pr_number})
        elapsed = time.monotonic() - start
        state.update(stage="done", status="shipped",
                     timings={"elapsed_s": round(elapsed, 2), "time_to_green_s": None})
        _elapsed_summary(ui, elapsed, sres.pr_number,
                         "existing PR" if sres.existing else "--no-watch")
        return 0

    cap = 0 if args.no_heal else max(0, min(args.max_heal, config.MAX_HEAL))
    fixes = 0
    run_url = ""
    needs_human = False
    guards_ok = True
    green_sha = sres.commit_sha
    merged: _Live | None = None
    exit_code: int | None = None
    try:
        with ui.step(8, total, "Watch CI") as s:
            run = find_run(sres.branch, sres.commit_sha, runner, repo=repo)
            run_url = run.url
            state.update(run_id=run.run_id)
            run = wait_for_run(run.run_id, runner, repo=repo,
                               on_update=lambda r: ui.info(f"run {r.run_id}: {r.status}"))
            run_url = run.url or run_url
            green = run.conclusion == "success"
            if green:
                state.update(timings={"time_to_green_s": round(time.monotonic() - start, 2)})
            (s.ok if green else s.fail)(f"conclusion {run.conclusion or run.status}")
        if not green:
            state.update(stage="heal")
            ctx = HealContext(repo=repo, branch=sres.branch, default_branch=base,
                              pr_number=sres.pr_number, profile=profile, run=run,
                              max_attempts=cap, artifacts=shipit_dir,
                              fix_models=(args.fix_model, args.fix_model))
            outcome = heal(ctx, runner, client, ui)
            fixes = len(outcome.fixes)
            green = outcome.green
            needs_human = outcome.needs_human
            guards_ok = not outcome.guard_rejected
            green_sha = next((f.sha for f in reversed(outcome.fixes) if f.sha), green_sha)
            state.update(heal_attempts=outcome.attempts)
            if green:
                state.update(timings={"time_to_green_s": round(time.monotonic() - start, 2)})
            if not green:
                outcome.run_url = outcome.run_url or run_url
                post_giveup_comment(sres.pr_number, outcome, runner, shipit_dir,
                                    default_branch=base, repo=repo)
    except (ShipItError, subprocess.TimeoutExpired, OSError, ValueError) as exc:  # PR exists: report, comment, exit 3 (FR-19)
        _log(repo, "watch-error", error=str(exc))
        ui.error(exc if isinstance(exc, ShipItError) else ShipItError(f"timed out: {exc}"))
        green = False
        try:
            post_giveup_comment(sres.pr_number, HealOutcome(green=False, reason=str(exc),
                                                            run_url=run_url),
                                runner, shipit_dir, default_branch=base, repo=repo)
        except ShipItError as inner:
            ui.error(inner)
    if green and auto_merge:
        merged, exit_code = _merge_and_deploy(ui, runner, state, repo, sres.pr_number, base,
                                              site_url, guards_ok, needs_human, green_sha, start,
                                              total)
    _log(repo, "result", green=green, fixes=fixes)
    write_summary(repo, tokens, {"pr": sres.pr_number, "green": green, "auto_fixes": fixes})
    elapsed = time.monotonic() - start
    state.update(stage="done", status="green" if green else "failed", tokens=tokens.to_summary(),
                 timings={"elapsed_s": round(elapsed, 2),
                          "give_up_s": None if green else round(elapsed, 2)})
    if merged is None:
        ui.final_summary(elapsed, fixes, sres.pr_number, green)
    else:
        ui.final_summary(elapsed, fixes, sres.pr_number, green, live_url=merged.url)
    if exit_code is not None:
        return exit_code
    return 0 if green else 3


def _deploy_kwargs(deploy_on: bool, site_url: str | None) -> dict:
    return {"deploy": True, "pages_url": site_url} if deploy_on else {}


_REMOTE_RE = re.compile(r"github\.com[:/](?P<owner>[^/\s]+)/(?P<repo>[^/\s]+?)(?:\.git)?/?\s*$")


def _pages_url_from_origin(repo: Path, runner: Runner) -> str | None:
    """Pages URL from the origin remote; local git only, no network (also used by --dry-run)."""
    try:
        res = runner.run(["git", "remote", "get-url", "origin"], cwd=repo, timeout=30)
    except (subprocess.TimeoutExpired, OSError):
        return None
    m = _REMOTE_RE.search(res.stdout.strip()) if res.returncode == 0 else None
    return pages_url(m.group("owner"), m.group("repo")) if m else None


class _Live:
    def __init__(self, url: str) -> None:
        self.url = url


def _watch_deploy(ui: UI, runner: Runner, repo: Path, run_id: int) -> deploy.DeployResult:
    with ui.status("Deploying") as update:
        def on_update(info, elapsed: int) -> None:
            update(f"deploy run {run_id}: {info.status} ({format_duration(elapsed)})")
        return deploy.watch_deploy_run(runner, repo, run_id, on_update=on_update)


def _report_deploy_failure(ui: UI, runner: Runner, repo: Path,
                           result: deploy.DeployResult) -> None:
    if result.timed_out:
        ui.line("fail", "deploy did not finish within the watch limit")
    else:
        ui.line("fail", f"deploy {result.conclusion or result.run.status}")
    try:
        excerpt = deploy.deploy_failure_excerpt(runner, repo, result.run.run_id)
        if excerpt:
            ui.panel(excerpt, "deploy failure")
    except ShipItError as exc:
        ui.error(exc)


def _verify_and_print(ui: UI, url: str, sha: str, deploy_s: float, total_s: float) -> bool:
    if deploy.verify_live_sha(url, sha):
        for line in deploy.format_live_block(url, deploy.short_sha(sha), deploy_s,
                                             total_s).splitlines():
            ui.info(line)
        return True
    ui.info(f"{url}  deploy finished, CDN still updating")
    return False


def _merge_and_deploy(ui: UI, runner: Runner, state: RunState, repo: Path, pr_number: int,
                      base: str, site_url: str | None, guards_ok: bool, needs_human: bool,
                      green_sha: str, start: float, total: int) -> tuple[_Live | None, int]:
    """FR-30: conditions, confirm, merge via `gh pr merge`, watch deploy, verify live page.
    Returns (live info or None, exit code). Deploy failures are never healed."""
    n = total - 2
    state.update(stage="merge")
    try:
        with ui.step(n, total, "Merge") as s:
            info = deploy.fetch_pr_info(runner, repo, pr_number)
            checks = info.get("statusCheckRollup") or []
            reasons = deploy.check_merge_conditions(info, checks, guards_ok, needs_human, base,
                                                    green_sha)
            if reasons:
                for r in reasons:
                    s.fail(r)
                state.update(status="merge-blocked", error="; ".join(reasons)[:300])
                return None, 3
            if not ui.confirm("Merge and deploy?", default=False):
                raise AbortedError("declined at Merge and deploy?")
            sha = deploy.merge_pr(runner, repo, pr_number, green_sha)
            s.ok(f"merged PR #{pr_number} ({deploy.short_sha(sha)})")
        state.update(merge_sha=sha)
        with ui.step(n + 1, total, "Deploy") as s:
            run = deploy.find_deploy_run(runner, repo, sha, default_branch=base)
            state.update(deploy_run_id=run.run_id)
            result = _watch_deploy(ui, runner, repo, run.run_id)
            state.update(timings={"deploy_s": result.duration_s})
            if result.conclusion != "success":
                _report_deploy_failure(ui, runner, repo, result)
                state.update(status="deploy-failed")
                return None, 3
            s.ok(f"deploy succeeded in {format_duration(result.duration_s)}")
        url = site_url or deploy.get_pages_url(runner, repo)
        with ui.step(total, total, "Verify live"):
            live = _verify_and_print(ui, url, sha, result.duration_s, time.monotonic() - start)
        state.update(live_url=url, status="deployed" if live else "deployed-cdn-pending")
    except AbortedError:
        raise
    except (ShipItError, subprocess.TimeoutExpired, OSError) as exc:
        ui.error(exc if isinstance(exc, ShipItError) else ShipItError(f"timed out: {exc}"))
        state.update(status="deploy-failed")
        return None, 3
    try:
        res = runner.run(["gh", "pr", "comment", str(pr_number), "--body",
                          deploy.merged_comment_text(url, sha)], cwd=repo, timeout=60)
        if res.returncode != 0:
            ui.line("warn", "could not comment on the merged PR")
    except (subprocess.TimeoutExpired, OSError):
        ui.line("warn", "could not comment on the merged PR")
    return _Live(url), 0


def cmd_deploy_status(args: argparse.Namespace, ui: UI, runner: Runner) -> int:
    """FR-31: read-only; never merges, pushes or comments."""
    start = time.monotonic()
    repo = Path(args.repo).resolve()
    report = run_preflight(repo, runner, need_github=True, need_ai=False, allow_dirty=True)
    base = report.default_branch or "main"
    run = deploy.latest_deploy_run(runner, repo, base)
    result = _watch_deploy(ui, runner, repo, run.run_id)
    if result.conclusion != "success":
        _report_deploy_failure(ui, runner, repo, result)
        return 3
    sha = result.run.head_sha or run.head_sha
    url = _pages_url_from_origin(repo, runner) or deploy.get_pages_url(runner, repo)
    _verify_and_print(ui, url, sha, result.duration_s, time.monotonic() - start)
    _log(repo, "deploy-status", run=run.run_id)
    return 0


def _remove_if_untracked(repo: Path, path: Path, runner: Runner) -> None:
    """Undo our own workflow write when ship() failed before it was committed."""
    try:
        rel = path.relative_to(repo).as_posix()
        res = runner.run(["git", "status", "--porcelain", "--", rel], cwd=repo)
        if res.stdout.startswith("??") or res.stdout.startswith("A "):
            if res.stdout.startswith("A "):
                runner.run(["git", "reset", "-q", "--", rel], cwd=repo)
            path.unlink(missing_ok=True)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass


COMMANDS = ("run", "detect", "doctor", "deploy-status")


def main(argv: Sequence[str] | None = None, runner: Runner | None = None) -> int:
    """Entry point. ShipItError -> message + hint + its exit code; Ctrl-C -> 130; any other
    exception -> masked message, exit 1 (traceback with --verbose). `.git/info/exclude` gets
    `.shipit/` even on --dry-run; it is local metadata, never part of the work tree (FR-14)."""
    tokens = list(sys.argv[1:] if argv is None else argv)
    if not tokens or (tokens[0] not in COMMANDS and tokens[0] not in ("-h", "--help", "--version")):
        tokens = ["run", *tokens]
    args = build_parser().parse_args(tokens)
    command = args.command
    ui = UI(no_color=getattr(args, "no_color", False), verbose=getattr(args, "verbose", False),
            assume_yes=getattr(args, "yes", False))
    repo = Path(args.repo).resolve()
    if command == "run" and args.auto_merge and not args.deploy:  # FR-30: exit 2, no side effects
        return ui.error(PreflightError("--auto-merge requires --deploy",
                                       hint="re-run with --deploy"))
    runner = runner or Runner(repo / config.SHIPIT_DIR)
    try:
        if command == "detect":
            return cmd_detect(args, ui)
        if command == "doctor":
            return cmd_doctor(args, ui, runner)
        if command == "deploy-status":
            return cmd_deploy_status(args, ui, runner)
        return cmd_run(args, ui, runner)
    except ShipItError as exc:
        _log(repo, "error", error=str(exc))
        return ui.error(exc)
    except subprocess.TimeoutExpired as exc:
        return ui.error(ShipItError(f"command timed out: {masking.mask(str(exc.cmd))}"))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001 - last-resort handler, output is masked
        _log(repo, "error", error=str(exc))
        return ui.error(exc)


