# ShipIt

**One command from repo to green CI.** ShipIt detects your stack, plans a pipeline, shows it as a graph, generates and lints a GitHub Actions workflow, opens a PR, then watches the run and fixes CI-only failures (max 3 attempts) without ever touching `main`.

> **Status:** the CLI is wired: `shipit run`, `shipit detect` and `shipit doctor` work end to end (`src/shipit/cli.py`). Verified live on the personal account `HARSH3330` (`docs/LIVE-RESULTS.md`, 2026-12-01): M5 (`demo-py-fastapi`) and M7 (`demo-py-broken`) went red, the Copilot ci-fixer healed them and CI went green (time to green 1 m 54 s and 2 m 05 s; `main` unchanged). The earlier enterprise-account runs (`docs/E2E-REPORT.md`) were blocked by disabled hosted runners. **CD (`--deploy`, `--auto-merge`, `deploy-status`): implemented per SPEC FR-29..31; live verification pending** (not verified live until `docs/LIVE-RESULTS.md` says so).

Supported stacks: Python (pip) and Next.js/Node (npm). Monorepos, pnpm, yarn, poetry and uv are out of scope and exit 4.

## Install
Requirements: Python >= 3.11, `git`, the GitHub CLI `gh`, and `actionlint` (Windows: `winget install rhysd.actionlint`). The Copilot CLI is optional (see `--offline-agent`).

```powershell
gh auth login --scopes repo,workflow
pip install -e .[dev]     # from a checkout of this repo; provides the `shipit` command
shipit --version
```
Runtime dependencies: pydantic, jinja2, pyyaml, rich.

## Usage
```powershell
shipit doctor                          # preflight table only
shipit detect --repo C:\path\to\repo   # detect only; prints the project profile
shipit run --dry-run                   # everything local, nothing pushed (`run` is the default command)
shipit --yes                           # full run, skip the "Proceed?" prompt
```

All commands accept `--repo PATH` (default: current directory).

### `shipit run` flags
| Flag | Effect |
|---|---|
| `--dry-run` | Detect, plan, visualise, generate, validate. Writes only under `.shipit/` (workflow goes to `.shipit/ci.generated.yml`), prints the git/gh commands it would run. No branch, commit, push, PR or `gh` call; no `gh` login needed. |
| `--offline-agent` | Skip Copilot; use the deterministic rules planner and rules fixer. |
| `--no-heal` | Watch CI but never push fixes; a diagnosis comment is still posted on failure. |
| `--max-heal N` | Heal attempts, 0-3 (clamped to 3). Default 3. |
| `--no-watch` | Stop after the PR is opened. |
| `--yes` | Skip the "Proceed?" confirmation. Without a TTY, `--yes` is required (otherwise exit 2). |
| `--deploy` | Next.js only, default OFF (FR-29). Adds a `deploy` job (GitHub Pages) to the workflow; other stacks print "CD not supported for this stack yet, running CI only". |
| `--auto-merge` | Default OFF, requires `--deploy` (else exit 2). After green CI, merges the guarded PR (FR-30), then watches the deploy and prints the LIVE block. |
| `--stack python\|node` | Pick a stack in a polyglot repo. |
| `--base BRANCH` | PR base branch (default: the repo's default branch). |
| `--plan-model M` / `--fix-model M` | Model for the planner / fixer agent. |
| `--verbose` | Show Copilot argv (secrets masked), prompts, raw responses, stack traces. |
| `--no-color` | Plain text output (also automatic without a TTY). |

### Exit codes
`0` success (PR opened and green if watched; dry-run ok; existing PR found) · `1` error · `2` preflight failed · `3` CI still red or needs a human (diagnosis posted) · `4` unsupported repo · `130` aborted by the user.

### Pipeline steps
`[0/7]` preflight, `[1/7]` detect, `[2/7]` plan, `[3/7]` visualise, `[4/7]` generate, `[5/7]` validate, `[6/7]` ship, `[7/7]` watch and heal. Artifacts and a JSON-lines log go to `.shipit/` in the target repo (excluded from git via `.git/info/exclude`), including `project-profile.json`, `pipeline.spec.yaml` and `pipeline.md` (Mermaid graph).

The console actually numbers the steps `[1/8]`..`[8/8]` (preflight, detect, plan, visualise, generate and validate, confirm, ship, watch CI); a dry run shows `[1/6]`..`[6/6]` and stops after validate.

### Run state: `.shipit/state.json`
Written (masked) after every step: `stage`, `status` (`running`, `dry-run`, `shipped`, `green`, `failed`, `aborted`, `error`), `branch`, `pr_url`, `run_id`, `heal_attempts`, `timings`, `tokens`, `updated_at`. Use it to see where a run is or stopped.

### Timer and summary line
The last line is `Summary   <label> <duration> · auto-fixes N · PR #n · main untouched`.
- `time to green` only when CI went green.
- `time of failure` when CI stayed red (exit 3).
- `elapsed ... · time to green not measured (<reason>)` when ShipIt never waited on CI: `--dry-run`, `--no-watch`, or an existing open PR.

### Branch handling
Shipping creates and pushes a `shipit/add-ci-<UTC>` branch. After a real run (success, failure or error) ShipIt switches back to the branch you started on, using a plain `git switch` (never forced; if it cannot switch it warns and tells you the command). Dry runs never change branches. This and the early check below were fixed in a Wave 3 follow-up and are unit-tested; they have not been re-run against the live repos.

### Existing PR
Right after preflight (before detect and Copilot, so no tokens are spent) ShipIt looks for an open `shipit/*` PR; if there is one it prints its URL and exits 0 without creating anything.

### When CI is red
On failure the PR gets one "could not get CI green" comment with the run URL and, when the job never started a step (e.g. hosted runners disabled), the GitHub check-run annotation message. Exit code 3.

## CI + CD (Next.js, GitHub Pages)
Status: implemented per SPEC FR-29..31 (US9); live verification pending.

```powershell
shipit run --repo ..\demo-next-app --deploy --auto-merge --yes
```
Flow: PR -> CI green -> guarded auto-merge -> GitHub Pages deploy -> LIVE URL. Without `--deploy` nothing changes (output is byte-identical to CI-only).

- `--deploy` adds a `deploy` job to `ci.yml` (push to the default branch only, never on PRs; shown as a separate "CD" stage in the graph and PR body).
- `--auto-merge` (needs `--deploy`) merges only if all checks are green, guards passed, no NEEDS_HUMAN, the PR is mergeable and its base is the default branch. It asks "Merge and deploy? [y/N]" unless `--yes`. Merge is `gh pr merge <n> --squash --delete-branch`.
- ShipIt then finds and watches the deploy run for the merge commit and polls the Pages URL (up to 120 s) until `#commit-sha` shows the merge commit's short SHA. Output:
```
🚀 LIVE: <url>
   commit <short sha> · deploy <Xs> · total <Ym Zs>
```
If the SHA is not seen in time it prints the URL with "deploy finished, CDN still updating" (exit 0). The URL is added to the summary line and posted as a comment on the merged PR.
- Manual-merge flow: after you merge the PR yourself, run `shipit deploy-status --repo PATH`. It finds the latest deploy run on the default branch, watches it, verifies the SHA and prints the same LIVE block. It never merges, pushes or changes anything on GitHub.

Exit codes for CD: `2` `--auto-merge` without `--deploy`; `3` a merge condition failed (the failing condition is printed, nothing is merged) or the deploy run failed (failing step's redacted log excerpt printed); `130` you answered `n` at the merge prompt.

Requirements and limits: Next.js only (Python prints "CD not supported" and runs CI only); GitHub Pages must be enabled in the repo with source **GitHub Actions** (Settings > Pages); deploy failures are not healed.

## Safety model
- **Never pushes directly to `main`.** ShipIt pushes only to `shipit/add-ci-<UTC>` branches (push guard in code). Code reaches `main` only through a green, guarded PR, merged by a human by default or by ShipIt only with `--auto-merge`.
- **No deploy healing.** A failed deploy is reported (exit 3), never auto-fixed.
- **Idempotent.** If an open ShipIt PR exists, ShipIt prints its URL and creates nothing. An existing `ci.yml` is never overwritten (`shipit-ci.yml` is written instead).
- **Fail early, change nothing.** Dirty tree, missing `gh` scope or missing `actionlint` exit 2 before any change; unsupported repos exit 4.
- **Validated output.** Workflows are rendered from templates (not by an LLM) and must pass `actionlint` plus static safety checks before any git write.
- **No secrets.** `.env*` are never read; required secrets are listed by name only; logs, commits, PR text and prompts are redacted.
- **Minimal agent tools.** `pipeline-architect` gets only `skill` and sees only the project profile, not repo files; `ci-fixer` gets `view grep glob skill` with shell and write denied. No allow-all.
- **Bounded loops.** Heal is capped at 3 attempts, planner retry at 1, run discovery 120 s, run watch 15 min.
- **Fix guards.** Self-heal changes only allow-listed CI-config files (at most 3 files and 200 lines); lockfiles, `.env*` and app source are denied. If app code must change, nothing is applied and a "Needs a human" comment is posted.

## Squad overview
The CI Squad is build-time tooling used to build ShipIt (not a runtime requirement). Runtime agents are only `pipeline-architect` and `ci-fixer`.

| Squad | Agents |
|---|---|
| Pipeline (`pipeline-lead`) | `stack-analyst`, `pipeline-architect`, `ci-engineer` |
| Ship & Heal (`shipheal-lead`) | `shipper`, `ci-fixer` |
| Quality (`quality-lead`) | `test-engineer`, `code-reviewer` |

`ci-lead` routes across the leads and enforces the gates; `scribe` writes decisions and docs. Agents live in `.github/agents/`, skills in `.github/skills/` (`python-ci`, `node-ci`), squad state in `.squad/`. See `AGENTS.md` and `docs/AGENTS-GUIDE.md`.

## Development
```powershell
pytest -q
ruff check .
```

## Docs
`docs/SPEC.md` (requirements) · `docs/PLAN.md` (scope) · `docs/DESIGN.md` (design) · `docs/DEMO.md` (3-minute demo script) · `docs/E2E-REPORT.md` (live results) · `docs/REHEARSAL.md` (rehearsal transcript, what is unverified) · `demo/README.md` (demo repos and `reset.ps1`).
