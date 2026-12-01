# CI Squad: work assignments (parallel waves)

Source: `docs/SPEC.md` (FR/NFR) and `docs/DESIGN.md` Â§3, Â§15. Run with `copilot --agent ci-lead -p "run wave N from .squad/assignments.md"`.

## Wave 0: blockers (parallel with each other)
| Task | Owner | FR/NFR |
|---|---|---|
| Skeleton: pyproject, models, errors, runner, config, cli stub | ci-engineer | FR-14, NFR-5, NFR-10 |
| `gh auth login --scopes repo,workflow` | **human** | FR-1 |
| 3 demo repos (DESIGN Â§13) | test-engineer, human pushes | US1, US2, US5 |

## Wave 1: after skeleton, ALL PARALLEL (separate modules, no shared files)
| Lane | Task | Owner | FR/NFR |
|---|---|---|---|
| A Pipeline | detector + fixtures | stack-analyst | FR-2, FR-3, FR-13, NFR-8 |
| A Pipeline | rules_planner | stack-analyst | FR-5 |
| A Pipeline | visualiser | ci-engineer | FR-6, FR-23 |
| A Pipeline | generator + templates + validator | ci-engineer | FR-8, FR-9 |
| A Pipeline | copilot_client + planner + assets | ci-engineer | FR-4, NFR-3 |
| B Ship & Heal | guards (push guard first) | shipper | NFR-1, FR-17, FR-18 |
| B Ship & Heal | preflight | shipper | FR-1 |
| C Quality | ui + token meter + log masking | test-engineer | FR-14, FR-20, FR-21, NFR-2, NFR-9 |

## Wave 2 (after guards)
| Task | Owner | FR/NFR |
|---|---|---|
| shipper + PR body + idempotency | shipper | FR-11, FR-12 |
| watcher + heal + giveup + rules_fixer | shipper | FR-15, FR-16, FR-19, FR-22, NFR-4 |
| acceptance tests `test_us*_ac*_*` per finished module | test-engineer | NFR-10 |

## Wave 3: sync
1. Review G2 (code-reviewer) || tests G3 (test-engineer), in parallel.
2. Wiring: cli run, `--dry-run`, `--no-watch` (ci-engineer; FR-7, FR-10).
3. E2E on 3 demo repos (test-engineer + shipper; needs gh login).
4. Docs, demo script (scribe).

Note: `ci-fixer` and `pipeline-architect` are runtime, read-only agents; they own no build tasks. The same task board is in the session SQL todos.

## Status
- Wave 0: skeleton DONE, demo repos DONE (local, not pushed), gh login BLOCKED on user. Details: .squad/log.md.
- Wave 1: DONE (all 8 tasks, 6 parallel lanes). 108 tests pass; code-reviewer PASS after fixes (.squad/completed.md) (1 skipped: actionlint not installed), ruff clean. Details: .squad/log.md. [FR-1 FR-2 FR-3 FR-4 FR-5 FR-6 FR-8 FR-9 FR-13 FR-14 FR-17 FR-18 FR-20 FR-21 FR-23 NFR-1 NFR-2 NFR-3 NFR-7 NFR-8 NFR-9]
  - Follow-ups for Wave 2/3: guards use config.FIX_ALLOWLIST (narrower than DESIGN 7.2); ui.log_event/masking not yet wired into cli (Wave 3); install actionlint for G1; no git on PATH here.
- Wave 2: shipper, watcher/heal/giveup, rules_fixer DONE (137 tests pass, ruff clean, code-reviewer 0 Critical/High; 2 Medium + 3 Low fixed). Acceptance tests `test_us1_ac3/ac4`, `test_us4_ac1`, `test_us5_ac1-3`, `test_us6_ac1-2`, `test_nfr4_loops_bounded` written. [FR-11 FR-12 FR-15 FR-16 FR-17 FR-18 FR-19 FR-22 NFR-1 NFR-2 NFR-4]
- Env: git, gh, actionlint installed (refresh PATH or open a NEW terminal). `gh` logged in as harsh-shah_signify with scopes repo, workflow. Demo repos pushed (PRIVATE: EMU account forbids public): github.com/harsh-shah_signify/demo-py-fastapi, demo-next-app, demo-py-broken.
- Wave 3: not started.
- fix-quality (test-engineer): DONE [FR-7 FR-13 NFR-2]

- Wave 3 cli-wiring (ci-engineer): DONE run/detect/doctor wired in src/shipit/cli.py + tests/test_cli.py (7 tests) [FR-7 FR-10 FR-14]; review PENDING

## Wave 3 status (2026-11-30, scribe)
- Wiring: DONE (cli.py run/detect/doctor; `.shipit/state.json` written after every step via src/shipit/state.py; timer labels `time to green` / `time of failure` / `elapsed ... not measured` for dry-run, --no-watch, existing PR). [FR-7 FR-10 FR-14 FR-19 FR-21]
- Review fixes: DONE (G2 findings in config/guards/shipper/watcher, byte-exact apply/revert). Follow-up fixes now in code: restore original branch after ship (`_restore_branch`), open-PR check right after preflight, give-up comment with run URL and job annotation. Unit-tested; NOT re-run live. [FR-12 FR-16 FR-17 FR-18 FR-19]
- Acceptance tests: DONE tests/test_acceptance_pipeline.py (17).
- Integration tests: DONE tests/test_integration_watch_heal.py, tests/test_integration_copilot.py. Full suite at 2026-11-30: 257 passed, ruff clean.
- Live E2E (docs/E2E-REPORT.md, docs/e2e-*.txt): PR + run discovery + give-up comment verified on 3 private demo repos; idempotency verified. **BLOCKED: GitHub-hosted runners are disabled by enterprise policy, every job failed in ~3 s with no steps.** Green CI and ci-fixer healing are UNVERIFIED live. Needs: enterprise admin, a self-hosted runner, or an allowed repo/org (docs/REHEARSAL.md).
- Docs: DONE README.md, docs/DEMO.md, docs/REHEARSAL.md, demo/README.md, demo/reset.ps1 (preview verified; `-Confirm` not run).
- Open / human: (1) unblock runners and re-run the live E2E; (2) screen-recorded backup video (manual, steps in docs/DEMO.md); (3) run `demo\reset.ps1 -Confirm` before a live demo; (4) `gh auth setup-git` for push credentials.

## Wave 5: CD (feat/cd-pages)
Status as of 2026-12-01 (scribe). Spec: SPEC US9, FR-29..31, NFR-1, NFR-4. Live CD is NOT verified; nothing below is marked DONE unless reviewed.
| Lane | Task | Owner | Status |
|---|---|---|---|
| A | Option B (demo page shows `#commit-sha`) | ci-engineer | IN PROGRESS |
| B | Demo fixture (`demo-next-app` CD-ready) | stack-analyst, test-engineer | IN PROGRESS |
| C | Deploy job template + graph CD stage + goldens | ci-engineer, pipeline-lead | IN PROGRESS |
| D | `src/shipit/deploy.py` (check_merge_conditions, merge_pr, find_deploy_run, watch_deploy_run, verify_live_sha, format_live_block) | shipper | IN PROGRESS |
| E | CLI wiring: `--deploy`, `--auto-merge`, `deploy-status`, exit codes | ci-engineer | IN PROGRESS |
| F | Docs: README "CI + CD", docs/DEMO.md, docs/DESIGN.md section 18 | scribe | DONE (docs only) |
| G | Review against SPEC US9 | code-reviewer | PENDING (blocks next wave on Critical/High) |
| H | Live test M12 on `demo-next-app` | shipper | BLOCKED on human approval |
SPEC: FR-29 pending, FR-30 pending, FR-31 pending, NFR-1 pending, NFR-4 pending (docs written; code unreviewed)
