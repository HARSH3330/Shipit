# Hermetic end-to-end verification (2026-12-01)

Real CLI (`shipit.cli.main` in-process and the installed `shipit.exe`), real `git`, real `actionlint`, `--offline-agent` (no Copilot). No network and no GitHub: `gh` is a scripted fake and `origin` is a local bare repo. Covers FR-7, FR-11, FR-12, FR-15 to FR-19, NFR-1, NFR-4 (SPEC US1, US3, US5, US6).

Run: `.venv\Scripts\python.exe -m pytest -m e2e` (12 tests, about 2 min on this Windows box). Files: `tests/e2e/conftest.py`, `tests/e2e/fake_gh.py`, `tests/e2e/test_hermetic_e2e.py`.

## Design
- **Demo repos:** `git archive main` of `C:\Users\670336314\projects\demo-repos\<demo>` (read only) into a tmp repo with a fresh commit; templates are built once per session and copied per test. Override the location with `SHIPIT_DEMO_REPOS`.
- **origin:** preflight requires a github.com fetch URL, so `remote.origin.url` is `https://github.com/e2e-user/demo.git` (a dead-proxy `http.proxy` in a per-test `GIT_CONFIG_GLOBAL` keeps `ls-remote` offline; it only warns) and `remote.origin.pushurl` is a local bare repo. All pushes land in the bare repo; the tests inspect it directly.
- **fake gh:** `tests/e2e/fake_gh.py`, state in a JSON file (`FAKE_GH_STATE`). Emulates `auth status`, `repo view`, `pr list/create/comment`, `run list/view (--log-failed)/rerun`, `api .../annotations`. CI results are computed from the commit actually pushed to the bare branch (e.g. `needs_deps`: red with `ModuleNotFoundError` until `requirements.txt` on that branch lists the package), so a heal commit really turns the next run green. Unknown commands exit 64.
- **On PATH:** a subprocess without a shell cannot run a `.cmd` shim (CreateProcess only appends `.exe`), so the fixture builds `gh.exe` from the venv's console-script launcher with the fake zipped in, and also writes `gh.cmd`. The fixture asserts `which gh` resolves to the fake.
- Watcher sleeps are patched to no-ops; fake CI completes instantly.

## Scenarios (all PASS, 12/12)
| # | Scenario | Test | Verified |
|---|---|---|---|
| 1 | green path, py (via `shipit.exe`) and next | `test_us1_green_path_pr_created_main_untouched[*]` | branch `shipit/add-ci-*`, one PR to main, one commit touching only `.github/workflows/ci.yml`, bare `main` log identical, exit 0, back on `main`, clean tree |
| 2 | demo-py-broken heals on attempt 1 (US5 AC1) | `test_us5_ac1_...` | exit 0, `auto-fixes 1`, fix commit changes only `requirements.txt` (adds PyYAML), pushed to the same shipit branch, runs red then green, no comment |
| 3 | stays red (US5 AC2) | `test_us5_ac2_...` | 3 fix commits, exactly 4 runs (no 4th push), give-up comment with cap text and log excerpt, exit 3 |
| 4 | `--no-heal` and `--max-heal 0` (US5 AC3) | `test_us5_ac3_no_heal[*]` | nothing pushed after the red run, comment posted, exit 3 |
| 5 | app-code failure (US6) | `test_us6_...` | `Needs a human` comment, no commit/push, tree clean, exit 3 |
| 6 | rerun with open PR (US1 AC4) | `test_us1_ac4_...` | exit 0, existing PR URL printed, no second `pr create`, branch tip unchanged |
| 7a | decline at prompt (US3 AC4) | `test_us3_ac4_...` | simulated TTY, answer `n`: exit 130, no branch/commit/PR, tree clean, main untouched |
| 7b | no TTY without `--yes` (FR-7) | `test_fr7_...` (in-process and `shipit.exe`) | exit 2, nothing changed |
| 8 | hosted runners disabled (infra) | `test_infra_failure_...` | NEEDS_HUMAN, annotation text in comment, 0 heal attempts, one run, one commit, exit 3 |

## Findings
- No bugs found in `src/shipit`; no source changes. Files avoided (owned by another agent): `pr_body` template, shipper timing line, generator/docker templates.
- Only config change: `pyproject.toml` registers the `e2e` marker and sets `addopts = "-q -m 'not e2e'"`.
- **NFR-10 trade-off:** the 12 tests spawn about 40 processes each; CreateProcess costs 0.1 to 0.2 s here (about 0.65 s per `Runner` call in preflight), so the suite takes about 120 s, over the 60 s budget. Therefore it is excluded from the default `pytest -q` (268 pass in about 15 s) and must be run explicitly (`-m e2e`) or as a separate CI job. Not added to a workflow here (no new files outside `tests/e2e`, `docs`, `.squad`).
- Observation: with a github.com fetch URL and no network, preflight's `git ls-remote` only warns (`check network and credentials`), as designed.
- Not covered: Copilot-driven planning/fixing (offline rules only), real GitHub Actions behaviour.
