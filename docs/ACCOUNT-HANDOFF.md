# Account handoff (old account: harsh-shah_signify)

Recorded 2026-12-01 before switching GitHub accounts. Evidence from the old account must stay as-is:
`docs/E2E-REPORT.md` and `docs/e2e-*.txt` (live runs; hosted runners were disabled by enterprise policy).

## What the old account owns (all PRIVATE; the EMU account forbids public repos)
| Repo | Local copy (`origin` -> old account) | Open PR (branch) |
|---|---|---|
| `harsh-shah_signify/shipit` | `projects\shipit` | none checked (code on `main` + backup branch) |
| `harsh-shah_signify/demo-py-fastapi` | `projects\demo-repos\demo-py-fastapi` | #1 `shipit/add-ci-20261130-104241` |
| `harsh-shah_signify/demo-next-app` | `projects\demo-repos\demo-next-app` | #1 `shipit/add-ci-20261130-104529` |
| `harsh-shah_signify/demo-py-broken` | `projects\demo-repos\demo-py-broken` | #1 `shipit/add-ci-20261130-104641` |

`gh` was logged in as `harsh-shah_signify` with scopes gist, read:org, repo, workflow.

## Not done on purpose
`demo\reset.ps1 -Confirm` was NOT run. It mutates GitHub repos (closes PRs, deletes `shipit/*` branches); run it only on the
new account's repos when you are ready for a live demo.

## Switching checklist
1. `gh auth login --scopes repo,workflow`, then `gh auth setup-git`.
2. Create the repos under the new account, then `git remote set-url origin <new url>` in each local copy and push.
3. Enable Actions; confirm hosted runners work before re-running M5-M9 and M11 (see `docs/MANUAL-CHECKLIST.md`).
