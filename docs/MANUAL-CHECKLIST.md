# Manual checklist (DESIGN §12) - results

Run 2026-12-01 on Windows. Demo repos were copied from `C:\Users\670336314\projects\demo-repos` into
`.scratch-manual\` (originals untouched; scratch dir removed afterwards). Outputs below are real, trimmed only where marked.

| ID | Item | Result |
|---|---|---|
| M1 | `shipit doctor` all green | PARTIAL: all local checks ok, network check warns (see below) |
| M2 | `--dry-run` demo-py-fastapi | PASS |
| M3 | `--dry-run` demo-next-app | PASS |
| M4 | `--dry-run --offline-agent` | PASS (rules path; Wi-Fi was NOT switched off, Copilot is simply bypassed) |
| M5 | Real run demo-py-fastapi: PR, diagram, Actions green | LIVE-ONLY / BLOCKED: needs GitHub; green CI not verifiable (hosted runners disabled by org policy, see `docs/E2E-REPORT.md`). PR-body/diagram rendering covered by unit tests; hermetic flow in `docs/E2E-HERMETIC.md` (lane A). |
| M6 | Real run demo-next-app: green, `.next/cache` step | LIVE-ONLY / BLOCKED (same). Cache step present in golden `tests/golden/ci.node.yml`; hermetic E2E (lane A). |
| M7 | Real run demo-py-broken: red -> heal 1 -> green, 2 commits | LIVE-ONLY / BLOCKED (no green CI possible). Heal logic covered by `tests/test_integration_watch_heal.py` and hermetic E2E (lane A); NOT verified live. |
| M8 | `--max-heal 0`: no push, comment, exit 3 | Covered by `tests/test_cli.py::test_red_run_heal_cap_and_giveup_exit3` and hermetic E2E (lane A); live give-up comment seen in `docs/E2E-REPORT.md`. |
| M9 | Forbidden fix -> "needs human" comment | Unit-only (`tests/test_integration_watch_heal.py`, app-code NEEDS_HUMAN); hermetic E2E (lane A). SHOULD item. |
| M10 | no `--allow-all`/`--yolo` in `src/` | PASS (0 matches) |
| M11 | Reset script restores the three repos | NOT RUN: `demo/reset.ps1` mutates GitHub repos; only a preview was run earlier (see `.squad/completed.md`). SHOULD item. |

## M1 `shipit doctor`
In the ShipIt repo itself (no `origin`) it correctly fails, exit 2:
```
[x] preflight failed: remote: no `origin` remote. Fix: `git remote add origin https://github.com/<owner>/<repo>.git`
```
In the demo-py-fastapi copy (exit 0):
```
  [ok] git work tree: ok
  [ok] clean tree: ok
  [ok] remote: ok
  [ok] gh auth: ok
  [ok] actionlint: ok
  [ok] copilot: ok
  [!] `git ls-remote origin` failed; check network and credentials (Fix: `gh auth setup-git`)
```
Not fully green: the copy's `origin` (`harsh-shah_signify/demo-py-fastapi`) is not reachable with current credentials.

## M2 demo-py-fastapi `shipit run --dry-run --yes` (exit 0, `git status` clean, planner: copilot)
```
[2/6] Detect stack   [ok] python / pip
[3/6] Plan pipeline  [ok] planned by copilot
Layer 1: [lint]  [test]    Dependencies: none (all stages run in parallel)
[5/6] Generate and validate  [ok] actionlint clean 1.7.12
  Whole-repo context (est.)  204 tok  11 files
  ShipIt payload (est.)      188 tok  -> 7.8% less repo context
  Copilot billed (measured)  15,929 in / 1,020 out  2 calls
Summary   elapsed 45 s | time to green not measured (dry-run) | no PR | main untouched
```

## M3 demo-next-app `shipit run --dry-run --yes` (exit 0, `git status` clean, planner: copilot)
```
[2/6] Detect stack   [ok] node / npm
Layer 1: [lint]  [test]   Layer 2: [build]   Dependencies: lint -> build, test -> build
[5/6] Generate and validate  [ok] actionlint clean 1.7.12
  Whole-repo context (est.)  285 tok  10 files
  ShipIt payload (est.)      171 tok  -> 40.0% less repo context
  Copilot billed (measured)  15,887 in / 678 out  2 calls
Summary   elapsed 1 m 01 s | time to green not measured (dry-run) | no PR | main untouched
```

## M4 demo-py-fastapi `--dry-run --offline-agent --yes` (exit 0, `git status` clean)
```
[3/6] Plan pipeline  [ok] planned by rules
  Copilot billed (measured)  n/a (offline)
Summary   elapsed 1.1 s | time to green not measured (dry-run) | no PR | main untouched
```

## M10
`grep -rE "allow-all|yolo|allow-all-tools" src/` (run with the repo grep tool): `No matches found.`

## NFR-6 (ShipIt-controlled time start -> PR-ready, dry runs; `.shipit/state.json` `timings.elapsed_s`)
| Run | elapsed_s | Target <= 60 s |
|---|---|---|
| demo-py-fastapi, Copilot planner | 45.19 | PASS |
| demo-next-app, Copilot planner | 61.29 | FAIL by 1.3 s (single sample) |
| demo-py-fastapi, `--offline-agent` | 1.09 | PASS |

The time is dominated by the two Copilot calls (planner); the rules path takes ~1 s. These are dry runs (no push/PR call), so
real PR-open time adds git push + `gh pr create`. `summary.json` itself holds token data only; timings live in `state.json`.

## NFR-10 pytest wall time (`pytest -q -p no:cacheprovider`, wrapper-measured)
- 8.2 s on a warm run: PASS (< 10 s).
- 16.5 s on the first run after edits (cold: bytecode/imports/AV scan): FAIL on that run.
- Slowest tests: real-actionlint tests (0.68 s, 0.56 s), fake-copilot-on-PATH (0.60 s); pytest collection/import is ~1.9 s.
  NFR-10 is therefore met only when warm on this machine; margin is thin.
- UPDATE (after lane A added `tests/e2e/`): plain `pytest` now collects 280 tests and takes 128-169 s (two runs), FAIL of the
  "< 10 s" criterion for the whole tree. Cause: `tests/e2e/test_hermetic_e2e.py` (real git + subprocess CLI runs; slowest
  19.2 s, 15.9 s, 12.8 s, 12.0 s). The unit suite without it was the ~8 s above. Not faked: either exclude `tests/e2e` from the
  default run (e.g. a marker / `--ignore=tests/e2e`) for NFR-10, or accept that NFR-10 applies to the unit suite only; needs a
  decision (owner of tests/e2e / pytest config).
- RESOLVED 2026-12-01: `pyproject.toml` already has `addopts = "-q -m 'not e2e'"`, so default `pytest` skips the e2e tests
  (run them with `pytest -m e2e`). Measured: 272 passed, 2 skipped, 12 deselected in 6.46 s (wall 7.9 s): PASS (< 10 s).
  `ruff check .` clean; `allow-all`/`yolo` in `src/`: 0 matches. [NFR-10, NFR-3]

## FR-23 pipeline preview
`file://` is blocked in the Playwright browser tools, so the generated `.shipit/pipeline.html` (self-contained SVG, no external
assets) was served via `python -m http.server` on 127.0.0.1 and opened there. Screenshot: `docs/assets/pipeline-preview.png`
(demo-next-app). Confirmed in the DOM: 3 node boxes (Lint, Test, Build with their commands) and 2 arrowed edges
(lint -> build, test -> build), all visible. Only console error: `favicon.ico` 404 from the ad-hoc server.
