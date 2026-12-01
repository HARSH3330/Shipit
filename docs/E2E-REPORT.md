# ShipIt live E2E report (2026-11-30)

Operator: test-engineer/shipper. Approved scope: the 3 private demo repos under `harsh-shah_signify`. Raw console output: `docs/e2e-*.txt`.

## Verdict
ShipIt's pipeline works end to end up to a green-run check: detect, real Copilot planning, actionlint, push, PR, run discovery and the give-up comment all worked on all 3 repos. **CI could not go green on any repo for an environmental reason, not a ShipIt fault:** every job failed within 3 s with no steps. The check-run annotation says: *"GitHub Actions hosted runners are disabled for this repository. ... contact your GitHub Enterprise Administrator."* (`actions/permissions` shows `enabled: true`; the hosted runners are blocked by an enterprise policy.) This is not CI-fixable per PLAN §9. Green CI and ci-fixer healing remain **unverified live** and need an enterprise admin to enable hosted runners (or a self-hosted runner).

## Per-repo results
| Repo | Planner | Exit | PR | Run | Conclusion | Heal attempts | Wall clock |
|---|---|---|---|---|---|---|---|
| demo-py-fastapi | rules (1st run, bug 2); copilot on rerun | 3 | https://github.com/harsh-shah_signify/demo-py-fastapi/pull/1 | https://github.com/harsh-shah_signify/demo-py-fastapi/actions/runs/46402570178 | failure (infra) | 0 | 45 s |
| demo-next-app | copilot (claude-haiku-5.5) | 3 | https://github.com/harsh-shah_signify/demo-next-app/pull/1 | https://github.com/harsh-shah_signify/demo-next-app/actions/runs/46403001644 | failure (infra) | 0 | 79 s |
| demo-py-broken | copilot (claude-haiku-5.5) | 3 | https://github.com/harsh-shah_signify/demo-py-broken/pull/1 | https://github.com/harsh-shah_signify/demo-py-broken/actions/runs/46403183702 | failure (infra) | 0 | 65 s |

Each PR holds one commit on a `shipit/add-ci-<UTC>` branch; main is untouched. Each PR got one give-up comment (FR-19): "could not get CI green after 0 attempt(s) ... log not found: <job id>". PRs were not deleted.

## Token meter (copied from output)
- demo-py-fastapi (rules run): whole-repo 204 tok, payload 0 tok, Copilot n/a (offline fallback).
- demo-py-fastapi (rerun): whole-repo 537 tok / 12 files, payload 194 tok (63.9% less), Copilot billed 15,973 in / 1,073 out, 2 calls, claude-haiku-5.5.
- demo-next-app: whole-repo 285 tok / 10 files, payload 171 tok (40.0% less), billed 15,833 in / 854 out, 2 calls.
- demo-py-broken: whole-repo 200 tok / 11 files, payload 188 tok (6.0% less), billed 15,889 in / 1,169 out, 2 calls.

Observation: the demo repos are tiny, so the "less repo context" percentage is low. The billed input (about 16k, under the 20k NFR-7 cap) is dominated by the Copilot system prompt. "2 calls" per plan means the first call was retried once (planner retry = 1) or a model fallback ran; not investigated.

## Idempotency (FR-12)
Rerun on demo-py-fastapi with PR #1 open: exit 0, printed `https://github.com/harsh-shah_signify/demo-py-fastapi/pull/1`, no new branch, commit or PR (`gh pr list --state all` shows only #1; one local and one remote `shipit/*` branch). PASS. Note that it still ran detect and the Copilot planner first (about 16k billed tokens) before the check, so the open-PR lookup could be moved earlier to save cost (suggestion, not a spec violation).

## PLAN §11 observations
- **Item 10 (run discovery):** ShipIt does not use `gh run watch`. It polls `gh run list --branch <b> --json databaseId,headSha,status,conclusion,event,url --limit 10`. The run existed about 1 s after `gh pr create` returned (first poll hit), then `gh run view <id> --json status,conclusion,jobs,url,headSha` per poll. Failed run: `gh run view --log-failed` exits 1 with `log not found: <jobid>` when the job never started a step. `gh pr create --body-file` works. Pushing a workflow file succeeded with the current gh token (the `workflow` scope was sufficient or not needed).
- **Item 1/3 (agent discovery, cwd):** `copilot -C <demo repo> -p --agent pipeline-architect --add-dir <shipit root>` found the agent in the ShipIt repo and worked with cwd = a different repo.
- **Items 2/3/4/5:** all flags in `build_argv` (`-s`, `--no-ask-user`, `--available-tools`, `--deny-tool=`, `--secret-env-vars`, `--model`, `--usage-output-file`) were accepted. Invalid `--max-ai-credits 20` made the CLI exit 1 immediately with `Invalid value for --max-ai-credits: "20". Use at least 30 AI credits.` (a clean error, not a hang). The default model was claude-haiku-5.5.
- **Item 7:** `--usage-output-file` gives per-call input/output tokens and model; ShipIt parsed 15,9xx in / ~1k out for 2 calls.
- **Windows:** the VS Code `copilot-shim\copilot.EXE` shadows the npm install on PATH and fails with `Could not start GitHub Copilot CLI at ...copilot.cmd: UnsupportedWindowsCommandValue` (bug 1). The native binary is `%APPDATA%\npm\node_modules\@github\copilot\node_modules\@github\copilot-win32-x64\copilot.exe`.
- Console output piped via Tee-Object showed `�` for `·` in the token line (cp1252 pipe); only cosmetic, not changed.

## Bugs fixed in src/shipit (with tests)
1. `copilot_client.resolve_copilot_exe` picked the first `copilot` on PATH (the VS Code shim), which cannot pass multi-line prompts, so planning silently fell back to rules. It now checks every PATH entry for the native npm binary first. Test: `test_resolve_prefers_native_exe_over_shadowing_shim`.
2. Planner `max_ai_credits=20` is below the CLI minimum of 30, so every real Copilot plan call failed. Changed to 30. Existing tests unaffected. Full suite passes, ruff clean.

## Bugs open / environment
- **E1 (blocker for green):** hosted runners disabled by enterprise policy on all 3 repos. Needs an admin; not CI-fixable.
- **B3 (watcher, not fixed):** when a job fails with no steps/log (infra failure), `gh run view --log-failed` fails and the give-up comment says "Run: n/a" with an opaque `log not found: <id>`. Suggested: on missing logs, fetch `check-runs/<job id>/annotations` (`gh api`) and put the annotation message in the comment, so the cause above is shown. The run URL was also not put in the comment (`Run: n/a`). Left open (watcher is out of scope for this pass and may need a new `gh api` call plus tests).
- **B4 (environment):** Git Credential Manager had no valid credential for the EMU account, so the first `git push` failed with "Invalid username or token". ShipIt reported it clearly. Workaround used (per process, no config written): `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0='!gh auth git-credential'`. Suggested: `gh auth setup-git`, or have preflight warn.
- **B5 (cli.py, not edited):** a failed push left the working tree on the new `shipit/...` branch (I deleted the stale local branch by hand); after the successful runs the repos were also left on the shipit branch (I checked `main` out again). Consider restoring the original branch after ship. Also the summary says "time of failure" with exit 3, which is accurate.
- Not verified live: green CI, ci-fixer healing within 3 attempts, and the heal-cap path on a real runner. Unit/integration coverage exists (`tests/test_integration_watch_heal.py`).
- Housekeeping: while fixing bug 2 I briefly rewrote `copilot_client.py` with PowerShell (adding a BOM); the BOM was removed and the file's line endings may have been normalised to CRLF. No git repo here to diff, so check it.
