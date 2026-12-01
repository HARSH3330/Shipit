# ShipIt rehearsal transcript

Built from real captured output: `docs/e2e-*.txt` (live run, 2026-11-30, private repos under `harsh-shah_signify`) and two `--dry-run --offline-agent` runs made while writing this file against the local `demo-py-broken` and `demo-next-app` repos (clean trees, stayed on `main`, nothing pushed). Output is copied, not invented; `�` in some captured lines is a cp1252 pipe artefact for `·`.

## What is verified and what is not
| Claim | Status |
|---|---|
| Detect, plan (real Copilot, `claude-haiku-5.5`), actionlint, push, PR, run discovery on all 3 repos | **Verified live** |
| Idempotency: re-run with PR #1 open creates nothing (exit 0, prints PR URL) | **Verified live** |
| `--dry-run --offline-agent`: no network/Copilot/`gh` login needed, nothing written outside `.shipit/` | **Verified** (runs below) |
| Give-up path (exit 3, comment on PR) when CI is red and not healable | **Verified live**, but only because of an infra failure (see below) |
| **Green CI** on any demo repo | **Not verified.** Blocked by org policy |
| **ci-fixer healing a real failure** (`demo-py-broken`: `ModuleNotFoundError: yaml` -> fix `requirements.txt`) | **Not verified live.** Blocked by org policy; covered only by fakes |
| Branch restore, early open-PR check, annotation in give-up comment | In code and unit-tested; **not re-run live** after the change |
| Screen-recorded backup video | **Not made** (manual human step, `docs/DEMO.md`) |

### The blocker
Every job on all 3 repos failed within 3 s with no steps. The check-run annotation: *"GitHub Actions hosted runners are disabled for this repository ... contact your GitHub Enterprise Administrator."* (`actions/permissions` says `enabled: true`; an enterprise policy blocks hosted runners.) ShipIt cannot fix this (PLAN §9: not CI-fixable). Live runs: `demo-py-fastapi` run 46402570178, `demo-next-app` 46403001644, `demo-py-broken` 46403183702, all `failure`, 0 heal attempts.

Options to unblock (a human has to do one):
1. **Self-hosted runner**: register a runner on each demo repo (Settings > Actions > Runners). The generated workflow uses `runs-on: ubuntu-latest` (hosted label), so the runner must be given that label, or the workflow edited to the runner's labels; either is a manual step that ShipIt does not do today. Not tried.
2. **An allowed repo or org**: copy the three demo repos (`python demo/make_demo_repos.py <dir>`) to a personal account or an org where hosted runners are allowed, push, and re-run. Not tried.
3. **Ask the Enterprise administrator** to allow hosted runners for these repos.
4. **Local deterministic heal rehearsal** (works today, no network): see the last section.

## Rehearsal 1: `demo-next-app`, real run (captured, `docs/e2e-demo-next-app.txt`)
Command: `shipit` (answer `Y`). Output (copied):
```
[1/8] Preflight
  [ok] checks passed
[2/8] Detect stack
  [ok] node / npm
[3/8] Plan pipeline
  [ok] planned by copilot
[4/8] Visualise
Layer 1: [lint]  [test]
Layer 2: [build]
Dependencies: lint -> build, test -> build
  [ok] .shipit/pipeline.md
[5/8] Generate and validate
  [ok] actionlint clean 1.7.12
Token meter
  Whole-repo context (est.)          285 tok   10 files   [git ls-files, no lockfiles]
  ShipIt payload (est.)              171 tok   profile + instructions   ->  40.0% less repo context
  Copilot billed (measured)       15,833 in · 854 out   2 calls · claude-haiku-5.5
[6/8] Confirm
  [ok] confirmed
[7/8] Ship
  [ok] https://github.com/harsh-shah_signify/demo-next-app/pull/1
[8/8] Watch CI
run 46403001644: completed
  [x] conclusion failure
[x] could not fetch failure log: log not found: 141794012266
  -> next: rerun with --verbose and check .shipit/logs/shipit.log
Summary   time of failure 1 m 17 s | auto-fixes 0 | PR #1 | main untouched
```
Read it honestly: everything up to `Ship` is the real happy path. `Watch CI` shows a **red run caused by the disabled hosted runners**, not by the workflow. That capture predates the Wave 3 follow-up; the give-up comment now carries the run URL and the job annotation message (see `src/shipit/watcher.py`, `src/shipit/templates/pr_comment_giveup.md.j2`), which is not in this transcript.

## Rehearsal 2: `demo-py-broken`, real run (captured, `docs/e2e-demo-py-broken.txt`)
Same steps; planner `copilot`, Python/pip, layers `[lint] [test]`, token meter `200 tok / 11 files` vs payload `188 tok` (6.0% less), billed `15,889 in · 1,169 out`, PR #1, run 46403183702, `conclusion failure`, `auto-fixes 0`, exit 3. The intended story (red `ModuleNotFoundError: yaml` -> diagnosis -> fix `requirements.txt` -> green) **did not happen live**: the run never started a step, so there was no log to diagnose.

## Rehearsal 3: idempotent re-run (captured, `docs/e2e-fastapi-rerun.txt`)
PR #1 already open. Output ended with:
```
[7/8] Ship
  [ok] https://github.com/harsh-shah_signify/demo-py-fastapi/pull/1
Summary   elapsed 30 s | time to green not measured (existing PR) | PR #1 | main untouched
```
At that time detect and the Copilot planner ran before the check (about 16k billed tokens). The code now checks for an open `shipit/*` PR right after preflight (`src/shipit/cli.py`, "FR-12" block), before detect and Copilot; this was **not re-run live**.

## Rehearsal 4: dry run, no network (works on stage with no Wi-Fi)
Command: `python -m shipit run --dry-run --offline-agent --no-color` in `demo-py-broken` (real output, exit 0; the branch name carries the run time):
```
[1/6] Preflight
  [ok] checks passed
[2/6] Detect stack
  [ok] python / pip
[3/6] Plan pipeline
  [ok] planned by rules
[4/6] Visualise
Layer 1: [lint]  [test]
Dependencies: none (all stages run in parallel)
  [ok] .shipit/pipeline.md
[5/6] Generate and validate
  [ok] actionlint clean 1.7.12
Token meter
  Whole-repo context (est.)          200 tok   11 files   [git ls-files, no lockfiles]
  ShipIt payload (est.)                0 tok   profile + instructions   ->  100.0% less repo context
  Copilot billed (measured)     n/a (offline)
  [ok] dry-run: commands that would run
git switch -c shipit/add-ci-20261130-104852
git add -- .github/workflows/ci.yml
git commit -F .shipit/commit-msg.txt
git push -u origin HEAD:refs/heads/shipit/add-ci-20261130-104852
gh pr create --base main --head shipit/add-ci-20261130-104852 --title "ci: add GitHub Actions CI pipeline" --body-file .shipit/pr-body.md
Summary   elapsed 0.7 s | time to green not measured (dry-run) | no PR | main untouched
```
Afterwards `git status` was clean and the branch still `main`. `.shipit/state.json` ended with `"stage": "done"`, `"status": "dry-run"`, `"planner": "rules"`, `"timings": {"elapsed_s": 0.71, "time_to_green_s": null}`. The payload "100% less" is an artefact of the offline rules planner sending nothing to an agent; do not quote it as a saving.

The same command on `demo-next-app` printed `node / npm`, layers `[lint] [test]` then `[build]`, `actionlint clean 1.7.12`, `285 tok / 10 files`, and exit 0 with the tree clean on `main`.

## Rehearsal 5: local deterministic heal (no GitHub, no Copilot)
Shows the heal loop, 3-attempt cap, guards and push-only-to-branch behaviour with fakes. This is **simulated**: no real CI run, no real Copilot. It is a rehearsal of the logic, not evidence of a live green.
```powershell
pip install -e .[dev]
pytest tests\test_integration_watch_heal.py -v
```
Cases to point at (`tests/test_integration_watch_heal.py`):
- `test_heal_green_on_attempt_one_pushes_only_to_branch`: a fake fixer appends `PyYAML` to `requirements.txt`, one push to `HEAD:refs/heads/<shipit branch>`, no `--force`, green on attempt 1 (the `demo-py-broken` story).
- `test_heal_red_three_times_gives_up_at_cap_with_comment`: 3 pushes, then stops, one PR comment.
- `test_heal_uses_cheap_model_first_then_stronger`, `test_heal_app_code_proposal_needs_human_no_push_no_write`, `test_heal_guard_rejects_disallowed_paths`, `test_heal_never_pushes_when_branch_is_default`, `test_heal_infra_flaky_reruns_then_gives_up_at_cap`, `test_heal_cancelled_run_is_not_fixable`, `test_heal_timeout_waiting_for_ci`.

Full suite at the time of writing: 257 tests passed (no failures), `ruff check .` clean.

## Housekeeping before a real rehearsal
- `demo\reset.ps1` (preview by default; `-Confirm` to apply) closes the shipit PRs, deletes `shipit/*` branches and returns to `main`. Its preview was run; `-Confirm` was not. See `demo/README.md`.
- On this machine Git Credential Manager has no valid EMU credential; run `gh auth setup-git` before pushing.
- `copilot` on PATH may resolve to the VS Code shim; ShipIt now prefers the native npm binary (E2E-REPORT bug 1).
