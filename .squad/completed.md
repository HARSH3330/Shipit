# Completed work ledger

Append-only. One row per completed item. Maintained by `ci-lead`/`scribe`. Review column is the `code-reviewer` verdict against docs/SPEC.md (PENDING until reviewed).

| Date | Wave | Item | Owner | FR/NFR | Tests | Review |
|---|---|---|---|---|---|---|
| 2026-11-30 | 0 | Skeleton: pyproject, models, errors, runner, config, cli stub | ci-engineer | FR-14 NFR-5 NFR-10 | 9 pass | n/a (pre-rule) |
| 2026-11-30 | 0 | 3 demo repos (local, not pushed) | test-engineer | US1 US2 US5 | manual | n/a (pre-rule) |
| 2026-11-30 | 1 | detector | stack-analyst | FR-2 FR-3 FR-13 NFR-8 | 27 (with rules_planner) | PASS (re-review; 0 Critical/High) |
| 2026-11-30 | 1 | rules_planner | stack-analyst | FR-5 | see above | PASS (re-review; 0 Critical/High) |
| 2026-11-30 | 1 | visualiser (terminal, Mermaid, HTML) | ci-engineer | FR-6 FR-23 NFR-9 | 4 | PASS (re-review; 0 Critical/High) |
| 2026-11-30 | 1 | generator + templates | ci-engineer | FR-8 NFR-8 | pass | PASS (re-review; 0 Critical/High) |
| 2026-11-30 | 1 | validator | ci-engineer | FR-9 | pass (real actionlint test skipped) | PASS (re-review; 0 Critical/High) |
| 2026-11-30 | 1 | copilot_client + planner | ci-engineer | FR-4 NFR-3 NFR-4 | 13 | PASS (re-review; 0 Critical/High) |
| 2026-11-30 | 1 | guards | shipper | NFR-1 FR-17 FR-18 NFR-2 | pass | PASS (re-review; 0 Critical/High) |
| 2026-11-30 | 1 | preflight | shipper | FR-1 | pass | PASS (re-review; 0 Critical/High) |
| 2026-11-30 | 1 | ui + tokens + masking | test-engineer | FR-14 FR-20 FR-21 NFR-2 NFR-7 NFR-9 | 10 | PASS (re-review; 0 Critical/High) |

| 2026-11-30 | 1 | Review fixes: confirm needs --yes (FR-7), no .env read (NFR-2), single masking set incl. runner.mask, Copilot fallback (FR-5), timeouts (NFR-9), node cache (FR-8), default_branch (FR-2), remote check (FR-1), UsageRecord, mermaid ids | test-engineer, shipper, ci-engineer, stack-analyst | FR-1 FR-2 FR-5 FR-7 FR-8 FR-13 NFR-2 NFR-9 | 108 pass, 1 skip | PASS |
| 2026-11-30 | 2 | shipper + PR body + idempotency (src/shipit/shipper.py, templates/pr_body.md.j2) | shipper | FR-11 FR-12 NFR-1 | test_shipper.py 10 | PASS (0 Critical/High; fixes applied) |
| 2026-11-30 | 2 | watcher + heal + giveup comment (src/shipit/watcher.py, templates/pr_comment_giveup.md.j2) | shipper | FR-15 FR-16 FR-17 FR-18 FR-19 NFR-4 | test_watcher.py 13 | PASS (0 Critical/High; fixes applied) |
| 2026-11-30 | 2 | rules_fixer (src/shipit/rules_fixer.py) | shipper | FR-22 | test_rules_fixer.py 5 | PASS (Medium local-module finding fixed) |
| 2026-11-30 | 3 | G3 acceptance tests across modules (tests/test_acceptance_pipeline.py) | test-engineer | FR-2 FR-4 FR-5 FR-6 FR-8 FR-9 FR-17 FR-18 NFR-1 NFR-2 NFR-8 | 17 pass; real actionlint pass | PENDING |
| 2026-11-30 | 3 | G2 review fixes (config.py, guards.py, shipper.py, watcher.py + tests) | shipper | FR-16 FR-17 FR-18 NFR-1 | test_guards/test_shipper/test_watcher + 20 new cases, full suite passes | PENDING |
| 2026-11-30 | 3 | CLI wiring (src/shipit/cli.py: run/detect/doctor, watch-error give-up exit 3 incl. OSError/ValueError) | ci-engineer | FR-7 FR-10 FR-14 FR-19 | tests/test_cli.py 21 | PASS (G2 PASS after fixes) |
| 2026-11-30 | 3 | Fixes: watcher _apply/_revert byte-exact (CRLF, non-UTF-8, revert on any Exception); ruff clean src+tests | shipper | FR-16 FR-17 FR-18 NFR-1 | test_watcher +2 cases; full suite pass | PASS (G2 PASS after fixes) |
| 2026-11-30 | 3 | Acceptance tests (tests/test_acceptance_pipeline.py) | test-engineer | FR-2 FR-4 FR-5 FR-6 FR-8 FR-9 FR-17 FR-18 NFR-1 NFR-2 NFR-8 | 17 pass | PASS (G2 PASS after fixes) |
| 2026-11-30 | 3 | Docs (README.md, docs/DEMO.md) | scribe | FR-10 FR-11 FR-16 NFR-1 NFR-9 | n/a | PASS (G2 PASS after fixes) |
| 2026-11-30 | 3 | Integration tests: watcher/heal + copilot/planner (tests/test_integration_watch_heal.py, tests/test_integration_copilot.py) | test-engineer | FR-4 FR-5 FR-15..FR-19 FR-22 NFR-2 NFR-3 NFR-4 | full suite pass, 1 xfail(strict) for stderr-masking bug | PENDING |
| 2026-11-30 | 3 | E2E bug fixes: branch restore, FR-12 check before detect/plan, infra give-up via annotations (no heal), preflight git credential check (src/shipit/cli.py, watcher.py, preflight.py, models.py, templates/pr_comment_giveup.md.j2) | shipheal-lead | FR-11 FR-12 FR-15 FR-16 FR-19 NFR-2 NFR-4 | +9 tests (test_cli, test_watcher, test_preflight); full pytest pass; ruff clean | PENDING |
| 2026-11-30 | 3 | Run state: .shipit/state.json (src/shipit/state.py) + timer labels in cli.py/ui.py | ci-engineer | FR-14 FR-21 NFR-3 | tests/test_state.py, tests/test_cli.py; full suite 257 pass | PENDING |
| 2026-11-30 | 3 | Follow-up fixes: restore original branch, early open-PR check, give-up comment run URL + annotation (cli.py, watcher.py, pr_comment_giveup.md.j2) | ci-engineer, shipper | FR-12 FR-19 | unit tests only; not re-run live | PENDING |
| 2026-11-30 | 3 | Live E2E on 3 demo repos (docs/E2E-REPORT.md, docs/e2e-*.txt): PR/discovery/give-up/idempotency verified; green CI + heal NOT verified (hosted runners disabled by org policy) | test-engineer, shipper | FR-10 FR-11 FR-12 FR-19 | live, 3 repos | PENDING |
| 2026-11-30 | 3 | Demo docs: README.md, docs/DEMO.md, docs/REHEARSAL.md, demo/README.md, demo/reset.ps1 (preview run, -Confirm not run) | scribe | FR-10 FR-12 FR-21 NFR-1 | reset.ps1 preview on 3 repos; dry-run x2; pytest 257 pass | PENDING |
| 2026-12-01 | stretch | FR-24 docker golden tests, FR-25 plugin/ + tests/test_plugin.py, FR-27 healthcheck stub stage (models.py, rules_planner.py, ci.yml.j2, tests/golden/ci.node.docker.yml, ci.python.health.yml, docs/DESIGN.md s17) | ci-engineer | FR-24 FR-25 FR-27 NFR-8 | pytest 268 pass; ruff clean; actionlint clean on goldens | PENDING |

| 2026-12-01 | 4 | CORRECTION NOTE (append-only; no rows deleted): near-duplicate rows above are the same work recorded twice - "Acceptance tests (tests/test_acceptance_pipeline.py)" repeats "G3 acceptance tests across modules"; "Follow-up fixes: restore original branch, early open-PR check, give-up comment..." repeats "E2E bug fixes: branch restore, FR-12 check..."; "Demo docs (README.md, docs/DEMO.md, ...)" overlaps "Docs (README.md, docs/DEMO.md)"; the two "Review fixes"/"G2 review fixes" rows overlap for shipper/watcher. Count each pair once. | scribe | n/a | n/a | n/a |
| 2026-12-01 | 4 | PR body timing line ("ShipIt time to PR: Ns", no time-to-green claim) + token line kept (templates/pr_body.md.j2, shipper.py, tests/test_shipper.py); docs/MANUAL-CHECKLIST.md (M1-M4, M10 run; M5-M9, M11 blocked/covered); NFR-6/NFR-10 measured; FR-23 screenshot docs/assets/pipeline-preview.png | shipper, test-engineer | FR-11 FR-23 NFR-6 NFR-10 | test_shipper +1; full pytest 280 pass | PENDING |
| 2026-12-01 | 4 | Hermetic e2e suite: tests/e2e/conftest.py, fake_gh.py, test_hermetic_e2e.py (12 tests, scenarios 1-8), pyproject.toml `e2e` marker (excluded by default), docs/E2E-HERMETIC.md; no src bugs found | test-engineer | FR-7 FR-11 FR-12 FR-15 FR-16 FR-17 FR-18 FR-19 NFR-1 NFR-4 NFR-10 | pytest -m e2e 12 pass (~120s); default pytest 268 pass (~15s); ruff clean | PENDING |
| 2026-12-01 | 4 | Review fixes: started_at wired from cli, honest 'time before push' PR line; detached-HEAD restore; watcher log-fetch failure classification + retry; give-up comment fence/mention neutralising; healthcheck opt-in in semantic_errors (templates/pr_body.md.j2, pr_comment_giveup.md.j2, cli.py, watcher.py, models.py + tests) | shipheal-lead | FR-11 FR-16 FR-19 FR-27 NFR-6 NFR-8 | +6 tests; default pytest pass; e2e skipped locally (no git/actionlint on PATH); ruff clean | PENDING |
| 2026-12-01 | 4 | Review of cli.py wiring (code-reviewer): PASS, 1 Medium fixed - _restore_branch UnboundLocalError on timeout/OSError (argv built before try) + test_restore_branch_survives_timeout (src/shipit/cli.py, tests/test_cli.py); NFR-10 resolved via e2e marker (docs/MANUAL-CHECKLIST.md); SPEC NFR-3/NFR-2 item ticked (docs/SPEC.md) | ci-lead | FR-7 FR-10 FR-14 NFR-2 NFR-3 NFR-10 | pytest 273 pass 2 skip 12 deselected (~9s); ruff clean | PASS 0C/0H/1M(fixed)/0L |
