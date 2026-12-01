# ShipIt: 3-minute demo script

The CLI is wired. Verified live: detect, Copilot plan, actionlint, PR, run discovery, give-up comment, idempotent re-run (`docs/E2E-REPORT.md`, `docs/REHEARSAL.md`). **Not verified live: a green run and ci-fixer healing**: the org policy disables hosted runners on the demo repos, so segment 1:15-2:30 (red -> diagnosis -> fix -> green) cannot be shown live until a runner is available (options in `docs/REHEARSAL.md`). Until then, show the PR, the red run with its annotation, and `pytest tests\test_integration_watch_heal.py -v` (simulated with fakes; say so). Demo repos: `demo-py-fastapi`, `demo-next-app`, `demo-py-broken` (built by `demo/make_demo_repos.py`; DESIGN §13). The script table below is the target flow; rows that need a green run are unverified.

## Pre-flight (before going on stage)
- [ ] `gh auth login --scopes repo,workflow` done; `shipit doctor` all green.
- [ ] Demo repos pushed, reset to pre-demo state (no CI, no `shipit/*` branches or PRs), clean working trees.
- [ ] Browser tabs ready: the existing PRs for all three repos (green runs only if runners work; backup b).
- [ ] Terminal font large, `--no-color` not needed; Wi-Fi tested.
- [ ] Backup recording saved (see below).

## Script
| Time | Say | Do | Must be visible |
|---|---|---|---|
| 0:00-0:25 | Many Signify repos, inconsistent or missing CI, about an hour each. | Show an empty `.github/` in `demo-next-app`. | Empty `.github/` |
| 0:25-1:15 | One command: repo to green CI. | In `demo-next-app` (and, if time allows, `demo-py-fastapi`): `shipit`. Walk detect, plan, graph, then answer `Y` at "Proceed?". Open the PR. | Detect line (node, npm); spec stages; graph; `actionlint clean`; branch `shipit/add-ci-*`; PR URL; Mermaid rendered in PR body; token meter (est. whole-repo vs payload, billed measured); `.next/cache` step |
| 1:15-2:30 | Now a repo where CI fails for a real reason. | In `demo-py-broken`: `shipit`. Show red run, diagnosis, guard, fix, green. | Red run (`ModuleNotFoundError: yaml`); `ci-fixer` diagnosis; guard ✔ for `requirements.txt`; fix commit and push; green run; PR timeline with 2 commits; summary "auto-fixes 1" |
| 2:30-2:50 | Safety: changes only via PR, never main, minimal agent tools, heal cap of 3. | Show `git log origin/main` unchanged; show `.github/agents/` and skills. | "main untouched" |
| 2:50-3:00 | Time to green, tokens, auto-fixes; built Plan, Design, Execute with Copilot. | Metrics slide. | Time to green (estimate vs manual labelled "estimate") |

Time-saver: start the Actions run for `demo-py-broken` before its segment and cut to the finished PR if the queue is slow (backup d).

For `demo-py-fastapi` the expected screen is: detect line (python 3.11, pip, ruff, pytest), spec stages, graph, `actionlint clean`, PR URL, green run, token meter, "main untouched".

## Backup plan
1. **Recording (a): manual human step; the agent cannot screen-record.** Not done yet. To make it: (1) run `.\demo\reset.ps1` (preview) then `.\demo\reset.ps1 -Confirm`; (2) once hosted or self-hosted runners work (see `docs/REHEARSAL.md`), start OBS (Display Capture, 1080p, mic on) or Win+G (Xbox Game Bar, Win+Alt+R toggles recording; it records one window only); (3) with a large terminal font, run `shipit` in `demo-next-app`, then `demo-py-fastapi`, then `demo-py-broken`, narrating per the script; (4) stop, trim to 3 minutes, save the `.mp4` outside the repo (it may show private repo names) and copy it to the demo laptop plus a USB stick or OneDrive. If runners stay blocked, record the dry-run and the PR/annotation views instead and label the video accordingly; do not present a simulated heal as live.
2. **Pre-created PRs (b):** open tabs to the existing PRs for all three repos (PR #1 in each, currently with red runs caused by disabled runners; green runs only exist once runners work); narrate over them.
3. **No Copilot or network (c):** `shipit run --dry-run --offline-agent` works without Wi-Fi or Copilot and needs no `gh` login (verified: `docs/REHEARSAL.md`, rehearsal 4). It shows the graph, validates the generated workflow with actionlint, prints the git/gh commands it would run and changes nothing; the rules planner is used. It does not print the workflow itself; open `.shipit/ci.generated.yml`.
4. **Queue waits (d):** start runs ahead of time and cut to the finished PR.
5. **Heal doesn't land:** run with `--max-heal 0` to show the diagnosis comment and exit 3, and cite the cap-of-3 unit test (`test_heal_red_three_times_gives_up_at_cap_with_comment`).
6. **Reset:** `.\demo\reset.ps1` previews; `.\demo\reset.ps1 -Confirm` closes shipit PRs, deletes `shipit/*` branches and returns to `main` (details and limits in `demo/README.md`). Preview verified; `-Confirm` not yet run.
