# ShipIt: independent review (Claude)

**Date:** 2026-12-01, ~10:40–10:55 IST. **Snapshot:** the working tree as of 10:41:54. Files in `src/` and `tests/` changed **while this review was running** (`cli.py`, `watcher.py`, `models.py`, two templates, three test files at 10:41). I re-ran lint and tests on that snapshot. Anything edited after it has not been reviewed.
**Method:** I read the docs, all 19 modules, the templates, the agents and skills, and the tests. I ran ruff, the unit suite, the hermetic e2e suite, the CLI on fresh copies of the 3 demo repos plus 7 edge-case repos (all in a temp dir, never your real demo repos), and a repro script for each bug claimed below. I made no network `gh` calls, made no changes to the project, and changed no git state.

**Tooling note:** the shell this review ran in did not have `git`, `gh`, `actionlint` or `shipit` on `PATH` (the user `PATH` had them, but the process had an older copy). Plain `pytest` then reports **2 skips, "actionlint not installed"**. Before going on stage, open a **new** terminal and check `actionlint -version` and `gh --version`.

---

## 1. Verdict

1. The deterministic core works. Detect → plan → graph → generate → actionlint → dry-run is solid, fast (≈2 s offline) and well tested: **274 unit tests pass, 12 hermetic e2e tests pass, ruff is clean**. The code mostly matches SPEC.md.
2. The headline feature, **Copilot self-heal to green, has never run against a real CI run**. Neither has any green run. The live evidence stops at "PR opened, then the run failed because hosted runners are disabled". The e2e heal tests use `--offline-agent` (a regex fixer), so the Copilot `ci-fixer` path is only exercised against a fake client.
3. I found one real heal bug: a fix that fails actionlint crashes the loop and leaves a dirty tree. The fix guard also lets a "fix" go green by **deleting or neutering the tests**. Both matter because GitHub judges will ask "can it cheat?"
4. Process risk is the biggest threat today. **The ShipIt repo has zero commits and no remote**, and an agent is editing `src/` while you work. Nothing is backed up, there is nothing to roll back to, and there is nothing to link in a submission.
5. Honest score today: **5/10**. A live red → green heal on a public personal repo, plus the two guard fixes and a backup video, gets you to about 8.

What I believe the product does: ShipIt is a Python CLI that runs in a pip or npm repo. It detects the stack deterministically and sends only a ~190-token profile to a Copilot custom agent (`pipeline-architect`), which returns a stage DAG. ShipIt shows that DAG as a terminal and Mermaid graph, renders `ci.yml` from Jinja, lints it with actionlint and opens a PR from a `shipit/*` branch. It then watches the run. On failure, a second agent (`ci-fixer`) proposes changes that are limited to CI-config files and checked by guards, with at most 3 pushes. Anything that needs app code becomes "Needs a human". **Does the code match SPEC.md?** Largely yes. The deviations are listed in §2 and §4.

---

## 2. Claims check

| Copilot's claim | Verdict | Evidence |
|---|---|---|
| All MUST + SHOULD FRs (FR-1 to FR-23) are built | **Partly true** | Every FR has code. Deviations: FR-3/US7-AC2: a real (non-dry) run makes `gh` and Copilot calls and writes `.shipit/state.json` before detection rejects the repo (`cli.py:90`, `cli.py:139`, `cli.py:157`; I observed `.shipit/state.json` after exit 4). FR-15: there is no per-job progress; only `run <id>: <status>` is printed (`cli.py:264`). FR-17: the fixer may weaken tests (§4 H2). NFR-9: the SPEC says `[n/7]`, the CLI prints `[n/8]`/`[n/6]` (README admits it). |
| Built and unit-tested | **Verified, with caveats** | `pytest` (venv): `274 passed, 12 deselected in 9.24s`. `pytest -m e2e`: `12 passed, 274 deselected in 79.65s` (re-run on the 10:41 snapshot). Caveat: `FakeRunner` returns exit 0 for any command that was not scripted (`runner.py:95`), so `actionlint` "passes" in most unit tests. That is how bug H1 went unnoticed: the "reverted: actionlint failed" branch has no test (grep finds none). |
| ruff is clean | **Verified** | `ruff check .` → `All checks passed!`. (`ruff format --check` would reformat 45 files; that was not claimed.) |
| Live runs on 3 demo repos reached PR creation | **Verified from transcripts, not re-run by me** | `docs/e2e-fastapi.txt`, `docs/e2e-demo-py-broken.txt` and `docs/E2E-REPORT.md` show PR #1 opened on each. I made no network `gh` calls (out of scope). |
| Most NFRs pass | **Partly true** | NFR-3 grep: 0 matches ✔. NFR-10 (< 10 s): 9.24 s on the first run and **10.99 s** on the re-run, so borderline or failing. NFR-6 (≤ 60 s to PR): my Copilot dry run took 34.8 s, of which **15.6 s is the Copilot "Reply ok" liveness probe** (`preflight.py:131`); live transcripts show 44 to 79 s wall including watch. |
| Commits reference FR/NFR IDs (AGENTS.md rule) | **False** | `git log` → `fatal: your current branch 'main' does not have any commits yet`. `git remote` → none. |
| The Playwright MCP server is used | **Unverifiable / partly** | No Playwright server is configured in `.mcp.json` or `.copilot/mcp-config.json`, which only hold `squad_state` and an `EXAMPLE-github` placeholder. Only `test-engineer.agent.md:4` lists `playwright/*`. A screenshot exists (`docs/assets/pipeline-preview.png`). |
| Every item is reviewed by code-reviewer (AGENTS.md) | **False** | `.squad/completed.md`: 32 rows, **12 still `PENDING`**, including today's `cli.py`/`watcher.py` edits. |
| Latest ledger row: "full pytest 280 pass" | **False** | 274 pass on the same snapshot. |
| Copilot plans the pipeline | **True, but adds little** | The live Copilot spec for `demo-py-fastapi` is identical to the rules planner's (lint ∥ test, test matrix 3.11/3.12). Copilot only adds rationale and PR prose. Cost: `16,093 in · 1,092 out, 2 calls` (the 2 calls are skill load plus answer, not a retry; `usage-plan.json` shows `totalUserRequests: 1`). |

---

## 3. What works / what doesn't

Legend: ✅ verified by me · ⚠️ works with a defect · ❌ broken · ⏭️ needs a live run · 🚫 not built

| Story / area | Status | Evidence |
|---|---|---|
| US1 Python → PR (detect, plan, actionlint) | ✅ | Dry run on `demo-py-fastapi`: exit 0, `python / pip`, `actionlint clean 1.7.12` |
| US1-AC3 branch + PR, never main | ✅ (e2e) / ⏭️ re-run live | e2e `test_us1_green_path_*` pass; push guard `guards.py:36` |
| US1-AC4 idempotent re-run | ✅ e2e | `test_us1_ac4_rerun_with_open_pr_creates_nothing` |
| US1-AC5 never overwrite `ci.yml` | ✅ | `generator.py:113-117` + golden tests |
| US1-AC6 preflight exit 2 | ✅ | Non-git dir → exit 2 with fix hint |
| US2 Next.js → PR | ✅ dry / ⏭️ green | `node / npm`, lint ∥ test → build, `.next/cache` step present |
| US3 graph before any write, Mermaid in PR | ✅ | `.shipit/pipeline.md` and `.html` written; Mermaid in `pr_body.md.j2` |
| US3-AC4 `n` → exit 130 | ✅ e2e | `test_us3_ac4_decline_exits_130_nothing_changed` |
| US4 `--dry-run` changes nothing | ✅ | `git status --porcelain` empty before and after on all 3 repos; still on `main` |
| US4-AC3 `--offline-agent` | ✅ | `planned by rules`, `n/a (offline)` |
| US5 self-heal ≤ 3 → green | ⏭️ **never live** / ⚠️ | Offline regex fixer heals in e2e; Copilot `ci-fixer` path only tested against a fake client; bug H1 |
| US5-AC2/AC3 cap and `--no-heal` comment | ✅ e2e | `test_us5_ac2_*`, `test_us5_ac3_no_heal[*]` |
| US6 app code → "Needs a human" | ✅ e2e / ⚠️ | Works for paths outside the allow-list; but test-weakening edits *inside* the allow-list are applied (H2) |
| US7 unsupported → exit 4 | ✅ / ⚠️ | polyglot, pnpm, poetry, monorepo, no-stack: all exit 4 with a next action. ⚠️ A real run calls `gh` and Copilot first and writes `state.json` (M3) |
| US8 token meter | ⚠️ | Prints, but the story contradicts itself on stage (H3) |
| FR-14 masked log | ⚠️ | Masking also runs over the generated workflow and erases secret names (M2) |
| FR-23 HTML preview | ✅ | `.shipit/pipeline.html` written, self-contained SVG |
| FR-24/25/27 stretch (docker, plugin, healthcheck) | ✅ (golden tests) | `tests/golden/*`, `plugin/` |
| FR-26/28 | 🚫 | Not built (as planned) |
| `shipit doctor` | ⚠️ | On any failure the per-check table is never printed (M6) |
| Windows | ✅ | Everything above ran on Windows 11 / PowerShell 5.1 |
| Linux | ⏭️ | Never run (ShipIt has no CI of its own, and no repo) |

---

## 4. Issues found

### Critical

**C1. The ShipIt repo has no commits, no remote, and is being edited concurrently.**
- *Where:* repo root. `git log` → "does not have any commits yet". `git remote` → empty. `src/shipit/watcher.py`, `cli.py` and `models.py` changed at 10:41 during this review.
- *Failure scenario:* at 15:10 an agent wave breaks `watcher.py`. There is no last-good state, so you debug under time pressure. Or the jury asks for the repo link and there is none. The AGENTS.md rule "every commit references FR IDs" is unprovable.
- *Fix (you run it; I did not):*
  ```powershell
  git add -A; git commit -m "feat: ShipIt CLI, agents, skills, tests [FR-1..FR-27]"
  gh repo create <you>/shipit --private --source . --push   # or --public for the jury
  git tag demo-candidate-1                                    # re-tag after every green rehearsal
  ```
  Then stop parallel agent edits, or commit before and after every wave.

**C2. The demo's centrepiece (red → Copilot diagnosis → fix → green) has never happened live, and there is no backup video.**
- *Where:* `docs/DEMO.md:3` and `docs/REHEARSAL.md:12-15` (both honestly say so). `src/shipit/templates/ci.yml.j2:38` hard-codes `runs-on: ubuntu-latest`.
- *Failure scenario:* on stage, the very first real green run, the first real `ci-fixer` call and the first real fix push all happen at once. Any surprise (agent contract drift, a new run not found within 120 s, Next build failing on Actions) kills the 1:15–2:30 segment. Your demo repos are on an EMU account (`harsh-shah_signify`), where hosted runners are blocked.
- *Fix:* use a **personal github.com account and public repos** (hosted runners are free there; EMU accounts cannot create public repos, so you need a separate login). This needs no code change:
  ```powershell
  python demo\make_demo_repos.py C:\demo-public --npm-lock
  gh auth login --hostname github.com --scopes repo,workflow   # personal account
  gh auth setup-git
  # per repo: gh repo create <you>/demo-py-broken --public --source . --push
  ```
  Do **not** start an `act` mode: it can't produce a GitHub run or PR to watch, so the watcher would need a new code path (multi-hour). A self-hosted runner also needs a `runs-on` override that doesn't exist yet.

### High

**H1. Heal crashes and leaves a dirty tree when the fixer's workflow edit fails actionlint.**
- *Where:* `src/shipit/watcher.py:349-355` checks `validate_workflow(...).ok`, but `src/shipit/validator.py:108-115` **raises** `WorkflowInvalidError` instead of returning `ok=False`. The revert branch is dead code and has no test.
- *Failure scenario (reproduced):* `ci-fixer` returns a `ci.yml` with a typo (`runs-on: ubuntu-latestt`). `_apply` writes it, `validate_workflow` raises, `heal` exits without `_revert`, and the CLI posts a give-up comment. `_restore_branch` then can't `git switch main` because of the local change, so you're left on `shipit/*` with an uncommitted invalid workflow, and the next `shipit` fails preflight (dirty tree). Repro output: `RAISED WorkflowInvalidError … workflow on disk left modified: True`.
- *Fix:*
  ```diff
  -            bad = [f for f in workflows
  -                   if not validate_workflow(ctx.repo / f, runner).ok]
  +            bad = []
  +            for f in workflows:
  +                try:
  +                    validate_workflow(ctx.repo / f, runner)
  +                except WorkflowInvalidError:
  +                    bad.append(f)
               if bad:
                   _revert(ctx.repo, originals)
  ```
  Add a test with `FakeRunner({("actionlint", "-no-color"): (1, '[{"kind":"x","message":"y"}]', "")})`.

**H2. The fix guard accepts changes that make CI "green" by disabling tests.**
- *Where:* `src/shipit/guards.py:174-188` (the workflow check only looks for *added* risky constructs) and `guards.py:29` (`scripts` is an editable `package.json` key). `pyproject.toml`/`pytest.ini` contents are not checked at all.
- *Failure scenario (reproduced, all → `APPLY`):* (a) delete the `- name: pytest -q / run: pytest -q` step from `ci.yml`; (b) change `package.json` `"test": "jest --ci"` to `"test": "exit 0"`; (c) add `addopts = "-k not_a_real_test"` to `pyproject.toml`. The agent prompt forbids this (`ci-fixer.agent.md:19`), but the code doesn't enforce it, and a judge from GitHub will ask exactly this.
- *Fix (small, deterministic):*
  ```python
  # guards.py, in _workflow_violation(old, new):
  def _run_cmds(t: str) -> set[str]:
      return {v for p, v, k in _walk(yaml.safe_load(t) or {}) if not k and p and p[-1] == "run"}
  if old.strip() and not _run_cmds(old) <= _run_cmds(new):
      return "removes an existing CI command (tests/lint may not be dropped)"
  # in _package_json_violation: forbid changing existing scripts.test/lint/build/typecheck values
  for s in ("test", "lint", "build", "typecheck"):
      if s in before.get("scripts", {}) and before["scripts"][s] != after.get("scripts", {}).get(s):
          return f"package.json script {s!r} may not change"
  # in check_patch: reject edits to pytest addopts / [tool.pytest*] / testpaths -> NEEDS_HUMAN
  ```

**H3. The token-savings story contradicts itself on screen.**
- *Where:* `src/shipit/tokens.py:144-157`; `planner.py:111` (`payload_tokens=0` for rules).
- *Failure scenario:* the live screen shows `Whole-repo 204 tok … payload 188 tok → 7.8% less … Copilot billed 16,093 in`. A judge reads that as "spent 16k tokens to save 16". Offline it prints `0 tok → 100.0% less repo context`, which is meaningless. Demo repos are tiny, so the comparison can't win.
- *Fix:* stop leading with %. Show what's actually true and impressive: *"Sent to Copilot: 188-token profile (no source code) · 1 premium request · 16k tokens billed, mostly cached system prompt."* Hide the % row when offline or when the baseline is under ~5k tokens:
  ```python
  if r.offline or r.baseline_tokens < 5000:
      lines[2] = f"  {'Sent to Copilot':<30}{r.payload_tokens:>8,} tok   profile only, no source files"
  ```

### Medium

**M1. The ship branch is cut from the current HEAD, not from the base branch.** `src/shipit/shipper.py:222` (`git switch -c <branch>`). *Scenario:* you run `shipit` while on `feature/x` with 4 unpushed commits; the PR to `main` contains those 4 commits plus `ci.yml`. *Fix:* `_git(runner, repo, "switch", "-c", branch, f"origin/{default_branch}")` after a `git fetch origin <base>`, or refuse when `HEAD != origin/<base>`.

**M2. Secret masking runs over the generated workflow and erases content.** `src/shipit/cli.py:197` → `masking.write_artifact` → `masking.py:77` `mask(content)`. *Scenario (reproduced):* a repo using `os.getenv("STRIPE_API_KEY")` gets `# requires ***` instead of `# requires secret: STRIPE_API_KEY` in the shipped `ci.yml`. The same regex turns `id-token: write` into `***` and `NPM_TOKEN: ${{ secrets.NPM_TOKEN }}` into `*** secrets.NPM_TOKEN }}`, which corrupts YAML the moment a template emits OIDC or env secrets. *Fix:* the workflow holds no secret values (static checks already reject literals), so write it unmasked:
```diff
- generated = masking.write_artifact(repo, "ci.generated.yml", render_workflow(spec, profile))
+ generated = shipit_dir / "ci.generated.yml"
+ generated.parent.mkdir(parents=True, exist_ok=True)
+ generated.write_text(render_workflow(spec, profile), encoding="utf-8", newline="\n")
```

**M3. Unsupported repos are touched before they are rejected (FR-3, US7-AC2).** `cli.py:90` writes `state.json`; `cli.py:139` runs the Copilot liveness probe; `cli.py:157` runs `gh pr list`, all before `detect()` at `cli.py:171`. *Scenario:* `shipit --yes` in a pnpm repo spends a Copilot premium request and 15 s, then exits 4 with `.shipit/state.json` present (observed). *Fix:* run `detect()` (pure, ~50 ms) right after the git-tree check and before the gh/Copilot checks. Write `state.json` only after detection succeeds.

**M4. The Copilot liveness probe costs 15.6 s and a premium request, and uses a different binary.** `src/shipit/preflight.py:131-134` runs bare `copilot` (which can resolve to the VS Code shim), while the planner uses `resolve_copilot_exe()` (the npm native binary). *Scenario:* 15 s of silent "[1/8] Preflight" on stage, and the probe can pass or fail independently of the real call. *Fix:* drop the probe. `planner.plan` already falls back to rules on `CopilotUnavailableError` (`planner.py:127-128`). Add a `rich` spinner around the plan and watch steps.

**M5. Windows `.cmd` fallback can pass CI-log text through `cmd.exe`.** `src/shipit/copilot_client.py:68,79-80`: if the native exe isn't found, `shutil.which("copilot")` can return the npm `copilot.cmd`. CPython runs `.cmd` files through `cmd.exe` without escaping, and the fixer prompt (`-p`) contains CI log text. *Scenario:* a test prints `& del …` or `%PATH%`, which breaks the prompt or worse. *Fix:* refuse `.cmd`/`.bat` and raise `CopilotUnavailableError("native copilot.exe not found")`.

**M6. `shipit doctor` never shows its table when something fails.** `cli.py:76-84`: `run_preflight` raises on failure, so only the joined error line prints, and `doctor` returns 0 on success regardless. *Fix:* call a non-raising variant (`raise_on_fail=False`), print every row, and `return 0 if report.ok else 2`.

**M7. Error hints and agents point to commands that don't exist.** `validator.py:114` says "re-run `shipit validate`". `ci-engineer.agent.md:11,14` (`shipit generate`, `shipit validate`), `stack-analyst.agent.md:11` (`shipit detect --json`, which errors with `unrecognized arguments: --json`) and `test-engineer.agent.md:11,13` (`shipit graph`) do the same. *Fix:* change the hint to "re-run `shipit run --dry-run`" and fix the agent text.

**M8. The test double hides failures.** `src/shipit/runner.py:95`: `FakeRunner` returns success for any unscripted command. *Fix:* add `FakeRunner(strict=True)`, which raises `AssertionError(f"unscripted: {argv}")`, and use it in `test_watcher.py`/`test_integration_watch_heal.py`. That would have caught H1.

### Low
- **L1** `docs/SPEC.md` contains 62 mojibake sequences (`Â§`, `â€”`, `â‰¤`); `models.py` has 2. They look sloppy on GitHub. Fix: replace `Â§`→`§`, `â€”`→`—`, `â‰¤`→`≤`.
- **L2** `shipit --help` and `run --help` have **no descriptions** for any subcommand or flag (`cli.py:37-57`). Add `help=` strings.
- **L3** Errors print twice: once from `ui.step` (`ui.py:97-99`), once from `ui.error`. Example: `✖ pnpm project detected…` appears 2×.
- **L4** Commits in users' repos carry ShipIt's internal SPEC IDs (`shipper.py:96`, `"Implements: FR-8, FR-9, FR-11"`). That's meaningless to a target repo; drop it from product output and keep FR IDs for ShipIt's own commits.
- **L5** The artifact is `pipeline.spec.json` (`cli.py:183`), but the SPEC and commit text say `pipeline.spec.yaml`.
- **L6** `ASSETS_ROOT = parents[2]` (`cli.py:34`) only finds `.github/agents` in an editable install. A wheel install silently falls back to rules.
- **L7** Agent copies drift: `spikes/assets/.github/agents/{ci-fixer,pipeline-architect}.agent.md` differ from `.github/agents/` (different hashes). The `plugin/` copies match today. Delete `spikes/` or add a sync test.
- **L8** `pipeline-architect.agent.md:44-45` advertises `poetry|uv|pnpm|yarn`, but `models.Runtime` only accepts `pip|npm`, which invites retries.
- **L9** `code-reviewer.agent.md` step 2 repeats the security sentence twice.
- **L10** `.copilot/mcp-config.json` holds an `EXAMPLE-github` server pointing at a non-existent package. Remove it so a judge doesn't open it.
- **L11** Prompts and raw Copilot responses are saved unmasked (`copilot_client.py:117`, `planner.py:153`). The inputs are already redacted upstream, so the risk is low, but this contradicts "everything written to `.shipit/` is masked".

---

## 5. Scorecard (strict, 1–10)

| Area | Score | Reason |
|---|---|---|
| Functionality | 6 | Repo → validated PR works (live transcripts + my dry runs); green and heal never live; Copilot's plan equals the rules plan on the demo repos |
| Reliability | 5 | H1 dirty-tree crash, M1 wrong base, untested `reset.ps1 -Confirm`, no git history while agents edit live |
| Code quality | 7 | Clean module split, argv-only `subprocess` (no `shell=True`), bounded loops, typed models. Minus dead code (H1), duplicated `COMMIT_RE` (planner + shipper), lazy in-function imports |
| Test quality | 6 | 274 AC-named unit tests and a hermetic e2e with a real git origin are strong. Minus the default-success fake, e2e only offline, no test for the actionlint-revert path |
| Safety | 7 | Never-main guard, explicit refspec, allow-list, 3-cap, redaction, minimal runtime agent tools all good. Minus the test-weakening loophole (H2), masking corrupting output (M2), `.cmd` fallback (M5) |
| Use of Copilot features | 6 | Real runtime custom agents with tool allow and deny lists, plus skills, invoked via `copilot -p`: genuinely good. The 10 build-time squad agents and the huge `.squad/templates` scaffolding read as decoration; Playwright MCP isn't configured; 12 reviews still PENDING |
| UX / terminal output | 5 | Clear `[n/8]` steps and summary line. Minus ~30 s of silent waiting, empty `--help`, duplicate errors, "Layer 1" and "100% less" wording |
| Docs | 7 | Unusually honest about what's unverified (a real strength). Too many docs; the README's first screen is a status disclaimer; SPEC mojibake; agents cite non-existent commands |
| Demo-readiness | 3 | No live green run, no live heal, no video, PR #1 still open on all 3 demo repos (a rerun would just say "PR already exists"), reset `-Confirm` never run, project not pushed |
| Innovation | 6 | "Deterministic core, LLM at the edges, guarded self-heal" is a strong, defensible architecture; CI generation itself is a crowded idea |
| **Overall** | **5** | Solid engineering whose winning moment is still unproven |

**What it would take to reach 9/10:** (1) a live, recorded red → `ci-fixer` → green heal on a real repo, with the PR timeline showing 2 commits; (2) the H1/H2 guards fixed and demonstrated (show a cheating fix rejected with "Needs a human"); (3) the repo pushed with a clean history; (4) a 30-second, jargon-free terminal story with spinners, an honest cost line and one before/after number; (5) ShipIt's own CI generated by ShipIt (dog-fooding: "this repo's CI was made by the tool you're looking at").

---

## 6. Clarity recommendations (3-minute jury)

**Tagline:** *"ShipIt: one command takes a repo from no CI to a green pull request, and fixes its own CI failures without touching your code."*

**README first screen** (replace the current "Status" paragraph, and move it to a "Limitations" section further down):
```
# ShipIt
One command: repo → reviewed PR with green CI. Copilot plans and repairs; deterministic code decides.

[screenshot: terminal summary  +  PR with rendered Mermaid graph  +  green check]

  shipit        # in any pip or npm repo

1. Detects your stack (no AI, no network)
2. Copilot agent plans the pipeline from a 200-token profile, never your source
3. Generates the workflow from templates and lints it with actionlint
4. Opens a PR (never pushes to main), watches CI
5. If CI fails, Copilot proposes a fix to CI config only (max 3 tries); app-code issues → "Needs a human"
```

**Terminal wording:**
| Now | Better |
|---|---|
| `[1/8] Preflight ✔ checks passed` | `Ready ✔ git clean · gh ✔ · actionlint ✔ · Copilot ✔` |
| `✔ planned by copilot` / `rules` | `✔ Copilot pipeline-architect planned 3 stages` / `✔ Offline planner (no Copilot)` |
| `Layer 1: [lint] [test]  Dependencies: lint -> build…` | `lint ─┐` / `test ─┴─▶ build` |
| `Token meter … 7.8% less repo context` | `Sent to Copilot: 188-token profile, no source files · 1 request` |
| `ci-fixer proposing patch (attempt 1/3)` | `CI failed: ModuleNotFoundError 'yaml' → Copilot ci-fixer: add PyYAML to requirements.txt (guard ✔ CI file only)` |

**Jargon to drop on stage and in user-facing output:** FR/NFR IDs, G1–G4 gates, squad leads, "payload est.", "rules planner", `NEEDS_HUMAN`, `infra-flaky`, "Layer", "Wave".

**One before/after metric:** *"Adding CI by hand: ~60 min (team estimate). With ShipIt: ~45 s to PR, ~N min to green, 1 automatic fix, 0 lines of app code touched."* Measure N on the public repo and label the 60 min as an estimate.

**The 3 moments to show:**
1. **The graph and the PR**: one command, the DAG in the terminal, then the PR with the rendered Mermaid graph (`demo-next-app`).
2. **The heal**: `demo-py-broken` goes red with `ModuleNotFoundError: yaml`, Copilot's diagnosis appears, the guard approves `requirements.txt`, a second commit lands, and CI turns green. *This is the moment that wins; everything else supports it.*
3. **The refusal**: a fix that needs app code (or one that tries to delete a test, after H2) produces a "Needs a human" comment, and `git log origin/main` is unchanged.

---

## 7. Action plan to 16:30

Clock assumes you start at ~11:00. **Feature freeze 15:30. Backup video recorded before 16:00.**

| # | When | Est. | Must / Nice | Item | Files |
|---|---|---|---|---|---|
| 1 | 11:00 | 15 min | **Must** | Commit and push ShipIt (C1); pause or serialise agent edits; tag each good state | none (git) |
| 2 | 11:15 | 75 min | **Must** | Unblock live CI (C2): personal account, public `demo-*` repos, `gh auth setup-git`. Run all 3 for real; get the first green run and the first real heal; fix whatever breaks | `demo/make_demo_repos.py` (run only) |
| 3 | 12:30 | 25 min | **Must** | Fix H1 (catch `WorkflowInvalidError` → revert) and add a strict-runner test | `src/shipit/watcher.py`, `tests/test_watcher.py` |
| 4 | 12:55 | 30 min | **Must** | Close H2: no removed `run:` commands, no changed test/lint/build scripts, no pytest `addopts` edits. Add 3 tests | `src/shipit/guards.py`, `tests/test_guards.py` |
| 5 | 13:25 | 40 min | **Must** | Stage polish: drop the Copilot liveness probe (M4), add spinners on plan and watch, fix the token line (H3), add `--help` text (L2), fix the `shipit validate` hint (M7) | `src/shipit/preflight.py`, `cli.py`, `tokens.py`, `ui.py`, `validator.py` |
| 6 | 14:05 | 25 min | **Must** | README first screen and tagline; cut DEMO.md to the 3 moments; fix SPEC mojibake | `README.md`, `docs/DEMO.md`, `docs/SPEC.md` |
| 7 | 14:30 | 60 min | **Must** | Two full rehearsals on the public repos. Run `demo\reset.ps1 -Confirm` for the first time **now**, not at 16:15. Then freeze at 15:30 and record the backup video by 16:00 | `demo/reset.ps1` (run only) |
| 8 | spare | 20 min | Nice | M2 (write the workflow unmasked), M1 (branch from `origin/<base>`), M3 (detect before gh/Copilot) | `src/shipit/cli.py`, `src/shipit/shipper.py` |

**Most likely to break on stage, in order:** (1) the first-ever live green or heal surprises you; (2) the demo repos still have PR #1 open, so `shipit` prints "PR already exists" and exits; (3) `gh`/`git` credentials (EMU vs personal, Git Credential Manager; see E2E B4); (4) 30 s of silent Copilot waits read as a hang; (5) the venue Wi-Fi. The fallback is `shipit --dry-run --offline-agent` plus the video.
