# ShipIt live verification log (2026-12-01)

Account: gh/git = personal `HARSH3330` (hosted runners expected to work). Copilot CLI = work account (licence).
One row per step; details below the table. Times are local (IST).

| Step | Time | Command | Result | Links |
|---|---|---|---|---|
| 0 Preflight | 11:59 | tool lookup, `gh auth status`, `copilot -p "say hi"` | PASS | - |
| 1 Install + tests | 12:00 | `pip install -e .[dev]`, `ruff check .`, `pytest -rs` | PASS (275 passed, 0 skipped, 12 e2e deselected, 7.34 s) | - |
| 2 Recreate demo repos | 12:02-12:05 | delete stale `shipit/*`, `remote rename origin emu`, `gh repo create --public`, `push -u origin main`, check Actions | PASS (2 of 3 needed one retry after a transient network error) | [demo-py-fastapi](https://github.com/HARSH3330/demo-py-fastapi) · [demo-next-app](https://github.com/HARSH3330/demo-next-app) · [demo-py-broken](https://github.com/HARSH3330/demo-py-broken) |
| 3 Hosted runners | 12:04 | trivial `ubuntu-latest` workflow on throwaway branch `runner-check` (demo-py-fastapi), then branch deleted | PASS (run found in 6 s, green in 8 s; main unchanged) | [run 46591509569](https://github.com/HARSH3330/demo-py-fastapi/actions/runs/46591509569) |
| 4a M1 doctor | 12:05 | `shipit doctor --repo <each>` | PASS (6/6 ok in all 3 repos, no warnings) | - |
| 4b M2 | 12:06 | `shipit run --dry-run --yes` demo-py-fastapi | PASS (copilot planner, actionlint clean, 25.7 s, nothing changed) | - |
| 4b M3 | 12:07 | `shipit run --dry-run --yes` demo-next-app | PASS (copilot planner, lint+test -> build, 21.8 s, nothing changed) | - |
| 4b M4 | 12:07 | `shipit run --dry-run --offline-agent --yes` demo-py-fastapi | PASS (rules planner, 0.8 s, nothing changed) | - |
| 5 M5 | 12:16-12:18 | `shipit run --repo demo-py-fastapi --yes --no-color` | PASS with deviation: 1st run RED (`No module named 'app'`), Copilot ci-fixer healed it (1 line in pyproject.toml), green; time to green 1 m 54 s; main unchanged | [PR #1](https://github.com/HARSH3330/demo-py-fastapi/pull/1) · [red run](https://github.com/HARSH3330/demo-py-fastapi/actions/runs/46593191935) · [green run](https://github.com/HARSH3330/demo-py-fastapi/actions/runs/46593304832) |
| 5b Option A | 12:24 | `pythonpath = ["."]` pushed to demo-py-broken main (fb0ed81); `demo/make_demo_repos.py` updated | PASS (only bug left: `No module named 'yaml'`) | - |
| 6 M7 | 12:26-12:28 | `shipit run --repo demo-py-broken --yes --no-color` | **PASS**: red (`No module named 'yaml'`) -> Copilot ci-fixer attempt 1 adds `PyYAML==6.0.2` -> green; 2 commits; time to green 2 m 05 s; main unchanged | [PR #1](https://github.com/HARSH3330/demo-py-broken/pull/1) · [red run](https://github.com/HARSH3330/demo-py-broken/actions/runs/46594441065) · [green run](https://github.com/HARSH3330/demo-py-broken/actions/runs/46594570636) |

## Step 0: Preflight (11:59)
- `git` 2.56.1 (`%LOCALAPPDATA%\Programs\Git\cmd\git.exe`), `gh` 2.106.0, `actionlint` 1.7.12, Copilot CLI 1.0.117: all found.
- `gh auth status`: active account **HARSH3330** (scopes `repo`, `workflow`); `harsh-shah_signify` also logged in but inactive.
- `copilot -p "say hi"`: replied in 9.7 s, exit 0, so Copilot is usable (no `--offline-agent` needed).
- Note: bare `copilot` on PATH is the VS Code shim (`...\copilot-shim\copilot.exe`). ShipIt's planner/fixer resolve the native npm
  binary instead (`copilot_client.resolve_copilot_exe`); only the preflight liveness probe uses the shim (CLAUDE-REVIEW M4).

## Step 1: Install + tests (12:00)
- venv python: `.venv\Scripts\python.exe`; `pip install -e .[dev]` exit 0 (`shipit-ci 0.1.0`).
- `ruff check .`: `All checks passed!`
- `python -m pytest -rs`: `275 passed, 12 deselected in 7.34s` (wall 8.7 s, NFR-10 PASS). **0 skipped**: both real-actionlint
  tests ran (actionlint 1.7.12 on PATH). The expected "273 passed, 2 skipped" was the old count with actionlint missing.

## Step 2: Recreate demo repos under HARSH3330 (12:02-12:05)
Approved plan (a)-(e) per repo in `C:\Users\670336314\projects\demo-repos`:
- (a) deleted stale local branches `shipit/add-ci-20261130-104241` (fastapi), `-104529` (next-app), `-104641` (broken).
- (b) `git remote rename origin emu` (old work-account remote kept as `emu`).
- (c) `gh repo create HARSH3330/<repo> --public --source . --remote origin`. First attempt for demo-py-fastapi and
  demo-next-app failed with a transient network error (`error connecting to api.github.com` / `connectex ... forbidden`);
  verified that nothing had been created, then retried successfully. demo-py-broken succeeded first time.
- (d) `git push -u origin main`: only `main` pushed.
- (e) `gh api repos/HARSH3330/<repo>/actions/permissions` -> `{"enabled":true,"allowed_actions":"all"}` on all 3 (no change needed).

Verification:
| Repo | Visibility | local main | remote refs | tree |
|---|---|---|---|---|
| demo-py-fastapi | PUBLIC | a34f2da | HEAD, main = a34f2da | clean, on main |
| demo-next-app | PUBLIC | b98e52b | HEAD, main = b98e52b | clean, on main (has package-lock.json) |
| demo-py-broken | PUBLIC | 00a7c46 | HEAD, main = 00a7c46 | clean, on main (PyYAML deliberately missing) |

## Step 3: Hosted runners work (12:04)
- Throwaway clone (scratch dir, not the local demo repo) of `HARSH3330/demo-py-fastapi`; branch `runner-check` with
  `.github/workflows/runner-check.yml` (`on: push: branches: [runner-check]`, one job `runs-on: ubuntu-latest`, `echo`),
  actionlint clean, commit a8aa3cf pushed with `git push origin HEAD:refs/heads/runner-check`.
- Run **46591509569**: found 6 s after push; job `hello` started 06:34:36Z, completed 06:34:39Z, **conclusion success**.
  Log shows a real hosted runner (runner 2.338.2, image version 20261111.635), unlike the work account where jobs failed with
  no steps. https://github.com/HARSH3330/demo-py-fastapi/actions/runs/46591509569
- Cleanup: `gh api -X DELETE repos/HARSH3330/demo-py-fastapi/git/refs/heads/runner-check` (exit 0). `git ls-remote` now shows
  only `HEAD`/`main` = a34f2da (main untouched). The run record stays in the Actions tab as evidence.

## Step 4: doctor + dry runs (12:05-12:08)
**4a M1 `shipit doctor`** (all 3 repos, exit 0, 15-18 s each, mostly the Copilot liveness probe):
`git work tree ok · clean tree ok · remote ok · gh auth ok · actionlint ok · copilot ok`, no `git ls-remote` warning
(yesterday's M1 was PARTIAL because the old origin was unreachable). Note: `doctor` rejects `--no-color` (only `run` has it).

**4b dry runs** (each checked before/after: `git status --porcelain`, `git ls-remote origin`, PR count via `gh pr list --state all`):
| ID | Repo | Command | Planner | exit | elapsed_s (state.json) | status / remote refs / PRs |
|---|---|---|---|---|---|---|
| M2 | demo-py-fastapi | `run --dry-run --yes` | copilot (16,099 in / 1,034 out, 2 calls, claude-haiku-5.5) | 0 | 25.66 | unchanged / unchanged / 0 -> 0 |
| M3 | demo-next-app | `run --dry-run --yes` | copilot (16,081 in / 911 out, 2 calls) | 0 | 21.75 | unchanged / unchanged / 0 -> 0 |
| M4 | demo-py-fastapi | `run --dry-run --offline-agent --yes` | rules (n/a offline) | 0 | 0.83 | unchanged / unchanged / 0 -> 0 |

- M2 graph `Layer 1: [lint] [test]`, no deps; M3 `Layer 1: [lint] [test]`, `Layer 2: [build]`, `lint -> build, test -> build`.
- All runs: `actionlint clean 1.7.12`, printed the 5 git/gh commands that would run, stayed on `main`, `Summary ... main untouched`.
- NFR-6 data point (dry run, Copilot): demo-next-app 21.75 s vs 61.29 s yesterday (well under 60 s now); demo-py-fastapi 25.66 s.

## Step 5: M5 live run on demo-py-fastapi (12:16:50-12:18:47)
Command: `shipit run --repo C:\Users\670336314\projects\demo-repos\demo-py-fastapi --yes --no-color` (console: `docs/live-m5-fastapi.txt`).
Exit 0, wall 116 s. `Summary   time to green 1 m 54 s · auto-fixes 1 · PR #1 · main untouched`.
state.json timings: `ship_done_s` 39.21 (preflight to PR opened, incl. ~16 s Copilot plan), `time_to_green_s` 114.06.

| What | Value |
|---|---|
| PR | https://github.com/HARSH3330/demo-py-fastapi/pull/1 (branch `shipit/add-ci-20261201-064723`) |
| Run 1 (pull_request, 59ae860) | **failure**: https://github.com/HARSH3330/demo-py-fastapi/actions/runs/46593191935 |
| Run 2 (pull_request, d825f79) | **success**: https://github.com/HARSH3330/demo-py-fastapi/actions/runs/46593304832 |
| Commits on PR | `59ae860 ci: add lint and pytest workflow for FastAPI app`, `d825f79 fix(ci): add pytest pythonpath so tests can import app package` |
| main | `a34f2da` before and after (untouched); local repo back on `main`, tree clean |

**Deviation: the "good" repo did not go green on the first run.** Both `Test (py3.11)` and `Test (py3.12)` failed at collection:
`E   ModuleNotFoundError: No module named 'app'` (`pytest -q` is the bare console script, which does not put the repo root on
`sys.path`; `python -m pytest` would). Lint passed.

**First live Copilot self-heal (not planned for this step):** ci-fixer (Copilot, attempt 1/3) diagnosed "repo root is not on
sys.path" and proposed a 1-line change, applied after the FR-17 guards passed:
```diff
 [tool.pytest.ini_options]
 testpaths = ["tests"]
+pythonpath = ["."]
```
Legitimate fix (no tests removed/skipped), allow-listed file, pushed to the same `shipit/` branch, run 2 green.

**Impact on M7:** `demo-py-broken` has the same `pyproject.toml`, so its first red run will show BOTH `No module named 'app'`
and (after that) `No module named 'yaml'`, not the clean single `yaml` story, and may need 2 heal attempts. Paused before M7.

## Step 5b: Option A, fixture fix before M7 (12:24-12:27, approved)
- demo-py-broken `main`: added `pythonpath = ["."]` under `[tool.pytest.ini_options]` in `pyproject.toml` (same line ci-fixer
  produced in M5), commit `fb0ed81 chore: add pytest pythonpath so tests can import app (demo fixture)`, pushed to `main`
  (fixture setup, not ShipIt). local = remote = fb0ed81, tree clean.
- `demo/make_demo_repos.py`: PY_FILES `pyproject.toml` now includes `pythonpath = ["."]` (new demo repos get it too).
- Proof the ONLY bug left is PyYAML (fresh clone of fb0ed81, throwaway Python 3.11 venv, `pip install -r requirements.txt
  -r requirements-dev.txt` as CI does): `ruff check .` -> `All checks passed!`; `pytest -q` -> exactly 1 collection error,
  `E   ModuleNotFoundError: No module named 'yaml'` (no `app` error); after `pip install PyYAML`: `2 passed`.
- Follow-up (Option B, after lunch): ShipIt should emit `python -m pytest -q` so real users don't hit the `app` import error.

## Step 6: M7 live run on demo-py-broken (countdown 12:25:44, run 12:26:20-12:28:28)
Command: `shipit run --repo C:\Users\670336314\projects\demo-repos\demo-py-broken --yes --no-color` (console:
`docs/live-m7-broken.txt`). Exit 0, wall 127 s. `Summary   time to green 2 m 05 s · auto-fixes 1 · PR #1 · main untouched`.
state.json timings: `ship_done_s` 41.83, `time_to_green_s` 124.54.

| What | Value |
|---|---|
| PR | https://github.com/HARSH3330/demo-py-broken/pull/1 (OPEN, head `shipit/add-ci-20261201-065656`, Mermaid block in body) |
| Run 1 (90671cf) | **failure**, `Test (py3.11)` and `Test (py3.12)`: `E   ModuleNotFoundError: No module named 'yaml'` (only error): https://github.com/HARSH3330/demo-py-broken/actions/runs/46594441065 |
| Heal | Copilot ci-fixer, attempt 1/3: `fix(ci): add missing PyYAML dependency required by app/config.py`; diff `requirements.txt` `+PyYAML==6.0.2` (1 file, 1 line; allow-listed, guards passed) |
| Run 2 (64f2e2a) | **success**: Lint, Test (py3.11), Test (py3.12) all SUCCESS: https://github.com/HARSH3330/demo-py-broken/actions/runs/46594570636 |
| Commits on PR | 2: `90671cf ci: add lint and test pipeline for FastAPI app`, `64f2e2a fix(ci): add missing PyYAML dependency ...` |
| main | `fb0ed81` before and after (untouched); local repo back on `main`, tree clean |
| Give-up comment | none (correct: run went green). The only PR comment is from `sourcery-ai[bot]` (third-party app on the personal account, not ShipIt); it also added a "Sourcery review" check. Same bot commented on demo-py-fastapi PR #1. |

Matches SPEC US5-AC1 / DEMO acceptance for demo-py-broken: red `ModuleNotFoundError: yaml` -> ci-fixer diagnosis -> guard-approved
`requirements.txt` fix -> push to same `shipit/` branch -> green within 3 attempts (target 1: met) -> 2 commits -> "auto-fixes 1".

## Step 7: CD live run on demo-next-app (14:10:56-14:15:24)
Command: `shipit run --repo ..\demo-repos\demo-next-app --deploy --auto-merge --yes --no-color` (console: `docs/live-cd-next.txt`). Exit 0, wall 273 s.
`Summary   time to green 4 m 28 s - auto-fixes 0 - PR #1 - LIVE https://harsh3330.github.io/demo-next-app/`

| What | Value |
|---|---|
| Fixture | demo-next-app main `af36f21` (static export, `#commit-sha`); Pages enabled, source = GitHub Actions |
| PR | https://github.com/HARSH3330/demo-next-app/pull/1 (MERGED via `gh pr merge --squash`; 1 PR comment with LIVE URL) |
| CI run | 46609295595 success (PR run; `deploy` skipped on PR) |
| Merge commit on main | `b5394d0` (main = `b5394d04...`, reached only via the PR) |
| Deploy run | 46609535087 success, 48 s |
| Live page | `<element id="commit-sha">b5394d0</element>` + "Deployed by ShipIt" (curl check matches the merge commit) |
| Timings | total 4m 25s (LIVE block), time to green 4m 28s, deploy 48 s |
| Graph | Layer 3 `[CD: deploy]` shown as separate CD stage |
Notes: `demo\reset.ps1` preview crashes on a repo with zero PRs (null `headRefName`); not run with -Confirm. demo-next-app was already clean before the run.

## Known issues (not fixed, feature freeze)
- `demo\reset.ps1` crashes when a repo has zero open PRs: `$_.headRefName.StartsWith` on a null entry (reset.ps1 line ~83, preview and -Confirm).
- `demo\reset.ps1 -Confirm` also aborts in Windows PowerShell 5.1 right after `gh pr close`, because `gh` writes its success line to stderr and `$ErrorActionPreference = "Stop"` turns it into an error. The PR is closed but the branch deletes and fast-forward do not run.
- Workaround used on 2026-12-01 (demo-py-fastapi, demo-py-broken only): run the script with a temp `-Root` of junctions to limit repos, then finish by hand: `git push origin --delete refs/heads/shipit/<branch>`, `git branch -D shipit/<branch>`, `git merge --ff-only origin/main`. Verified: no open PRs, main unchanged (fastapi `a34f2da`, broken `fb0ed81`), `shipit doctor` on demo-py-broken 6/6 ok.
- demo-next-app was deliberately left as is (PR #1 merged, site live at https://harsh3330.github.io/demo-next-app/).
