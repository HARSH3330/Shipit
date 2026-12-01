# ShipIt: SPEC

> Source of truth for WHAT ShipIt does and HOW WE KNOW it works. Implementation detail lives in `DESIGN.md`; scope and schedule in `PLAN.md`. If they disagree with this file, this file wins and the other must be fixed.
> Status: v1, 2026-11-30. Build window: 4h45m, solo.

## Conflicts resolved (PLAN / DESIGN / agents vs this SPEC)
| # | Conflict | Chosen | Docs updated |
|---|---|---|---|
| K1 | Branch name: `shipit/ci-<ts>` (shipper agent) vs `shipit/add-ci-<ts>` (PLAN, DESIGN) | `shipit/add-ci-<UTC yyyyMMdd-HHmmss>` | `shipper.agent.md` |
| K2 | Demo heals "on attempt 2" (PLAN Â§9) vs deterministic 1-attempt heal (DESIGN Â§13.3) | Broken repo heals on attempt 1; the contract is "within 3" | PLAN Â§9 |
| K3 | Profile size target â‰¤ 1 KB (PLAN) vs â‰¤ 1.5 KB asserted (DESIGN) | â‰¤ 1.5 KB | PLAN Â§4.1 |
| K4 | Re-run: DESIGN only resumes on a `shipit/*` branch; from `main` the timestamped branch name would open a duplicate PR | Before creating a branch, ShipIt looks for an open ShipIt PR and, if found, creates nothing (FR-12) | DESIGN Â§8.1, Â§11 |
| K5 | DESIGN Â§0/Â§2 call a reviewer agent a STRETCH "Squad role" and list only 2 agents | The 9-agent CI Squad is **build-time tooling** (not a product requirement). Runtime agents stay exactly `pipeline-architect` and `ci-fixer` | DESIGN header + Â§2 |
| K6 | DESIGN Â§12 test names are by module; the SPEC needs tests named by acceptance criterion | Acceptance tests are `test_us<N>_ac<M>_<slug>`; module tests may stay as designed | DESIGN Â§12 |

**Open questions Q1â€“Q6 were answered by the user (see Â§11 "Decisions").**

## 1. Vision
Signify teams have many repos with missing or inconsistent CI, and every repo costs an engineer an hour or more. **ShipIt: one command from repo to green CI.** It detects the stack, plans a pipeline, shows it as a graph, generates and lints the workflow, opens a PR, then watches the run and fixes CI-only failures (max 3 attempts), without ever touching `main`.

## 2. Users and context
A Signify developer with a new or legacy Python (pip) or Next.js (npm) repo on GitHub, no or inconsistent CI, a laptop with `gh auth login` done. Reviewer = the same developer, who approves via the PR.

## 3. User stories and acceptance criteria
Notation: ACs are the tests. Names: `test_us<N>_ac<M>_*`.

**US1 (MUST): Python repo â†’ PR with valid CI.** As a developer with a pip-based Python repo without CI, I run `shipit` and get a PR with a valid workflow.
- AC1 Given a clean Python repo (`requirements.txt`, pytest) on its default branch, When I run `shipit --yes`, Then the profile says `stack=python`, `package_manager=pip` and the spec has a `test` stage.
- AC2 When generation finishes, Then `.github/workflows/ci.yml` passes `actionlint` (exit 0).
- AC3 When shipping, Then branch `shipit/add-ci-<UTC>` is pushed, a PR to the default branch is opened, and no commit is added to the default branch.
- AC4 Given an open ShipIt PR for this repo, When I rerun, Then no branch or PR is created, the existing PR URL is printed, exit 0.
- AC5 Given `.github/workflows/ci.yml` already exists, Then `shipit-ci.yml` is written and `ci.yml` is byte-identical.
- AC6 Given a dirty working tree, or `gh` without the `workflow` scope, or `actionlint` missing, Then ShipIt prints the cause and the fix command, exits 2 and changes nothing.

**US2 (MUST): Next.js repo â†’ PR with valid CI.**
- AC1 Given a clean Next.js repo with `package-lock.json`, When I run `shipit --yes`, Then the profile says `stack=node`, `package_manager=npm` and lists the lint/test/build commands that exist in `package.json`.
- AC2 Then `ci.yml` passes `actionlint`, uses the npm cache and the Node version from `.nvmrc`/`engines` (default 20).
- AC3 Then a branch and PR are created exactly as US1 AC3.

**US3 (MUST): See the pipeline as a graph before anything is pushed.**
- AC1 Given a valid spec, When the Visualise step runs, Then the terminal shows every stage and every dependency, before any git write.
- AC2 Then `.shipit/pipeline.md` contains a Mermaid flowchart with one node per stage and one edge per `needs` entry.
- AC3 Then the same Mermaid block is in the PR description.
- AC4 Given I answer `n` at "Proceed?", Then nothing is committed or pushed and exit is 130.

**US4 (MUST): `--dry-run` does everything locally.**
- AC1 Given `--dry-run`, Then `git status --porcelain` is unchanged, no branch/commit/push/PR is made and no `gh` network call is made.
- AC2 Then profile, spec, diagram and `.shipit/ci.generated.yml` (actionlint-clean) exist and the git/gh commands that would run are printed; exit 0.
- AC3 Given `--offline-agent`, Then the run completes with no Copilot call.

**US5 (SHOULD): CI fails â†’ self-heal in â‰¤ 3 attempts, or stop with a diagnosis.**
- AC1 Given `demo-py-broken` (PyYAML missing from `requirements.txt`), When the run fails, Then the fix changes only allow-listed files, is pushed to the same `shipit/` branch, and the run turns green within 3 attempts (target: 1).
- AC2 Given CI that stays red, Then after the 3rd attempt ShipIt makes no further push, posts a PR comment with the diagnosis (category, root cause, attempts table, redacted log excerpt) and exits 3.
- AC3 Given `--no-heal`, Then nothing is pushed after the red run, the diagnosis comment is posted, exit 3.
- AC4 Throughout, the default branch has no new commit.

**US6 (SHOULD): Fix needs app-code changes â†’ NEEDS_HUMAN, nothing applied.**
- AC1 Given the fixer reports `touches_app_code=true` or proposes a path outside the allow-list, Then no file in the working tree changes and no commit or push happens.
- AC2 Then the PR comment contains "Needs a human" and the suggested change; exit 3.

**US7 (MUST): Unsupported stack â†’ clear message, non-zero exit, nothing changed.**
- AC1 Given a monorepo or polyglot repo (without `--stack`), a pnpm/yarn/poetry/uv repo, or no recognisable stack, Then ShipIt prints the reason and the next action and exits 4.
- AC2 Then `git status --porcelain` is empty, no branch exists, and no `gh` or Copilot call was made.

**US8 (SHOULD): Token savings shown at the end.**
- AC1 Given a successful run with Copilot, Then three labelled numbers are printed: whole-repo context estimate, ShipIt payload estimate, Copilot billed tokens (measured).
- AC2 Then the whole-repo estimate is larger than the payload estimate on both demo repos, and the savings % is shown for planning only.
- AC3 Then the PR body contains the token line; estimates are labelled "est.".
- AC4 Given `--offline-agent`, Then the billed line says "n/a (offline)".

## 4. Functional requirements
Each is testable. Priority matches PLAN cut lines (MUST â‰ˆ 14:45, SHOULD â‰ˆ 15:50, STRETCH after).

| ID | Pri | Requirement (measurable) |
|---|---|---|
| FR-1 | MUST | Preflight verifies: git work tree is clean, `gh` is authenticated with `repo` and `workflow` scopes (skipped with `--dry-run`, which needs no `gh` login), `actionlint` is on PATH, Copilot responds (skipped with `--offline-agent`). Any failure exits 2 before any change. |
| FR-2 | MUST | Detect (no LLM, no network) yields `project-profile.json` valid against `shipit.profile/v1` with stack (python/node), language version, package manager (pip/npm), install/lint/test/build commands that exist, default branch, required secret **names**; â‰¤ 1.5 KB; same repo â†’ identical output. |
| FR-3 | MUST | Unsupported repos (monorepo/polyglot without `--stack`, pnpm/yarn/poetry/uv, no stack) stop with exit 4, a reason and a next action, writing nothing outside `.shipit/logs/`. |
| FR-4 | MUST | Plan: the Copilot agent receives only the profile (no repo files in the prompt) and returns a spec valid against `shipit.pipeline/v1` (DAG acyclic, every `needs` resolves, every command appears verbatim in the profile, no shell metacharacters). Invalid output: retry once with the error; second failure exits 1 and saves the response. |
| FR-5 | MUST | A deterministic rules planner produces a valid spec offline; it is used with `--offline-agent` and automatically when Copilot is unavailable (banner shown and noted in the PR). |
| FR-6 | MUST | Visualise renders the spec as a terminal diagram and a Mermaid block in `.shipit/pipeline.md` (one node per stage, one edge per `needs`) before any git write. |
| FR-7 | MUST | A "Proceed?" confirmation precedes shipping, skipped only by `--yes` or `--dry-run`; `n` exits 130 with nothing changed. Without a TTY and without `--yes`, ShipIt exits 2 before any change with "re-run with --yes". |
| FR-8 | MUST | Generate renders `ci.yml` from Jinja templates (not LLM): triggers, language-version setup, dependency cache, `needs:` from the spec; same spec â†’ byte-identical output; never overwrites an existing `ci.yml` (writes `shipit-ci.yml`). |
| FR-9 | MUST | Validate runs `actionlint` and the static safety checks on the generated workflow; exit 0 is required before any git write; a failure stops with the findings (exit 1). |
| FR-10 | MUST | `--dry-run` runs detectâ†’validate, writes only under `.shipit/`, runs no git write or `gh` call, prints the commands it would run, exits 0. |
| FR-11 | MUST | Ship: creates `shipit/add-ci-<UTC>`, stages only the generated workflow, commits with a Conventional Commit (`^(ci|fix\(ci\)|chore)(\([a-z-]+\))?: .{3,72}$`) plus FR/trailer lines as designed, pushes with an explicit `HEAD:refs/heads/<branch>` refspec, opens a PR with `gh pr create`. PR body has summary, Mermaid graph, stage table, required secret names, token line, review checklist. |
| FR-12 | MUST | Idempotent: if an open PR from a `shipit/*` branch exists for the repo, ShipIt prints its URL and creates no branch, commit or PR (exit 0). |
| FR-13 | MUST | Required secrets are only listed by name (profile, PR body); ShipIt never creates, reads values of, or prints secrets. |
| FR-14 | MUST | Every run writes artifacts and a JSON-lines log to `.shipit/` (excluded from git via `.git/info/exclude`); logged commands have secrets masked. |
| FR-15 | SHOULD | Watch: find the run for the pushed SHA (give up after 120 s), poll status with per-job progress, stop after 15 min. |
| FR-16 | SHOULD | Heal loop: on a red run fetch failed-job logs (â‰¤ 150 lines/job, â‰¤ 12k chars, redacted), call `ci-fixer`, apply a passing patch, commit, push to the same branch, re-watch. Hard cap 3 attempts (`--max-heal N` clamps to 3; `--no-heal` = 0); never two pushes without a run result between them. |
| FR-17 | SHOULD | Fix guards: only allow-listed CI-config paths; â‰¤ 3 files, â‰¤ 200 changed lines, files still parse, no `continue-on-error`/`|| true`/`pull_request_target`/new secrets; lockfiles, `.env*` and app source dirs always denied. A violation applies nothing. |
| FR-18 | SHOULD | App-code needed (fixer flag or guard rejection) ends the loop as NEEDS_HUMAN: working tree untouched, comment posted, exit 3. |
| FR-19 | SHOULD | Give-up (cap reached, infra failure, timeout, NEEDS_HUMAN) posts one PR diagnosis comment rendered from the last diagnosis and exits 3. |
| FR-20 | SHOULD | Token meter prints three numbers (whole-repo est., payload est., billed measured) in the DESIGN Â§9 format, saves them to `.shipit/summary.json` and adds the line to the PR body. |
| FR-21 | SHOULD | Final summary line: time to green (or time of failure), auto-fix count, PR number, "main untouched". |
| FR-22 | SHOULD | Rules-based offline fixer handles the known `ModuleNotFoundError` â†’ requirements pattern when Copilot is unavailable. |
| FR-23 | SHOULD | Standalone HTML preview of the graph (`.shipit/pipeline.html`). |
| FR-24 | STRETCH | `docker` stage when a Dockerfile exists (build only). |
| FR-25 | STRETCH | Package as a Copilot CLI plugin (`.claude-plugin/plugin.json` + agents + skills). |
| FR-26 | STRETCH | `--llm-generate` with an agent repair loop for YAML. |
| FR-27 | STRETCH | Post-deploy health-check stub (SRE theme). |
| FR-28 | STRETCH | pnpm, yarn, poetry, uv support (needs DESIGN update first). |

## 5. Non-functional requirements
| ID | Pri | Requirement (measurable) |
|---|---|---|
| NFR-1 | MUST | Safety: ShipIt never pushes to the default branch or any non-`shipit/` branch (push guard in code; unit-tested for main, master, default, empty). Every change reaches the repo only through a PR. |
| NFR-2 | MUST | No secrets in logs, commits, PR text, prompts or `.shipit/`: `.env*` are never read; a redaction test with a planted token shows `***` everywhere. |
| NFR-3 | MUST | Runtime agents have minimal tools: `pipeline-architect` = `skill` only; `ci-fixer` = `view grep glob skill`, with shell/write denied and `.env*` read denied. `grep -rE "allow-all\|yolo\|allow-all-tools" src/` returns nothing. |
| NFR-4 | MUST | All loops are bounded: heal â‰¤ 3, planner retry = 1, run discovery â‰¤ 120 s, run watch â‰¤ 15 min, Copilot call timeout â‰¤ 180 s. |
| NFR-5 | MUST | Runs on Windows 11 (PowerShell) with Python â‰¥ 3.11 and only the runtime dependencies pydantic, jinja2, pyyaml, rich. ShipIt itself is Python only. Linux: SHOULD (see Q2). |
| NFR-6 | SHOULD | Time: on the demo repos, ShipIt-controlled time from start to PR opened â‰¤ 60 s (excluding the confirmation prompt); each heal attempt â‰¤ 60 s of ShipIt time (excluding Actions wait). Target time to green â‰¤ 8 min (depends on the Actions queue, so reported, not enforced). |
| NFR-7 | SHOULD | Token budget: planner payload â‰¤ 1,500 est. tokens; fixer payload â‰¤ 6,000 est. tokens; Copilot billed input â‰¤ 20k per planner call. |
| NFR-8 | MUST | Determinism: the same repo state produces a byte-identical profile and `ci.yml`. |
| NFR-9 | MUST | Output: each step prints `[n/7]` header and âœ”/âœ–/âš ; every error states the cause and the next action; no stack trace without `--verbose`; output degrades to plain text without a TTY. |
| NFR-10 | MUST | The unit suite runs in < 10 s with no network and no Copilot (all external commands via a fake runner). |

## 6. Interfaces (contract)
**Commands:** `shipit [run] [--repo PATH] [--dry-run] [--offline-agent] [--no-heal] [--max-heal N] [--no-watch] [--yes] [--stack python|node] [--base BRANCH] [--plan-model M] [--fix-model M] [--verbose] [--no-color]`; `shipit detect [--repo PATH]` (MUST); `shipit doctor` (SHOULD); `shipit --version`. Flag semantics: DESIGN Â§10.1.

**Exit codes:** `0` success (PR opened and, if watched, green; dry-run ok; existing PR found) Â· `1` error Â· `2` preflight failed Â· `3` CI still red / NEEDS_HUMAN (diagnosis posted) Â· `4` unsupported repo Â· `130` aborted by the user.

**Files read:** repo manifests, lockfile names, `.python-version`/`.nvmrc`, test folders, Dockerfile presence; never `.env*`.
**Files written:** `.shipit/project-profile.json`, `.shipit/pipeline.spec.yaml`, `.shipit/pipeline.md`, `.shipit/summary.json`, `.shipit/logs/shipit.log` (always); `.shipit/ci.generated.yml` (dry-run); `.github/workflows/ci.yml` or `shipit-ci.yml` (ship); fix commits touch only the FR-17 allow-list.
**Schemas:** `shipit.profile/v1` and `shipit.pipeline/v1`, defined in DESIGN Â§4 (not copied here).

## 7. Out of scope
Monorepos; private registries; creating secrets or cloud credentials (only list names); production deploys; merging PRs; pushing to the default branch; stacks other than Python (pip) and Next.js/Node (npm) in the MUST/SHOULD scope; editing application source (flag only).

## 8. Demo acceptance
Repos (personal, public, dummy code): `demo-py-fastapi`, `demo-next-app`, `demo-py-broken` (DESIGN Â§13).
| Repo | Command | Must be visible on screen |
|---|---|---|
| demo-py-fastapi | `shipit` | Detect line (python 3.11, pip, ruff, pytest); spec stages; graph; `actionlint clean`; branch `shipit/add-ci-*`; PR URL; green run; token meter; "main untouched" |
| demo-next-app | `shipit` | Same, with node/npm, `.next/cache`; Mermaid rendered in the PR body |
| demo-py-broken | `shipit` | Red run (`ModuleNotFoundError: yaml`); `ci-fixer` diagnosis; guard âœ” for `requirements.txt`; fix commit + push; green run; PR timeline with 2 commits; summary "auto-fixes 1" |
| any | `shipit --dry-run --offline-agent` | Diagram and "no changes made" with Wi-Fi/Copilot unavailable (fallback) |

## 9. Definition of Done (hackathon)
- [ ] All MUST FRs/NFRs pass their tests in the matrix; `pytest -q` and `ruff check .` green.
- [ ] Manual checklist M1-M8 and M10 (DESIGN Â§12) ticked; M9 and M11 if SHOULD shipped.
- [ ] Real PRs opened and green on both good demo repos; `git log origin/main` unchanged on all three.
- [ ] If SHOULD shipped: `demo-py-broken` heals on attempt 1 and `--max-heal 0` posts a diagnosis.
- [x] No `allow-all`/`yolo` in `src/` (NFR-3); redaction test passes (NFR-2). (verified 2026-12-01: 0 matches, pytest 272 passed)
- [ ] README quickstart, `docs/DEMO.md` with the 3-minute script, backup video saved.
- [ ] Every commit message and PR references FR/NFR IDs.
- [ ] Submitted before 16:30.

## 10. Traceability matrix
Squads (build-time ownership; agents in `.squad/team.md`): **Pipeline** = stack-analyst, pipeline-architect, ci-engineer Â· **Ship & Heal** = shipper, ci-fixer Â· **Quality** = test-engineer, code-reviewer. `ci-lead` coordinates all three; `scribe` documents. M# = DESIGN Â§12 manual checklist item (1 doctor, 2 dry-run py, 3 dry-run next, 4 offline dry-run, 5 real py, 6 real next, 7 real broken, 8 `--max-heal 0`, 9 forbidden fix, 10 no-allow-all grep, 11 demo reset).

| Req | Story | Module (DESIGN Â§3) | Test | Squad |
|---|---|---|---|---|
| FR-1 | US1 AC6 | preflight | `test_us1_ac6_preflight_exit2`, M1 | Ship & Heal |
| FR-2 | US1 AC1, US2 AC1 | detector | `test_us1_ac1_python_profile`, `test_us2_ac1_next_profile`, `test_profile_size` | Pipeline |
| FR-3 | US7 | detector, cli | `test_us7_ac1_unsupported_exit4`, `test_us7_ac2_nothing_changed` | Pipeline |
| FR-4 | US1 AC1 | planner, copilot_client | `test_planner_retry_once`, `test_copilot_parse_*`, M5 | Pipeline |
| FR-5 | US4 AC3 | rules_planner, planner | `test_us4_ac3_offline_no_copilot`, M4 | Pipeline |
| FR-6 | US3 AC1-2 | visualiser, ui | `test_us3_ac1_terminal_graph`, `test_us3_ac2_mermaid_nodes_edges` | Pipeline |
| FR-7 | US3 AC4 | cli | `test_us3_ac4_decline_exit130` | Ship & Heal |
| FR-8 | US1 AC5, US2 AC2 | generator | `test_us2_ac2_node_ci_yml_golden`, `test_us1_ac5_no_overwrite`, `test_generator_deterministic` | Pipeline |
| FR-9 | US1 AC2 | validator | `test_us1_ac2_actionlint_clean`, `test_validator_bad_yaml_blocks_ship` | Pipeline |
| FR-10 | US4 AC1-2 | cli, shipper | `test_us4_ac1_dry_run_no_git_writes`, `test_us4_ac2_artifacts`, M2, M3 | Quality |
| FR-11 | US1 AC3, US2 AC3, US3 AC3 | shipper | `test_us1_ac3_pr_created_not_main`, `test_us3_ac3_graph_in_pr_body`, M5, M6 | Ship & Heal |
| FR-12 | US1 AC4 | shipper | `test_us1_ac4_rerun_no_duplicate_pr` | Ship & Heal |
| FR-13 | US2 AC1 | detector, shipper | `test_secrets_names_only` | Pipeline |
| FR-14 | all | runner, cli | `test_artifacts_and_log_masked` | Quality |
| FR-15 | US5 | watcher | `test_watcher_find_run_timeout`, `test_watcher_green` | Ship & Heal |
| FR-16 | US5 AC1-3 | watcher, copilot_client | `test_us5_ac1_heal_in_one_attempt`, `test_us5_ac2_cap_three_then_comment`, `test_us5_ac3_no_heal`, M7, M8 | Ship & Heal |
| FR-17 | US6 AC1 | guards | `test_us6_ac1_guard_rejects_app_code`, `test_guards_patch_checks` | Ship & Heal |
| FR-18 | US6 | watcher, guards | `test_us6_ac1_no_changes_applied`, `test_us6_ac2_needs_human_comment`, M9 | Ship & Heal |
| FR-19 | US5 AC2, US6 AC2 | watcher | `test_us5_ac2_cap_three_then_comment` | Ship & Heal |
| FR-20 | US8 | tokens | `test_us8_ac1_three_numbers`, `test_us8_ac2_baseline_gt_payload`, `test_us8_ac4_offline_na` | Quality |
| FR-21 | US5 | cli, ui | `test_summary_line`, M7 | Quality |
| FR-22 | US5 | rules_fixer | `test_rules_fixer_modulenotfound` | Ship & Heal |
| FR-23 | US3 | visualiser | manual check (Playwright screenshot of `.shipit/pipeline.html`) | Quality |
| FR-24 to FR-28 | n/a | n/a | manual check when built | Pipeline (24, 25, 26, 28), Ship & Heal (27) |
| NFR-1 | US1 AC3, US5 AC4 | guards, shipper | `test_nfr1_push_guard_refuses_main`, M5-M7 | Ship & Heal |
| NFR-2 | US5 | guards, runner | `test_nfr2_redaction_planted_token` | Quality |
| NFR-3 | US5 | copilot_client | `test_nfr3_copilot_argv_minimal_tools`, M10 | Quality |
| NFR-4 | US5 AC2 | watcher, planner | `test_nfr4_loops_bounded` | Ship & Heal |
| NFR-5 | US1, US2 | all | manual check (Windows run; Linux via ShipIt's own CI) | Quality |
| NFR-6 | US1, US5 | cli | manual check (timings in `summary.json`) | Quality |
| NFR-7 | US8 | tokens, planner | `test_nfr7_payload_budget` | Quality |
| NFR-8 | US4 | generator, detector | `test_generator_deterministic`, `test_detector_deterministic` | Pipeline |
| NFR-9 | all | ui, errors | `test_nfr9_error_has_cause_and_next_action` | Quality |
| NFR-10 | n/a | tests/ | `pytest -q` wall time < 10 s | Quality |

Every MUST row has a test and a squad owner.

## 11. Decisions (former open questions, answered by the user)
- **Q1 Streamlit:** keep the current plan: CLI + static HTML preview (FR-23); Streamlit stays a STRETCH dashboard.
- **Q2 Linux:** SHOULD, only for ShipIt's own CI. Not required for the demo.
- **Q3 Dry-run and `gh`:** `--dry-run` works WITHOUT a `gh` login (FR-1 skips the gh check in dry-run; FR-10 already forbids `gh` calls).
- **Q4 "Proceed?" in non-TTY:** requires `--yes`; otherwise exit 2 before any change (FR-7).
- **Q5 Time-to-green baseline:** estimate is acceptable; label it "estimate".
- **Q6 Squad leads:** dedicated lead agents: `pipeline-lead`, `shipheal-lead`, `quality-lead`; `ci-lead` is the top-level router over them. Each lead checks its squad's output against FR/NFR IDs and lists them on a `SPEC:` line; `quality-lead`'s PASS/FAIL is judged against SPEC acceptance criteria.

## 12. Open questions
None.
